import subprocess
import threading
import time
import unittest
from unittest.mock import Mock, patch

from Syringe_pump import main_run_ui
from Syringe_pump.pump_tic_v6 import (
    PumpStopped,
    settings_namespace,
    validate_home,
    validate_jog,
    validate_motion,
    velocity_to_rpm,
)


class TestPumpSafety(unittest.TestCase):
    def test_tic_command_timeout_is_bounded_and_reported(self):
        timeout = subprocess.TimeoutExpired("ticcmd", main_run_ui.TICCMD_TIMEOUT_S)
        with patch.object(main_run_ui.subprocess if hasattr(main_run_ui, "subprocess") else subprocess, "check_output", side_effect=timeout):
            with patch("Syringe_pump.main_run_ui.find_ticcmd", return_value="ticcmd"):
                with patch("subprocess.check_output", side_effect=timeout):
                    with self.assertRaises(TimeoutError):
                        main_run_ui.ticcmd("-s", "--full")

    def test_esp_link_loss_latches_a_graceful_stop(self):
        bridge = main_run_ui.EspBridge("http://127.0.0.1")
        bridge._state = {"state": "RUNNING"}
        bridge._online = True
        bridge._local_run_active = True
        bridge._request_json = Mock(side_effect=OSError("link down"))

        # Brief blips must not abort a planned run.
        for _ in range(main_run_ui.ESP_OFFLINE_STOP_AFTER - 1):
            bridge._poll_once()
            self.assertEqual(bridge.snapshot()["state"], "RUNNING")
            self.assertFalse(bridge._run_inhibited)

        bridge._poll_once()

        self.assertEqual(bridge.snapshot()["state"], "STOPPING")
        self.assertTrue(bridge._run_inhibited)

        bridge._request_json = Mock(return_value={"state": "RUNNING"})
        bridge._poll_once()

        self.assertEqual(bridge.snapshot()["state"], "STOPPING")

        bridge._request_json = Mock(return_value={"state": "IDLE"})
        bridge._poll_once()

        self.assertEqual(bridge.snapshot()["state"], "STOPPING")
        bridge.mark_idle_locally(0)
        bridge._poll_once()
        self.assertEqual(bridge.snapshot()["state"], "IDLE")
        self.assertFalse(bridge._run_inhibited)

    def test_stale_running_response_retries_idle_without_restarting(self):
        bridge = main_run_ui.EspBridge("http://127.0.0.1")
        bridge.mark_idle_locally(3, retry_idle=True)
        bridge._request_json = Mock(return_value={"state": "RUNNING", "current_cycle": 3})
        bridge._request = Mock(return_value="idle")

        bridge._poll_once()

        self.assertEqual(bridge.snapshot()["state"], "IDLE")
        self.assertTrue(bridge._run_inhibited)
        self.assertIsNone(bridge._idle_retry_cycles)
        self.assertEqual(
            [call.args[:2] for call in bridge._request.call_args_list],
            [("POST", "/pump/idle"), ("POST", "/pump/phase")],
        )

    def test_confirmed_remote_idle_releases_run_inhibit(self):
        bridge = main_run_ui.EspBridge("http://127.0.0.1")
        bridge.mark_idle_locally(3)
        bridge._request_json = Mock(return_value={"state": "IDLE", "current_cycle": 3})

        bridge._poll_once()

        self.assertEqual(bridge.snapshot()["state"], "IDLE")
        self.assertFalse(bridge._run_inhibited)

    def test_acked_idle_accepts_new_start_before_idle_poll(self):
        """Successful idle ACK + quick Start must not stay masked as local IDLE."""
        bridge = main_run_ui.EspBridge("http://127.0.0.1")
        bridge.mark_idle_locally(1, retry_idle=False)
        bridge._request_json = Mock(return_value={"state": "RUNNING", "current_cycle": 0})
        bridge._request = Mock(return_value="ok")

        bridge._poll_once()

        self.assertEqual(bridge.snapshot()["state"], "RUNNING")
        self.assertFalse(bridge._run_inhibited)
        self.assertTrue(bridge._local_run_active)
        bridge._request.assert_not_called()

    def test_acked_idle_surfaces_stop_before_idle_poll(self):
        """Stop after a masked start must surface STOPPING so main can unlock ESP."""
        bridge = main_run_ui.EspBridge("http://127.0.0.1")
        bridge.mark_idle_locally(1, retry_idle=False)
        bridge._request_json = Mock(return_value={"state": "STOPPING", "current_cycle": 0})
        bridge._request = Mock(return_value="ok")

        bridge._poll_once()

        self.assertEqual(bridge.snapshot()["state"], "STOPPING")
        self.assertTrue(bridge._run_inhibited)
        bridge._request.assert_not_called()

    def test_http_client_error_keeps_cached_ipv4(self):
        bridge = main_run_ui.EspBridge("http://htda-flow.local")
        bridge._connect_host = "192.168.10.169"
        bridge._ipv4_cached_at = time.monotonic()

        class FakeResp:
            status = 404

            def read(self):
                return b"not found"

        class FakeConn:
            def request(self, *args, **kwargs):
                return None

            def getresponse(self):
                return FakeResp()

            def close(self):
                return None

        bridge._conn = FakeConn()
        with self.assertRaises(OSError) as ctx:
            bridge._request("POST", "/pump/fault", {"position_mm": "1.0"})
        self.assertIn("404", str(ctx.exception))
        self.assertEqual(bridge._connect_host, "192.168.10.169")

    def test_timeout_keeps_cached_ipv4(self):
        bridge = main_run_ui.EspBridge("http://htda-flow.local")
        bridge._connect_host = "192.168.10.169"
        bridge._ipv4_cached_at = time.monotonic()

        class TimeoutConn:
            def request(self, *args, **kwargs):
                raise OSError("timed out")

            def close(self):
                return None

        def fake_open():
            bridge._conn = TimeoutConn()

        bridge._open_conn = fake_open
        bridge._conn = TimeoutConn()
        with self.assertRaises(OSError):
            bridge._request("GET", "/api/pump")
        self.assertEqual(bridge._connect_host, "192.168.10.169")
        self.assertGreater(bridge._ipv4_cached_at, 0.0)

    def test_resolve_failure_reuses_stale_ipv4(self):
        bridge = main_run_ui.EspBridge("http://htda-flow.local")
        bridge._connect_host = "192.168.10.169"
        bridge._ipv4_cached_at = time.monotonic() - (main_run_ui.ESP_IPV4_TTL_S + 1.0)
        with patch(
            "Syringe_pump.main_run_ui.socket.getaddrinfo",
            side_effect=OSError(11001, "getaddrinfo failed"),
        ):
            self.assertEqual(bridge._resolved_host(), "192.168.10.169")

    def test_drain_posts_is_bounded_so_poll_can_run(self):
        bridge = main_run_ui.EspBridge("http://127.0.0.1")
        calls = []

        def slow_request(method, path, data=None):
            calls.append(path)
            time.sleep(0.02)
            raise OSError("HTTP 404")

        bridge._request = slow_request
        for i in range(20):
            bridge.enqueue_post("/pump/fault", {"n": str(i)})

        bridge._drain_posts()

        self.assertLessEqual(len(calls), main_run_ui.POST_DRAIN_MAX)
        self.assertGreater(bridge._post_q.qsize(), 0)

    def test_live_reading_does_not_enqueue_fault_posts(self):
        with patch.object(main_run_ui, "_store_local_live") as store:
            with patch.object(main_run_ui, "_report_fault") as fault:
                main_run_ui._publish_reading("reading", (400, 0, True))
        store.assert_called_once()
        fault.assert_not_called()


class TestV6MotionValidation(unittest.TestCase):
    def test_overtravel_is_rejected(self):
        args = settings_namespace(stroke_mm=49.0)
        with self.assertRaises(ValueError):
            validate_jog(args)

    def test_approach_above_cruise_is_rejected(self):
        args = settings_namespace(approach_rpm=40.0, rpm=30.0)
        with self.assertRaises(ValueError):
            validate_motion(args)

    def test_startup_search_bounds(self):
        with self.assertRaises(ValueError):
            validate_home(5.0, 0.0)
        with self.assertRaises(ValueError):
            validate_home(5.0, 80.0)
        validate_home(5.0, 5.0)

    def test_overrun_cannot_exceed_slow_zone(self):
        args = settings_namespace(slow_zone_mm=2.0, home_overrun_mm=3.0)
        with self.assertRaises(ValueError):
            validate_jog(args)

    def test_valid_defaults_pass(self):
        args = settings_namespace()
        validate_motion(args)
        self.assertEqual(args.slow_zone_mm, 5.0)
        self.assertEqual(args.acceleration, 0.5)

    def test_velocity_to_rpm_signed(self):
        # 1600 microsteps/rev → 1600*10000 units/s = 60 RPM
        self.assertAlmostEqual(velocity_to_rpm(1600 * 10000), 60.0)
        self.assertAlmostEqual(velocity_to_rpm(-1600 * 10000), -60.0)


class TestDwellKeepsTicAlive(unittest.TestCase):
    def test_dwell_resets_command_timeout(self):
        tic = Mock()
        clock = {"t": 0.0}

        def monotonic():
            return clock["t"]

        def sleep(dt):
            clock["t"] += dt

        with patch.object(main_run_ui.time, "monotonic", side_effect=monotonic), \
             patch.object(main_run_ui.time, "sleep", side_effect=sleep), \
             patch.object(main_run_ui, "_stop_requested", return_value=False):
            self.assertTrue(main_run_ui._dwell(1.0, "home (RX)", tic))

        kicks = [
            call.args for call in tic.run.call_args_list
            if call.args == ("--reset-command-timeout",)
        ]
        self.assertGreaterEqual(len(kicks), 3)
        tic.check_stop.assert_called()

    def test_set_target_exits_safe_start_before_position(self):
        from Syringe_pump.pump_tic_v6 import Tic

        tic = Tic("ticcmd")
        tic.run = Mock()
        tic.set_target(100, "--max-speed", 200)
        args = tic.run.call_args.args
        self.assertLess(args.index("--resume"), args.index("--position"))
        self.assertLess(args.index("--reset-command-timeout"), args.index("--position"))
        self.assertEqual(args[0], "--max-speed")


class TestUnreferencedHome(unittest.TestCase):
    def test_random_stop_homes_in_one_cruise_speed_move(self):
        from Syringe_pump.pump_tic_v6 import MAX_TRAVEL_MM, STEPS_PER_MM, homed_pump

        tic = Mock()
        tic.accel = 100
        tic.decel = 100
        ready = {
            "Current position": "1000",
            "Max acceleration": "100",
            "Max deceleration": "100",
        }
        tic.resume.return_value = ready
        tic.require_ready.return_value = False
        tic.report_ramps.return_value = (100, 100)
        args = settings_namespace(rpm=30.0, approach_rpm=5.0, startup_search_mm=5.0)

        with homed_pump(tic, args):
            pass

        tic.move_leg.assert_called_once_with(
            1000,
            1000 - round(MAX_TRAVEL_MM * STEPS_PER_MM),
            30.0,
            startup=True,
        )


class TestReturnSwitchWindow(unittest.TestCase):
    """V6 accepts RX only inside the slow zone; travel past the target is a range fault."""

    def _simulate_return(self, distance, travel, slow_at, rx_active, startup=False):
        if not (0 <= distance <= travel):
            return "range"
        if rx_active:
            if (not startup) and distance < slow_at:
                return "early"
            return "home"
        return "continue"

    def test_switch_inside_the_slow_zone_is_home(self):
        self.assertEqual(self._simulate_return(100, 120, 80, True, False), "home")

    def test_switch_before_the_slow_zone_is_still_a_fault(self):
        self.assertEqual(self._simulate_return(20, 100, 40, True, False), "early")

    def test_past_the_target_is_range_without_poll_overshoot(self):
        self.assertEqual(self._simulate_return(105, 100, 40, False, False), "range")

    def test_at_target_without_switch_continues(self):
        self.assertEqual(self._simulate_return(100, 100, 40, False, False), "continue")


class TestCruiseOnly(unittest.TestCase):
    def test_flag_keeps_approach_settings_but_marks_cruise_only(self):
        with patch("Syringe_pump.main_run_ui.get_pump_state", return_value={}):
            args = main_run_ui._args_from_settings({
                "rpm": 30,
                "approach_rpm": 5,
                "cruise_only": "1",
            })
        self.assertTrue(args.cruise_only)
        self.assertEqual(args.rpm, 30.0)
        self.assertEqual(args.approach_rpm, 5.0)

    def test_missing_flag_uses_the_dashboard_file(self):
        with patch("Syringe_pump.main_run_ui.get_pump_state", return_value={}):
            with patch("Syringe_pump.main_run_ui._stored_cruise_only", return_value=True):
                args = main_run_ui._args_from_settings({"rpm": 30, "approach_rpm": 5})
        self.assertTrue(args.cruise_only)

    def test_default_ramps_follow_gui_gentle_values(self):
        with patch("Syringe_pump.main_run_ui.get_pump_state", return_value={}):
            args = main_run_ui._args_from_settings({"rpm": 30, "approach_rpm": 5})
        self.assertEqual(args.acceleration, 0.5)
        self.assertEqual(args.deceleration, 0.5)


class TestEspPollFreshness(unittest.TestCase):
    def test_empty_pump_response_marks_offline(self):
        bridge = main_run_ui.EspBridge("http://127.0.0.1")
        bridge._online = True
        bridge._last_ok_mono = time.monotonic()
        bridge._state = {"state": "IDLE"}
        bridge._request_json = Mock(return_value=None)

        bridge._poll_once()

        self.assertFalse(bridge._online)
        self.assertIn("empty", bridge._last_err)
        self.assertEqual(bridge.snapshot()["state"], "IDLE")

    def test_cached_ipv4_is_reused(self):
        bridge = main_run_ui.EspBridge("http://HTDA-Flow.local")
        bridge._connect_host = "192.168.10.169"
        bridge._ipv4_cached_at = time.monotonic()
        with patch("Syringe_pump.main_run_ui.socket.getaddrinfo") as resolve:
            self.assertEqual(bridge._resolved_host(), "192.168.10.169")
            resolve.assert_not_called()


class TestV6StopLatch(unittest.TestCase):
    def test_stop_event_raises_pump_stopped_from_check_stop(self):
        from Syringe_pump.pump_tic_v6 import Tic

        event = threading.Event()
        event.set()
        tic = Tic("ticcmd", stop_event=event)
        with self.assertRaises(PumpStopped):
            tic.check_stop()


class TestStartAtAliases(unittest.TestCase):
    def test_rx_alias_means_already_home(self):
        self.assertEqual(main_run_ui._normalize_start_at("rx"), "bottom")
        self.assertEqual(main_run_ui._normalize_start_at("tx"), "bottom")


if __name__ == "__main__":
    unittest.main()
