import tempfile
import time
import unittest
from pathlib import Path

from flow_recording import CSV_HEADER, LocalFlowRecorder


class TestLocalFlowRecorder(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmpdir.name)
        self.payload = {
            "s1": {"enabled": True, "flow_1s": 1.25, "temp_1s": 25.0},
            "s2": {"enabled": True, "flow_1s": -0.5, "temp_1s": 24.5},
            "s3": {"enabled": False, "flow_1s": 9.0, "temp_1s": 20.0},
            "s4": {"enabled": True, "flow_1s": 0.0, "temp_1s": 26.1},
        }
        self.recorder = LocalFlowRecorder(
            get_sensor_payload=lambda: self.payload,
            recordings_dir=self.dir,
            tick_interval=0.05,
        )

    def tearDown(self):
        self.recorder.shutdown()
        self._tmpdir.cleanup()

    def test_manual_start_stop_writes_csv(self):
        ok, err = self.recorder.start("manual")
        self.assertTrue(ok, err)
        self.recorder.ensure_thread()
        time.sleep(0.18)
        meta = self.recorder.stop()
        self.assertIsNotNone(meta)
        path = Path(meta["filepath"])
        self.assertTrue(path.is_file())
        text = path.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertEqual(lines[0], ",".join(CSV_HEADER))
        self.assertGreaterEqual(len(lines), 2)
        # Disabled channel leaves empty flow/temp cells.
        self.assertIn(",,", lines[1])
        st = self.recorder.status()
        self.assertFalse(st["recording"])
        self.assertEqual(st["manual_csv"]["file_name"], meta["file_name"])


if __name__ == "__main__":
    unittest.main()
