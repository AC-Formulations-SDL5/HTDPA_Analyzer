#!/usr/bin/env python3
"""MJPEG stream for the HTDA bench camera. Runs on the Raspberry Pi, not the lab PC.

USB gadget URLs:
  http://10.12.194.1:8000/health
  http://10.12.194.1:8000/stream.mjpg?q=low
  http://10.12.194.1:8000/controls
"""

from __future__ import annotations

import io
import json
import logging
import threading
import time
from http import server
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlparse

PRESETS = {
    "low": {"fps": 15},
    "medium": {"fps": 30},
    "high": {"fps": 56},
}
MAIN_SIZE = (1280, 720)
RAW_SIZE = (2304, 1296)
CAPTURE_FPS = 56
FRAME_US = 17857
MAX_VIEWERS = 3
IDLE_GRACE_S = 10.0
AF_WAIT_S = 3.0
JPEG_BOUNDARY = b"FRAME"
FLICKER_60_US = 16666
FLICKER_50_US = 20000

_CONTROL_SPECS = {
    "ExposureValue": (float, -8.0, 8.0),
    "Brightness": (float, -1.0, 1.0),
    "Contrast": (float, 0.0, 32.0),
    "Saturation": (float, 0.0, 32.0),
    "Sharpness": (float, 0.0, 16.0),
    "AwbMode": (int, 0, 7),
    "AwbEnable": (bool, False, True),
    "AeEnable": (bool, False, True),
    "AfMode": (int, 0, 2),
    "LensPosition": (float, 0.0, 32.0),
    "AeFlickerMode": (int, 0, 1),
    "AeFlickerPeriod": (int, 100, 1000000),
}

_log = logging.getLogger("htda-cam")
_lock = threading.Lock()
_output = None
_picam2 = None
_encoder = None
_running = False
_viewers = 0
_camera_ok = True
_sensor = "imx708"
_error = ""
_idle_deadline = 0.0
_need_af = True
_stop = threading.Event()
_desired = {
    "AeEnable": True,
    "ExposureValue": 0.0,
    "Brightness": 0.0,
    "Contrast": 1.0,
    "Saturation": 1.0,
    "Sharpness": 1.0,
    "AwbEnable": True,
    "AwbMode": 0,
    "AfMode": 0,
    "LensPosition": 1.0,
    "AeFlickerMode": 1,
    "AeFlickerPeriod": FLICKER_60_US,
}


class StreamingOutput(io.BufferedIOBase):
    def __init__(self) -> None:
        self.frame: bytes | None = None
        self.seq = 0
        self.condition = threading.Condition()

    def write(self, buf) -> int:  # type: ignore[override]
        data = bytes(buf)
        with self.condition:
            self.frame = data
            self.seq += 1
            self.condition.notify_all()
        return len(data)


def _preset(name: str) -> dict:
    key = (name or "low").strip().lower()
    return PRESETS.get(key, PRESETS["low"])


def _clamp(kind, lo, hi, value):
    if kind is bool:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    try:
        number = kind(value)
    except (TypeError, ValueError):
        raise ValueError(f"invalid {kind.__name__}")
    if number < lo:
        return lo
    if number > hi:
        return hi
    return number


def _sanitize_controls(payload: dict) -> dict:
    out = {}
    for key, spec in _CONTROL_SPECS.items():
        if key not in payload:
            continue
        kind, lo, hi = spec
        out[key] = _clamp(kind, lo, hi, payload[key])
    return out


def health_payload() -> dict:
    with _lock:
        values = dict(_desired)
        running = _running
        picam2 = _picam2
        payload = {
            "ok": True,
            "running": running,
            "viewers": _viewers,
            "sensor": _sensor,
            "error": _error,
            "mode": {"raw": list(RAW_SIZE), "main": list(MAIN_SIZE), "fps": CAPTURE_FPS},
            "presets": PRESETS,
            "values": values,
        }
    if running and picam2 is not None:
        try:
            meta = picam2.capture_metadata()
            pos = meta.get("LensPosition")
            if pos is not None:
                payload["values"]["LensPosition"] = float(pos)
        except Exception:
            pass
    return payload


def _autofocus_once(picam2) -> None:
    try:
        picam2.set_controls({"AfMode": 1, "AfTrigger": 0})
    except Exception as exc:
        _log.warning("AF start failed: %s", exc)
        return
    deadline = time.monotonic() + AF_WAIT_S
    while time.monotonic() < deadline:
        try:
            state = picam2.capture_metadata().get("AfState")
        except Exception:
            break
        if state in (2, 3):
            break
        time.sleep(0.08)
    try:
        pos = picam2.capture_metadata().get("LensPosition")
        if pos is not None:
            _desired["LensPosition"] = float(pos)
            picam2.set_controls({"AfMode": 0, "LensPosition": float(pos)})
            _desired["AfMode"] = 0
            return
    except Exception as exc:
        _log.warning("AF lock failed: %s", exc)
    try:
        picam2.set_controls({"AfMode": 0})
    except Exception:
        pass


def _af_background() -> None:
    global _need_af
    with _lock:
        picam2 = _picam2
        running = _running
    if not running or picam2 is None:
        return
    _autofocus_once(picam2)
    with _lock:
        _need_af = False
        if _running and _picam2 is not None:
            try:
                _picam2.set_controls(dict(_desired))
            except Exception as exc:
                _log.warning("Applying controls after AF failed: %s", exc)


def _make_encoder():
    from picamera2.encoders import JpegEncoder

    try:
        from picamera2.encoders import MJPEGEncoder, Quality

        encoder = MJPEGEncoder()
        encoder.framerate = CAPTURE_FPS
        return encoder, Quality.HIGH, "mjpeg-hw"
    except Exception as exc:
        _log.warning("Hardware MJPEG unavailable (%s); using software JPEG", exc)
        return JpegEncoder(q=80), None, "jpeg-sw"


def _start_encoder(encoder, output, quality) -> None:
    if quality is not None:
        _picam2.start_encoder(encoder, output, quality=quality, name="main")
    else:
        _picam2.start_encoder(encoder, output, name="main")


def _start_camera_locked() -> None:
    global _picam2, _encoder, _output, _running, _camera_ok, _sensor, _error, _need_af
    if _running:
        return
    from picamera2 import Picamera2
    from picamera2.outputs import FileOutput

    if _picam2 is None:
        _picam2 = Picamera2()
        try:
            props = _picam2.camera_properties or {}
            _sensor = str(props.get("Model") or props.get("model") or "imx708")
        except Exception:
            _sensor = "imx708"
        config = _picam2.create_video_configuration(
            main={"size": MAIN_SIZE, "format": "YUV420"},
            raw={"size": RAW_SIZE},
            controls={"FrameDurationLimits": (FRAME_US, FRAME_US)},
            buffer_count=6,
        )
        try:
            _picam2.configure(config)
        except Exception as exc:
            _log.warning("Full-FOV config failed (%s); retrying without raw pin", exc)
            config = _picam2.create_video_configuration(
                main={"size": MAIN_SIZE, "format": "YUV420"},
                controls={"FrameDurationLimits": (FRAME_US, FRAME_US)},
                buffer_count=4,
            )
            _picam2.configure(config)

    _picam2.start()
    try:
        controls = dict(_desired)
        if _need_af:
            controls.pop("AfMode", None)
            controls.pop("LensPosition", None)
        _picam2.set_controls(controls)
    except Exception as exc:
        _log.warning("Applying controls failed: %s", exc)

    encoder, quality, kind = _make_encoder()
    output = StreamingOutput()
    try:
        _start_encoder(encoder, FileOutput(output), quality)
    except Exception as exc:
        _log.warning("Encoder start failed (%s); retrying software JPEG", exc)
        from picamera2.encoders import JpegEncoder

        try:
            try:
                _picam2.stop_encoder()
            except Exception:
                pass
            encoder, quality, kind = JpegEncoder(q=80), None, "jpeg-sw"
            _start_encoder(encoder, FileOutput(output), quality)
        except Exception:
            try:
                _picam2.stop()
            except Exception:
                pass
            raise
    _encoder = encoder
    _output = output
    _running = True
    _camera_ok = True
    _error = ""
    _log.info("Camera started (%s) %sx%s @ %sfps via %s", _sensor, MAIN_SIZE[0], MAIN_SIZE[1], CAPTURE_FPS, kind)
    if _need_af:
        threading.Thread(target=_af_background, name="cam-af", daemon=True).start()


def _stop_camera_locked() -> None:
    global _running, _encoder, _output
    if not _running:
        return
    picam2 = _picam2
    try:
        if picam2 is not None:
            try:
                picam2.stop_encoder()
            except Exception:
                pass
            try:
                picam2.stop()
            except Exception:
                pass
    finally:
        _encoder = None
        _output = None
        _running = False
        _log.info("Camera idle")


def _acquire_viewer() -> None:
    global _viewers, _idle_deadline, _camera_ok, _error
    with _lock:
        if _viewers >= MAX_VIEWERS:
            raise RuntimeError("busy")
        try:
            _start_camera_locked()
        except Exception as exc:
            _error = str(exc) or "camera failed"
            _log.exception("Camera start failed")
            raise
        _viewers += 1
        _idle_deadline = 0.0
        _camera_ok = True
        _error = ""


def _release_viewer() -> None:
    global _viewers, _idle_deadline
    with _lock:
        _viewers = max(0, _viewers - 1)
        if _viewers == 0:
            _idle_deadline = time.monotonic() + IDLE_GRACE_S


def _apply_controls(updates: dict) -> dict:
    sanitized = _sanitize_controls(updates)
    with _lock:
        _desired.update(sanitized)
        running = _running
        picam2 = _picam2
        desired = dict(_desired)
    if running and picam2 is not None and sanitized:
        try:
            picam2.set_controls(sanitized)
        except Exception as exc:
            _log.warning("set_controls failed: %s", exc)
            raise RuntimeError(str(exc) or "set_controls failed") from exc
    return desired


def _refocus() -> dict:
    global _need_af
    with _lock:
        running = _running
        picam2 = _picam2
        if not running or picam2 is None:
            _need_af = True
            _desired["AfMode"] = 0
            return dict(_desired)
    _autofocus_once(picam2)
    with _lock:
        return dict(_desired)


def _idle_watch() -> None:
    while not _stop.is_set():
        time.sleep(0.5)
        with _lock:
            if _running and _viewers == 0 and _idle_deadline and time.monotonic() >= _idle_deadline:
                try:
                    _stop_camera_locked()
                except Exception:
                    _log.exception("Idle stop failed")
                _idle_deadline = 0.0


def _wait_frame(output: StreamingOutput, last_seq: int, timeout_s: float) -> tuple[int, bytes | None]:
    deadline = time.monotonic() + timeout_s
    with output.condition:
        while output.seq <= last_seq and not _stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return output.seq, output.frame
            output.condition.wait(timeout=remaining)
        return output.seq, output.frame


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        _log.info("%s - " + fmt, self.address_string(), *args)

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        self._send_bytes(status, json.dumps(payload).encode("utf-8"), "application/json")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        if length > 8192:
            raise ValueError("body too large")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON object required")
        return data

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if path in ("/", "/health"):
            payload = health_payload()
            self._send_json(200 if payload["ok"] or path == "/health" else 503, payload)
            return
        if path == "/controls":
            self._send_json(200, health_payload())
            return
        if path != "/stream.mjpg":
            self.send_error(404)
            return
        self._handle_stream(parsed.query)

    def do_POST(self) -> None:
        path = urlparse(self.path).path.rstrip("/") or "/"
        try:
            body = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return
        if path == "/refocus":
            try:
                values = _refocus()
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "values": values})
            return
        if path != "/controls":
            self.send_error(404)
            return
        try:
            values = _apply_controls(body)
        except Exception as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return
        self._send_json(200, {"ok": True, "values": values})

    def _handle_stream(self, query: str) -> None:
        preset = _preset((parse_qs(query).get("q") or ["low"])[0])
        try:
            _acquire_viewer()
        except RuntimeError:
            self._send_json(
                503,
                {
                    "ok": False,
                    "error": "too many live views; stop another browser first",
                    "viewers": MAX_VIEWERS,
                },
            )
            return
        except Exception as exc:
            self._send_json(503, {"ok": False, "error": str(exc) or "camera not ready", "viewers": _viewers})
            return

        interval = 1.0 / max(1, int(preset["fps"]))
        last_seq = -1
        next_send = 0.0
        try:
            self.send_response(200)
            self.send_header("Age", "0")
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Pragma", "no-cache")
            self.send_header(
                "Content-Type", "multipart/x-mixed-replace; boundary=" + JPEG_BOUNDARY.decode()
            )
            self.end_headers()
            while not _stop.is_set():
                output = _output
                if output is None:
                    time.sleep(0.05)
                    continue
                now = time.monotonic()
                if now < next_send:
                    time.sleep(min(0.01, next_send - now))
                    continue
                last_seq, frame = _wait_frame(output, last_seq, 1.0)
                if not frame:
                    continue
                self.wfile.write(b"--" + JPEG_BOUNDARY + b"\r\n")
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(frame)))
                self.end_headers()
                self.wfile.write(frame)
                self.wfile.write(b"\r\n")
                try:
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    break
                next_send = time.monotonic() + interval
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError) as exc:
            _log.info("Client left: %s", exc)
        finally:
            _release_viewer()


class Server(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    threading.Thread(target=_idle_watch, name="cam-idle", daemon=True).start()
    httpd = Server(("", 8000), Handler)
    _log.info("Streaming on port 8000 -> /stream.mjpg?q=low|medium|high")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _stop.set()
        with _lock:
            try:
                _stop_camera_locked()
            except Exception:
                pass
            if _picam2 is not None:
                try:
                    _picam2.close()
                except Exception:
                    pass
        httpd.server_close()


if __name__ == "__main__":
    main()
