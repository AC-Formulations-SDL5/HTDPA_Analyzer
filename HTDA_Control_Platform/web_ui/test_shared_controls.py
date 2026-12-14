import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

import server


class TestCameraSessionIntent(unittest.TestCase):
    def setUp(self):
        self.initial = server.camera_session_snapshot()

    def tearDown(self):
        with server._camera_session_lock:
            server._camera_session.update({
                key: self.initial[key] for key in ("running", "quality", "revision")
            })

    def intent_fields(self, intent):
        return {key: intent[key] for key in ("running", "quality", "revision")}

    def test_restart_default_is_stopped(self):
        with server._camera_session_lock:
            server._camera_session.update(running=False, quality="low", revision=0)

        self.assertEqual(
            self.intent_fields(server.camera_session_snapshot()),
            {"running": False, "quality": "low", "revision": 0},
        )
        self.assertTrue(server.camera_session_snapshot()["instance"])

    def test_show_and_stop_are_shared_revisioned_commands(self):
        with server._camera_session_lock:
            server._camera_session.update(running=False, quality="low", revision=0)

        status, shown = server.handle_camera_session_post({"action": "show"})
        self.assertEqual(status, 200)
        self.assertEqual(
            self.intent_fields(shown["intent"]),
            {"running": True, "quality": "low", "revision": 1},
        )

        status, stopped = server.handle_camera_session_post({"action": "stop"})
        self.assertEqual(status, 200)
        self.assertEqual(
            self.intent_fields(stopped["intent"]),
            {"running": False, "quality": "low", "revision": 2},
        )
        self.assertEqual(shown["intent"]["instance"], stopped["intent"]["instance"])

    def test_quality_is_shared_and_invalid_actions_are_rejected(self):
        status, changed = server.handle_camera_session_post(
            {"action": "quality", "quality": "high"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(changed["intent"]["quality"], "high")

        status, error = server.handle_camera_session_post(
            {"action": "quality", "quality": "ultra"}
        )
        self.assertEqual(status, 400)
        self.assertFalse(error["ok"])

    @patch.object(server, "_open_camera_stream")
    @patch.object(server, "_cam_slots")
    def test_stopped_intent_rejects_new_stream_before_allocating_viewer(self, slots, open_stream):
        handler = SimpleNamespace(path="/camera?q=high")
        handler._send_json = Mock()
        with patch.object(server, "camera_session_snapshot", return_value={"running": False, "quality": "low"}):
            server.DashboardHandler._handle_camera_stream(handler)

        handler._send_json.assert_called_once_with(409, {"ok": False, "error": "livestream is stopped"})
        slots.acquire.assert_not_called()
        open_stream.assert_not_called()

    @patch.object(server, "_open_camera_stream")
    def test_running_stream_proxies_chunks_unbuffered(self, open_stream):
        mock_resp = Mock()
        mock_resp.getheader.return_value = "multipart/x-mixed-replace; boundary=FRAME"
        mock_fp = Mock()
        mock_fp.read1.side_effect = [b"--FRAME\r\nchunk1", b"chunk2", b""]
        mock_resp.fp = mock_fp
        mock_conn = Mock()
        open_stream.return_value = (mock_conn, mock_resp, "")

        handler = SimpleNamespace(path="/camera?q=low")
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = Mock()

        with patch.object(server, "camera_session_snapshot", return_value={"running": True, "quality": "low"}):
            server.DashboardHandler._handle_camera_stream(handler)

        handler.send_response.assert_called_once_with(200)
        self.assertEqual(handler.wfile.write.call_count, 2)
        self.assertEqual(handler.wfile.flush.call_count, 2)
        mock_conn.close.assert_called_once()


class TestSerializedRunCommand(unittest.TestCase):
    def setUp(self):
        self._cruise_patch = patch.object(server, "set_cruise_only", return_value=False)
        self._cruise_patch.start()
        # Default: no independent recording in progress before /run.
        self._finalize_patch = patch.object(
            server, "_finalize_independent_recording_before_run", return_value=(None, None)
        )
        self._finalize_patch.start()
        self._local_rec_patch = patch.object(
            server, "_start_local_recording", return_value=(True, None)
        )
        self._local_rec_patch.start()

    def tearDown(self):
        self._local_rec_patch.stop()
        self._finalize_patch.stop()
        self._cruise_patch.stop()

    def request_body(self):
        return json.dumps({
            "settings": {
                "rpm": "30",
                "distance_mm": "37",
                "approach_rpm": "5",
                "slow_zone_mm": "5",
                "startup_search_mm": "5",
                "home_overrun_mm": "0.25",
                "acceleration": "3.125",
                "deceleration": "3.125",
                "use_tic_ramps": "0",
                "sleep_bottom_s": "1.5",
                "sleep_top_s": "1.5",
                "num_cycles": "2",
                "run_forever": "0",
                "start_at": "raised",
            },
            "calibration": {"k1": "1", "k2": "1", "k3": "1", "k4": "1"},
        }).encode()

    @patch.object(server, "_proxy_request")
    @patch.object(server, "set_start_at")
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_start_applies_settings_then_runs_once(self, _state, set_start, proxy):
        proxy.side_effect = [(200, [], b"ok"), (200, [], b"ok"), (200, [], b"running")]

        status, result = server._start_run_command(self.request_body())

        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(
            [call.args[1] for call in proxy.call_args_list],
            ["/pump/settings", "/sensor/calib", "/pump/run"],
        )
        set_start.assert_called_once_with("raised")

    @patch.object(server, "_proxy_request")
    @patch.object(server, "_pump_motion_state", return_value=("RUNNING", None))
    def test_start_while_already_running_does_not_warn(self, _state, proxy):
        status, result = server._start_run_command(self.request_body())

        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertTrue(result["already_running"])
        proxy.assert_not_called()

    @patch.object(server, "_proxy_request")
    @patch.object(server, "_pump_motion_state", side_effect=[("IDLE", None), ("RUNNING", None)])
    def test_busy_reply_is_success_when_the_run_started(self, _state, proxy):
        proxy.side_effect = [(200, [], b"ok"), (200, [], b"ok"), (409, [], b"busy")]

        status, result = server._start_run_command(self.request_body())

        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertTrue(result["reconciled"])

    @patch.object(server, "_proxy_request")
    @patch.object(server, "socket_status", return_value={"ok": False, "error": "outlet unreachable"})
    @patch.object(server, "get_outlet_labels", return_value=[{"id": 2, "name": "Pump", "role": "pump"}])
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_start_requires_confirmed_power_for_assigned_pump_outlet(self, _state, _labels, _socket, proxy):
        status, result = server._start_run_command(self.request_body())

        self.assertEqual(status, 503)
        self.assertIn("outlet", result["error"])
        proxy.assert_not_called()

    def test_simultaneous_starts_accept_only_one_run(self):
        remote_state = {"state": "IDLE"}
        run_calls = []
        results = []
        barrier = threading.Barrier(2)

        def pump_state():
            return remote_state["state"], None

        def proxy_request(method, path, headers, body):
            if path == "/pump/run":
                run_calls.append(path)
                remote_state["state"] = "RUNNING"
            return 200, [], b"running"

        def start():
            barrier.wait()
            results.append(server._start_run_command(self.request_body())[0])

        with patch.object(server, "_pump_motion_state", side_effect=pump_state):
            with patch.object(server, "_proxy_request", side_effect=proxy_request):
                with patch.object(server, "set_start_at"):
                    with patch.object(server, "_start_local_recording", return_value=(True, None)):
                        threads = [threading.Thread(target=start) for _ in range(2)]
                        for thread in threads:
                            thread.start()
                        for thread in threads:
                            thread.join(timeout=2)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertCountEqual(results, [200, 200])
        self.assertEqual(run_calls, ["/pump/run"])

    @patch.object(server, "_proxy_request")
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_out_of_range_settings_never_reach_esp(self, _state, proxy):
        data = json.loads(self.request_body())
        data["settings"]["rpm"] = "81"

        status, result = server._save_shared_settings(json.dumps(data).encode())

        self.assertEqual(status, 400)
        self.assertIn("rpm", result["error"])
        proxy.assert_not_called()

    @patch.object(server, "_proxy_request")
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_approach_above_cruise_is_rejected(self, _state, proxy):
        data = json.loads(self.request_body())
        data["settings"]["approach_rpm"] = "40"
        data["settings"]["rpm"] = "30"

        status, result = server._save_shared_settings(json.dumps(data).encode())

        self.assertEqual(status, 400)
        self.assertIn("approach_rpm", result["error"])
        proxy.assert_not_called()

    @patch.object(server, "_proxy_request")
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_stroke_above_48_mm_is_rejected(self, _state, proxy):
        data = json.loads(self.request_body())
        data["settings"]["distance_mm"] = "49"

        status, result = server._save_shared_settings(json.dumps(data).encode())

        self.assertEqual(status, 400)
        self.assertIn("distance_mm", result["error"])
        proxy.assert_not_called()

    @patch.object(server, "set_start_at")
    @patch.object(server, "_proxy_request", return_value=(200, [], b"ok"))
    @patch.object(server, "_pump_motion_state", return_value=("RUNNING", None))
    def test_live_settings_do_not_change_cycle_or_carriage_fields(self, _state, proxy, set_start):
        status, result = server._save_shared_settings(self.request_body())

        self.assertEqual(status, 200)
        self.assertTrue(result["applied_live"])
        pump_settings = parse_qs(proxy.call_args_list[0].args[3].decode())
        self.assertNotIn("num_cycles", pump_settings)
        self.assertNotIn("run_forever", pump_settings)
        self.assertNotIn("start_at", pump_settings)
        set_start.assert_not_called()


class TestSerializedStopCommand(unittest.TestCase):
    @patch.object(server, "_proxy_request", return_value=(200, [], b"ok"))
    def test_stop_requests_motor_and_recording_stop_once(self, proxy):
        status, result = server._stop_run_command()

        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(
            [call.args[1] for call in proxy.call_args_list],
            ["/pump/stop"],
        )

    @patch.object(server, "_proxy_request", return_value=(200, [], b"ok"))
    def test_missing_pump_stop_still_stops_through_legacy_route(self, proxy):
        proxy.side_effect = [(404, [], b"not found"), (200, [], b"ok")]

        status, result = server._stop_run_command()

        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "STOPPING")


class TestAutoOffSafety(unittest.TestCase):
    def setUp(self):
        self.previous_result = server._timer_last_result

    def tearDown(self):
        with server._timer_lock:
            server._timer_last_result = self.previous_result

    @patch.object(server, "TIMER_STOP_CONFIRM_TIMEOUT_S", 0)
    @patch.object(server, "socket_set_switch", return_value={"ok": True, "on": False})
    @patch.object(server, "get_outlet_labels", return_value=[
        {"id": 1, "name": "Pump", "role": "pump"},
        {"id": 2, "name": "Heater", "role": "heater"},
    ])
    @patch.object(server, "_proxy_request", return_value=(200, [], b"stopping"))
    @patch.object(server, "_pump_motion_state", side_effect=[("RUNNING", None), ("RUNNING", None)])
    def test_auto_off_leaves_pump_powered_without_confirmed_idle(self, _state, _proxy, _labels, switch):
        result = server._execute_auto_off([1, 2])

        self.assertFalse(result["ok"])
        self.assertFalse(result["pump_idle_confirmed"])
        self.assertEqual(result["skipped_outlets"], [1])
        self.assertEqual([call.args[0] for call in switch.call_args_list], [2])
        self.assertEqual(server.get_timer_public()["last_result"]["skipped_outlets"], [1])

    @patch.object(server, "TIMER_STOP_CONFIRM_TIMEOUT_S", 0)
    @patch.object(server, "socket_set_switch", return_value={"ok": True, "on": False})
    @patch.object(server, "get_outlet_labels", return_value=[{"id": 1, "name": "Pump", "role": "pump"}])
    @patch.object(server, "_proxy_request", return_value=(200, [], b"stopping"))
    @patch.object(server, "_pump_motion_state", side_effect=[("RUNNING", None), ("IDLE", None), ("IDLE", None)])
    def test_auto_off_cuts_pump_only_after_confirmed_idle(self, _state, _proxy, _labels, switch):
        result = server._execute_auto_off([1])

        self.assertTrue(result["ok"])
        self.assertTrue(result["pump_idle_confirmed"])
        switch.assert_called_once_with(1, False)

    @patch.object(server, "TIMER_STOP_CONFIRM_TIMEOUT_S", 0)
    @patch.object(server, "socket_set_switch", return_value={"ok": True, "on": False})
    @patch.object(server, "get_outlet_labels", return_value=[
        {"id": 1, "name": "Pump", "role": "pump"},
        {"id": 2, "name": "Heater", "role": "heater"},
    ])
    @patch.object(server, "_proxy_request", return_value=(200, [], b"stopping"))
    @patch.object(server, "_pump_motion_state", side_effect=[("RUNNING", None), ("IDLE", None), ("IDLE", None)])
    def test_auto_off_waits_for_active_pump_even_without_pump_outlet_selected(self, _state, proxy, _labels, switch):
        result = server._execute_auto_off([2])

        self.assertTrue(result["pump_idle_confirmed"])
        switch.assert_called_once_with(2, False)
        self.assertEqual([call.args[1] for call in proxy.call_args_list], ["/pump/stop"])

    @patch.object(server, "TIMER_STOP_CONFIRM_TIMEOUT_S", 0)
    @patch.object(server, "socket_set_switch", return_value={"ok": True, "on": False})
    @patch.object(server, "get_outlet_labels", return_value=[{"id": 2, "name": "Outlet 2", "role": "spare"}])
    @patch.object(server, "_proxy_request", return_value=(200, [], b"stopping"))
    @patch.object(server, "_pump_motion_state", side_effect=[("RUNNING", None), ("RUNNING", None)])
    def test_auto_off_preserves_unknown_outlets_if_pump_stop_is_unconfirmed(self, _state, _proxy, _labels, switch):
        result = server._execute_auto_off([2])

        self.assertFalse(result["ok"])
        self.assertEqual(result["skipped_outlets"], [2])
        switch.assert_not_called()

    @patch.object(server, "TIMER_STOP_CONFIRM_TIMEOUT_S", 0)
    @patch.object(server, "_wait_for_pump_idle")
    @patch.object(server, "socket_set_switch", return_value={"ok": True, "on": False})
    @patch.object(server, "get_outlet_labels", return_value=[{"id": 1, "name": "Pump", "role": "pump"}])
    @patch.object(server, "_proxy_request", return_value=(200, [], b"stopping"))
    @patch.object(server, "_pump_motion_state", return_value=("RUNNING", None))
    def test_start_is_blocked_while_auto_off_waits_for_idle(self, _state, _proxy, _labels, _switch, wait_idle):
        wait_entered = threading.Event()
        allow_wait_to_finish = threading.Event()

        def wait_for_idle(_timeout):
            wait_entered.set()
            allow_wait_to_finish.wait(timeout=2)
            return False, "RUNNING", None

        wait_idle.side_effect = wait_for_idle
        worker = threading.Thread(target=server._execute_auto_off, args=([1],))
        worker.start()
        self.assertTrue(wait_entered.wait(timeout=1))

        status, result = server._start_run_command(TestSerializedRunCommand().request_body())
        self.assertEqual(status, 409)
        self.assertIn("auto-off", result["error"])

        allow_wait_to_finish.set()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())


class TestPumpOutletInterlock(unittest.TestCase):
    def test_pump_outlet_off_serializes_before_start_check(self):
        outlet_state = {"on": True}
        off_started = threading.Event()
        allow_off_to_finish = threading.Event()
        start_finished = threading.Event()
        start_result = []

        def set_switch(outlet_id, on):
            outlet_state["on"] = on
            off_started.set()
            allow_off_to_finish.wait(timeout=2)
            return {"ok": True, "on": on, "switches": {outlet_id: on}}

        def start():
            start_result.append(server._start_run_command(TestSerializedRunCommand().request_body())[0])
            start_finished.set()

        with patch.object(server, "socket_is_configured", return_value=True):
            with patch.object(server, "get_outlet_labels", return_value=[{"id": 1, "name": "Pump", "role": "pump"}]):
                with patch.object(server, "socket_status", side_effect=lambda: {"ok": True, "switches": {1: outlet_state["on"]}}):
                    with patch.object(server, "socket_set_switch", side_effect=set_switch):
                        with patch.object(server, "_pump_motion_state", return_value=("IDLE", None)):
                            with patch.object(server, "_proxy_request", return_value=(200, [], b"ok")) as proxy:
                                with patch.object(server, "set_start_at"):
                                    off = threading.Thread(
                                        target=server._handle_socket_post,
                                        args=("/socket/off", json.dumps({"id": 1}).encode()),
                                    )
                                    off.start()
                                    self.assertTrue(off_started.wait(timeout=1))
                                    start_thread = threading.Thread(target=start)
                                    start_thread.start()
                                    self.assertFalse(start_finished.wait(timeout=0.05))
                                    allow_off_to_finish.set()
                                    off.join(timeout=2)
                                    start_thread.join(timeout=2)

        self.assertFalse(off.is_alive())
        self.assertFalse(start_thread.is_alive())
        self.assertEqual(start_result, [409])
        self.assertNotIn("/run", [call.args[1] for call in proxy.call_args_list])


class TestNetworkInfo(unittest.TestCase):
    def test_network_info_structure(self):
        info = server._network_info()
        self.assertTrue(info.get("ok"))
        self.assertIn("hostname", info)
        self.assertIn("short_hostname", info)
        self.assertIn("port", info)
        self.assertIn("lan_urls", info)
        self.assertIn("tailscale_url", info)
        self.assertEqual(info["port"], server.UI_PORT)


class TestV6PumpLiveAndCommands(unittest.TestCase):
    def tearDown(self):
        for path in (server.PUMP_LIVE_FILE, server.PUMP_COMMAND_FILE):
            try:
                if path.is_file():
                    path.unlink()
            except OSError:
                pass

    def test_inject_merges_local_live_telemetry(self):
        server.DATA_DIR.mkdir(parents=True, exist_ok=True)
        server.PUMP_LIVE_FILE.write_text(
            json.dumps({
                "position_mm": 12.5,
                "motor_rpm_signed": -7.25,
                "velocity_steps_s": -1000,
                "rx_active": True,
            }),
            encoding="utf-8",
        )
        raw = json.dumps({"state": "IDLE", "rpm": 30, "tx_active": False}).encode()
        out, changed = server._inject_start_at(raw)
        self.assertTrue(changed)
        payload = json.loads(out)
        self.assertEqual(payload["position_mm"], 12.5)
        self.assertEqual(payload["motor_rpm_signed"], -7.25)
        self.assertTrue(payload["rx_active"])
        self.assertTrue(payload["tx_active"])
        self.assertIn("start_at", payload)

    def test_queue_check_and_jog_commands(self):
        status, result = server._queue_pump_command("check")
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(result["command"]["action"], "check")
        self.assertEqual(result["command"]["status"], "queued")

        status, result = server._queue_pump_command("jog", target_mm=10)
        self.assertEqual(status, 200)
        self.assertEqual(result["command"]["action"], "jog")
        self.assertEqual(result["command"]["target_mm"], 10.0)

    def test_jog_target_updates_while_running(self):
        server._write_pump_command({"action": "jog", "status": "running", "target_mm": 5})
        status, result = server._queue_pump_command("jog", target_mm=18.5)
        self.assertEqual(status, 200)
        self.assertEqual(result["command"]["target_mm"], 18.5)
        self.assertEqual(result["command"]["status"], "running")

    def test_rx_start_at_alias(self):
        self.assertEqual(server._normalize_start_at("rx"), "bottom")


class TestIndependentFlowRecording(unittest.TestCase):
    def tearDown(self):
        server._set_recording_mode(None)
        server._run_recording_armed = False
        try:
            server._flow_recorder.stop()
        except Exception:
            pass

    @patch.object(server, "_start_local_recording", return_value=(True, None))
    @patch.object(
        server._flow_recorder,
        "status",
        return_value={"recording": False, "mode": None, "manual_csv": None, "run_csv": None},
    )
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_start_independent_record(self, _state, _status, start_local):
        status, result = server._start_record_command()
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "manual")
        start_local.assert_called_once_with("manual")

    @patch.object(server, "_pump_motion_state", return_value=("RUNNING", None))
    def test_independent_record_blocked_while_pump_runs(self, _state):
        status, result = server._start_record_command()
        self.assertEqual(status, 409)
        self.assertIn("pump", result["error"])

    @patch.object(
        server._flow_recorder,
        "stop",
        return_value={"file_name": "manual_20260101_120000.csv", "size_bytes": 12},
    )
    @patch.object(
        server._flow_recorder,
        "status",
        return_value={"recording": True, "mode": "manual", "manual_csv": None, "run_csv": None},
    )
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_stop_independent_record_archives_csv(self, _state, _status, stop_local):
        server._set_recording_mode("manual")
        status, result = server._stop_record_command()
        self.assertEqual(status, 200)
        self.assertFalse(result["recording"])
        self.assertEqual(result["manual_csv"]["file_name"], "manual_20260101_120000.csv")
        self.assertIsNone(server._get_recording_mode())
        stop_local.assert_called_once()

    @patch.object(server, "_start_local_recording", return_value=(True, None))
    @patch.object(server, "_apply_shared_settings", return_value=(200, {"ok": True}))
    @patch.object(server, "_proxy_request", return_value=(200, [], b"running"))
    @patch.object(server, "_finalize_independent_recording_before_run", return_value=(
        {"file_name": "manual_20260101_110000.csv", "size_bytes": 40}, None
    ))
    @patch.object(server, "get_outlet_labels", return_value=[])
    @patch.object(server, "_pump_motion_state", return_value=("IDLE", None))
    def test_start_run_archives_independent_recording_first(
        self, _state, _labels, finalize, proxy, _settings, start_local
    ):
        body = TestSerializedRunCommand().request_body()
        status, result = server._start_run_command(body)
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(result["manual_csv_archived"]["file_name"], "manual_20260101_110000.csv")
        finalize.assert_called_once()
        start_local.assert_called_once_with("run")
        self.assertEqual(proxy.call_args.args[1], "/pump/run")

    @patch.object(server, "_maybe_finalize_run_recording")
    def test_inject_adds_recording_mode_fields(self, _finalize):
        with patch.object(
            server._flow_recorder,
            "status",
            return_value={
                "recording": True,
                "mode": "manual",
                "file_name": "manual_active.csv",
                "elapsed_s": 12.0,
                "csv_size_bytes": 100,
                "record_interval_s": 1.0,
                "seconds_to_next_record": 0.4,
                "sample_count": 12,
                "manual_csv": {"file_name": "manual_prev.csv", "size_bytes": 10},
                "run_csv": None,
            },
        ):
            raw = json.dumps({"run": {"recording": False}}).encode()
            out, changed = server._inject_recording_fields(raw)
        self.assertTrue(changed)
        payload = json.loads(out)
        self.assertTrue(payload["run"]["recording"])
        self.assertEqual(payload["run"]["mode"], "manual")
        self.assertTrue(payload["run"]["manual_csv_ready"])
        self.assertEqual(payload["run"]["manual_file_name"], "manual_prev.csv")
        self.assertEqual(payload["run"]["file_name"], "manual_active.csv")


if __name__ == "__main__":
    unittest.main()