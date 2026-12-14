"""
Local flow CSV recording on the lab PC.

Polls live ESP sensor snapshots (~1 Hz) and appends rows to disk so the ESP
microSD is not used for long experiment logs.
"""

from __future__ import annotations

import csv
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

NUM_SENSORS = 4
CSV_HEADER = ["time_s"]
for _i in range(1, NUM_SENSORS + 1):
    CSV_HEADER.extend([f"s{_i}_flow_ml_min", f"s{_i}_temp_c"])


class LocalFlowRecorder:
    def __init__(
        self,
        get_sensor_payload: Callable[[], dict | None],
        recordings_dir: Path | str,
        tick_interval: float = 1.0,
    ):
        self._get_sensor_payload = get_sensor_payload
        self._recordings_dir = Path(recordings_dir)
        self._tick_interval = tick_interval
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._active = False
        self._mode: str | None = None  # "manual" | "run"
        self._file = None
        self._writer = None
        self._filepath: Path | None = None
        self._filename: str | None = None
        self._started_mono: float | None = None
        self._sample_count = 0
        self._enabled_mask = [True] * NUM_SENSORS

        self._last_manual: dict | None = None
        self._last_run: dict | None = None

    def ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="LocalFlowRecorder", daemon=True
        )
        self._thread.start()

    def start(self, mode: str = "manual") -> tuple[bool, str | None]:
        mode = str(mode or "manual").strip().lower()
        if mode not in ("manual", "run"):
            return False, "mode must be manual or run"
        with self._lock:
            if self._active:
                return False, "already recording"
            self._recordings_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            prefix = "manual" if mode == "manual" else "run"
            self._filename = f"{prefix}_{stamp}.csv"
            self._filepath = self._recordings_dir / self._filename
            payload = self._get_sensor_payload() or {}
            self._enabled_mask = self._enabled_from_payload(payload)
            try:
                self._file = open(self._filepath, "w", newline="", encoding="utf-8")
                self._writer = csv.writer(self._file)
                self._writer.writerow(CSV_HEADER)
                self._file.flush()
            except OSError as exc:
                self._reset_open_state()
                return False, str(exc)
            self._active = True
            self._mode = mode
            self._started_mono = time.monotonic()
            self._sample_count = 0
        self.ensure_thread()
        return True, None

    def stop(self) -> dict | None:
        with self._lock:
            if not self._active:
                return self._last_for_mode(self._mode)
            meta = self._close_active_locked()
            return meta

    def status(self) -> dict:
        with self._lock:
            elapsed = 0.0
            size_bytes = 0
            if self._active and self._started_mono is not None:
                elapsed = time.monotonic() - self._started_mono
                if self._filepath and self._filepath.is_file():
                    try:
                        size_bytes = self._filepath.stat().st_size
                    except OSError:
                        size_bytes = 0
            return {
                "recording": self._active,
                "mode": self._mode if self._active else None,
                "file_name": self._filename if self._active else None,
                "elapsed_s": round(elapsed, 1),
                "sample_count": self._sample_count,
                "csv_size_bytes": size_bytes,
                "record_interval_s": self._tick_interval,
                "seconds_to_next_record": (
                    max(0.0, self._tick_interval - (elapsed % self._tick_interval))
                    if self._active
                    else 0.0
                ),
                "manual_csv": dict(self._last_manual) if self._last_manual else None,
                "run_csv": dict(self._last_run) if self._last_run else None,
            }

    def last_manual_path(self) -> Path | None:
        with self._lock:
            path = (self._last_manual or {}).get("filepath")
            return Path(path) if path else None

    def last_run_path(self) -> Path | None:
        with self._lock:
            if self._active and self._mode == "run" and self._filepath:
                return self._filepath
            path = (self._last_run or {}).get("filepath")
            return Path(path) if path else None

    def shutdown(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        with self._lock:
            if self._active:
                self._close_active_locked()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception:
                pass
            self._stop_event.wait(self._tick_interval)

    def _tick(self) -> None:
        with self._lock:
            if not self._active or self._writer is None or self._started_mono is None:
                return
        payload = self._get_sensor_payload()
        if not isinstance(payload, dict):
            return
        with self._lock:
            if not self._active or self._writer is None or self._started_mono is None:
                return
            elapsed = time.monotonic() - self._started_mono
            row = [f"{elapsed:.3f}"]
            for i in range(NUM_SENSORS):
                if not self._enabled_mask[i]:
                    row.extend(["", ""])
                    continue
                sensor = payload.get(f"s{i + 1}") or {}
                flow = sensor.get("flow_1s")
                temp = sensor.get("temp_1s")
                try:
                    flow_s = f"{float(flow):.3f}"
                except (TypeError, ValueError):
                    flow_s = ""
                try:
                    temp_s = f"{float(temp):.1f}"
                except (TypeError, ValueError):
                    temp_s = ""
                row.extend([flow_s, temp_s])
            self._writer.writerow(row)
            if self._file is not None:
                self._file.flush()
            self._sample_count += 1

    def _close_active_locked(self) -> dict | None:
        mode = self._mode
        filename = self._filename
        filepath = self._filepath
        samples = self._sample_count
        if self._file is not None:
            try:
                self._file.flush()
                self._file.close()
            except OSError:
                pass
        self._reset_open_state()
        meta = None
        if filepath is not None and filepath.is_file():
            try:
                size = filepath.stat().st_size
            except OSError:
                size = 0
            meta = {
                "label": mode or "manual",
                "file_name": filename or filepath.name,
                "filepath": str(filepath),
                "saved_at": time.time(),
                "size_bytes": size,
                "sample_count": samples,
            }
            if mode == "run":
                self._last_run = meta
            else:
                self._last_manual = meta
        self._active = False
        self._mode = None
        self._filepath = None
        self._filename = None
        self._started_mono = None
        self._sample_count = 0
        return meta

    def _reset_open_state(self) -> None:
        self._file = None
        self._writer = None

    def _last_for_mode(self, mode: str | None) -> dict | None:
        if mode == "run":
            return dict(self._last_run) if self._last_run else None
        if mode == "manual":
            return dict(self._last_manual) if self._last_manual else None
        return None

    @staticmethod
    def _enabled_from_payload(payload: dict) -> list[bool]:
        mask = []
        for i in range(1, NUM_SENSORS + 1):
            sensor = payload.get(f"s{i}") or {}
            mask.append(bool(sensor.get("enabled", True)))
        return mask
