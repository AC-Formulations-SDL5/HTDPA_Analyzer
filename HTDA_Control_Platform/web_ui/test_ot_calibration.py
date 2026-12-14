import ast
import hashlib
import io
import json
import math
import os
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import ot_compile
import ot_session
from ot_planner import PlanError
from ot_robot import RobotClient, RobotError, procedure_index, summarize_commands


class TestProtocolCompiler(unittest.TestCase):
    def execute(self, test_id, volume=100):
        protocol = MagicMock()
        protocol_api = SimpleNamespace(ProtocolContext=object)
        opentrons = ModuleType("opentrons")
        opentrons.protocol_api = protocol_api
        opentrons.types = SimpleNamespace(
            Point=lambda **coordinates: coordinates,
            Location=lambda point, labware=None: {"point": point, "labware": labware},
        )
        instruments = {}

        def load_instrument(name, mount, **kwargs):
            instrument = MagicMock()
            instruments[mount] = instrument
            protocol.attach_mock(instrument, mount)
            return instrument

        protocol.load_instrument.side_effect = load_instrument
        namespace = {}
        source = ot_compile.compile_test_protocol(test_id, volume)
        ast.parse(source)
        with patch.dict("sys.modules", {"opentrons": opentrons}):
            exec(compile(source, test_id + ".py", "exec"), namespace)
            namespace["run"](protocol)
        return protocol, instruments, namespace

    def test_every_test_pauses_before_motion_and_excludes_schedule(self):
        for entry in ot_compile.test_catalog():
            with self.subTest(test=entry["id"]):
                protocol, instruments, namespace = self.execute(entry["id"])
                self.assertIn("Confirm the full HTDA deck", protocol.pause.call_args_list[0].args[0])
                calls = [call[0] for call in protocol.mock_calls]
                first_pause = calls.index("pause")
                for index, name in enumerate(calls):
                    if name.startswith(("left.", "right.")):
                        self.assertGreater(index, first_pause)
                source = ot_compile.compile_test_protocol(entry["id"])
                self.assertNotIn("protocol.delay(minutes=EQUILIBRATION_MIN)", source)
                self.assertIn("APPARATUS_DEF", namespace)
                for definition in (namespace["APPARATUS_DEF"], namespace["MEDIA_DEF"]):
                    self.assertIsInstance(definition, dict)
                self.assertTrue(namespace["LID_DEF"]["parameters"]["isTiprack"])
                self.assertEqual(namespace["LID_DEF"]["parameters"]["tipLength"], ot_compile.LID_TIP_LENGTH_MM)
                self.assertNotIn("SLOT_LID_TOOL", source)
                self.assertNotIn("lid_tool_rack", source)
                self.assertNotIn("opentrons_lid_tiprack_1000ul", source)

    def test_tip_return_after_inspection(self):
        protocol, instruments, namespace = self.execute("tip")
        instruments["left"].pick_up_tip.assert_called_once()
        instruments["left"].return_tip.assert_called_once()
        instruments["left"].transfer.assert_not_called()
        instruments["right"].pick_up_tip.assert_not_called()
        self.assertEqual(protocol.pause.call_count, 2)

    def test_lid_moves_only_between_plate_and_holder(self):
        source = ot_compile.compile_test_protocol("lid")
        self.assertNotIn("SLOT_LID_TOOL", source)
        self.assertNotIn("lid_tool_rack", source)
        self.assertNotIn("opentrons_lid_tiprack_1000ul", source)
        self.assertIn("home_after=False", source)
        self.assertIn('SLOT_LID_HOLDER = "6"', source)
        protocol, instruments, namespace = self.execute("lid")
        self.assertEqual(instruments["right"].pick_up_tip.call_count, 2)
        self.assertEqual(instruments["right"].drop_tip.call_count, 2)
        for call in instruments["right"].drop_tip.call_args_list:
            self.assertFalse(call.kwargs.get("home_after", True))

    def test_tiprack_slots_are_compiled_and_media_maps_six_vials(self):
        source = ot_compile.compile_protocol({
            "n_samples": 24,
            "reuse_tips": False,
            "plate_slots": ["3", "8"],
            "tiprack_slots": ["2", "5"],
        })
        self.assertIn('TIPRACK_SLOTS = [\'2\', \'5\']', source)
        self.assertIn("MEDIA_WELLS = ['A1', 'A2', 'A3', 'A4', 'B1', 'B2']", source)
        self.assertIn("vials A1–B2", source)
        self.assertNotIn("NEEDS_EXTRA_TIPRACK", source)
        from ot_planner import plan_run, MEDIA_WELLS, CHANNELS
        planned = plan_run({
            "n_samples": 24,
            "reuse_tips": False,
            "plate_slots": ["3", "8"],
            "tiprack_slots": ["2", "5"],
        })
        self.assertTrue(planned["ok"])
        self.assertEqual(planned["tiprack_slots"], ["2", "5"])
        self.assertEqual(planned["tip_racks_required"], 2)
        self.assertEqual(len(MEDIA_WELLS), CHANNELS)
        self.assertEqual(MEDIA_WELLS[0], "A1")
        self.assertEqual(MEDIA_WELLS[5], "B2")
        self.assertEqual(planned["media_sources"][-1], {"channel": 6, "well": "B2"})

    def test_liquid_checks_use_one_transfer_at_requested_volume(self):
        protocol, instruments, namespace = self.execute("sample", 120)
        left = instruments["left"]
        left.transfer.assert_not_called()
        left.aspirate.assert_called_once()
        self.assertEqual(left.aspirate.call_args.args[0], 120)
        left.dispense.assert_called_once()
        self.assertEqual(left.dispense.call_args.args[0], 120)
        self.assertIsNone(left.dispense.call_args.args[1]["labware"])
        left.blow_out.assert_called_once()
        self.assertIsNone(left.blow_out.call_args.args[0]["labware"])
        instruments["right"].pick_up_tip.assert_not_called()
        source = ot_compile.compile_test_protocol("sample")
        self.assertIn("plate_liquid_location(dest, SAMPLE_DISPENSE_CLEARANCE_MM)", source)
        self.assertNotIn("plate[to_well]", source)

        protocol, instruments, namespace = self.execute("media", 120)
        instruments["left"].transfer.assert_called_once()
        self.assertEqual(instruments["left"].transfer.call_args.args[0], 120)
        instruments["left"].aspirate.assert_not_called()
        instruments["right"].pick_up_tip.assert_not_called()

    def test_cycle_has_two_transfers_and_lid_round_trip(self):
        protocol, instruments, namespace = self.execute("cycle")
        self.assertEqual(instruments["left"].transfer.call_count, 1)
        self.assertEqual(instruments["left"].aspirate.call_count, 1)
        self.assertEqual(instruments["left"].dispense.call_count, 1)
        self.assertIsNone(instruments["left"].dispense.call_args.args[1]["labware"])
        self.assertEqual(instruments["right"].pick_up_tip.call_count, 2)
        self.assertEqual(instruments["right"].drop_tip.call_count, 2)
        self.assertEqual(protocol.pause.call_count, 3)

    def test_invalid_input_is_rejected(self):
        for volume in (True, None, "100", 0, 29, 301, math.nan, math.inf):
            with self.subTest(volume=volume), self.assertRaises(PlanError):
                ot_compile.compile_test_protocol("tip", volume)
        for test_id in (None, [], "../experiment", "unknown"):
            with self.subTest(test_id=test_id), self.assertRaises(PlanError):
                ot_compile.compile_test_protocol(test_id)

    def test_normal_experiment_still_compiles_without_test_pauses(self):
        source = ot_compile.compile_protocol({})
        ast.parse(source)
        self.assertNotIn("protocol.pause(", source)
        self.assertIn("for time_point in range(N_SAMPLES)", source)

    def test_optional_plate_definition_is_embedded_when_supplied(self):
        original = ot_compile._labware_literal
        definition = json.dumps({"parameters": {"loadName": ot_compile.LOAD_PLATE}, "namespace": "unit-test-only"})

        def labware_literal(load_name, **kwargs):
            return definition if load_name == ot_compile.LOAD_PLATE else original(load_name, **kwargs)

        with patch.object(ot_compile, "_labware_literal", side_effect=labware_literal):
            for source in (ot_compile.compile_test_protocol("tip"), ot_compile.compile_protocol({}), ot_compile.compile_setup_protocol({})):
                ast.parse(source)
                self.assertIn("PLATE_DEF_JSON = " + repr(definition), source)

    def test_bundled_plate_matches_pinned_official_definition(self):
        path = ot_compile.LABWARE_DIR / (ot_compile.LOAD_PLATE + ".json")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                         "a8e0e0614f804a223d7604ef2fa8335d37a2a35facc95960dd3ae74ad1e90381")
        definition = json.loads(path.read_text())
        self.assertEqual(definition["parameters"]["loadName"], ot_compile.LOAD_PLATE)
        self.assertEqual(definition["namespace"], "opentrons")
        self.assertEqual(definition["version"], 1)
        self.assertEqual(len(definition["wells"]), 96)

    def test_plate_is_embedded_in_test_experiment_and_setup(self):
        definition = ot_compile._labware_literal(ot_compile.LOAD_PLATE)
        for source in (ot_compile.compile_test_protocol("tip"), ot_compile.compile_protocol({}), ot_compile.compile_setup_protocol({})):
            self.assertIn("PLATE_DEF_JSON = " + repr(definition), source)

    def test_committed_bank_matches_dashboard_compiler(self):
        directory = ot_compile.ROOT / "OT_Protocls" / "calibration"
        self.assertEqual(len(list(directory.glob("test_*.py"))), len(ot_compile.test_catalog()))
        for entry in ot_compile.test_catalog():
            with self.subTest(test=entry["id"]):
                self.assertEqual((directory / ("test_" + entry["id"] + ".py")).read_text(),
                                 ot_compile.compile_test_protocol(entry["id"]))


class TestLaunchSafety(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        for name, value in (("DATA_DIR", directory), ("SETTINGS_PATH", directory / "settings.json"),
                            ("CURRENT_PATH", directory / "current.json"), ("RUNS_DIR", directory / "runs"),
                            ("CURRENT", ot_session.default_current()), ("SNAPSHOT", None),
                            ("COMMAND_CACHE", {"run_id": None, "commands": []}),
                            ("LAUNCH", None), ("LAST_LAUNCH_ERROR", None),
                            ("LAUNCH_IN_BACKGROUND", False)):
            patcher = patch.object(ot_session, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.factory = patch.object(ot_session, "RobotClient")
        self.client = self.factory.start().return_value
        self.addCleanup(self.factory.stop)
        self.client.upload_protocol.return_value = {"protocol_id": "protocol-test"}
        self.client.create_run.return_value = "run-test"
        self.client.run_status.return_value = {"run_id": "run-test", "status": "paused", "active": True, "commands": []}
        ot_session.save_settings({"robot_host": "robot", "robot_connected": True, "labware_calibrated": False})

    def test_acknowledgement_required(self):
        for acknowledgement in (None, False, "true", 1):
            with self.subTest(value=acknowledgement), self.assertRaises(ot_session.SetupRequired):
                ot_session.start_test({"test_id": "tip", "setup_acknowledged": acknowledgement})
        self.client.upload_protocol.assert_not_called()

    def test_disconnected_test_rejected(self):
        ot_session.save_settings({"robot_connected": False})
        with self.assertRaises(ot_session.NotConnected):
            ot_session.start_test({"test_id": "tip", "setup_acknowledged": True})
        self.client.upload_protocol.assert_not_called()

    def test_busy_robot_cannot_upload_test_or_experiment(self):
        self.client.require_idle.side_effect = RobotError("Busy")
        with self.assertRaises(RobotError):
            ot_session.start_test({"test_id": "tip", "setup_acknowledged": True})
        with self.assertRaises(RobotError):
            ot_session.play_run({})
        self.client.upload_protocol.assert_not_called()

    def test_launch_persists_source_and_controls_without_accepting_calibration(self):
        ot_session.save_settings({"labware_calibrated": True, "setup_confirmed": True})
        result = ot_session.start_test({"test_id": "sample", "volume_ul": 120, "setup_acknowledged": True})
        self.assertEqual(result["run_id"], "run-test")
        self.client.require_idle.assert_called_once()
        self.client.play.assert_called_once_with("run-test")
        self.assertEqual(json.loads(ot_session.CURRENT_PATH.read_text())["run_id"], "run-test")
        self.assertEqual(ot_session.current_status()["test_id"], "sample")
        source = next(ot_session.RUNS_DIR.glob("*.py")).read_text()
        self.assertEqual(source, ot_compile.compile_test_protocol("sample", 120))
        self.assertFalse(ot_session.load_settings()["labware_calibrated"])
        self.assertFalse(ot_session.load_settings()["setup_confirmed"])
        # Soft disconnect/reconnect always clear the dashboard claim.
        disconnected = ot_session.disconnect_robot()
        self.assertFalse(disconnected["connected"])
        self.assertIsNone(ot_session.CURRENT["run_id"])

        ot_session.save_settings({"robot_host": "robot", "robot_connected": True, "labware_calibrated": True})
        ot_session.CURRENT["run_id"] = "run-test"
        ot_session.CURRENT["base_url"] = "http://robot:31950"
        self.client.health.return_value = {"name": "opentrons"}
        reconnected = ot_session.connect_robot("another-robot")
        self.assertTrue(reconnected["connected"])
        self.assertIsNone(ot_session.CURRENT["run_id"])

    def test_failed_play_stops_orphan_and_clears_local_run(self):
        self.client.play.side_effect = RobotError("Connection lost")
        with self.assertRaises(RobotError):
            ot_session.start_test({"test_id": "tip", "setup_acknowledged": True})
        self.client.stop.assert_called_once_with("run-test")
        self.assertIsNone(ot_session.CURRENT["run_id"])
        self.assertFalse(ot_session.current_status()["active"])

    def test_failed_play_keeps_run_id_when_stop_also_fails(self):
        self.client.play.side_effect = RobotError("Connection lost")
        self.client.stop.side_effect = RobotError("Still unreachable")
        with self.assertRaises(RobotError):
            ot_session.start_test({"test_id": "tip", "setup_acknowledged": True})
        self.assertEqual(ot_session.CURRENT["run_id"], "run-test")
        self.assertTrue(ot_session.current_status()["active"])

    def test_unreachable_robot_allows_reconnect_and_disconnect(self):
        ot_session.CURRENT["run_id"] = "stuck-run"
        ot_session.CURRENT["base_url"] = "http://old-robot:31950"
        ot_session.save_settings({"robot_host": "old-robot", "robot_connected": True})

        def mock_client_factory(base, *args, **kwargs):
            mock = MagicMock()
            if "new-robot-ip" in base:
                mock.health.return_value = {"name": "opentrons"}
            else:
                mock.health.side_effect = RobotError("Robot unreachable: timed out")
            return mock

        ot_session.RobotClient.side_effect = mock_client_factory
        status = ot_session.robot_status()
        self.assertFalse(status["reachable"])
        self.assertEqual(status["link"], "Unreachable")

        reconnected = ot_session.connect_robot("new-robot-ip")
        self.assertTrue(reconnected["reachable"])
        self.assertEqual(ot_session.load_settings()["robot_host"], "new-robot-ip")
        self.assertIsNone(ot_session.CURRENT["run_id"])
        self.assertFalse(ot_session.current_status()["active"])

        ot_session.CURRENT["run_id"] = "stuck-run-2"
        ot_session.CURRENT["base_url"] = "http://new-robot-ip:31950"

        def all_unreachable(base, *args, **kwargs):
            mock = MagicMock()
            mock.health.side_effect = RobotError("Robot unreachable: timed out")
            return mock

        ot_session.RobotClient.side_effect = all_unreachable
        disconnected = ot_session.disconnect_robot()
        self.assertFalse(disconnected["connected"])
        self.assertFalse(ot_session.load_settings()["robot_connected"])
        self.assertIsNone(ot_session.CURRENT["run_id"])

    def test_stop_when_robot_unreachable_forces_local_clear(self):
        ot_session.CURRENT["run_id"] = "unreachable-run"
        ot_session.CURRENT["base_url"] = "http://robot:31950"
        self.client.stop.side_effect = RobotError("Robot unreachable: timed out")
        result = ot_session.control_current_run("stop")
        self.assertFalse(result["active"])
        self.assertEqual(result["status"], "stopped")
        self.assertIsNone(ot_session.CURRENT["run_id"])
        self.assertFalse(ot_session.current_status()["active"])

    def test_terminal_run_clears_run_id_and_allows_subsequent_run(self):
        ot_session.save_settings({"labware_calibrated": True, "setup_confirmed": True})
        ot_session.CURRENT["run_id"] = "run-test"
        ot_session.CURRENT["base_url"] = "http://robot:31950"
        self.client.run_status.return_value = {
            "run_id": "run-test",
            "status": "succeeded",
            "active": False,
            "commands": [],
            "issued_comments": [],
        }
        refreshed = ot_session._refresh_live_snapshot()
        self.assertFalse(refreshed["active"])
        self.assertIsNone(ot_session.CURRENT["run_id"])
        self.assertFalse(ot_session.current_status()["active"])
        # Confirming setup and playing a subsequent run is now allowed
        self.client.require_idle.return_value = None
        ot_session.confirm_setup({})
        self.assertTrue(ot_session.load_settings()["setup_confirmed"])
        next_run = ot_session.play_run({})
        self.assertEqual(next_run["run_id"], "run-test")

    def test_play_requires_every_tip_rack_on_confirmed_deck(self):
        ot_session.save_settings({"labware_calibrated": True})
        one_rack = {"n_samples": 16, "reuse_tips": False, "plate_slots": ["3", "8"], "tiprack_slots": ["2"]}
        with self.assertRaises(PlanError):
            ot_session.confirm_setup(one_rack)
        with self.assertRaises(PlanError):
            ot_session.play_run(one_rack)
        two_racks = dict(one_rack, tiprack_slots=["2", "5"])
        ot_session.plan(two_racks)
        ot_session.confirm_setup(two_racks)
        self.assertTrue(ot_session.robot_status()["can_play"])
        # Removing a rack after confirming invalidates the deck again.
        ot_session.plan(one_rack)
        self.assertFalse(ot_session.robot_status()["can_play"])
        with self.assertRaises(PlanError):
            ot_session.play_run(one_rack)
        self.client.create_run.assert_not_called()

    def test_failed_status_refresh_keeps_active_for_stop(self):
        ot_session.CURRENT["run_id"] = "stale-run"
        ot_session.CURRENT["base_url"] = "http://robot:31950"
        self.client.run_status.side_effect = RobotError("Robot unreachable: timed out")
        refreshed = ot_session._refresh_live_snapshot()
        self.assertTrue(refreshed["active"])
        self.assertIn("Robot unreachable: timed out", refreshed["error"])
        # Soft disconnect still clears the stuck claim.
        disconnected = ot_session.disconnect_robot()
        self.assertFalse(disconnected["connected"])
        self.assertIsNone(ot_session.CURRENT["run_id"])


class TestBackgroundLaunch(unittest.TestCase):
    """Play must return before robot-side analysis finishes (the UI froze on this)."""

    def setUp(self):
        TestLaunchSafety.setUp(self)
        patcher = patch.object(ot_session, "LAUNCH_IN_BACKGROUND", True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.release = threading.Event()
        self.analyzing = threading.Event()

        def slow_upload(filename, source, on_analyzing=None):
            if on_analyzing:
                on_analyzing()
            self.analyzing.set()
            self.assertTrue(self.release.wait(5))
            return {"protocol_id": "protocol-test"}

        # Cleanups run last-in first-out: release the fake upload, then let the worker
        # finish before the temporary data folder is removed.
        self.addCleanup(self._join_launch_threads)
        self.addCleanup(self.release.set)
        ot_session.save_settings({"labware_calibrated": True})
        ot_session.confirm_setup({})
        self.client.upload_protocol.side_effect = slow_upload

    def _join_launch_threads(self):
        for thread in threading.enumerate():
            if thread.name == "ot-launch":
                thread.join(5)

    def _wait(self, predicate):
        deadline = time.time() + 5
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def test_play_returns_while_robot_analyses(self):
        started = ot_session.play_run({})
        self.assertTrue(started["launching"])
        self.assertTrue(self.analyzing.wait(5))
        live = ot_session.current_status()
        self.assertTrue(live["active"])
        self.assertEqual(live["status"], "analyzing")
        self.assertEqual(live["procedure_index"], -1)
        self.assertFalse(ot_session.robot_status()["can_play"])
        with self.assertRaises(RobotError):
            ot_session.play_run({})
        # The live poller is not locked out while the robot analyses.
        self.assertTrue(ot_session._robot_lock.acquire(blocking=False))
        ot_session._robot_lock.release()
        self.release.set()
        self.assertTrue(self._wait(lambda: ot_session.CURRENT["run_id"] == "run-test"))
        self.assertTrue(self._wait(lambda: self.client.play.called))
        self.client.play.assert_called_once_with("run-test")
        self.assertIsNone(ot_session.LAUNCH)

    def test_stop_during_analysis_never_creates_run(self):
        ot_session.play_run({})
        self.assertTrue(self.analyzing.wait(5))
        result = ot_session.control_current_run("stop")
        self.assertFalse(result["active"])
        self.assertFalse(ot_session.current_status()["active"])
        self.release.set()
        self.assertTrue(self._wait(lambda: ot_session.CURRENT["last_command"] == "Launch cancelled"))
        time.sleep(0.05)
        self.client.create_run.assert_not_called()
        self.client.play.assert_not_called()

    def test_failed_analysis_is_reported(self):
        def failing_upload(filename, source, on_analyzing=None):
            raise RobotError("Protocol analysis failed")

        self.client.upload_protocol.side_effect = failing_upload
        ot_session.play_run({})
        self.assertTrue(self._wait(lambda: ot_session.LAUNCH is None))
        self.assertFalse(ot_session.current_status()["active"])
        self.assertIn("Protocol analysis failed", ot_session.robot_status()["error"])
        self.client.create_run.assert_not_called()


class TestTimelineMatchesProtocol(unittest.TestCase):
    """Every progress comment the robot prints must be a step on the dashboard timeline."""

    def _comments(self, run):
        import types
        comments = []

        class Anything:
            def __init__(self, *args, **kwargs): pass
            def __getattr__(self, name): return Anything()
            def __call__(self, *args, **kwargs): return Anything()
            def __getitem__(self, key): return Anything()
            def __iter__(self): return iter([Anything() for _ in range(12)])
            def __len__(self): return 12
            def __add__(self, other): return Anything()
            __radd__ = __sub__ = __mul__ = __add__

        class Context(Anything):
            def comment(self, message): comments.append(message)

        fake = types.ModuleType("opentrons")
        fake.protocol_api = types.SimpleNamespace(ProtocolContext=Context)
        fake.types = types.SimpleNamespace(Point=Anything, Location=Anything)
        with patch.dict(sys.modules, {"opentrons": fake, "opentrons.protocol_api": fake.protocol_api,
                                      "opentrons.types": fake.types}):
            namespace = {}
            exec(compile(ot_compile.compile_protocol(run), "protocol.py", "exec"), namespace)
            namespace["run"](Context())
        return comments

    def test_comments_equal_timeline_and_progress_reaches_every_step(self):
        from ot_planner import plan_run
        for run in (
            {"n_samples": 3, "reuse_tips": False, "plate_slots": ["3"], "tiprack_slots": ["2"]},
            {"n_samples": 14, "reuse_tips": True, "plate_slots": ["3", "5"], "tiprack_slots": ["2"]},
        ):
            with self.subTest(run=run):
                timeline = plan_run(run)["timeline"]
                comments = self._comments(run)
                self.assertEqual(comments, [step["label"] for step in timeline])
                for count in range(1, len(comments) + 1):
                    index = procedure_index(timeline, {"status": "running", "issued_comments": comments[:count]})
                    self.assertEqual(index, count - 1)

    def test_unknown_comments_do_not_stall_progress(self):
        timeline = [{"label": "A"}, {"label": "B"}, {"label": "C"}]
        summary = {"status": "running", "issued_comments": ["A", "Inspect tip", "B"]}
        self.assertEqual(procedure_index(timeline, summary), 1)


class TestTipPlanning(unittest.TestCase):
    """Planner tip counts must equal what the compiled protocol picks up."""

    def test_counts_and_racks(self):
        from ot_planner import plan_run, tips_required, tip_racks_for
        self.assertEqual(tips_required(12, True), 78)
        self.assertEqual(tips_required(8, False), 54)
        self.assertEqual(tips_required(24, True), 78)
        self.assertEqual(tips_required(24, False), 150)
        self.assertEqual(tip_racks_for(15, False), 1)   # 6 + 90 = 96
        self.assertEqual(tip_racks_for(16, False), 2)   # 102
        short = plan_run({"n_samples": 16, "reuse_tips": False, "plate_slots": ["3", "8"], "tiprack_slots": ["2"]})
        self.assertFalse(short["ok"])
        self.assertEqual(short["tip_racks_required"], 2)
        self.assertEqual(short["tip_count"], 102)
        self.assertTrue(any("2 tip rack" in error for error in short["errors"]))
        too_many = plan_run({"n_samples": 72, "reuse_tips": False,
                             "plate_slots": ["3", "5", "8", "9", "10", "11"], "tiprack_slots": ["2"]})
        self.assertFalse(too_many["ok"])
        self.assertTrue(any("at most" in error for error in too_many["errors"]))

    def test_tip_map_is_exact_and_never_shared_across_channels(self):
        from ot_planner import plan_run
        for run in (
            {"n_samples": 12, "reuse_tips": True, "plate_slots": ["3"], "tiprack_slots": ["2"]},
            {"n_samples": 30, "reuse_tips": True, "plate_slots": ["3", "8", "9"], "tiprack_slots": ["2"]},
            {"n_samples": 24, "reuse_tips": False, "plate_slots": ["3", "8"], "tiprack_slots": ["2", "5"]},
        ):
            with self.subTest(run=run):
                planned = plan_run(run)
                self.assertTrue(planned["ok"], planned["errors"])
                tips = planned["tip_map"]
                owner = {}
                for channel, tip in enumerate(tips["media"]):
                    owner.setdefault(tuple(tip), set()).add(("media", channel))
                for point in tips["sample"]:
                    for channel, tip in enumerate(point):
                        owner.setdefault(tuple(tip), set()).add(("sample", channel))
                self.assertEqual(len(owner), planned["tip_count"])
                self.assertTrue(all(len(roles) == 1 for roles in owner.values()))
                self.assertTrue({slot for slot, _well in owner} <= set(run["tiprack_slots"]))

    def test_protocol_uses_explicit_tips_only(self):
        source = ot_compile.compile_protocol({"n_samples": 12, "reuse_tips": True})
        body = source.split("def run(protocol")[1]
        self.assertNotIn("p300.pick_up_tip()", body)
        self.assertNotIn("reset_tipracks", body)
        self.assertIn('TIP_MAP["sample"][time_point][n]', body)
        self.assertIn('TIP_MAP["media"][n]', body)


class TestRobotStatus(unittest.TestCase):
    def test_live_runs_are_rejected_and_idle_orphans_are_stopped(self):
        client = RobotClient("http://robot")
        for status in ("running", "paused", "finishing", "stop-requested"):
            with self.subTest(status=status), patch.object(
                client, "_request", return_value=(200, {"data": [{"id": "run-1", "status": status}]})
            ):
                with self.assertRaises(RobotError):
                    client.require_idle()
        with patch.object(client, "_request", return_value=(200, {"data": [{"status": "succeeded"}]})):
            client.require_idle()
        with patch.object(client, "_request", return_value=(200, {"data": [{"id": "orphan", "status": "idle"}]})):
            with patch.object(client, "stop") as stop:
                client.require_idle()
                stop.assert_called_once_with("orphan")

    def test_pause_message_is_visible(self):
        summary = summarize_commands([{"commandType": "pause", "status": "running", "params": {"message": "Inspect tip"}}])
        self.assertEqual(summary["step_comment"], "Inspect tip")


@unittest.skipUnless(os.environ.get("HTDA_SIMULATE_OT2") == "1", "Set HTDA_SIMULATE_OT2=1 with the optional OT-2 simulator installed")
class TestOT2Simulation(unittest.TestCase):
    def test_all_standalone_protocols(self):
        from opentrons import simulate

        directory = ot_compile.ROOT / "OT_Protocls" / "calibration"
        for entry in ot_compile.test_catalog():
            with self.subTest(test=entry["id"]):
                with (directory / ("test_" + entry["id"] + ".py")).open() as source:
                    commands, bundle = simulate.simulate(source)
                self.assertGreater(len(commands), 0)

    def test_experiment_and_setup_with_bundled_plate(self):
        from opentrons import simulate

        for run in (
            {"n_samples": 1, "plate_slots": ["3"], "tiprack_slots": ["2"]},
            {"n_samples": 24, "reuse_tips": True, "plate_slots": ["3", "8"], "tiprack_slots": ["2"]},
            {"n_samples": 24, "reuse_tips": False, "plate_slots": ["3", "8"], "tiprack_slots": ["2", "5"]},
        ):
            with self.subTest(run=run):
                commands, bundle = simulate.simulate(io.StringIO(ot_compile.compile_protocol(run)))
                self.assertGreater(len(commands), 0)
                commands, bundle = simulate.simulate(io.StringIO(ot_compile.compile_setup_protocol(run)))
                self.assertGreater(len(commands), 0)


if __name__ == "__main__":
    unittest.main()