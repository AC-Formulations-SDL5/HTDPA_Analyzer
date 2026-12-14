"""OT-2 connection, setup confirm, and run control for the HTDA dashboard."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from ot_compile import compile_protocol, compile_setup_protocol, compile_test_protocol, test_catalog
from ot_planner import PlanError, plan_run
from ot_robot import (
    LIVE_RUN_STATUSES,
    TERMINAL_RUN_STATUSES,
    CalibrationRequired,
    NotConnected,
    RobotClient,
    RobotError,
    SetupRequired,
    procedure_index,
    robot_base_url,
)

UI_DIR = Path(__file__).resolve().parent
DATA_DIR = UI_DIR / "data"
SETTINGS_PATH = DATA_DIR / "otentrons.json"
CURRENT_PATH = DATA_DIR / "ot_current.json"
RUNS_DIR = DATA_DIR / "ot_runs"

LIVE_POLL_S = 0.5
IDLE_POLL_S = 2.0
# Upload + robot-side analysis can take minutes; run it off the HTTP request so the
# dashboard stays responsive. Tests switch this off to exercise the launch inline.
LAUNCH_IN_BACKGROUND = True

_state_lock = threading.Lock()
_robot_lock = threading.RLock()
_poll_stop = threading.Event()
_poll_thread: threading.Thread | None = None

CURRENT = {"run_id": None, "base_url": None, "last_command": "—", "procedure": None, "test_id": None}
COMMAND_CACHE = {"run_id": None, "commands": []}
SNAPSHOT = None
# A protocol that is uploading/being analysed and has no robot run yet.
LAUNCH = None
LAST_LAUNCH_ERROR = None


class LaunchCancelled(RobotError):
    pass


def default_settings():
    return {
        "robot_host": "",
        "labware_calibrated": False,
        "robot_connected": False,
        "setup_confirmed": False,
        "confirmed_deck_key": "",
        "last_plan": None,
    }


def _atomic_write(path: Path, text: str):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(text)
    os.replace(tmp_path, path)


def load_settings():
    out = default_settings()
    if not SETTINGS_PATH.is_file():
        return out
    try:
        data = json.loads(SETTINGS_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return out
    if not isinstance(data, dict):
        return out
    out.update(data)
    out["labware_calibrated"] = bool(out.get("labware_calibrated"))
    out["robot_connected"] = bool(out.get("robot_connected"))
    out["setup_confirmed"] = bool(out.get("setup_confirmed"))
    out["robot_host"] = (out.get("robot_host") or "").strip()
    out["confirmed_deck_key"] = out.get("confirmed_deck_key") or ""
    if out.get("last_plan") is not None and not isinstance(out.get("last_plan"), dict):
        out["last_plan"] = None
    return out


def save_settings(patch):
    existing = load_settings()
    stored = {
        "robot_host": (patch["robot_host"] if "robot_host" in patch else existing.get("robot_host") or "").strip(),
        "labware_calibrated": bool(
            patch["labware_calibrated"] if "labware_calibrated" in patch else existing.get("labware_calibrated")
        ),
        "robot_connected": bool(
            patch["robot_connected"] if "robot_connected" in patch else existing.get("robot_connected")
        ),
        "setup_confirmed": bool(
            patch["setup_confirmed"] if "setup_confirmed" in patch else existing.get("setup_confirmed")
        ),
        "confirmed_deck_key": (
            patch["confirmed_deck_key"] if "confirmed_deck_key" in patch else existing.get("confirmed_deck_key") or ""
        ),
        "last_plan": patch["last_plan"] if "last_plan" in patch else existing.get("last_plan"),
    }
    _atomic_write(SETTINGS_PATH, json.dumps(stored, indent=2))
    return stored


def default_current():
    return {"run_id": None, "base_url": None, "last_command": "—", "procedure": None, "test_id": None}


def save_current():
    payload = {
        "run_id": CURRENT.get("run_id"),
        "base_url": CURRENT.get("base_url"),
        "last_command": CURRENT.get("last_command") or "—",
        "procedure": CURRENT.get("procedure"),
        "test_id": CURRENT.get("test_id"),
    }
    _atomic_write(CURRENT_PATH, json.dumps(payload, indent=2))
    return payload


def load_current():
    out = default_current()
    if not CURRENT_PATH.is_file():
        CURRENT.update(out)
        return dict(CURRENT)
    try:
        data = json.loads(CURRENT_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        CURRENT.update(out)
        return dict(CURRENT)
    if not isinstance(data, dict):
        CURRENT.update(out)
        return dict(CURRENT)
    CURRENT["run_id"] = data.get("run_id")
    CURRENT["base_url"] = data.get("base_url")
    CURRENT["last_command"] = data.get("last_command") or "—"
    procedure = data.get("procedure")
    CURRENT["procedure"] = procedure if isinstance(procedure, list) else None
    CURRENT["test_id"] = data.get("test_id")
    return dict(CURRENT)


def reset_live_cache():
    global SNAPSHOT
    with _state_lock:
        COMMAND_CACHE["run_id"] = None
        COMMAND_CACHE["commands"] = []
        SNAPSHOT = None


def _cached_commands(run_id):
    with _state_lock:
        if COMMAND_CACHE.get("run_id") != run_id:
            return []
        return list(COMMAND_CACHE.get("commands") or [])


def _store_snapshot(summary):
    global SNAPSHOT
    with _state_lock:
        SNAPSHOT = summary
        if summary is not None and summary.get("commands") is not None:
            COMMAND_CACHE["run_id"] = summary.get("run_id")
            COMMAND_CACHE["commands"] = list(summary.get("commands") or [])


def _copy_snapshot(run_id):
    with _state_lock:
        summary = SNAPSHOT
        if not summary or summary.get("run_id") != run_id:
            return None
        return dict(summary)


def public_live_view(summary):
    procedure = CURRENT.get("procedure") or []
    out = {
        key: value
        for key, value in summary.items()
        if key not in ("commands", "issued_comments")
    }
    out["procedure"] = procedure
    out["procedure_index"] = procedure_index(procedure, summary)
    out["test_id"] = CURRENT.get("test_id")
    return out


def idle_live_state():
    return {
        "active": False,
        "status": None,
        "run_id": None,
        "step_comment": None,
        "procedure": None,
        "procedure_index": 0,
        "commands_done": 0,
        "commands_total": 0,
    }


def _launch_view():
    with _state_lock:
        launch = LAUNCH
        if launch is None:
            return None
        return {
            "active": True,
            "status": launch["status"],
            "run_id": None,
            "step_comment": launch["message"],
            "procedure": launch["procedure"],
            # No step is under way until the robot actually starts the run.
            "procedure_index": -1,
            "commands_done": 0,
            "commands_total": 0,
            "test_id": launch["test_id"],
        }


def current_status():
    settings = load_settings()
    if not settings.get("robot_connected"):
        return {"active": False}
    launching = _launch_view()
    if launching is not None:
        return launching
    with _state_lock:
        cached = dict(SNAPSHOT) if SNAPSHOT else None
    if not CURRENT.get("run_id") or not CURRENT.get("base_url"):
        if cached is not None:
            return public_live_view(cached)
        return idle_live_state()
    if cached is None or cached.get("run_id") != CURRENT["run_id"]:
        waiting = idle_live_state()
        waiting["active"] = True
        waiting["run_id"] = CURRENT["run_id"]
        waiting["status"] = "running"
        waiting["procedure"] = CURRENT.get("procedure") or []
        waiting["test_id"] = CURRENT.get("test_id")
        return waiting
    return public_live_view(cached)


def _refresh_live_snapshot():
    settings = load_settings()
    if not settings.get("robot_connected"):
        return None
    run_id = CURRENT.get("run_id")
    base = CURRENT.get("base_url")
    if not run_id or not base:
        return None
    client = RobotClient(base, timeout=2)
    try:
        summary = client.run_status(run_id, commands=_cached_commands(run_id))
    except RobotError as exc:
        previous = _copy_snapshot(run_id)
        if previous:
            # Sticky last-known state (MEF-style); keep active so Stop still works.
            previous["error"] = str(exc)
            _store_snapshot(previous)
            return previous
        failed = {
            "active": True,
            "run_id": run_id,
            "error": str(exc),
            "status": "error",
            "issued_comments": [],
            "commands": [],
            "step_comment": None,
            "procedure": CURRENT.get("procedure") or [],
            "test_id": CURRENT.get("test_id"),
        }
        _store_snapshot(failed)
        return failed
    summary.pop("error", None)
    if summary.get("status") in TERMINAL_RUN_STATUSES:
        summary["active"] = False
        _clear_local_run()
    _store_snapshot(summary)
    return summary


def refresh_live_snapshot():
    if not _robot_lock.acquire(blocking=False):
        return None
    try:
        return _refresh_live_snapshot()
    finally:
        _robot_lock.release()


def _poll_delay():
    with _state_lock:
        summary = SNAPSHOT
    status = (summary or {}).get("status")
    if status in LIVE_RUN_STATUSES:
        return LIVE_POLL_S
    return IDLE_POLL_S


def _poll_loop():
    while not _poll_stop.is_set():
        try:
            refresh_live_snapshot()
        except Exception:
            pass
        if _poll_stop.wait(_poll_delay()):
            break


def start():
    load_current()
    global _poll_thread
    if _poll_thread is not None and _poll_thread.is_alive():
        return
    _poll_stop.clear()
    _poll_thread = threading.Thread(target=_poll_loop, name="ot-poller", daemon=True)
    _poll_thread.start()


def stop():
    _poll_stop.set()


def robot_status():
    settings = load_settings()
    connected = bool(settings.get("robot_connected"))
    live = current_status()
    last_plan = settings.get("last_plan") if isinstance(settings.get("last_plan"), dict) else None
    plan_ok = bool(last_plan and last_plan.get("ok"))
    live_active = bool(live.get("active"))
    setup_confirmed = bool(settings.get("setup_confirmed"))
    if setup_confirmed and last_plan and last_plan.get("deck_key") != settings.get("confirmed_deck_key"):
        setup_confirmed = False
    can_play = bool(
        connected
        and settings.get("labware_calibrated")
        and setup_confirmed
        and plan_ok
        and not live_active
    )
    info = {
        "host": settings.get("robot_host") or "",
        "labware_calibrated": bool(settings.get("labware_calibrated")),
        "setup_confirmed": setup_confirmed,
        "connected": connected,
        "link": "Connected" if connected else "Disconnected",
        "reachable": False,
        "health": None,
        "last_command": CURRENT.get("last_command") or "—",
        "error": None,
        "plan": last_plan,
        "live": live,
        "can_play": can_play,
        "tests": test_catalog(),
    }
    if not connected:
        return info
    base = robot_base_url(settings.get("robot_host"))
    if not base:
        info["error"] = "No robot address"
        return info
    try:
        info["health"] = RobotClient(base, timeout=2).health()
        info["reachable"] = True
    except RobotError as exc:
        info["error"] = str(exc)
        info["reachable"] = False
    info["link"] = "Connected" if info["reachable"] else "Unreachable"
    if info["error"] is None and LAST_LAUNCH_ERROR:
        info["error"] = LAST_LAUNCH_ERROR
    return info


def snapshot():
    return robot_status()


def plan(body):
    planned = plan_run(body if isinstance(body, dict) else {})
    settings = load_settings()
    setup_confirmed = bool(settings.get("setup_confirmed"))
    if planned.get("ok") and planned.get("deck_key") != settings.get("confirmed_deck_key"):
        setup_confirmed = False
        save_settings({
            "setup_confirmed": False,
            "last_plan": planned,
        })
    else:
        save_settings({"last_plan": planned})
    result = dict(planned)
    result["setup_confirmed"] = setup_confirmed
    return result


def connect_robot(host):
    """Soft dashboard claim: health-check first, then clear local run tracking."""
    with _robot_lock:
        return _connect_robot(host)


def _connect_robot(host):
    host = (host or "").strip()
    base = robot_base_url(host)
    if not base:
        raise RobotError("Enter the robot address before Connect")
    health = RobotClient(base, timeout=5).health()
    _cancel_launch(clear_error=True)
    save_settings({
        "robot_host": host,
        "robot_connected": True,
        "setup_confirmed": False,
        "confirmed_deck_key": "",
    })
    CURRENT["run_id"] = None
    CURRENT["procedure"] = None
    CURRENT["test_id"] = None
    CURRENT["last_command"] = "Connected"
    CURRENT["base_url"] = base
    save_current()
    reset_live_cache()
    info = robot_status()
    info["health"] = health
    info["reachable"] = True
    info["last_command"] = "Connected"
    return info


def disconnect_robot():
    """Release the dashboard claim without requiring Stop first (MEF-style soft disconnect)."""
    with _robot_lock:
        return _disconnect_robot()


def _disconnect_robot():
    _cancel_launch(clear_error=True)
    save_settings({
        "robot_connected": False,
        "setup_confirmed": False,
        "confirmed_deck_key": "",
    })
    CURRENT["run_id"] = None
    CURRENT["base_url"] = None
    CURRENT["procedure"] = None
    CURRENT["test_id"] = None
    CURRENT["last_command"] = "Disconnected"
    save_current()
    reset_live_cache()
    info = robot_status()
    info["last_command"] = "Disconnected"
    return info


def _clear_local_run(last_command=None):
    CURRENT["run_id"] = None
    CURRENT["procedure"] = None
    CURRENT["test_id"] = None
    if last_command is not None:
        CURRENT["last_command"] = last_command
    save_current()
    save_settings({"setup_confirmed": False, "confirmed_deck_key": ""})


def _play_created_run(client, run_id):
    """Play a newly created run; stop orphans if play fails so the robot stays usable."""
    try:
        client.play(run_id)
    except RobotError:
        try:
            client.stop(run_id)
        except RobotError:
            # Keep run_id so Stop remains available if the robot still holds the run.
            raise
        _clear_local_run(CURRENT.get("last_command"))
        reset_live_cache()
        raise


def set_calibrated(calibrated):
    save_settings({"labware_calibrated": bool(calibrated)})
    return robot_status()


def confirm_setup(run=None):
    settings = load_settings()
    if not settings.get("robot_connected"):
        raise NotConnected("Connect to the robot before confirming setup")
    base = robot_base_url(settings.get("robot_host"))
    if not base:
        raise RobotError("Set the robot address before confirming setup")
    if isinstance(run, dict) and any(key in run for key in ("n_samples", "interval_min", "equilibration_min")):
        body = run
    else:
        body = (settings.get("last_plan") or {}).get("run") or {}
    planned = plan_run(body)
    if not planned["ok"]:
        raise PlanError(planned["errors"] or ["This deck cannot be confirmed"])
    client = RobotClient(base)
    try:
        client.upload_protocol("htda_deck_setup.py", compile_setup_protocol(body))
    except RobotError:
        save_settings({
            "setup_confirmed": False,
            "confirmed_deck_key": "",
            "last_plan": planned,
        })
        raise
    save_settings({
        "setup_confirmed": True,
        "confirmed_deck_key": planned["deck_key"],
        "last_plan": planned,
    })
    CURRENT["last_command"] = "Setup confirmed"
    save_current()
    return robot_status()


def _set_launch(**changes):
    with _state_lock:
        if LAUNCH is not None:
            LAUNCH.update(changes)


def _cancel_launch(clear_error=False):
    """Abandon a pending upload/analysis. The worker sees this and never creates a run."""
    global LAUNCH, LAST_LAUNCH_ERROR
    with _state_lock:
        launch = LAUNCH
        LAUNCH = None
        if clear_error:
            LAST_LAUNCH_ERROR = None
    if launch is not None:
        launch["cancel"].set()
    return launch


def _begin_launch(base, filename, source, procedure, test_id, label, on_created=None):
    """Upload, wait for analysis, create and play a run.

    Returns at once (background) or after play (inline). Only the short create/play
    step holds _robot_lock, so status polling and Stop keep working meanwhile.
    """
    global LAUNCH, LAST_LAUNCH_ERROR
    launch = {
        "status": "uploading",
        "message": "Uploading protocol to the robot",
        "procedure": procedure,
        "test_id": test_id,
        "label": label,
        "cancel": threading.Event(),
    }
    with _state_lock:
        if LAUNCH is not None:
            raise RobotError("A protocol is already being uploaded to the robot")
        LAUNCH = launch
        LAST_LAUNCH_ERROR = None
    CURRENT["last_command"] = "Uploading " + label
    save_current()
    if not LAUNCH_IN_BACKGROUND:
        return _launch_worker(launch, base, filename, source, on_created, raise_errors=True)
    threading.Thread(
        target=_launch_worker,
        args=(launch, base, filename, source, on_created),
        name="ot-launch",
        daemon=True,
    ).start()
    return {"launching": True, "run_id": None}


def _launch_worker(launch, base, filename, source, on_created=None, raise_errors=False):
    global LAUNCH, LAST_LAUNCH_ERROR

    def check_cancelled():
        with _state_lock:
            current = LAUNCH
        if launch["cancel"].is_set() or current is not launch:
            raise LaunchCancelled("Launch cancelled before the run started")

    def analyzing():
        _set_launch(status="analyzing", message="Robot is analysing the protocol")
        CURRENT["last_command"] = "Robot analysing " + launch["label"]

    try:
        client = RobotClient(base)
        uploaded = client.upload_protocol(filename, source, on_analyzing=analyzing)
        check_cancelled()
        with _robot_lock:
            check_cancelled()
            run_id = client.create_run(uploaded["protocol_id"])
            CURRENT.update({
                "run_id": run_id,
                "base_url": base,
                "procedure": launch["procedure"],
                "test_id": launch["test_id"],
                "last_command": (
                    "Test: " + launch["label"] if launch["test_id"] else "Play " + run_id
                ),
            })
            save_current()
            if on_created is not None:
                on_created()
            reset_live_cache()
            with _state_lock:
                if LAUNCH is launch:
                    LAUNCH = None
            _play_created_run(client, run_id)
            try:
                _refresh_live_snapshot()
            except Exception:
                pass
        return {"run_id": run_id, "protocol_id": uploaded["protocol_id"]}
    except LaunchCancelled as exc:
        CURRENT["last_command"] = "Launch cancelled"
        save_current()
        if raise_errors:
            raise
        return None
    except Exception as exc:
        message = str(exc) or type(exc).__name__
        CURRENT["last_command"] = "Launch failed: " + message
        save_current()
        with _state_lock:
            LAST_LAUNCH_ERROR = "Launch failed: " + message
            if LAUNCH is launch:
                LAUNCH = None
        if raise_errors:
            raise
        return None


def play_run(run):
    with _robot_lock:
        settings = load_settings()
        if not settings.get("robot_connected"):
            raise NotConnected("Connect to the robot before play")
        base = robot_base_url(settings.get("robot_host"))
        if not base:
            raise RobotError("Set the robot address before play")
        if _launch_view() is not None:
            raise RobotError("A protocol is already being uploaded to the robot")
        RobotClient(base).require_idle()
        return _play_run(run)


def start_test(body):
    source = compile_test_protocol(body.get("test_id"), body.get("volume_ul", 100))
    if body.get("setup_acknowledged") is not True:
        raise SetupRequired("Confirm the test deck, starting positions, and water before launching")
    with _robot_lock:
        settings = load_settings()
        if not settings.get("robot_connected"):
            raise NotConnected("Connect to the robot before launching a test")
        base = robot_base_url(settings.get("robot_host"))
        if not base:
            raise RobotError("Set the robot address before launching a test")
        if _launch_view() is not None:
            raise RobotError("A protocol is already being uploaded to the robot")
        client = RobotClient(base)
        client.require_idle()
        test = next(item for item in test_catalog() if item["id"] == body["test_id"])
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        filename = "test_" + body["test_id"] + "_" + stamp + ".py"
        (RUNS_DIR / filename).write_text(source)
        (RUNS_DIR / (filename + ".json")).write_text(json.dumps({
            "test_id": body["test_id"], "volume_ul": body.get("volume_ul", 100),
            "preparation": test["preparation"], "saved_at": stamp,
        }, indent=2))

        def on_created():
            save_settings({"setup_confirmed": False, "confirmed_deck_key": "", "labware_calibrated": False})

        started = _begin_launch(base, filename, source, [], body["test_id"], test["label"], on_created)
        result = dict(started)
        result["test_id"] = body["test_id"]
        return result


def _play_run(run):
    settings = load_settings()
    if not settings.get("robot_connected"):
        raise NotConnected("Connect to the robot before play")
    if not settings.get("labware_calibrated"):
        raise CalibrationRequired("Labware calibration has not been accepted")
    base = robot_base_url(settings.get("robot_host"))
    if not base:
        raise RobotError("Set the robot address before play")
    planned = plan_run(run if isinstance(run, dict) else {})
    if not planned["ok"]:
        raise PlanError(planned["errors"])
    if not settings.get("setup_confirmed") or settings.get("confirmed_deck_key") != planned["deck_key"]:
        raise SetupRequired("Confirm the deck setup before play")
    protocol_text = compile_protocol(run)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    record = {
        "saved_at": stamp,
        "run": planned["run"],
        "plan": planned,
    }
    json_path = RUNS_DIR / (stamp + ".json")
    json_path.write_text(json.dumps(record, indent=2))
    (RUNS_DIR / (stamp + ".py")).write_text(protocol_text)
    save_settings({"last_plan": planned})
    procedure = planned.get("timeline") or []
    started = _begin_launch(base, stamp + ".py", protocol_text, procedure, None, "experiment protocol")
    result = dict(started)
    result.update({
        "saved": str(json_path),
        "procedure": procedure,
        "plan": planned,
    })
    return result


def control_current_run(action_type):
    settings = load_settings()
    if not settings.get("robot_connected"):
        raise NotConnected("Connect to the robot before controlling a run")
    with _robot_lock:
        # The launch worker clears LAUNCH under this lock once the run exists, so a
        # Stop here either cancels the upload or stops the real run, never neither.
        if _launch_view() is not None:
            if action_type != "stop":
                raise RobotError("The robot is still analysing the protocol")
            _cancel_launch()
            CURRENT["last_command"] = "Launch cancelled"
            save_current()
            return idle_live_state()
        run_id = CURRENT.get("run_id")
        base = CURRENT.get("base_url") or robot_base_url(settings.get("robot_host"))
        if not run_id or not base:
            raise RobotError("No active run to control")
        client = RobotClient(base, timeout=10)
        if action_type == "pause":
            client.pause(run_id)
        elif action_type == "play":
            client.play(run_id)
        elif action_type == "stop":
            stop_error = None
            try:
                client.stop(run_id)
            except RobotError as exc:
                stop_error = str(exc)
            _clear_local_run("Stop " + run_id)
            if stop_error:
                stopped_summary = {
                    "active": False,
                    "status": "stopped",
                    "run_id": run_id,
                    "error": stop_error,
                    "step_comment": "Stop requested (robot unreachable: " + stop_error + ")",
                    "procedure": [],
                    "procedure_index": 0,
                    "commands_done": 0,
                    "commands_total": 0,
                    "issued_comments": [],
                    "commands": [],
                }
                _store_snapshot(stopped_summary)
                return public_live_view(stopped_summary)
            try:
                summary = client.run_status(run_id, commands=_cached_commands(run_id))
            except RobotError:
                summary = {
                    "active": False,
                    "status": "stopped",
                    "run_id": run_id,
                    "step_comment": "Stopped",
                    "procedure": [],
                    "procedure_index": 0,
                    "commands_done": 0,
                    "commands_total": 0,
                    "issued_comments": [],
                    "commands": [],
                }
            summary["active"] = False
            _store_snapshot(summary)
            return public_live_view(summary)
        else:
            raise RobotError("Unknown run action: " + str(action_type))
        CURRENT["last_command"] = action_type.capitalize() + " " + run_id
        CURRENT["base_url"] = base
        save_current()
        summary = client.run_status(run_id, commands=_cached_commands(run_id))
        _store_snapshot(summary)
        return public_live_view(summary)
