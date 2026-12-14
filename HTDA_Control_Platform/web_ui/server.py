#!/usr/bin/env python3
"""
HTDA flow dashboard -- static UI + reverse proxy to ESP API.

Serves web_ui/index.html, style.css, app.js from this folder.
Proxies sensor/pump/recording API calls to the flow board (HTDA-Flow.local).
Streams the Raspberry Pi camera at GET /camera (see camera/README.md).

Usage:
  python web_ui/server.py
  HTDA_ESP_HOST=http://192.168.x.x python web_ui/server.py
  HTDA_CAM_HOST=http://10.12.194.1:8000 python web_ui/server.py

Also run Syringe_pump/main_run_ui.py for syringe motor control (unchanged).
"""

from __future__ import annotations

import csv
import http.client
import io
import json
import math
import mimetypes
import os
import socket
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

UI_DIR = Path(__file__).resolve().parent
ROOT = UI_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ot_session  # noqa: E402
import plate_reader_session  # noqa: E402
from ot_planner import PlanError  # noqa: E402
from ot_robot import CalibrationRequired, NotConnected, RobotError, SetupRequired  # noqa: E402
from smart_socket.socket_control import (  # noqa: E402
    OUTLET_IDS,
    is_configured as socket_is_configured,
    set_switch as socket_set_switch,
    status as socket_status,
)
from flow_recording import LocalFlowRecorder  # noqa: E402

ESP_MDNS_HOST = "http://HTDA-Flow.local"
MOVING_PUMP_STATES = frozenset({"RUNNING", "STOPPING"})
ESP_IP_FALLBACK = "http://192.168.10.169"
_esp_ipv4_cache: dict[str, tuple[str, float]] = {}
_ESP_IPV4_TTL_S = 300.0
CAM_USB_HOST = "http://10.12.194.1:8000"
CAM_MDNS_HOST = "http://htdpacam.local:8000"
CAM_STREAM_PATH = "/stream.mjpg"
CAM_HEALTH_PATH = "/health"
CAM_CONNECT_TIMEOUT_S = float(os.environ.get("HTDA_CAM_TIMEOUT", "2.0"))
CAM_STREAM_TIMEOUT_S = float(os.environ.get("HTDA_CAM_STREAM_TIMEOUT", "10.0"))
CAM_CHUNK = 16384
CAM_MAX_VIEWERS = int(os.environ.get("HTDA_CAM_MAX_VIEWERS", "3"))
CAM_QUALITIES = frozenset({"low", "medium", "high"})
UI_HOST = os.environ.get("HTDA_UI_HOST", "0.0.0.0")
UI_PORT = int(os.environ.get("HTDA_UI_PORT", "8765"))
ESP_TIMEOUT_S = float(os.environ.get("HTDA_ESP_TIMEOUT", "2.0"))
OPEN_BROWSER = os.environ.get("HTDA_UI_OPEN_BROWSER", "1") != "0"

STATIC_FILES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/style.css": "style.css",
    "/app.js": "app.js",
    "/release.js": "release.js",
    "/calibration.js": "calibration.js",
    "/otentrons.js": "otentrons.js",
    "/camera.js": "camera.js",
}

PROXY_GET = frozenset({"/api", "/api/pump", "/logo.png"})
PROXY_POST = frozenset({
    "/start",
    "/stop",
    "/upload",
    "/sensor/calib",
    "/pump/settings",
    "/pump/run",
    "/pump/stop",
    "/pump/idle",
    "/pump/cycle",
    "/pump/phase",
    "/pump/fault",
})

DATA_DIR = UI_DIR / "data"
RECORDINGS_DIR = DATA_DIR / "recordings"
EXPERIMENTS_FILE = DATA_DIR / "experiments.json"
CARRIAGE_FILE = DATA_DIR / "carriage.json"
OUTLETS_FILE = DATA_DIR / "outlets.json"
POWER_TIMER_FILE = DATA_DIR / "power_timer.json"
PUMP_LIVE_FILE = DATA_DIR / "pump_live.json"
PUMP_COMMAND_FILE = DATA_DIR / "pump_command.json"
MANUAL_FLOW_CSV = DATA_DIR / "manual_flow.csv"
MANUAL_FLOW_META = DATA_DIR / "manual_flow.json"
OUTLET_ROLES = frozenset({"spare", "heater", "pump", "usb"})
DEFAULT_OUTLET_LABELS = {
    1: {"name": "Outlet 1", "role": "spare"},
    2: {"name": "Outlet 2", "role": "spare"},
    3: {"name": "Outlet 3", "role": "spare"},
    4: {"name": "Outlet 4", "role": "spare"},
    5: {"name": "USB", "role": "usb"},
}
_exp_lock = threading.Lock()
_carriage_lock = threading.Lock()
_outlets_lock = threading.Lock()
_timer_lock = threading.Lock()
_carriage_start_at = "raised"
_cruise_only = False
_recording_mode: str | None = None  # "manual" | "run" | None
_recording_lock = threading.Lock()
_run_recording_armed = False  # True after a run recording has seen RUNNING/STOPPING
_outlet_labels: dict[int, dict] = {i: dict(v) for i, v in DEFAULT_OUTLET_LABELS.items()}
_timer_state: dict = {
    "active": False,
    "deadline_unix": 0.0,
    "outlet_ids": [],
    "started_at": 0.0,
}
_timer_last_result: dict | None = None
_timer_wake = threading.Event()
_timer_thread: threading.Thread | None = None
TIMER_MIN_S = 60
TIMER_MAX_S = 72 * 3600
TIMER_FIRE_LATE_S = 5 * 60
TIMER_STALE_S = 6 * 3600
TIMER_STOP_CONFIRM_TIMEOUT_S = 120.0
TIMER_STOP_POLL_S = 0.5
QC_TIMEOUT_S = 8.0

_esp_base_url: str | None = None
_cam_base_url: str | None = None
_cam_lock = threading.Lock()
_camera_session_lock = threading.Lock()
_camera_control_lock = threading.Lock()
_camera_session = {"running": False, "quality": "low", "revision": 0}
_camera_session_instance = uuid.uuid4().hex
_cam_slots = threading.BoundedSemaphore(CAM_MAX_VIEWERS)
_esp_lock = threading.Lock()
_pump_command_lock = threading.RLock()
_pump_auto_off_active = False


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="replace")
            except Exception:
                pass


_configure_stdio()


def _log(msg: str) -> None:
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(str(msg).encode(enc, errors="replace").decode(enc), flush=True)


def _lan_urls(port: int) -> list[str]:
    """http://<lan-ip-or-hostname>:port for other devices on the same Wi-Fi."""
    urls: list[str] = []
    seen: set[str] = set()

    def add(host: str) -> None:
        host = (host or "").strip().rstrip(".")
        if not host or host.startswith("127.") or host.lower() in ("localhost", "0.0.0.0", "::1"):
            return
        url = f"http://{host}:{port}"
        if url not in seen:
            seen.add(url)
            urls.append(url)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            add(sock.getsockname()[0])
    except OSError:
        pass
    try:
        hostname = socket.gethostname()
        short = hostname.split(".")[0]
        add(hostname)
        add(short)
        add(f"{short}.local")
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    return urls


def _network_info() -> dict:
    hostname = ""
    try:
        hostname = socket.gethostname()
    except OSError:
        pass
    lan = _lan_urls(UI_PORT)
    ts_ip = None
    try:
        if hostname:
            for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
                ip = info[4][0]
                if ip.startswith("100."):
                    ts_ip = ip
                    break
    except OSError:
        pass
    short = hostname.split(".")[0] if hostname else "lab-pc"
    return {
        "ok": True,
        "hostname": hostname,
        "short_hostname": short,
        "port": UI_PORT,
        "lan_urls": lan,
        "tailscale_ip": ts_ip,
        "tailscale_url": f"http://{short}:{UI_PORT}",
    }


def _candidate_hosts() -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for h in (
        os.environ.get("HTDA_ESP_HOST", "").strip(),
        ESP_MDNS_HOST,
        ESP_IP_FALLBACK,
    ):
        if not h:
            continue
        if not h.startswith(("http://", "https://")):
            h = "http://" + h
        h = h.rstrip("/")
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def _probe_host(base_url: str) -> bool:
    parsed = urlparse(base_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        if parsed.scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=ESP_TIMEOUT_S)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=ESP_TIMEOUT_S)
        try:
            conn.request("GET", "/api/pump")
            resp = conn.getresponse()
            resp.read()
            return resp.status == 200
        finally:
            conn.close()
    except OSError:
        return False


def resolve_esp_host() -> str:
    global _esp_base_url
    _log("[ui] discovering flow board API ...")
    for url in _candidate_hosts():
        _log(f"[ui]   probing {url}/api/pump ...")
        if _probe_host(url):
            _log(f"[ui]   CONNECTED -> {url}")
            _esp_base_url = url
            parsed = urlparse(url)
            if parsed.scheme != "https" and parsed.hostname:
                _esp_ipv4(parsed.hostname, parsed.port or 80)
            return url
        _log("[ui]   fail")
    fallback = _candidate_hosts()[0]
    _log(
        f"[ui] WARNING: ESP not reachable; proxy will retry {fallback}\n"
        f"       Set HTDA_ESP_HOST=http://<esp-ip> if needed"
    )
    _esp_base_url = fallback
    return fallback


def get_esp_base_url() -> str:
    global _esp_base_url
    if _esp_base_url is None:
        resolve_esp_host()
    return _esp_base_url or ESP_IP_FALLBACK


def _esp_ipv4(host: str, port: int) -> str:
    """IPv4 for host, cached.

    Each dashboard poll opens a new connection. Resolving HTDA-Flow.local
    takes a few seconds on macOS, which made every /api reply slower than
    the 1 s poll. An address literal is returned unchanged. On mDNS failure,
    keep the last-known IP so a transient getaddrinfo blip does not force
    another .local connect.
    """
    if not host or host.replace(".", "").isdigit():
        return host
    now = time.monotonic()
    cached = _esp_ipv4_cache.get(host)
    if cached and now - cached[1] < _ESP_IPV4_TTL_S:
        return cached[0]
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as exc:
        _log(f"[ui] ESP resolve failed for {host}: {exc}")
        if cached:
            return cached[0]
        return host
    if not infos:
        if cached:
            return cached[0]
        return host
    ip = infos[0][4][0]
    _esp_ipv4_cache[host] = (ip, now)
    _log(f"[ui] ESP {host} -> {ip}")
    return ip


def _camera_quality(raw: str | None) -> str:
    q = (raw or "low").strip().lower()
    return q if q in CAM_QUALITIES else "low"


def _camera_candidates() -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for h in (
        os.environ.get("HTDA_CAM_HOST", "").strip(),
        CAM_USB_HOST,
        CAM_MDNS_HOST,
    ):
        if not h:
            continue
        if not h.startswith(("http://", "https://")):
            h = "http://" + h
        h = h.rstrip("/")
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out or [CAM_USB_HOST]


def _camera_urls() -> list[str]:
    urls: list[str] = []
    with _cam_lock:
        if _cam_base_url:
            urls.append(_cam_base_url)
    for url in _camera_candidates():
        if url not in urls:
            urls.append(url)
    return urls or [CAM_USB_HOST]


def _camera_request(
    method: str,
    path: str,
    body: bytes | None = None,
    timeout: float | None = None,
) -> tuple[int, dict | None, str]:
    global _cam_base_url
    timeout_s = CAM_CONNECT_TIMEOUT_S if timeout is None else timeout
    last_error = "camera not reachable"
    for url in _camera_urls():
        parsed = urlparse(url)
        host = parsed.hostname or "10.12.194.1"
        port = parsed.port or 8000
        conn = http.client.HTTPConnection(host, port, timeout=timeout_s)
        try:
            headers = {"Accept": "application/json"}
            payload = body
            if payload is not None:
                headers["Content-Type"] = "application/json"
                headers["Content-Length"] = str(len(payload))
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read(65536)
            if resp.status == 404:
                return 404, None, "camera software needs update"
            parsed_json: dict | None
            try:
                loaded = json.loads(raw.decode("utf-8", errors="replace"))
                parsed_json = loaded if isinstance(loaded, dict) else None
            except json.JSONDecodeError:
                parsed_json = None
            if 200 <= resp.status < 300:
                with _cam_lock:
                    _cam_base_url = url
                return resp.status, parsed_json if parsed_json is not None else {"ok": True}, ""
            if parsed_json and parsed_json.get("error"):
                last_error = str(parsed_json.get("error"))
            else:
                last_error = f"{url} HTTP {resp.status}"
            if resp.status == 503:
                return resp.status, parsed_json, last_error
        except OSError as exc:
            last_error = f"{url}: {exc}"
        finally:
            try:
                conn.close()
            except OSError:
                pass
    return 502, None, last_error


def camera_status() -> dict:
    try:
        status, payload, err = _camera_request("GET", CAM_HEALTH_PATH)
        if status == 200 and payload:
            out = {
                "ok": bool(payload.get("ok", True)),
                "host": None,
                "error": payload.get("error") or None,
            }
            with _cam_lock:
                out["host"] = _cam_base_url
            for key in ("running", "viewers", "sensor", "values", "mode", "presets"):
                if key in payload:
                    out[key] = payload[key]
            if not out["ok"]:
                out["error"] = out["error"] or "camera not reachable"
            out["intent"] = camera_session_snapshot()
            return out
        if status == 404:
            return {
                "ok": False,
                "error": "camera software needs update",
                "host": _camera_candidates()[0],
                "intent": camera_session_snapshot(),
            }
        return {
            "ok": False,
            "error": err or "camera not reachable",
            "host": _camera_candidates()[0],
            "intent": camera_session_snapshot(),
        }
    except Exception as exc:
        _log(f"[ui] camera status failed ({exc})")
        return {
            "ok": False,
            "error": "camera not reachable",
            "host": _camera_candidates()[0],
            "intent": camera_session_snapshot(),
        }


def camera_session_snapshot() -> dict:
    with _camera_session_lock:
        return {**_camera_session, "instance": _camera_session_instance}


def handle_camera_session_post(data: dict) -> tuple[int, dict]:
    action = str(data.get("action") or "").strip().lower()
    with _camera_session_lock:
        if action in ("show", "start"):
            _camera_session["running"] = True
        elif action in ("stop", "off"):
            _camera_session["running"] = False
        elif action == "quality":
            quality = _camera_quality(str(data.get("quality") or ""))
            if quality not in CAM_QUALITIES or quality != data.get("quality"):
                return 400, {"ok": False, "error": "quality must be low, medium, or high"}
            _camera_session["quality"] = quality
        else:
            return 400, {"ok": False, "error": "action must be show, stop, or quality"}
        _camera_session["revision"] += 1
        intent = {**_camera_session, "instance": _camera_session_instance}
        return 200, {"ok": True, "intent": intent}


def camera_controls(method: str, pi_path: str, body: bytes | None = None) -> tuple[int, dict]:
    timeout = 8.0 if pi_path.rstrip("/") == "/refocus" else CAM_CONNECT_TIMEOUT_S
    with _camera_control_lock:
        status, payload, err = _camera_request(method, pi_path, body=body, timeout=timeout)
    if status == 404:
        return 404, {"ok": False, "error": "camera software needs update"}
    if payload is None:
        return status if status else 502, {"ok": False, "error": err or "camera not reachable"}
    if "ok" not in payload:
        payload = dict(payload)
        payload["ok"] = 200 <= status < 300
    return status, payload


def _open_camera_stream(quality: str) -> tuple[http.client.HTTPConnection | None, http.client.HTTPResponse | None, str]:
    global _cam_base_url
    urls: list[str] = []
    with _cam_lock:
        if _cam_base_url:
            urls.append(_cam_base_url)
    for url in _camera_candidates():
        if url not in urls:
            urls.append(url)
    last_error = "camera not reachable"
    stream_path = f"{CAM_STREAM_PATH}?q={quality}"
    for url in urls:
        parsed = urlparse(url)
        host = parsed.hostname or "10.12.194.1"
        port = parsed.port or 8000
        conn = http.client.HTTPConnection(host, port, timeout=CAM_STREAM_TIMEOUT_S)
        try:
            conn.request("GET", stream_path)
            resp = conn.getresponse()
            if resp.status == 503:
                body = resp.read(1024).decode("utf-8", errors="replace")
                last_error = "too many live views"
                conn.close()
                _log(f"[ui] camera busy at {url}: {body[:180]}")
                return None, None, last_error
            if resp.status != 200:
                last_error = f"{url} HTTP {resp.status}"
                conn.close()
                continue
            if conn.sock is not None:
                conn.sock.settimeout(None)
            with _cam_lock:
                _cam_base_url = url
            return conn, resp, ""
        except OSError as e:
            last_error = f"{url}: {e}"
            try:
                conn.close()
            except OSError:
                pass
    _log(f"[ui] camera stream failed ({last_error})")
    return None, None, last_error


def _normalize_start_at(value) -> str:
    s = str(value or "").strip().lower()
    if s in ("bottom", "down", "limit", "home", "tx", "rx"):
        return "bottom"
    return "raised"


def _read_pump_live() -> dict:
    try:
        if PUMP_LIVE_FILE.is_file():
            data = json.loads(PUMP_LIVE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    return {}


def _read_pump_command() -> dict:
    try:
        if PUMP_COMMAND_FILE.is_file():
            data = json.loads(PUMP_COMMAND_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    return {}


def _write_pump_command(payload: dict) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    body = dict(payload)
    body["updated_at"] = time.time()
    tmp = PUMP_COMMAND_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(body), encoding="utf-8")
    tmp.replace(PUMP_COMMAND_FILE)
    return body


def _queue_pump_command(action: str, **fields) -> tuple[int, dict]:
    action = str(action or "").strip().lower()
    if action not in ("check", "home", "jog", "stop"):
        return 400, {"ok": False, "error": "action must be check, home, jog, or stop"}
    existing = _read_pump_command()
    status = str(existing.get("status") or "").lower()
    if action != "stop" and status == "running" and str(existing.get("action") or "").lower() == "jog":
        # Jog target updates reuse the same command file while the worker is live.
        if action == "jog" and "target_mm" in fields:
            payload = dict(existing)
            try:
                payload["target_mm"] = float(fields["target_mm"])
            except (TypeError, ValueError):
                return 400, {"ok": False, "error": "target_mm must be a number"}
            payload["status"] = "running"
            payload["action"] = "jog"
            return 200, {"ok": True, "command": _write_pump_command(payload)}
        return 409, {"ok": False, "error": "manual pump command already running", "command": existing}
    if action == "stop":
        payload = {"action": "jog", "status": "stop"}
        return 200, {"ok": True, "command": _write_pump_command(payload)}
    payload = {"action": action, "status": "queued"}
    if action == "jog":
        try:
            payload["target_mm"] = float(fields.get("target_mm", 0.0))
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "target_mm must be a number"}
    return 200, {"ok": True, "command": _write_pump_command(payload)}


def _normalize_cruise_only(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _load_carriage() -> None:
    global _carriage_start_at, _cruise_only
    try:
        if CARRIAGE_FILE.is_file():
            data = json.loads(CARRIAGE_FILE.read_text(encoding="utf-8"))
            with _carriage_lock:
                _carriage_start_at = _normalize_start_at(data.get("start_at"))
                _cruise_only = _normalize_cruise_only(data.get("cruise_only"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        _log(f"[ui] carriage.json read failed: {e}")


def _save_carriage() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _carriage_lock:
        payload = {"start_at": _carriage_start_at, "cruise_only": _cruise_only}
    CARRIAGE_FILE.write_text(json.dumps(payload), encoding="utf-8")


def get_start_at() -> str:
    with _carriage_lock:
        return _carriage_start_at


def set_start_at(value) -> str:
    global _carriage_start_at
    v = _normalize_start_at(value)
    with _carriage_lock:
        _carriage_start_at = v
    try:
        _save_carriage()
    except OSError as e:
        _log(f"[ui] carriage.json write failed: {e}")
    _log(f"[ui] carriage start_at -> {v}")
    return v


def get_cruise_only() -> bool:
    with _carriage_lock:
        return _cruise_only


def set_cruise_only(value) -> bool:
    global _cruise_only
    enabled = _normalize_cruise_only(value)
    with _carriage_lock:
        _cruise_only = enabled
    try:
        _save_carriage()
    except OSError as e:
        _log(f"[ui] carriage.json write failed: {e}")
    _log(f"[ui] cruise_only -> {enabled}")
    return enabled


def _parse_start_at_body(body: bytes | None) -> str:
    if not body:
        return get_start_at()
    text = body.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "start_at" in data:
            return _normalize_start_at(data.get("start_at"))
    except json.JSONDecodeError:
        pass
    qs = parse_qs(text)
    if "start_at" in qs and qs["start_at"]:
        return _normalize_start_at(qs["start_at"][0])
    return get_start_at()


def _inject_start_at(resp_body: bytes) -> tuple[bytes, bool]:
    try:
        payload = json.loads(resp_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return resp_body, False
    if not isinstance(payload, dict):
        return resp_body, False
    payload["start_at"] = get_start_at()
    payload["cruise_only"] = get_cruise_only()
    live = _read_pump_live()
    if live:
        if "position_mm" in live:
            try:
                payload["position_mm"] = float(live["position_mm"])
            except (TypeError, ValueError):
                pass
        if "velocity_steps_s" in live:
            try:
                payload["velocity_steps_s"] = int(live["velocity_steps_s"])
            except (TypeError, ValueError):
                pass
        if "motor_rpm_signed" in live:
            try:
                payload["motor_rpm_signed"] = float(live["motor_rpm_signed"])
            except (TypeError, ValueError):
                pass
        if "rx_active" in live:
            payload["rx_active"] = bool(live["rx_active"])
            payload["tx_active"] = bool(live["rx_active"])
        elif "tx_active" in live:
            payload["tx_active"] = bool(live["tx_active"])
            payload["rx_active"] = bool(live["tx_active"])
        if "jog_ready" in live:
            payload["jog_ready"] = bool(live["jog_ready"])
    cmd = _read_pump_command()
    if cmd:
        payload["manual"] = {
            "action": cmd.get("action"),
            "status": cmd.get("status"),
            "error": cmd.get("error"),
            "message": cmd.get("message"),
            "target_mm": cmd.get("target_mm"),
        }
    return json.dumps(payload).encode("utf-8"), True


def _pump_motion_state() -> tuple[str | None, str | None]:
    """ESP pump state, or (None, error) if we cannot confirm it is idle."""
    status, _headers, body = _proxy_request("GET", "/api/pump", {}, None)
    if status != 200:
        return None, f"cannot confirm pump is idle (HTTP {status})"
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, "cannot confirm pump is idle (bad JSON)"
    if not isinstance(payload, dict):
        return None, "cannot confirm pump is idle"
    st = str(payload.get("state") or "").upper()
    if not st:
        return None, "cannot confirm pump is idle"
    return st, None


def _validate_shared_settings(settings: dict, calibration: dict) -> str | None:
    limits = {
        "rpm": (1.0, 80.0),
        "distance_mm": (1.0, 48.0),
        "approach_rpm": (0.1, 80.0),
        "slow_zone_mm": (0.0025, 48.0),
        "startup_search_mm": (0.0025, 48.0),
        "home_overrun_mm": (0.0, 48.0),
        "acceleration": (0.01, 50.0),
        "deceleration": (0.01, 50.0),
        "sleep_bottom_s": (0.0, 300.0),
        "sleep_top_s": (0.0, 300.0),
    }
    for key, (minimum, maximum) in limits.items():
        try:
            value = float(settings[key])
        except (KeyError, TypeError, ValueError):
            return f"{key} must be a number"
        if not math.isfinite(value) or not minimum <= value <= maximum:
            return f"{key} must be between {minimum:g} and {maximum:g}"
    try:
        approach = float(settings["approach_rpm"])
        cruise = float(settings["rpm"])
        if approach > cruise:
            return "approach_rpm must be at or below cruise rpm"
        overrun = float(settings["home_overrun_mm"])
        slow_zone = float(settings["slow_zone_mm"])
        if overrun > slow_zone:
            return "home_overrun_mm must be at or below slow_zone_mm"
    except (KeyError, TypeError, ValueError):
        return "V6 motion parameters must be numbers"
    if str(settings.get("use_tic_ramps") or "").strip().lower() not in ("0", "1", "true", "false"):
        return "use_tic_ramps must be true or false"
    try:
        if int(settings["num_cycles"]) < 1:
            return "num_cycles must be at least 1"
    except (KeyError, TypeError, ValueError):
        return "num_cycles must be a whole number"
    if str(settings.get("run_forever") or "").strip().lower() not in ("0", "1", "true", "false"):
        return "run_forever must be true or false"
    if str(settings.get("start_at") or "").strip().lower() not in ("raised", "bottom"):
        return "start_at must be raised or bottom"
    if "cruise_only" in settings and str(settings.get("cruise_only") or "").strip().lower() not in (
        "0", "1", "true", "false",
    ):
        return "cruise_only must be true or false"
    for key in ("k1", "k2", "k3", "k4"):
        try:
            value = float(calibration[key])
        except (KeyError, TypeError, ValueError):
            return f"{key} must be a number"
        if not math.isfinite(value) or value < 0.1:
            return f"{key} must be at least 0.1"
    return None


def _apply_shared_settings(settings: dict, calibration: dict, state: str) -> tuple[int, dict]:
    error = _validate_shared_settings(settings, calibration)
    if error:
        return 400, {"ok": False, "error": error}
    pump_settings = dict(settings)
    pump_settings["run_forever"] = "1" if str(settings["run_forever"]).strip().lower() in ("1", "true") else "0"
    pump_settings["use_tic_ramps"] = (
        "1" if str(settings.get("use_tic_ramps") or "").strip().lower() in ("1", "true") else "0"
    )
    pump_settings["cruise_only"] = "1" if _normalize_cruise_only(settings.get("cruise_only")) else "0"
    if state == "IDLE":
        start_at = _normalize_start_at(settings.get("start_at"))
        pump_settings["start_at"] = start_at
    else:
        for key in ("num_cycles", "run_forever", "start_at"):
            pump_settings.pop(key, None)

    requests = (
        ("/pump/settings", pump_settings),
        ("/sensor/calib", calibration),
    )
    for path, values in requests:
        encoded = urlencode(values).encode("utf-8")
        status, _headers, response = _proxy_request(
            "POST", path, {"Content-Type": "application/x-www-form-urlencoded"}, encoded
        )
        if status < 200 or status >= 300:
            detail = response.decode("utf-8", errors="replace").strip()
            return status, {"ok": False, "error": detail or f"ESP rejected {path} (HTTP {status})"}
    if state == "IDLE":
        set_start_at(pump_settings["start_at"])
    set_cruise_only(pump_settings["cruise_only"])
    return 200, {"ok": True, "applied_live": state != "IDLE"}


def _save_shared_settings(body: bytes | None) -> tuple[int, dict]:
    data = _parse_json_or_form(body)
    settings = data.get("settings")
    calibration = data.get("calibration")
    if not isinstance(settings, dict) or not isinstance(calibration, dict):
        return 400, {"ok": False, "error": "settings and calibration are required"}
    with _pump_command_lock:
        if _pump_auto_off_active:
            return 409, {"ok": False, "error": "auto-off is stopping the pump"}
        state, error = _pump_motion_state()
        if error:
            return 503, {"ok": False, "error": error}
        return _apply_shared_settings(settings, calibration, state)


def _esp_sensor_payload() -> dict | None:
    """Raw ESP /api JSON for local CSV sampling (no recording inject)."""
    status, _headers, body = _proxy_request("GET", "/api", {}, None)
    if status != 200:
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


_flow_recorder = LocalFlowRecorder(_esp_sensor_payload, RECORDINGS_DIR)


def _set_recording_mode(mode: str | None) -> None:
    global _recording_mode
    with _recording_lock:
        _recording_mode = mode


def _get_recording_mode() -> str | None:
    with _recording_lock:
        return _recording_mode


def _manual_csv_meta() -> dict | None:
    st = _flow_recorder.status()
    manual = st.get("manual_csv")
    if isinstance(manual, dict) and manual.get("file_name"):
        return {
            "label": manual.get("label") or "manual",
            "file_name": manual.get("file_name"),
            "saved_at": manual.get("saved_at"),
            "size_bytes": manual.get("size_bytes"),
            "filepath": manual.get("filepath"),
            "sample_count": manual.get("sample_count"),
        }
    return None


def _run_csv_meta() -> dict | None:
    st = _flow_recorder.status()
    if st.get("recording") and st.get("mode") == "run":
        return {
            "label": "run",
            "file_name": st.get("file_name"),
            "size_bytes": st.get("csv_size_bytes"),
            "filepath": str(_flow_recorder.last_run_path() or ""),
            "sample_count": st.get("sample_count"),
            "active": True,
        }
    run = st.get("run_csv")
    if isinstance(run, dict) and run.get("file_name"):
        return {
            "label": run.get("label") or "run",
            "file_name": run.get("file_name"),
            "saved_at": run.get("saved_at"),
            "size_bytes": run.get("size_bytes"),
            "filepath": run.get("filepath"),
            "sample_count": run.get("sample_count"),
            "active": False,
        }
    return None


def _maybe_finalize_run_recording() -> None:
    """Stop local run CSV once the pump has moved and returned to IDLE."""
    global _run_recording_armed
    st = _flow_recorder.status()
    if not st.get("recording") or st.get("mode") != "run":
        _run_recording_armed = False
        return
    state, error = _pump_motion_state()
    if error:
        return
    if state in MOVING_PUMP_STATES:
        _run_recording_armed = True
        return
    if state == "IDLE" and _run_recording_armed:
        meta = _flow_recorder.stop()
        _run_recording_armed = False
        _set_recording_mode(None)
        if meta:
            _log(f"[ui] finalized run CSV -> {meta.get('file_name')} ({meta.get('size_bytes', 0)} bytes)")


def _finalize_independent_recording_before_run() -> tuple[dict | None, str | None]:
    """If a manual flow recording is active, stop it before starting a pump run."""
    st = _flow_recorder.status()
    if not st.get("recording"):
        return None, None
    if st.get("mode") != "manual":
        return None, None
    state, state_error = _pump_motion_state()
    if state_error:
        return None, state_error
    if state != "IDLE":
        return None, f"pump is {state}; cannot finalize independent recording"
    meta = _flow_recorder.stop()
    _set_recording_mode(None)
    return meta, None


def _start_local_recording(mode: str) -> tuple[bool, str | None]:
    global _run_recording_armed
    ok, error = _flow_recorder.start(mode=mode)
    if not ok:
        return False, error
    _set_recording_mode(mode)
    if mode == "run":
        _run_recording_armed = False
    return True, None


def _start_record_command() -> tuple[int, dict]:
    """Start local flow CSV recording without starting the pump."""
    with _pump_command_lock:
        state, error = _pump_motion_state()
        if error:
            return 503, {"ok": False, "error": error}
        if state != "IDLE":
            return 409, {
                "ok": False,
                "error": f"pump is {state}; stop the experiment before independent recording",
                "pump_state": state,
            }
        st = _flow_recorder.status()
        if st.get("recording"):
            if st.get("mode") == "manual":
                _set_recording_mode("manual")
                return 200, {
                    "ok": True,
                    "recording": True,
                    "mode": "manual",
                    "already_recording": True,
                }
            return 409, {
                "ok": False,
                "error": "a pump-run recording is still active",
                "mode": st.get("mode"),
            }
        ok, start_error = _start_local_recording("manual")
        if not ok:
            return 500, {"ok": False, "error": start_error or "could not start local recording"}
        return 200, {"ok": True, "recording": True, "mode": "manual"}


def _stop_record_command() -> tuple[int, dict]:
    """Stop independent local flow recording and make the CSV downloadable."""
    with _pump_command_lock:
        state, error = _pump_motion_state()
        if error:
            return 503, {"ok": False, "error": error}
        if state != "IDLE":
            return 409, {
                "ok": False,
                "error": "experiment recording stops with the pump; use Stop on the run",
                "pump_state": state,
            }
        st = _flow_recorder.status()
        if not st.get("recording"):
            return 200, {
                "ok": True,
                "recording": False,
                "already_stopped": True,
                "manual_csv": _manual_csv_meta(),
            }
        if st.get("mode") != "manual":
            return 409, {
                "ok": False,
                "error": "experiment recording stops with the pump; use Stop on the run",
                "mode": st.get("mode"),
            }
        meta = _flow_recorder.stop()
        _set_recording_mode(None)
        return 200, {"ok": True, "recording": False, "mode": None, "manual_csv": meta}


def _inject_recording_fields(resp_body: bytes) -> tuple[bytes, bool]:
    try:
        payload = json.loads(resp_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return resp_body, False
    if not isinstance(payload, dict):
        return resp_body, False
    run = payload.get("run")
    if not isinstance(run, dict):
        run = {}
        payload["run"] = run

    _maybe_finalize_run_recording()
    st = _flow_recorder.status()
    recording = bool(st.get("recording"))
    mode = st.get("mode") if recording else None
    _set_recording_mode(mode)

    run["recording"] = recording
    run["mode"] = mode
    run["file_name"] = st.get("file_name") if recording else (st.get("run_csv") or {}).get("file_name")
    run["elapsed_s"] = st.get("elapsed_s") or 0
    run["csv_size_bytes"] = st.get("csv_size_bytes") or 0
    run["record_interval_s"] = st.get("record_interval_s") or 1.0
    run["seconds_to_next_record"] = st.get("seconds_to_next_record") or 0
    run["sample_count"] = st.get("sample_count") or 0
    run_meta = _run_csv_meta()
    run["csv_ready"] = bool(run_meta)
    if run_meta and not recording:
        run["file_name"] = run_meta.get("file_name")
        run["csv_size_bytes"] = run_meta.get("size_bytes") or 0

    manual = _manual_csv_meta()
    run["manual_csv_ready"] = bool(manual)
    if manual:
        run["manual_file_name"] = manual.get("file_name")
        run["manual_size_bytes"] = manual.get("size_bytes")
    else:
        run.pop("manual_file_name", None)
        run.pop("manual_size_bytes", None)
    return json.dumps(payload).encode("utf-8"), True


def _serve_local_csv(path: Path | None, download_name: str | None = None) -> tuple[int, list[tuple[str, str]], bytes] | None:
    if path is None or not path.is_file():
        return None
    data = path.read_bytes()
    name = download_name or path.name
    headers = [
        ("Content-Type", "text/csv; charset=utf-8"),
        ("Content-Disposition", f'attachment; filename="{name}"'),
        ("Content-Length", str(len(data))),
        ("Cache-Control", "no-store"),
    ]
    return 200, headers, data


def _start_run_command(body: bytes | None) -> tuple[int, dict]:
    global _run_recording_armed
    data = _parse_json_or_form(body)
    settings = data.get("settings")
    calibration = data.get("calibration")
    if not isinstance(settings, dict) or not isinstance(calibration, dict):
        return 400, {"ok": False, "error": "settings and calibration are required"}

    with _pump_command_lock:
        if _pump_auto_off_active:
            return 409, {"ok": False, "error": "auto-off is stopping the pump"}
        state, error = _pump_motion_state()
        if error:
            return 503, {"ok": False, "error": error}
        if state == "RUNNING":
            # A second start arrives after the board has already accepted the run.
            # The stroke is underway, so this is not a failure to show the operator.
            return 200, {"ok": True, "state": "RUNNING", "already_running": True}
        if state != "IDLE":
            return 409, {"ok": False, "error": f"pump is {state}; stop first", "pump_state": state}

        labels = get_outlet_labels()
        required_roles = [item for item in labels if item["role"] in ("pump", "heater")]
        if required_roles:
            live = socket_status()
            if not live.get("ok"):
                return 503, {"ok": False, "error": live.get("error") or "cannot confirm required outlet power"}
            switches = live.get("switches") or {}
            for item in required_roles:
                on = switches.get(item["id"], switches.get(str(item["id"])))
                if on is not True:
                    return 409, {
                        "ok": False,
                        "error": f"{item['name']} must be On before starting",
                        "outlet_id": item["id"],
                    }

        archived, archive_error = _finalize_independent_recording_before_run()
        if archive_error:
            return 502, {"ok": False, "error": archive_error}

        status, result = _apply_shared_settings(settings, calibration, state)
        if status != 200:
            return status, result

        ok, rec_error = _start_local_recording("run")
        if not ok:
            return 500, {"ok": False, "error": rec_error or "could not start local run recording"}

        status, _headers, response = _proxy_request("POST", "/pump/run", {}, b"")
        if 200 <= status < 300:
            payload = {"ok": True, "state": "RUNNING"}
            if archived:
                payload["manual_csv_archived"] = archived
            return 200, payload
        if status in (409, 502):
            confirmed, _error = _pump_motion_state()
            if confirmed == "RUNNING":
                payload = {"ok": True, "state": confirmed, "reconciled": True}
                if archived:
                    payload["manual_csv_archived"] = archived
                return 200, payload
        # Pump did not start — drop the empty/partial run CSV session.
        _flow_recorder.stop()
        _run_recording_armed = False
        _set_recording_mode(None)
        detail = response.decode("utf-8", errors="replace").strip()
        return status, {"ok": False, "error": detail or f"ESP rejected pump run (HTTP {status})"}


def _stop_run_command() -> tuple[int, dict]:
    with _pump_command_lock:
        status, _headers, response = _proxy_request("POST", "/pump/stop", {}, b"")
        if 200 <= status < 300:
            # Local run CSV keeps writing until the motor returns to IDLE.
            return 200, {"ok": True, "state": "STOPPING"}
        if status == 404:
            # Older firmware: fall back to /stop (also ends ESP SD recording if any).
            status, _headers, response = _proxy_request("POST", "/stop", {}, b"")
            if 200 <= status < 300:
                return 200, {"ok": True, "state": "STOPPING"}
        detail = response.decode("utf-8", errors="replace").strip()
        return 502, {"ok": False, "error": detail or f"ESP rejected stop (HTTP {status})"}


def _normalize_outlet_role(value, outlet_id: int) -> str:
    s = str(value or "").strip().lower().replace(" ", "_")
    if s in ("syringe", "syringe_pump", "pump"):
        return "pump"
    if s in OUTLET_ROLES:
        return s
    return "usb" if outlet_id == 5 else "spare"


def _normalize_outlet_name(value, outlet_id: int) -> str:
    name = str(value or "").strip()[:40]
    if name:
        return name
    return str(DEFAULT_OUTLET_LABELS[outlet_id]["name"])


def _load_outlets() -> None:
    global _outlet_labels
    try:
        if not OUTLETS_FILE.is_file():
            return
        data = json.loads(OUTLETS_FILE.read_text(encoding="utf-8"))
        items = data.get("outlets") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return
        next_labels = {i: dict(v) for i, v in DEFAULT_OUTLET_LABELS.items()}
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                oid = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            if oid not in OUTLET_IDS:
                continue
            next_labels[oid] = {
                "name": _normalize_outlet_name(item.get("name"), oid),
                "role": _normalize_outlet_role(item.get("role"), oid),
            }
        _apply_unique_roles(next_labels)
        with _outlets_lock:
            _outlet_labels = next_labels
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        _log(f"[ui] outlets.json read failed: {e}")


def _apply_unique_roles(labels: dict[int, dict], prefer_id: int | None = None) -> None:
    for role in ("pump", "heater"):
        ids = [i for i in OUTLET_IDS if labels[i]["role"] == role]
        if len(ids) <= 1:
            continue
        keep = prefer_id if prefer_id in ids else ids[-1]
        for i in ids:
            if i == keep:
                continue
            labels[i]["role"] = "usb" if i == 5 else "spare"


def _save_outlets() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _outlets_lock:
        payload = {"outlets": [{"id": i, **_outlet_labels[i]} for i in OUTLET_IDS]}
    tmp = OUTLETS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(OUTLETS_FILE)


def get_outlet_labels() -> list[dict]:
    with _outlets_lock:
        return [{"id": i, **dict(_outlet_labels[i])} for i in OUTLET_IDS]


def set_outlet_label(outlet_id: int, name=None, role=None) -> list[dict]:
    oid = int(outlet_id)
    if oid not in OUTLET_IDS:
        raise ValueError("outlet id must be 1-5")
    with _outlets_lock:
        current = {i: dict(_outlet_labels[i]) for i in OUTLET_IDS}
        if name is not None:
            current[oid]["name"] = _normalize_outlet_name(name, oid)
        if role is not None:
            current[oid]["role"] = _normalize_outlet_role(role, oid)
            _apply_unique_roles(current, prefer_id=oid)
        _outlet_labels.clear()
        _outlet_labels.update(current)
    try:
        _save_outlets()
    except OSError as e:
        _log(f"[ui] outlets.json write failed: {e}")
    return get_outlet_labels()


def _parse_json_or_form(body: bytes | None) -> dict:
    if not body:
        return {}
    text = body.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    qs = parse_qs(text)
    return {k: (v[0] if v else "") for k, v in qs.items()}


def _parse_outlet_id(data: dict) -> int | None:
    raw = data.get("id", data.get("outlet"))
    if raw in (None, ""):
        return None
    try:
        oid = int(raw)
    except (TypeError, ValueError):
        return None
    if oid not in OUTLET_IDS:
        return None
    return oid


def _empty_timer_state() -> dict:
    return {
        "active": False,
        "deadline_unix": 0.0,
        "outlet_ids": [],
        "started_at": 0.0,
    }


def _save_power_timer_unlocked() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "active": bool(_timer_state["active"]),
        "deadline_unix": float(_timer_state["deadline_unix"] or 0),
        "outlet_ids": [int(i) for i in _timer_state["outlet_ids"]],
        "started_at": float(_timer_state["started_at"] or 0),
    }
    tmp = POWER_TIMER_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(POWER_TIMER_FILE)


def get_timer_public() -> dict:
    with _timer_lock:
        active = bool(_timer_state["active"])
        deadline = float(_timer_state["deadline_unix"] or 0)
        ids = [int(i) for i in _timer_state["outlet_ids"]]
        started = float(_timer_state["started_at"] or 0)
        last_result = dict(_timer_last_result) if _timer_last_result else None
    remaining = max(0, int(round(deadline - time.time()))) if active else 0
    labels = {x["id"]: x["name"] for x in get_outlet_labels()}
    names = [str(labels.get(i, f"Outlet {i}")) for i in ids]
    return {
        "active": active,
        "remaining_s": remaining,
        "deadline_unix": int(deadline) if active else None,
        "outlet_ids": ids,
        "names": names,
        "started_at": int(started) if active else None,
        "last_result": last_result,
    }


def _normalize_timer_ids(raw_ids, select_all: bool) -> list[int]:
    if select_all:
        return list(OUTLET_IDS)
    ids: list[int] = []
    seen: set[int] = set()
    if not isinstance(raw_ids, (list, tuple)):
        raw_ids = [raw_ids] if raw_ids not in (None, "") else []
    for item in raw_ids:
        try:
            oid = int(item)
        except (TypeError, ValueError):
            continue
        if oid in OUTLET_IDS and oid not in seen:
            seen.add(oid)
            ids.append(oid)
    return ids


def _wait_for_pump_idle(timeout_s: float) -> tuple[bool, str | None, str | None]:
    deadline = time.monotonic() + max(0.0, timeout_s)
    while True:
        state, error = _pump_motion_state()
        if state == "IDLE":
            return True, state, None
        if time.monotonic() >= deadline:
            return False, state, error
        threading.Event().wait(min(TIMER_STOP_POLL_S, deadline - time.monotonic()))


def _execute_auto_off(outlet_ids: list[int]) -> dict:
    global _timer_last_result
    ids = _normalize_timer_ids(outlet_ids, False)
    _log(f"[ui] auto-off firing outlets={ids}")
    result = {"ok": True, "pump_idle_confirmed": True, "skipped_outlets": [], "failed_outlets": []}
    pump_outlet_ids = {item["id"] for item in get_outlet_labels() if item["role"] == "pump"}
    protect_pump = bool(pump_outlet_ids.intersection(ids))
    state = "IDLE"
    error = None
    global _pump_auto_off_active
    auto_off_latch_set = True
    with _pump_command_lock:
        _pump_auto_off_active = True
        state, error = _pump_motion_state()
        pump_idle_confirmed = state == "IDLE"
        if not pump_idle_confirmed:
            _stop_run_command()
    try:
        if not pump_idle_confirmed:
            pump_idle_confirmed, state, error = _wait_for_pump_idle(TIMER_STOP_CONFIRM_TIMEOUT_S)
        with _pump_command_lock:
            if pump_idle_confirmed:
                state, error = _pump_motion_state()
                pump_idle_confirmed = state == "IDLE"
            result["pump_idle_confirmed"] = pump_idle_confirmed
            for oid in ids:
                if not pump_idle_confirmed and (not pump_outlet_ids or oid in pump_outlet_ids):
                    result["skipped_outlets"].append(oid)
                    continue
                try:
                    switch_result = socket_set_switch(oid, False)
                    if not switch_result.get("ok") or switch_result.get("on") is not False:
                        result["failed_outlets"].append(oid)
                        _log(f"[ui] auto-off outlet {oid} failed: {switch_result.get('error') or 'off state not confirmed'}")
                except Exception as e:
                    result["failed_outlets"].append(oid)
                    _log(f"[ui] auto-off outlet {oid} error: {e}")
    finally:
        if auto_off_latch_set:
            with _pump_command_lock:
                _pump_auto_off_active = False
    result["ok"] = pump_idle_confirmed and not result["skipped_outlets"] and not result["failed_outlets"]
    if not pump_idle_confirmed:
        result["message"] = f"Pump still {state or 'unknown'}; stop was not confirmed, so selected outlet power was preserved where its role was uncertain."
    elif result["skipped_outlets"]:
        result["message"] = "Auto-off incomplete; pump outlet remains powered."
    elif result["failed_outlets"]:
        result["message"] = "Auto-off incomplete; one or more outlets did not confirm Off."
    else:
        result["message"] = "Auto-off completed."
    with _timer_lock:
        _timer_last_result = result
    _log(f"[ui] auto-off result: {result}")
    return result


def _timer_worker() -> None:
    while True:
        _timer_wake.clear()
        with _timer_lock:
            active = bool(_timer_state["active"])
            deadline = float(_timer_state["deadline_unix"] or 0)
        if not active:
            _timer_wake.wait()
            continue
        remaining = deadline - time.time()
        if remaining > 0:
            if _timer_wake.wait(timeout=remaining):
                continue
        with _timer_lock:
            still = (
                bool(_timer_state["active"])
                and abs(float(_timer_state["deadline_unix"] or 0) - deadline) < 0.5
            )
            fire_ids = list(_timer_state["outlet_ids"]) if still else []
            if still:
                _timer_state.update(_empty_timer_state())
                try:
                    _save_power_timer_unlocked()
                except OSError as e:
                    _log(f"[ui] power_timer.json write failed: {e}")
        if fire_ids:
            _execute_auto_off(fire_ids)


def _ensure_timer_thread() -> None:
    global _timer_thread
    t = _timer_thread
    if t is not None and t.is_alive():
        return
    _timer_thread = threading.Thread(target=_timer_worker, name="power-auto-off", daemon=True)
    _timer_thread.start()


def cancel_power_timer() -> dict:
    with _timer_lock:
        _timer_state.update(_empty_timer_state())
        try:
            _save_power_timer_unlocked()
        except OSError as e:
            _log(f"[ui] power_timer.json write failed: {e}")
    _timer_wake.set()
    _log("[ui] auto-off cancelled")
    return get_timer_public()


def arm_power_timer(hours, minutes, outlet_ids, select_all: bool) -> tuple[int, dict]:
    global _timer_last_result
    if not socket_is_configured():
        return 503, {"ok": False, "error": "not configured"}
    try:
        hrs = int(hours or 0)
        mins = int(minutes or 0)
    except (TypeError, ValueError):
        return 400, {"ok": False, "error": "hours and minutes must be numbers"}
    duration = hrs * 3600 + mins * 60
    if duration < TIMER_MIN_S or duration > TIMER_MAX_S:
        return 400, {"ok": False, "error": "duration must be between 1 minute and 72 hours"}
    ids = _normalize_timer_ids(outlet_ids, select_all)
    if not ids:
        return 400, {"ok": False, "error": "select at least one outlet"}
    now = time.time()
    with _timer_lock:
        _timer_last_result = None
        _timer_state["active"] = True
        _timer_state["deadline_unix"] = now + duration
        _timer_state["outlet_ids"] = ids
        _timer_state["started_at"] = now
        try:
            _save_power_timer_unlocked()
        except OSError as e:
            _log(f"[ui] power_timer.json write failed: {e}")
    _ensure_timer_thread()
    _timer_wake.set()
    _log(f"[ui] auto-off armed in {duration}s outlets={ids}")
    return 200, {"ok": True}


def _load_power_timer() -> None:
    global _timer_state
    try:
        if not POWER_TIMER_FILE.is_file():
            return
        data = json.loads(POWER_TIMER_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data.get("active"):
            return
        ids = _normalize_timer_ids(data.get("outlet_ids"), False)
        deadline = float(data.get("deadline_unix") or 0)
        started = float(data.get("started_at") or 0)
        if not ids or deadline <= 0:
            return
        now = time.time()
        late = now - deadline
        if deadline > now:
            with _timer_lock:
                _timer_state["active"] = True
                _timer_state["deadline_unix"] = deadline
                _timer_state["outlet_ids"] = ids
                _timer_state["started_at"] = started or now
            _ensure_timer_thread()
            _timer_wake.set()
            _log(f"[ui] auto-off resumed remaining={int(deadline - now)}s outlets={ids}")
        elif late <= TIMER_FIRE_LATE_S:
            _log("[ui] auto-off deadline passed while dashboard was down; firing now")
            threading.Thread(target=_execute_auto_off, args=(ids,), daemon=True, name="power-auto-off-late").start()
            with _timer_lock:
                _timer_state.update(_empty_timer_state())
                try:
                    _save_power_timer_unlocked()
                except OSError as e:
                    _log(f"[ui] power_timer.json write failed: {e}")
        else:
            reason = "stale" if late >= TIMER_STALE_S else "missed"
            _log(f"[ui] auto-off {reason} ({int(late)}s late); discarded")
            with _timer_lock:
                _timer_state.update(_empty_timer_state())
                try:
                    _save_power_timer_unlocked()
                except OSError as e:
                    _log(f"[ui] power_timer.json write failed: {e}")
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        _log(f"[ui] power_timer.json read failed: {e}")


def _merge_socket_status(live: dict, extra: dict | None = None) -> dict:
    switches = live.get("switches") or {}
    outlets = []
    for lab in get_outlet_labels():
        oid = lab["id"]
        on = switches.get(oid)
        if on is None:
            on = switches.get(str(oid))
        outlets.append({**lab, "on": on})
    payload = {
        "ok": bool(live.get("ok")),
        "configured": live.get("configured", socket_is_configured()),
        "error": live.get("error"),
        "outlets": outlets,
        "timer": get_timer_public(),
    }
    if extra:
        payload.update(extra)
    return payload


def _handle_socket_get() -> tuple[int, dict]:
    return 200, _merge_socket_status(socket_status())


def _handle_socket_post_unlocked(path: str, body: bytes | None) -> tuple[int, dict]:
    data = _parse_json_or_form(body)
    if path == "/socket/timer/cancel":
        timer = cancel_power_timer()
        live = socket_status() if socket_is_configured() else {"ok": True, "configured": False, "switches": {}}
        return 200, _merge_socket_status(live, extra={"ok": True, "timer": timer})
    if path == "/socket/timer":
        raw_ids = data.get("outlet_ids", data.get("ids"))
        if isinstance(raw_ids, str):
            raw_ids = [p for p in raw_ids.replace(" ", "").split(",") if p]
        select_all = str(data.get("all", "")).strip().lower() in ("1", "true", "yes", "on")
        code, extra = arm_power_timer(data.get("hours"), data.get("minutes"), raw_ids, select_all)
        live = socket_status() if socket_is_configured() else {"ok": False, "configured": False, "switches": {}}
        payload = _merge_socket_status(live, extra=extra)
        if code != 200:
            payload["ok"] = False
            if extra.get("error"):
                payload["error"] = extra["error"]
        return code, payload
    if path == "/socket/labels":
        oid = _parse_outlet_id(data)
        if oid is None:
            return 400, _merge_socket_status(
                {"ok": False, "configured": socket_is_configured(), "error": "missing id (1-5)", "switches": {}}
            )
        labels = set_outlet_label(oid, name=data.get("name"), role=data.get("role"))
        live = socket_status() if socket_is_configured() else {"ok": True, "configured": False, "switches": {}}
        return 200, _merge_socket_status(live, extra={"saved": labels})
    if not socket_is_configured():
        return 503, _merge_socket_status(socket_status())
    oid = _parse_outlet_id(data)
    if oid is None:
        return 400, _merge_socket_status(
            {"ok": False, "configured": True, "error": "missing id (1-5)", "switches": socket_status().get("switches") or {}}
        )
    if path == "/socket/off":
        role = next((x["role"] for x in get_outlet_labels() if x["id"] == oid), "spare")
        if role == "pump":
            st, err = _pump_motion_state()
            if err or (st in MOVING_PUMP_STATES):
                return 409, _merge_socket_status(
                    socket_status(),
                    extra={"ok": False, "error": err or f"pump is {st}; stop first", "pump_state": st, "id": oid},
                )
        live = socket_set_switch(oid, False)
        code = 200 if live.get("ok") else 503
        return code, _merge_socket_status(live, extra={"id": oid})
    if path == "/socket/on":
        live = socket_set_switch(oid, True)
        code = 200 if live.get("ok") else 503
        return code, _merge_socket_status(live, extra={"id": oid})
    return 404, {"ok": False, "error": "not found", "configured": True, "outlets": get_outlet_labels()}


def _handle_socket_post(path: str, body: bytes | None) -> tuple[int, dict]:
    with _pump_command_lock:
        return _handle_socket_post_unlocked(path, body)


def _should_proxy(path: str, method: str) -> bool:
    if path.startswith("/socket") or path.startswith("/camera"):
        return False
    if path.startswith("/api/experiments") or path in ("/api/last_run_qc", "/api/carriage"):
        return False
    if method == "GET" and path in PROXY_GET:
        return True
    if method == "POST" and path in PROXY_POST:
        return True
    return False


def _proxy_request(method: str, path: str, headers: dict, body: bytes | None, timeout: float | None = None) -> tuple[int, list[tuple[str, str]], bytes]:
    parsed = urlparse(get_esp_base_url())
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    use_https = parsed.scheme == "https"

    skip = {"host", "connection", "keep-alive", "proxy-connection", "transfer-encoding"}
    fwd_headers = {k: v for k, v in headers.items() if k.lower() not in skip}
    if body is not None:
        fwd_headers["Content-Length"] = str(len(body))

    timeout = timeout if timeout is not None else ESP_TIMEOUT_S
    connect_host = host if use_https else _esp_ipv4(host, port)

    for attempt in range(2):
        try:
            if use_https:
                conn = http.client.HTTPSConnection(host, port, timeout=timeout)
            else:
                conn = http.client.HTTPConnection(connect_host, port, timeout=timeout)
            try:
                conn.request(method, path, body=body, headers=fwd_headers)
                resp = conn.getresponse()
                resp_body = resp.read()
                resp_headers = [(k, v) for k, v in resp.getheaders() if k.lower() not in skip]
                # Redirect Location from ESP "/" should stay on PC UI origin
                out_headers: list[tuple[str, str]] = []
                for k, v in resp_headers:
                    if k.lower() == "location" and v in ("/", ""):
                        out_headers.append((k, "/"))
                    else:
                        out_headers.append((k, v))
                return resp.status, out_headers, resp_body
            finally:
                conn.close()
        except OSError as e:
            # Keep cached IPv4 across transient timeouts; wiping it forced
            # flaky .local re-resolve under load.
            connect_host = host if use_https else _esp_ipv4(host, port)
            if attempt == 1:
                return 502, [("Content-Type", "text/plain")], f"ESP proxy error: {e}".encode()
    return 502, [("Content-Type", "text/plain")], b"ESP proxy error"


def _load_experiments() -> list:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not EXPERIMENTS_FILE.is_file():
        return []
    try:
        data = json.loads(EXPERIMENTS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError) as e:
        _log(f"[ui] experiments.json read failed: {e}")
        return []


def _save_experiments(items: list) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = EXPERIMENTS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=True, indent=2), encoding="utf-8")
    tmp.replace(EXPERIMENTS_FILE)


def _sort_newest(items: list) -> list:
    return sorted(items, key=lambda e: int(e.get("created_at") or 0), reverse=True)


def _plateau_mean(values: list, high: bool) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = max(1, int(round(len(ordered) * 0.10)))
    chunk = ordered[-k:] if high else ordered[:k]
    return sum(chunk) / len(chunk)


def _parse_log_qc(csv_text: str) -> dict:
    reader = csv.DictReader(io.StringIO(csv_text))
    flows = [[] for _ in range(4)]
    temps = [[] for _ in range(4)]
    n_rows = 0
    for row in reader:
        n_rows += 1
        for i in range(4):
            fk = f"s{i + 1}_flow_ml_min"
            tk = f"s{i + 1}_temp_c"
            try:
                if fk in row and row[fk] not in (None, ""):
                    flows[i].append(float(row[fk]))
            except ValueError:
                pass
            try:
                if tk in row and row[tk] not in (None, ""):
                    temps[i].append(float(row[tk]))
            except ValueError:
                pass
    channels = []
    for i in range(4):
        tmean = (sum(temps[i]) / len(temps[i])) if temps[i] else None
        channels.append({
            "idx": i + 1,
            "q_plus": _plateau_mean(flows[i], True),
            "q_minus": _plateau_mean(flows[i], False),
            "temp_mean_c": tmean,
            "n": len(flows[i]),
        })
    return {"ok": True, "n_rows": n_rows, "source": "log.csv", "channels": channels}


def _fetch_last_run_qc() -> tuple[int, dict]:
    path = _flow_recorder.last_run_path()
    if path is None or not path.is_file():
        return 200, {
            "ok": False,
            "error": "no local run CSV available yet",
            "n_rows": 0,
            "source": None,
            "channels": [],
        }
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return 200, {
            "ok": False,
            "error": str(e),
            "n_rows": 0,
            "source": path.name,
            "channels": [],
        }
    if not text.strip():
        return 200, {
            "ok": False,
            "error": "run CSV is empty",
            "n_rows": 0,
            "source": path.name,
            "channels": [],
        }
    try:
        parsed = _parse_log_qc(text)
        parsed["source"] = path.name
    except Exception as e:
        return 200, {
            "ok": False,
            "error": str(e),
            "n_rows": 0,
            "source": path.name,
            "channels": [],
        }
    return 200, parsed


def _handle_experiments_get(path: str) -> tuple[int, dict | list]:
    with _exp_lock:
        items = _sort_newest(_load_experiments())
    if path == "/api/experiments":
        return 200, items
    exp_id = path[len("/api/experiments/") :].strip("/")
    for e in items:
        if str(e.get("id")) == exp_id:
            return 200, e
    return 404, {"ok": False, "error": "not found"}


def _handle_experiments_post(body: bytes | None) -> tuple[int, dict]:
    if not body:
        return 400, {"ok": False, "error": "empty body"}
    try:
        entry = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return 400, {"ok": False, "error": f"invalid JSON: {e}"}
    if not isinstance(entry, dict):
        return 400, {"ok": False, "error": "JSON object required"}
    exp_id = str(entry.get("id") or "").strip() or f"exp-{int(time.time() * 1000)}"
    entry["id"] = exp_id
    entry["created_at"] = int(entry.get("created_at") or time.time() * 1000)
    with _exp_lock:
        items = _load_experiments()
        items = [e for e in items if str(e.get("id")) != exp_id]
        items.append(entry)
        _save_experiments(items)
    return 200, {"ok": True, "id": exp_id}


def _handle_experiments_delete(path: str) -> tuple[int, dict]:
    exp_id = path[len("/api/experiments/") :].strip("/")
    if not exp_id:
        return 400, {"ok": False, "error": "missing id"}
    with _exp_lock:
        items = _load_experiments()
        next_items = [e for e in items if str(e.get("id")) != exp_id]
        if len(next_items) == len(items):
            return 404, {"ok": False, "error": "not found"}
        _save_experiments(next_items)
    return 200, {"ok": True, "id": exp_id}


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "HTDADashboard/1.0"

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def log_message(self, fmt: str, *args) -> None:
        if os.environ.get("HTDA_UI_QUIET") == "1":
            return
        sys.stderr.write("%s - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), fmt % args))

    def _send_static(self, rel_path: str) -> None:
        file_path = UI_DIR / rel_path
        if not file_path.is_file():
            self.send_error(404, "Not found")
            return
        data = file_path.read_bytes()
        ctype = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> bytes | None:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return None
        return self.rfile.read(length)

    def _handle_proxy(self) -> None:
        body = self._read_body()
        headers = {k: v for k, v in self.headers.items()}
        path = self.path.split("?", 1)[0]
        status, resp_headers, resp_body = _proxy_request(
            self.command, path, headers, body
        )
        if self.command == "GET" and path == "/api/pump" and status == 200:
            resp_body, changed = _inject_start_at(resp_body)
            if changed:
                resp_headers = [(k, v) for k, v in resp_headers if k.lower() != "content-length"]
                resp_headers.append(("Content-Length", str(len(resp_body))))
        if self.command == "GET" and path == "/api" and status == 200:
            resp_body, changed = _inject_recording_fields(resp_body)
            if changed:
                resp_headers = [(k, v) for k, v in resp_headers if k.lower() != "content-length"]
                resp_headers.append(("Content-Length", str(len(resp_body))))
        self.send_response(status)
        for k, v in resp_headers:
            self.send_header(k, v)
        if not any(k.lower() == "content-length" for k, _ in resp_headers):
            self.send_header("Content-Length", str(len(resp_body)))
        self.end_headers()
        self.wfile.write(resp_body)

    def _send_json(self, status: int, payload) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_plate_csv(self, name: str | None) -> None:
        path = plate_reader_session.csv_file(name)
        if path is None:
            self.send_error(404, "Not found")
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _handle_camera_stream(self) -> None:
        intent = camera_session_snapshot()
        if not intent["running"]:
            self._send_json(409, {"ok": False, "error": "livestream is stopped"})
            return
        quality = intent["quality"]
        acquired = _cam_slots.acquire(blocking=False)
        if not acquired:
            self.send_error(503, "Too many live views. Stop another browser first.")
            return
        conn = None
        try:
            conn, resp, err = _open_camera_stream(quality)
            if conn is None or resp is None:
                message = "Camera not reachable. Plug the Pi into this PC and see camera/README.md"
                if err == "too many live views":
                    message = "Too many live views. Stop another browser first."
                    self.send_error(503, message)
                else:
                    self.send_error(502, message)
                return
            self.send_response(200)
            ctype = resp.getheader("Content-Type") or "multipart/x-mixed-replace; boundary=FRAME"
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-cache, private, no-store, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.send_header("Age", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            read_chunk = getattr(resp.fp, "read1", resp.read) if getattr(resp, "fp", None) else resp.read
            while True:
                chunk = read_chunk(CAM_CHUNK)
                if not chunk:
                    break
                self.wfile.write(chunk)
                try:
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    break
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (TimeoutError, OSError) as exc:
            _log(f"[ui] camera client stream ended: {exc}")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
            _cam_slots.release()

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/camera":
            self._handle_camera_stream()
            return
        if path == "/camera/status":
            self._send_json(200, camera_status())
            return
        if path == "/camera/session":
            self._send_json(200, {"ok": True, "intent": camera_session_snapshot()})
            return
        if path == "/camera/controls":
            status, payload = camera_controls("GET", "/controls")
            self._send_json(status, payload)
            return
        if path == "/socket/status":
            status, payload = _handle_socket_get()
            self._send_json(status, payload)
            return
        if path == "/api/otentrons":
            self._send_json(200, ot_session.snapshot())
            return
        if path == "/api/otentrons/tests/protocol":
            query = parse_qs(urlparse(self.path).query)
            try:
                test_id = (query.get("test_id") or [""])[0]
                volume = float((query.get("volume_ul") or ["100"])[0])
                source = ot_session.compile_test_protocol(test_id, volume).encode("utf-8")
            except (PlanError, ValueError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/x-python; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="htda_test_' + test_id + '.py"')
            self.send_header("Content-Length", str(len(source)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(source)
            return
        if path == "/api/plate_reader":
            self._send_json(200, plate_reader_session.snapshot())
            return
        if path == "/api/plate_reader/csv":
            query = parse_qs(urlparse(self.path).query)
            name = (query.get("name") or [None])[0]
            self._send_plate_csv(name)
            return
        if path == "/api/carriage":
            self._send_json(200, {"start_at": get_start_at()})
            return
        if path == "/api/pump/command":
            self._send_json(200, {"ok": True, "command": _read_pump_command(), "live": _read_pump_live()})
            return
        if path == "/log.csv":
            meta = _run_csv_meta()
            served = _serve_local_csv(
                _flow_recorder.last_run_path(),
                (meta or {}).get("file_name"),
            )
            if served is None:
                self.send_error(404, "No local run CSV yet")
                return
            status, headers, data = served
            self.send_response(status)
            for key, value in headers:
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/record/manual.csv":
            meta = _manual_csv_meta() or {}
            served = _serve_local_csv(
                _flow_recorder.last_manual_path(),
                meta.get("file_name"),
            )
            if served is None:
                self.send_error(404, "No independent flow CSV archived yet")
                return
            status, headers, data = served
            self.send_response(status)
            for key, value in headers:
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/last_run_qc":
            status, payload = _fetch_last_run_qc()
            self._send_json(status, payload)
            return
        if path == "/api/experiments" or path.startswith("/api/experiments/"):
            status, payload = _handle_experiments_get(path)
            self._send_json(status, payload)
            return
        if path == "/api/network_info":
            self._send_json(200, _network_info())
            return
        if _should_proxy(path, "GET"):
            self._handle_proxy()
            return
        rel = STATIC_FILES.get(path)
        if rel:
            self._send_static(rel)
            return
        self.send_error(404, "Not found")

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/settings":
            status, payload = _save_shared_settings(self._read_body())
            self._send_json(status, payload)
            return
        if path == "/api/run":
            status, payload = _start_run_command(self._read_body())
            self._send_json(status, payload)
            return
        if path == "/api/stop":
            status, payload = _stop_run_command()
            self._send_json(status, payload)
            return
        if path == "/api/record/start":
            status, payload = _start_record_command()
            self._send_json(status, payload)
            return
        if path == "/api/record/stop":
            status, payload = _stop_record_command()
            self._send_json(status, payload)
            return
        if path == "/camera/session":
            try:
                data = _parse_json_or_form(self._read_body())
                status, payload = handle_camera_session_post(data)
            except (TypeError, ValueError) as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(status, payload)
            return
        if path == "/camera/controls":
            status, payload = camera_controls("POST", "/controls", self._read_body())
            self._send_json(status, payload)
            return
        if path == "/camera/refocus":
            status, payload = camera_controls("POST", "/refocus", self._read_body() or b"{}")
            self._send_json(status, payload)
            return
        if path in (
            "/socket/on",
            "/socket/off",
            "/socket/labels",
            "/socket/timer",
            "/socket/timer/cancel",
        ):
            body = self._read_body()
            with _pump_command_lock:
                status, payload = _handle_socket_post(path, body)
            self._send_json(status, payload)
            return
        if path.startswith("/api/otentrons"):
            status, payload = _handle_otentrons_command(path, self._read_body())
            self._send_json(status, payload)
            return
        if path == "/api/plate_reader/command":
            status, payload = _handle_plate_reader_command(self._read_body())
            self._send_json(status, payload)
            return
        if path == "/api/carriage":
            with _pump_command_lock:
                start_at = set_start_at(_parse_start_at_body(self._read_body()))
            self._send_json(200, {"start_at": start_at})
            return
        if path in (
            "/api/pump/check",
            "/api/pump/home",
            "/api/pump/jog",
            "/api/pump/jog/stop",
        ):
            body = self._read_body()
            data, err = _read_json_object(body)
            if err:
                self._send_json(400, {"ok": False, "error": err})
                return
            assert data is not None
            with _pump_command_lock:
                if path == "/api/pump/check":
                    status, payload = _queue_pump_command("check")
                elif path == "/api/pump/home":
                    status, payload = _queue_pump_command("home")
                elif path == "/api/pump/jog/stop":
                    status, payload = _queue_pump_command("stop")
                else:
                    status, payload = _queue_pump_command("jog", target_mm=data.get("target_mm", 0.0))
            self._send_json(status, payload)
            return
        if path == "/api/experiments":
            status, payload = _handle_experiments_post(self._read_body())
            self._send_json(status, payload)
            return
        if _should_proxy(path, "POST"):
            if path in ("/stop", "/pump/stop", "/pump/settings", "/sensor/calib"):
                with _pump_command_lock:
                    self._handle_proxy()
            else:
                self._handle_proxy()
            return
        self.send_error(404, "Not found")

    def do_DELETE(self) -> None:
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/experiments/"):
            status, payload = _handle_experiments_delete(path)
            self._send_json(status, payload)
            return
        self.send_error(404, "Not found")

    def do_HEAD(self) -> None:
        self.do_GET()


def _read_json_object(body: bytes | None) -> tuple[dict | None, str | None]:
    if not body:
        return {}, None
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, "Body must be JSON."
    if data is None:
        return {}, None
    if not isinstance(data, dict):
        return None, "Body must be a JSON object."
    return data, None


def _handle_otentrons_command(path: str, body: bytes | None) -> tuple[int, dict]:
    data, error = _read_json_object(body)
    if error:
        snap = ot_session.snapshot()
        snap["error"] = error
        snap["last_command"] = error
        return 400, snap
    assert data is not None
    try:
        if path == "/api/otentrons/plan":
            return 200, ot_session.plan(data)
        if path == "/api/otentrons/connect":
            return 200, ot_session.connect_robot(data.get("robot_host") or data.get("host"))
        if path == "/api/otentrons/disconnect":
            return 200, ot_session.disconnect_robot()
        if path == "/api/otentrons/settings":
            if "labware_calibrated" in data:
                return 200, ot_session.set_calibrated(data.get("labware_calibrated"))
            return 200, ot_session.snapshot()
        if path == "/api/otentrons/setup":
            return 200, ot_session.confirm_setup(data.get("run") if isinstance(data.get("run"), dict) else data)
        if path == "/api/otentrons/play":
            started = ot_session.play_run(data.get("run") if isinstance(data.get("run"), dict) else data)
            snap = ot_session.snapshot()
            snap.update(started)
            return 200, snap
        if path == "/api/otentrons/tests/run":
            started = ot_session.start_test(data)
            snap = ot_session.snapshot()
            snap.update(started)
            return 200, snap
        if path == "/api/otentrons/pause":
            ot_session.control_current_run("pause")
            return 200, ot_session.snapshot()
        if path == "/api/otentrons/resume":
            ot_session.control_current_run("play")
            return 200, ot_session.snapshot()
        if path == "/api/otentrons/stop":
            ot_session.control_current_run("stop")
            return 200, ot_session.snapshot()
    except PlanError as exc:
        return 400, {"ok": False, "errors": exc.errors, "error": str(exc)}
    except (NotConnected, CalibrationRequired, SetupRequired) as exc:
        snap = ot_session.snapshot()
        snap["error"] = str(exc)
        snap["last_command"] = str(exc)
        return 400, snap
    except RobotError as exc:
        snap = ot_session.snapshot()
        snap["error"] = str(exc)
        snap["last_command"] = str(exc)
        return 502, snap
    return 404, {"error": "Not found"}


def _handle_plate_reader_command(body: bytes | None) -> tuple[int, dict]:
    if not body:
        return plate_reader_session.submit("")
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        snap = plate_reader_session.snapshot()
        snap["error"] = "Command body must be JSON."
        snap["last_command"] = snap["error"]
        return 400, snap
    if not isinstance(data, dict):
        snap = plate_reader_session.snapshot()
        snap["error"] = "Command body must be a JSON object."
        snap["last_command"] = snap["error"]
        return 400, snap
    return plate_reader_session.submit(str(data.get("command") or ""), data)


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def main() -> None:
    _load_carriage()
    _load_outlets()
    _load_power_timer()
    plate_reader_session.start()
    ot_session.start()
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    _flow_recorder.ensure_thread()
    _ensure_timer_thread()
    resolve_esp_host()
    httpd = DashboardServer((UI_HOST, UI_PORT), DashboardHandler)
    ui_url = f"http://127.0.0.1:{UI_PORT}" if UI_HOST in ("0.0.0.0", "") else f"http://{UI_HOST}:{UI_PORT}"
    _log(f"[ui] this computer -> {ui_url}")
    lan = _lan_urls(UI_PORT)
    if lan:
        _log("[ui] other laptops, same Wi-Fi (bookmark one):")
        for url in lan:
            _log(f"[ui]   {url}")
    else:
        _log("[ui] no LAN address found (is Wi-Fi on?)")
    _log(f"[ui] ESP API proxy -> {get_esp_base_url()}")
    _log(f"[ui] flow CSV     -> {RECORDINGS_DIR} (local; ESP streams live only)")
    _log(f"[ui] camera proxy  -> {_camera_candidates()[0]}{CAM_STREAM_PATH} (lazy)")
    if socket_is_configured():
        _log("[ui] smart socket: configured (outlets 1-4 + USB)")
    else:
        _log("[ui] smart socket: not configured — copy smart_socket/device.json.example to device.json")
    if os.environ.get("HTDA_BUNDLE") != "1":
        _log("[ui] also run: python Syringe_pump/main_run_ui.py")
        _log("[ui] or start both: python run_htda.py")
    if OPEN_BROWSER:
        threading.Timer(0.8, lambda: webbrowser.open(ui_url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        _log("[ui] shutdown")
    finally:
        _flow_recorder.shutdown()
        plate_reader_session.stop()
        ot_session.stop()
        httpd.server_close()


if __name__ == "__main__":
    main()
