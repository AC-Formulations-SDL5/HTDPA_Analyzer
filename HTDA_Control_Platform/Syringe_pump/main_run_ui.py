"""
HTDA syringe-pump worker — RMSP V6 one-switch (RX home) motion.

Polls the ESP flow board for Run/Stop + settings, drives the Pololu Tic over
USB via ticcmd, and reports phase / cycle / idle / fault back to the UI.
Manual check / home / jog commands arrive via web_ui/data/pump_command.json.

Edit connection paths and Tic serial in pump_connection.py.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import queue
import socket
import sys
import threading
import time
from urllib.parse import urlencode, urlparse

try:
    from Syringe_pump.pump_connection import (
        GUI_RAMP_REV_S2,
        MAX_RPM,
        MAX_TRAVEL_MM,
        STEPS_PER_MM,
        TIC_SERIAL_NUMBER,
        resolve_esp_host_candidates,
    )
    from Syringe_pump.pump_tic_v6 import (
        PumpStopped,
        Tic,
        find_ticcmd,
        homed_pump,
        jog_pump,
        ramp_units,
        run_pump as run_pump_builtin,
        settings_namespace,
        switch_travel_limits,
        validate_motion,
        velocity_to_rpm,
    )
except ImportError:  # script launched inside Syringe_pump/
    from pump_connection import (  # type: ignore
        GUI_RAMP_REV_S2,
        MAX_RPM,
        MAX_TRAVEL_MM,
        STEPS_PER_MM,
        TIC_SERIAL_NUMBER,
        resolve_esp_host_candidates,
    )
    from pump_tic_v6 import (  # type: ignore
        PumpStopped,
        Tic,
        find_ticcmd,
        homed_pump,
        jog_pump,
        ramp_units,
        run_pump as run_pump_builtin,
        settings_namespace,
        switch_travel_limits,
        validate_motion,
        velocity_to_rpm,
    )

# ─── Timing / bridge ───────────────────────────────────────
IDLE_POLL_S = 1.0
ESP_POLL_S = 0.2
ESP_TIMEOUT_S = 1.5
# One Wi‑Fi/mDNS blip must not abort a planned run. ~3 failed polls at 1.5 s
# timeout ≈ a few seconds of silence before we latch STOPPING.
ESP_OFFLINE_STOP_AFTER = 3
ESP_IPV4_TTL_S = 300.0
POST_QUEUE_MAX = 32
# Never let async POSTs starve /api/pump polls (Stop depends on seeing STOPPING).
POST_DRAIN_MAX = 4
POST_DRAIN_BUDGET_S = 0.05
HEARTBEAT_S = 5.0
DWELL_CHUNK_S = 0.05
DWELL_MIN_S = 0.0
DWELL_MAX_S = 300.0
DWELL_DEFAULT_S = 1.5

ESP_HOST = resolve_esp_host_candidates()[0]

# Exposed for tests that previously patched ticcmd timeouts.
TICCMD_TIMEOUT_S = 2.0


def _ts():
    return time.strftime("%H:%M:%S")


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="replace")
            except Exception:
                pass


_configure_stdio()


def _log(msg):
    line = f"[{_ts()}] {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(line.encode(enc, errors="replace").decode(enc), flush=True)


# Compatibility shim used by test_pump_safety.py
def ticcmd(*args):
    """Run ticcmd with a bounded timeout (tests patch subprocess.check_output)."""
    import subprocess

    executable = find_ticcmd()
    try:
        return subprocess.check_output(
            [executable, *args],
            stderr=subprocess.STDOUT,
            timeout=TICCMD_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as e:
        _log(f"[tic] ticcmd {' '.join(str(a) for a in args)} timed out after {TICCMD_TIMEOUT_S:.1f}s")
        raise TimeoutError(f"ticcmd timed out: {' '.join(str(a) for a in args)}") from e


# ─── ESP host discovery ────────────────────────────────────
def _probe_host(base_url, timeout_s=ESP_TIMEOUT_S):
    parsed = urlparse(base_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        if parsed.scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=timeout_s)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout_s)
        try:
            conn.request("GET", "/api/pump", headers={"Connection": "close"})
            resp = conn.getresponse()
            raw = resp.read().decode()
            if resp.status != 200:
                return False, f"HTTP {resp.status}"
            j = json.loads(raw)
            if not isinstance(j, dict) or "state" not in j:
                return False, "bad JSON (no state)"
            return True, j
        finally:
            conn.close()
    except Exception as e:
        return False, str(e)


def resolve_esp_host():
    candidates = resolve_esp_host_candidates()
    _log("[esp] discovering UI board (same site as http://HTDA-Flow.local) ...")
    _log(f"[esp] candidates: {', '.join(candidates)}")
    if os.environ.get("HTDA_ESP_HOST", "").strip():
        _log("[esp] HTDA_ESP_HOST env override is active")

    for url in candidates:
        _log(f"[esp] probing {url}/api/pump ...")
        ok, detail = _probe_host(url)
        if ok:
            _log(
                f"[esp] CONNECTED -> {url}  "
                f"(state={detail.get('state', '?')}  rpm={detail.get('rpm', '?')}  "
                f"dist={detail.get('distance_mm', '?')} mm)"
            )
            return url
        _log(f"[esp]   fail: {detail}")

    fallback = candidates[0]
    _log(
        f"[esp] WARNING: no host responded. Will keep retrying via {fallback}\n"
        f"         * Open http://HTDA-Flow.local (or the ESP Serial IP) in a browser\n"
        f"         * Confirm PC is on the same Wi-Fi as the flow board\n"
        f"         * Set the live IP:  set HTDA_ESP_HOST=http://192.168.x.x"
    )
    return fallback


# ─── ESP8266 background bridge ─────────────────────────────
class EspBridge:
    """
    Long-lived worker: keep-alive GET /api/pump into a local cache, and drain
    fire-and-forget POSTs. Motion code only calls snapshot() / enqueue_post().
    Use post_sync() for must-complete operations (e.g. /pump/idle).
    """

    def __init__(self, base_url, poll_s=ESP_POLL_S, timeout_s=ESP_TIMEOUT_S):
        parsed = urlparse(base_url)
        self.base_url = base_url.rstrip("/")
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self._use_https = parsed.scheme == "https"
        self._poll_s = poll_s
        self._timeout_s = timeout_s
        self._lock = threading.Lock()
        self._conn_lock = threading.Lock()
        self._state = {"state": "IDLE"}
        self._post_q = queue.Queue(maxsize=POST_QUEUE_MAX)
        self._conn = None
        self._stop = threading.Event()
        self._thread = None
        self._drop_logged = False
        self._fail_count = 0
        self._ok_count = 0
        self._online = False
        self._last_ok_mono = 0.0
        self._last_err = ""
        self._last_state = None
        self._run_inhibited = False
        self._inhibit_state = None
        self._idle_retry_cycles = None
        self._local_run_active = False
        self._connect_host = self._host
        self._ipv4_cached_at = 0.0

    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="EspBridge", daemon=True)
        self._thread.start()
        _log(f"[esp] bridge thread started -> {self.base_url}/api/pump  (poll={self._poll_s}s)")

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        with self._conn_lock:
            self._close_conn()
        _log("[esp] bridge stopped")

    def snapshot(self):
        with self._lock:
            return dict(self._state)

    def health(self):
        with self._lock:
            age = (time.monotonic() - self._last_ok_mono) if self._last_ok_mono else None
            return {
                "online": self._online,
                "base_url": self.base_url,
                "fail_count": self._fail_count,
                "ok_count": self._ok_count,
                "last_err": self._last_err,
                "last_ok_age_s": age,
                "state": self._state.get("state", "?"),
                "rpm": self._state.get("rpm"),
                "distance_mm": self._state.get("distance_mm"),
            }

    def enqueue_post(self, path, data=None):
        item = (path, data)
        try:
            self._post_q.put_nowait(item)
            self._drop_logged = False
        except queue.Full:
            try:
                self._post_q.get_nowait()
            except queue.Empty:
                pass
            try:
                self._post_q.put_nowait(item)
            except queue.Full:
                pass
            if not self._drop_logged:
                _log("[esp] POST queue full -- dropping oldest report(s)")
                self._drop_logged = True

    def post_sync(self, path, data=None):
        try:
            raw = self._request("POST", path, data)
            _log(f"[esp] POST {path} ok" + (f"  body={data}" if data else ""))
            return raw
        except Exception as e:
            _log(f"[esp] POST {path} FAILED: {e}")
            return None

    def mark_idle_locally(self, completed_cycles, retry_idle=False):
        with self._lock:
            self._run_inhibited = True
            self._inhibit_state = "IDLE"
            self._idle_retry_cycles = completed_cycles if retry_idle else None
            self._local_run_active = False
            self._state = dict(self._state)
            self._state["state"] = "IDLE"
            self._state["current_cycle"] = completed_cycles
            self._state["direction"] = "-"
            self._last_state = "IDLE"

    def _cached_ipv4(self) -> str | None:
        """Last-known IPv4 if we resolved the hostname at least once."""
        host = self._host
        if (
            self._connect_host
            and self._connect_host != host
            and not self._use_https
            and host
            and not host.replace(".", "").isdigit()
        ):
            return self._connect_host
        return None

    def _resolved_host(self) -> str:
        """IPv4 for the flow board, cached.

        Each new connection otherwise resolves HTDA-Flow.local, which can
        take seconds and is not covered by the socket timeout. An address
        literal is used as-is. On mDNS failure, keep the last-known IP so a
        transient getaddrinfo blip cannot force another .local connect.
        """
        host = self._host
        if self._use_https or not host or host.replace(".", "").isdigit():
            return host
        now = time.monotonic()
        cached = self._cached_ipv4()
        if cached and now - self._ipv4_cached_at < ESP_IPV4_TTL_S:
            return cached
        try:
            infos = socket.getaddrinfo(host, self._port, socket.AF_INET, socket.SOCK_STREAM)
        except OSError as exc:
            _log(f"[esp] resolve failed for {host}: {exc}")
            if cached:
                return cached
            return host
        if not infos:
            if cached:
                return cached
            return host
        ip = infos[0][4][0]
        if ip != self._connect_host:
            _log(f"[esp] {host} -> {ip}")
        self._connect_host = ip
        self._ipv4_cached_at = now
        return ip

    def _open_conn(self):
        self._close_conn()
        connect_host = self._host if self._use_https else self._resolved_host()
        if self._use_https:
            self._conn = http.client.HTTPSConnection(
                connect_host, self._port, timeout=self._timeout_s
            )
        else:
            self._conn = http.client.HTTPConnection(
                connect_host, self._port, timeout=self._timeout_s
            )

    def _close_conn(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def _request(self, method, path, data=None):
        body = None
        headers = {}
        if data is not None:
            body = urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Content-Length"] = str(len(body))
        headers["Connection"] = "keep-alive"

        with self._conn_lock:
            for attempt in range(2):
                try:
                    if self._conn is None:
                        self._open_conn()
                    self._conn.request(method, path, body=body, headers=headers)
                    resp = self._conn.getresponse()
                    raw = resp.read()
                    if resp.status >= 400:
                        # Real HTTP reply from a reachable host. Do not wipe the
                        # IPv4 cache or retry client errors (e.g. missing routes).
                        raise OSError(f"HTTP {resp.status}")
                    return raw.decode() if raw else ""
                except OSError as e:
                    self._close_conn()
                    if str(e).startswith("HTTP "):
                        raise
                    # Keep cached IPv4. Clearing it forced flaky .local re-resolve
                    # and aborted planned runs after a single timeout.
                    if attempt == 1:
                        raise
                except Exception:
                    self._close_conn()
                    if attempt == 1:
                        raise
        return None

    def _request_json(self, path):
        raw = self._request("GET", path)
        if raw is None or raw == "":
            return None
        return json.loads(raw)

    def _drain_posts(self):
        """Send a bounded batch of queued POSTs, then return so state can poll.

        Unbounded drains were blocking /api/pump while /pump/fault 404 storms
        filled the queue, so Stop (STOPPING) never reached the motion loop.
        """
        deadline = time.monotonic() + POST_DRAIN_BUDGET_S
        drained = 0
        while drained < POST_DRAIN_MAX and time.monotonic() < deadline:
            try:
                path, data = self._post_q.get_nowait()
            except queue.Empty:
                break
            drained += 1
            try:
                self._request("POST", path, data)
            except Exception as e:
                _log(f"[esp] POST {path} (async) FAILED: {e}")

    def _poll_once(self):
        try:
            j = self._request_json("/api/pump")
            if not isinstance(j, dict):
                raise OSError("empty /api/pump response")
            with self._lock:
                prev_state = self._last_state
                was_online = self._online
                remote_state = str(j.get("state") or "").upper()
                if remote_state == "IDLE":
                    if self._run_inhibited and self._local_run_active:
                        self._state = dict(j)
                        self._state["state"] = self._inhibit_state or "STOPPING"
                    else:
                        self._run_inhibited = False
                        self._inhibit_state = None
                        self._idle_retry_cycles = None
                        self._state = j
                elif self._run_inhibited:
                    # After a successful /pump/idle ACK we inhibit until remote IDLE
                    # so a stale in-flight RUNNING poll cannot restart motion. If the
                    # operator Starts or Stops again before that IDLE poll arrives,
                    # trust the new remote state — ESP only leaves IDLE via /pump/run
                    # or /pump/stop.
                    idle_ack_done = (
                        not self._local_run_active
                        and self._idle_retry_cycles is None
                        and self._inhibit_state == "IDLE"
                    )
                    if idle_ack_done and remote_state == "RUNNING":
                        self._run_inhibited = False
                        self._inhibit_state = None
                        self._state = j
                        self._local_run_active = True
                    elif idle_ack_done and remote_state == "STOPPING":
                        self._state = dict(j)
                    else:
                        self._state = dict(j)
                        self._state["state"] = self._inhibit_state or "IDLE"
                else:
                    self._state = j
                    if remote_state == "RUNNING":
                        self._local_run_active = True
                self._online = True
                self._last_ok_mono = time.monotonic()
                self._ok_count += 1
                self._fail_count = 0
                self._last_err = ""
                self._last_state = self._state.get("state")
                effective_state = self._state.get("state")
                retry_cycles = self._idle_retry_cycles

            if remote_state != "IDLE" and retry_cycles is not None:
                try:
                    self._request("POST", "/pump/idle", {"completed_cycles": str(retry_cycles)})
                    self._request("POST", "/pump/phase", {"direction": "-"})
                    with self._lock:
                        if self._idle_retry_cycles == retry_cycles:
                            self._idle_retry_cycles = None
                    _log("[esp] retried /pump/idle after stale RUNNING response")
                except Exception as e:
                    _log(f"[esp] /pump/idle retry failed: {e}")

            if not was_online:
                _log(
                    f"[esp] ONLINE  state={effective_state}  "
                    f"rpm={j.get('rpm')}  dist={j.get('distance_mm')} mm  "
                    f"cycles={j.get('current_cycle')}/{j.get('num_cycles')}  "
                    f"forever={j.get('run_forever')}"
                )
            elif prev_state != effective_state:
                _log(
                    f"[esp] state {prev_state} -> {effective_state}  "
                    f"(rpm={j.get('rpm')}, dist={j.get('distance_mm')} mm)"
                )
        except Exception as e:
            latched_stop = False
            with self._lock:
                was_online = self._online
                self._online = False
                self._fail_count += 1
                self._last_err = str(e)
                n = self._fail_count
                # Tolerate brief Wi‑Fi/mDNS blips; only latch Stop after consecutive fails.
                if (
                    self._state.get("state") in ("RUNNING", "STOPPING")
                    and n >= ESP_OFFLINE_STOP_AFTER
                ):
                    self._run_inhibited = True
                    self._inhibit_state = "STOPPING"
                    self._state = dict(self._state)
                    self._state["state"] = "STOPPING"
                    self._last_state = "STOPPING"
                    latched_stop = True
            if was_online or n == 1 or n % 15 == 0 or latched_stop:
                if latched_stop:
                    _log(
                        f"[esp] OFFLINE/err (#{n}): {e}  -- run inhibited until ESP responds"
                    )
                else:
                    _log(
                        f"[esp] OFFLINE/err (#{n}): {e}  "
                        f"-- waiting for ESP ({n}/{ESP_OFFLINE_STOP_AFTER} before stop)"
                    )

    def _run(self):
        while not self._stop.is_set():
            self._drain_posts()
            self._poll_once()
            self._stop.wait(self._poll_s)
        self._drain_posts()
        with self._conn_lock:
            self._close_conn()


_bridge = None
_stop_event = threading.Event()
_active_tic = None
_manual_busy = False
_jog_target_steps = 0
_jog_target_lock = threading.Lock()

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DATA_DIR = os.path.join(_REPO_ROOT, "web_ui", "data")
_LIVE_PATH = os.path.join(_DATA_DIR, "pump_live.json")
_COMMAND_PATH = os.path.join(_DATA_DIR, "pump_command.json")


def _get_bridge():
    if _bridge is None:
        raise RuntimeError("EspBridge not started")
    return _bridge


def get_pump_state():
    return _get_bridge().snapshot()


def _ensure_data_dir():
    try:
        os.makedirs(_DATA_DIR, exist_ok=True)
    except OSError:
        pass


def _store_local_live(**fields):
    """Write local telemetry for the dashboard (velocity / signed RPM / RX)."""
    _ensure_data_dir()
    payload = {"updated_at": time.time()}
    payload.update({k: v for k, v in fields.items() if v is not None})
    tmp = _LIVE_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp, _LIVE_PATH)
    except OSError as e:
        _log(f"[live] write failed: {e}")


def _read_command():
    try:
        with open(_COMMAND_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _clear_command():
    try:
        if os.path.isfile(_COMMAND_PATH):
            os.remove(_COMMAND_PATH)
    except OSError:
        pass


def _write_command_status(status, error=None, **extra):
    _ensure_data_dir()
    payload = {"status": status, "updated_at": time.time()}
    if error:
        payload["error"] = str(error)
    payload.update(extra)
    tmp = _COMMAND_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp, _COMMAND_PATH)
    except OSError as e:
        _log(f"[cmd] status write failed: {e}")


def _set_jog_target_mm(mm: float):
    steps = max(0, round(float(mm) * STEPS_PER_MM))
    with _jog_target_lock:
        global _jog_target_steps
        _jog_target_steps = steps


def _get_jog_target_steps():
    with _jog_target_lock:
        return _jog_target_steps


def _report_cycle(n, fs=None, duty_pct=None, cycle_time_s=None):
    data = {"current_cycle": str(n)}
    if fs is not None:
        data["fs"] = str(round(fs, 3))
    if duty_pct is not None:
        data["duty_pct"] = str(round(duty_pct, 2))
    if cycle_time_s is not None:
        data["cycle_time_s"] = str(round(cycle_time_s, 3))
    _get_bridge().enqueue_post("/pump/cycle", data)
    _log(f"[esp] queued /pump/cycle  n={n}  fs={fs}  duty={duty_pct}")


def _report_phase(direction):
    _get_bridge().enqueue_post("/pump/phase", {"direction": direction})
    _log(f"[esp] queued /pump/phase  direction={direction}")


def _report_fault(**fields):
    data = {k: str(v) for k, v in fields.items() if v is not None}
    if not data:
        return
    _get_bridge().enqueue_post("/pump/fault", data)


def _clear_fault():
    _report_fault(clear="1", last_error="", setup_ok="1")


def _publish_reading(kind, value):
    if kind == "phase":
        phase = str(value)
        if "far end" in phase.lower() or phase.startswith("Move to"):
            _report_phase("UP")
        elif (
            "RX" in phase
            or "TX" in phase
            or "Homing" in phase
            or "Approach" in phase
            or "Cruise" in phase
            or "Live movement" in phase
        ):
            _report_phase("DOWN")
        _log(f"[tic] {phase}")
    elif kind == "reading" and isinstance(value, tuple) and len(value) >= 3:
        steps, velocity, rx_active = value[0], value[1], value[2]
        position_mm = steps / STEPS_PER_MM
        motor_rpm = velocity_to_rpm(velocity)
        # Live position/RPM stay on the PC (pump_live.json). Do not POST every
        # poll tick to /pump/fault — missing firmware routes 404, flood the
        # ESP queue, and starve Stop state polls.
        _store_local_live(
            position_mm=round(position_mm, 3),
            velocity_steps_s=int(velocity),
            motor_rpm_signed=round(motor_rpm, 3),
            rx_active=bool(rx_active),
            tx_active=bool(rx_active),  # deprecated alias
        )
    elif kind == "jog_ready":
        _store_local_live(jog_ready=True, jog_max_steps=int(value))
        _log(f"[jog] ready  max_steps={value}")
    elif kind == "cycle_start":
        _log(f"[pump] === Cycle {value} ===")
    elif kind == "stop_error":
        _log(f"[tic] {value}")
        _report_fault(last_error=str(value), setup_ok="0")


def _report_idle(completed):
    _log(f"[pump] reporting IDLE to UI (completed_cycles={completed}) ...")
    b = _get_bridge()
    idle_ack = b.post_sync("/pump/idle", {"completed_cycles": str(completed)}) is not None
    b.post_sync("/pump/phase", {"direction": "-"})
    b.mark_idle_locally(completed, retry_idle=not idle_ack)
    if not idle_ack:
        _log("[pump] ESP did not acknowledge IDLE; run remains inhibited until IDLE is confirmed")
    _log("[pump] UI should show Idle again")


def _stop_requested():
    return get_pump_state().get("state") == "STOPPING" or _stop_event.is_set()


def _clamp_dwell_s(value, default=DWELL_DEFAULT_S):
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = default
    return max(DWELL_MIN_S, min(DWELL_MAX_S, v))


def _read_dwells_from_cache(settings_fallback=None):
    s = get_pump_state()
    fb = settings_fallback or {}
    bottom = s.get("sleep_bottom_s", fb.get("sleep_bottom_s", DWELL_DEFAULT_S))
    top = s.get("sleep_top_s", fb.get("sleep_top_s", DWELL_DEFAULT_S))
    return _clamp_dwell_s(bottom), _clamp_dwell_s(top)


def _dwell(seconds, label, tic=None):
    seconds = _clamp_dwell_s(seconds, default=0.0)
    if seconds <= 0:
        return True
    _log(f"[dwell] {label} {seconds:.2f} s ...")
    deadline = time.monotonic() + seconds
    # Stay well inside a 1 s Tic command timeout so the coils stay energized.
    next_kick = time.monotonic()
    while time.monotonic() < deadline:
        if _stop_requested():
            _stop_event.set()
            _log(f"[dwell] {label} aborted (Stop)")
            return False
        if tic is not None and time.monotonic() >= next_kick:
            tic.check_stop()
            tic.run("--reset-command-timeout")
            next_kick = time.monotonic() + 0.25
        time.sleep(min(DWELL_CHUNK_S, max(0.0, deadline - time.monotonic())))
    _log(f"[dwell] {label} done")
    return True


def _normalize_start_at(value):
    s = str(value or "").strip().lower()
    if s in ("bottom", "down", "limit", "home", "tx", "rx"):
        return "bottom"
    return "raised"


def _fetch_start_at(settings=None):
    for src in (settings or {}, get_pump_state()):
        if _normalize_start_at(src.get("start_at")) == "bottom":
            return "bottom"
    return "raised"


def _set_start_at(value):
    value = _normalize_start_at(value)
    try:
        _get_bridge().enqueue_post("/pump/settings", {"start_at": value})
    except Exception:
        pass


def _stored_cruise_only() -> bool:
    """Only-cruising flag saved by the dashboard.

    The flow board may ignore a field it does not know, so the motor program
    also reads the same carriage file the dashboard writes before Start.
    """
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "web_ui",
        "data",
        "carriage.json",
    )
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return False
    if not isinstance(data, dict) or "cruise_only" not in data:
        return False
    return _boolish(data.get("cruise_only"), False)


def _boolish(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _float_setting(src, key, default):
    try:
        return float(src.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def _args_from_settings(settings) -> object:
    s = dict(settings or {})
    live = get_pump_state()
    for key in (
        "rpm",
        "distance_mm",
        "approach_rpm",
        "slow_zone_mm",
        "startup_search_mm",
        "home_overrun_mm",
        "acceleration",
        "deceleration",
        "use_tic_ramps",
        "cruise_only",
    ):
        if key in live and live.get(key) is not None:
            s[key] = live[key]

    cruise = _float_setting(s, "rpm", 30.0)
    approach = _float_setting(s, "approach_rpm", min(5.0, cruise))
    stroke = _float_setting(s, "distance_mm", 37.0)
    use_tic_ramps = _boolish(s.get("use_tic_ramps"), False)
    if "cruise_only" in s and s.get("cruise_only") is not None:
        cruise_only = _boolish(s.get("cruise_only"), False)
    else:
        cruise_only = _stored_cruise_only()
    accel = _float_setting(s, "acceleration", GUI_RAMP_REV_S2)
    decel = _float_setting(s, "deceleration", GUI_RAMP_REV_S2)

    run_forever = _boolish(s.get("run_forever"), False)
    try:
        cycles = 0 if run_forever else max(1, int(s.get("num_cycles", 1)))
    except (TypeError, ValueError):
        cycles = 1

    args = settings_namespace(
        stroke_mm=stroke,
        rpm=cruise,
        approach_rpm=approach,
        slow_zone_mm=_float_setting(s, "slow_zone_mm", 5.0),
        startup_search_mm=_float_setting(s, "startup_search_mm", 5.0),
        home_overrun_mm=_float_setting(s, "home_overrun_mm", 0.25),
        acceleration=accel,
        deceleration=decel,
        use_tic_ramps=use_tic_ramps,
        cruise_only=cruise_only,
        cycles=cycles,
        ramps=None if use_tic_ramps else (ramp_units(accel), ramp_units(decel)),
    )
    validate_motion(args)
    if not (0 < args.stroke_mm <= MAX_TRAVEL_MM):
        raise ValueError(f"Stroke must be between one microstep and {MAX_TRAVEL_MM:g} mm.")
    if args.rpm > MAX_RPM:
        raise ValueError(f"Cruise RPM must be at most {MAX_RPM:g}.")
    return args


def _make_tic() -> Tic:
    serial = (TIC_SERIAL_NUMBER or "").strip() or None
    tic = Tic(
        find_ticcmd(),
        serial=serial,
        stop_event=_stop_event,
        on_update=_publish_reading,
    )
    return tic


def _safe_halt(tic: Tic | None, fatal: bool = False):
    if tic is None:
        return
    try:
        tic.run("--halt-and-hold", "--enter-safe-start")
    except Exception as e:
        _log(f"[tic] halt/safe-start failed: {e}")
        _report_fault(last_error=f"Could not confirm Tic stop: {e}", setup_ok="0")
    if fatal:
        try:
            tic.deenergize()
        except Exception as e:
            _log(f"[tic] de-energize after fault failed: {e}")


def run_pump(settings):
    """
    Execute V6 one-switch cycles while the ESP reports RUNNING.

    Cycle: RX home → bottom dwell → far-end stroke → top dwell → return to RX → cycle report.
    Stop is immediate (halt + safe-start), matching the V6 desktop controller.
    """
    global _active_tic

    _stop_event.clear()
    completed = 0
    sleep_bottom_s, sleep_top_s = _read_dwells_from_cache(settings)
    fatal = False
    fault_message = ""

    try:
        args = _args_from_settings(settings)
    except (ValueError, TypeError) as e:
        fault_message = f"Invalid pump settings: {e}"
        _log(f"[pump] {fault_message}")
        _report_fault(last_error=fault_message, setup_ok="0")
        _report_idle(0)
        return

    run_forever = args.cycles == 0
    cycle_label = "inf" if run_forever else str(args.cycles)
    _log(
        f"[pump] RUN detected from UI  "
        f"cruise={args.rpm} RPM  approach={args.approach_rpm} RPM  "
        f"{'cruise-only  ' if args.cruise_only else ''}"
        f"stroke={args.stroke_mm} mm  "
        f"dwell_home={sleep_bottom_s}s  dwell_far={sleep_top_s}s  "
        f"cycles={cycle_label}"
    )

    tic = None
    try:
        tic = _make_tic()
        _active_tic = tic
        tic.check_setup(use_tic_ramps=args.use_tic_ramps, ramps=args.ramps)
        _report_fault(setup_ok="1", clear="1", last_error="")
        _log("[tic] check_setup OK (RX home, active-low, bounded search)")

        already_home = _fetch_start_at(settings) == "bottom"
        if already_home:
            _log("[pump] carriage marked AT RX HOME -- homed_pump will zero if RX is active")
        else:
            _log("[pump] carriage marked AWAY FROM HOME -- one cruise-speed move to RX")

        with homed_pump(tic, args):
            # Initial home/zero is done. Each cycle: dwell → far end → return to RX.
            while True:
                if _stop_requested():
                    _log("[pump] Stop requested -- before next cycle")
                    break

                args = _args_from_settings(settings)
                stroke, allowance = switch_travel_limits(args)
                # The slow zone (default 5 mm) is where the RX switch may close.
                slow_zone = math.ceil(args.slow_zone_mm * STEPS_PER_MM)
                leg_rpm = args.rpm if args.cruise_only else args.approach_rpm
                sleep_bottom_s, sleep_top_s = _read_dwells_from_cache(settings)

                t_cycle_start = time.time()
                if _stop_requested():
                    break
                if not _dwell(sleep_bottom_s, "home (RX)", tic):
                    break
                if _stop_requested():
                    break

                _log(f"[pump] FAR stroke -> {args.stroke_mm} mm ({stroke} uSteps)")
                _report_phase("UP")
                t_up_start = time.time()
                outward_end = tic.move_leg(
                    0,
                    stroke,
                    leg_rpm,
                    cruise_rpm=args.rpm,
                    slow_zone=slow_zone,
                )
                t_up_end = time.time()
                _set_start_at("raised")

                if _stop_requested():
                    break
                # Top dwell belongs at the far end. It used to run after the
                # return leg, which stacked it on the home dwell at RX.
                if not _dwell(sleep_top_s, "far end", tic):
                    break
                if _stop_requested():
                    break

                _report_phase("DOWN")
                tic.move_leg(
                    outward_end,
                    -allowance,
                    leg_rpm,
                    cruise_rpm=args.rpm,
                    slow_zone=slow_zone,
                    allowance=allowance,
                )
                t_home_end = time.time()
                _set_start_at("bottom")

                completed += 1
                cycle_time_s = t_home_end - t_cycle_start
                up_motion_s = t_up_end - t_up_start
                fs = 60.0 / cycle_time_s if cycle_time_s > 0 else 0.0
                duty_pct = 100.0 * up_motion_s / cycle_time_s if cycle_time_s > 0 else 0.0
                _log(
                    f"[pump] cycle {completed} complete  "
                    f"time={cycle_time_s:.2f}s  fs={fs:.2f}/min  duty={duty_pct:.0f}%"
                )
                _report_cycle(completed, fs=fs, duty_pct=duty_pct, cycle_time_s=cycle_time_s)

                if _stop_requested():
                    _log("[pump] Stop requested -- after cycle")
                    break
                if not run_forever and completed >= args.cycles:
                    _log(f"[pump] finished all {args.cycles} cycle(s)")
                    break

    except PumpStopped:
        _log("[pump] Stop request handled (halt + safe start)")
    except KeyboardInterrupt:
        _log("[pump] KeyboardInterrupt -- halting")
        _stop_event.set()
    except Exception as e:
        fatal = True
        fault_message = str(e)
        _log(f"[pump] aborted -- {e}")
        _report_fault(last_error=fault_message, setup_ok="0")
    finally:
        _safe_halt(tic, fatal=fatal)
        if not fault_message and not fatal:
            _clear_fault()
        _active_tic = None
        _stop_event.clear()
        _store_local_live(jog_ready=False)
        _report_idle(completed)
        _log(f"[pump] STOPPED after {completed} cycle(s)")


def _run_manual_check(settings=None):
    global _active_tic, _manual_busy
    _manual_busy = True
    _stop_event.clear()
    tic = None
    try:
        args = _args_from_settings(settings or get_pump_state())
        tic = _make_tic()
        _active_tic = tic
        tic.check_setup(use_tic_ramps=args.use_tic_ramps, ramps=args.ramps)
        status = tic.status("--reset-command-timeout")
        rx = Tic.rx_active(status)
        _store_local_live(
            position_mm=round(int(status["Current position"]) / STEPS_PER_MM, 3),
            velocity_steps_s=int(status["Current velocity"]),
            motor_rpm_signed=0.0,
            rx_active=rx,
            tx_active=rx,
        )
        _report_fault(
            setup_ok="1",
            clear="1",
            last_error="",
            position_mm=f"{int(status['Current position']) / STEPS_PER_MM:.3f}",
            tx_active="1" if rx else "0",
        )
        _write_command_status(
            "done",
            action="check",
            rx_active=rx,
            message="Controller check complete. RX home is active-low.",
        )
        _log(f"[cmd] check OK  RX={'Active' if rx else 'Inactive'}")
    except Exception as e:
        _report_fault(last_error=str(e), setup_ok="0")
        _write_command_status("error", action="check", error=str(e))
        _log(f"[cmd] check failed: {e}")
    finally:
        _safe_halt(tic)
        _active_tic = None
        _stop_event.clear()
        _manual_busy = False


def _run_manual_home(settings=None):
    global _active_tic, _manual_busy
    _manual_busy = True
    _stop_event.clear()
    tic = None
    try:
        args = _args_from_settings(settings or get_pump_state())
        args.cycles = 1
        tic = _make_tic()
        _active_tic = tic
        tic.check_setup(use_tic_ramps=args.use_tic_ramps, ramps=args.ramps)
        _report_fault(setup_ok="1", clear="1", last_error="")
        run_pump_builtin(tic, args, home_only=True)
        _set_start_at("bottom")
        _write_command_status("done", action="home", message="Home set at RX.")
        _log("[cmd] home complete")
    except PumpStopped:
        _write_command_status("done", action="home", message="Home stopped.")
        _log("[cmd] home stopped")
    except Exception as e:
        _report_fault(last_error=str(e), setup_ok="0")
        _write_command_status("error", action="home", error=str(e))
        _log(f"[cmd] home failed: {e}")
    finally:
        _safe_halt(tic)
        _active_tic = None
        _stop_event.clear()
        _manual_busy = False


def _run_manual_jog(settings=None, target_mm=0.0):
    global _active_tic, _manual_busy
    _manual_busy = True
    _stop_event.clear()
    _set_jog_target_mm(target_mm)
    tic = None
    try:
        args = _args_from_settings(settings or get_pump_state())
        # Jog uses approach / push-pull speed for live movement.
        if args.cruise_only:
            args.approach_rpm = args.rpm
        tic = _make_tic()
        _active_tic = tic
        tic.check_setup(use_tic_ramps=args.use_tic_ramps, ramps=args.ramps)
        _report_fault(setup_ok="1", clear="1", last_error="")
        _write_command_status("running", action="jog")
        jog_pump(tic, args, _get_jog_target_steps)
        _write_command_status("done", action="jog", message="Live movement ended.")
    except PumpStopped:
        _write_command_status("done", action="jog", message="Live movement stopped.")
        _log("[cmd] jog stopped")
    except Exception as e:
        _report_fault(last_error=str(e), setup_ok="0")
        _write_command_status("error", action="jog", error=str(e))
        _log(f"[cmd] jog failed: {e}")
    finally:
        _safe_halt(tic)
        _active_tic = None
        _stop_event.clear()
        _store_local_live(jog_ready=False)
        _manual_busy = False


def _poll_local_command():
    """Handle dashboard check/home/jog while ESP is IDLE."""
    global _manual_busy
    if _manual_busy:
        cmd = _read_command()
        if isinstance(cmd, dict) and str(cmd.get("action") or "").lower() == "jog":
            if str(cmd.get("status") or "").lower() == "stop":
                _stop_event.set()
                return
            if "target_mm" in cmd:
                try:
                    _set_jog_target_mm(float(cmd["target_mm"]))
                except (TypeError, ValueError):
                    pass
        return

    cmd = _read_command()
    if not isinstance(cmd, dict):
        return
    action = str(cmd.get("action") or "").strip().lower()
    status = str(cmd.get("status") or "").strip().lower()
    if action not in ("check", "home", "jog"):
        return
    if status in ("done", "error", "running"):
        return
    if get_pump_state().get("state") not in (None, "IDLE"):
        _write_command_status(
            "error",
            action=action,
            error="Stop the experiment run before using manual pump controls.",
        )
        return

    settings = get_pump_state()
    _manual_busy = True
    if action == "check":
        _write_command_status("running", action="check")
        threading.Thread(
            target=_run_manual_check, args=(settings,), name="PumpCheck", daemon=True
        ).start()
    elif action == "home":
        _write_command_status("running", action="home")
        threading.Thread(
            target=_run_manual_home, args=(settings,), name="PumpHome", daemon=True
        ).start()
    elif action == "jog":
        target = cmd.get("target_mm", 0.0)
        try:
            target_f = float(target)
        except (TypeError, ValueError):
            target_f = 0.0
        _write_command_status("running", action="jog", target_mm=target_f)
        threading.Thread(
            target=_run_manual_jog,
            kwargs={"settings": settings, "target_mm": target_f},
            name="PumpJog",
            daemon=True,
        ).start()
    else:
        _manual_busy = False


def _watch_stop_while_running():
    """Latch local stop_event as soon as ESP reports STOPPING."""
    if get_pump_state().get("state") == "STOPPING":
        _stop_event.set()


def _heartbeat(h):
    age = h.get("last_ok_age_s")
    age_s = f"{age:.1f}s ago" if age is not None else "never"
    if h["online"]:
        _log(
            f"[idle] waiting for Run  ESP=online ({age_s})  "
            f"state={h['state']}  rpm={h.get('rpm')}  dist={h.get('distance_mm')}  "
            f"via {h['base_url']}"
        )
    else:
        err = h.get("last_err") or "no response yet"
        _log(
            f"[idle] waiting for Run  ESP=OFFLINE  fails={h['fail_count']}  "
            f"last_err={err}  via {h['base_url']}"
        )
        if h["fail_count"] and h["fail_count"] % 3 == 0:
            _log(
                "[idle] tip: browser -> http://HTDA-Flow.local/api/pump should show JSON; "
                "if only IP works, run:  set HTDA_ESP_HOST=http://<esp-ip>"
            )


def main():
    global _bridge, ESP_HOST

    _log("[pump] RMSP V6 one-switch syringe controller starting")
    _log(f"[pump] Python {sys.version.split()[0]}  cwd={os.getcwd()}")
    serial_label = repr(TIC_SERIAL_NUMBER) if TIC_SERIAL_NUMBER else "(auto)"
    _log(
        f"[pump] connection: TIC_SERIAL={serial_label}  "
        f"max_travel={MAX_TRAVEL_MM} mm  max_rpm={MAX_RPM}"
    )
    _ensure_data_dir()

    resolved = resolve_esp_host()
    ESP_HOST = resolved

    _bridge = EspBridge(ESP_HOST)
    _bridge.start()
    _log(f"[pump] Controller ready. Press Run on the flow UI -> {ESP_HOST}")
    _log("[pump] Motor moves when ESP reports RUNNING, or via local check/home/jog commands.")

    try:
        tic = _make_tic()
        status = tic.status("--reset-command-timeout")
        _log(
            f"[tic] startup status  pos={status.get('Current position')}  "
            f"RX={'Active' if Tic.rx_active(status) else 'Inactive'}  "
            f"energized={status.get('Energized')}  VIN={status.get('VIN voltage')}"
        )
    except Exception as e:
        _log(f"[tic] WARNING: status failed (is ticcmd / USB Tic connected?): {e}")
        _log("[tic] controller will still wait for Run; moves will error until Tic is ready")

    last_hb = 0.0
    try:
        while True:
            state_data = get_pump_state()
            st = state_data.get("state")
            now = time.monotonic()
            if now - last_hb >= HEARTBEAT_S:
                _heartbeat(_bridge.health())
                last_hb = now

            _poll_local_command()

            if st == "STOPPING" and not _manual_busy:
                # Stop arrived while no stroke was running, so nothing else
                # will post IDLE and the page stays on Stopping.
                _log("[pump] Stop while idle -- reporting IDLE")
                _report_idle(int(state_data.get("current_cycle") or 0))
            elif st == "RUNNING" and not _manual_busy:
                _log("[pump] >>> UI Run received -- starting V6 motion loop <<<")
                stop_flag = {"run": True}

                def _stop_watcher():
                    while stop_flag["run"]:
                        _watch_stop_while_running()
                        time.sleep(0.05)

                watcher = threading.Thread(target=_stop_watcher, name="StopWatch", daemon=True)
                watcher.start()
                try:
                    run_pump(state_data)
                finally:
                    stop_flag["run"] = False
                    watcher.join(timeout=1.0)
                last_hb = 0.0
            time.sleep(IDLE_POLL_S if not _manual_busy else 0.05)
    except KeyboardInterrupt:
        _log("[pump] KeyboardInterrupt -- shutting down")
        _stop_event.set()
        _safe_halt(_active_tic)
    finally:
        _bridge.stop()
        _log("[pump] exit")


if __name__ == "__main__":
    main()
