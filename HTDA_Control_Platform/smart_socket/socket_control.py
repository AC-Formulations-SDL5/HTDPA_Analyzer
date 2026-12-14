#!/usr/bin/env python3
"""Local LAN on/off/status for the Teckin 4-outlet + USB strip.

Config: smart_socket/device.json  (copy from device.json.example; gitignored)

Outlet numbers match the brick: 1-4 along the strip, 5 = USB.

  python -m smart_socket.socket_control status
  python -m smart_socket.socket_control on 3
  python -m smart_socket.socket_control off 3
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

SOCKET_DIR = Path(__file__).resolve().parent
DEVICE_FILE = SOCKET_DIR / "device.json"
OUTLET_IDS = (1, 2, 3, 4, 5)
_lock = threading.Lock()


def _result(
    *,
    ok: bool,
    error: str | None = None,
    switches: dict | None = None,
    extra: dict | None = None,
) -> dict:
    payload = {
        "ok": ok,
        "error": error,
        "configured": error != "not configured",
        "switches": switches or {},
    }
    if extra:
        payload.update(extra)
    return payload


def _load_config() -> dict | None:
    if not DEVICE_FILE.is_file():
        return None
    try:
        data = json.loads(DEVICE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    dev_id = str(data.get("id") or "").strip()
    key = str(data.get("key") or "").strip()
    ip = str(data.get("ip") or "").strip()
    if not dev_id or not key or not ip or "x" * 8 in (dev_id + key):
        return None
    version = data.get("version", 3.3)
    try:
        version = float(version)
    except (TypeError, ValueError):
        version = 3.3
    return {"id": dev_id, "key": key, "ip": ip, "version": version}


def _dps_bool(dps: dict, outlet_id: int) -> bool | None:
    for key in (str(outlet_id), outlet_id):
        if key not in dps:
            continue
        val = dps[key]
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        if isinstance(val, str):
            return val.strip().lower() in ("true", "1", "on")
    return None


def _parse_switches(raw: dict | None) -> dict[int, bool | None]:
    if not isinstance(raw, dict):
        return {i: None for i in OUTLET_IDS}
    dps = raw.get("dps")
    if not isinstance(dps, dict):
        return {i: None for i in OUTLET_IDS}
    return {i: _dps_bool(dps, i) for i in OUTLET_IDS}


def _tuya_error(raw: dict | None) -> str | None:
    if not isinstance(raw, dict):
        return "no response from plug"
    err = raw.get("Error") or raw.get("Err")
    if err:
        return str(err)
    return None


def is_configured() -> bool:
    return _load_config() is not None


def _device():
    cfg = _load_config()
    if cfg is None:
        return None, _result(ok=False, error="not configured")
    try:
        import tinytuya
    except ImportError:
        return None, _result(ok=False, error="tinytuya not installed (pip install tinytuya)")
    d = tinytuya.OutletDevice(cfg["id"], cfg["ip"], cfg["key"], version=cfg["version"])
    d.set_socketTimeout(5)
    return d, None


def status() -> dict:
    with _lock:
        d, err = _device()
        if err:
            return err
        try:
            raw = d.status()
        except Exception as e:
            return _result(ok=False, error=str(e))
        switches = _parse_switches(raw)
        tuya_err = _tuya_error(raw)
        if tuya_err:
            return _result(ok=False, error=tuya_err, switches=switches)
        return _result(ok=True, switches=switches)


def set_switch(outlet_id: int, on: bool) -> dict:
    try:
        oid = int(outlet_id)
    except (TypeError, ValueError):
        return _result(ok=False, error="outlet id must be 1-5")
    if oid not in OUTLET_IDS:
        return _result(ok=False, error="outlet id must be 1-5")
    with _lock:
        d, err = _device()
        if err:
            return err
        try:
            raw = d.set_status(bool(on), oid)
            after = d.status()
        except Exception as e:
            return _result(ok=False, error=str(e), extra={"id": oid})
        switches = _parse_switches(after)
        tuya_err = _tuya_error(raw) or _tuya_error(after)
        want = bool(on)
        got = switches.get(oid)
        if tuya_err and got is not want:
            return _result(ok=False, error=tuya_err, switches=switches, extra={"id": oid})
        return _result(ok=True, switches=switches, extra={"id": oid, "on": got if got is not None else want})


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    cmd = (args[0] if args else "status").strip().lower()
    if cmd in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if cmd == "status":
        result = status()
    elif cmd in ("on", "off", "turn_on", "turn_off"):
        if len(args) < 2:
            print("usage: python -m smart_socket.socket_control on|off <1-5>", file=sys.stderr)
            return 2
        result = set_switch(args[1], cmd in ("on", "turn_on"))
    else:
        print(f"unknown command: {cmd}  (use status, on N, or off N)", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
