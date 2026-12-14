"""
Cycle the RMSP leadscrew pump from RX home to a programmed distance.

Recovered from the RMSP V6 One-Switch Pump Control app for use inside HTDA.
Talks to a Pololu Tic T500 through ticcmd (USB). Home limit is RX, active-low,
read as User input (software-monitored). The default 5 mm slow zone is the
switch-accept window on return.
"""

from __future__ import annotations

import itertools
import math
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace

try:
    from Syringe_pump.pump_connection import (
        FAR_END_POLL_SECONDS,
        GUI_RAMP_REV_S2,
        GUI_TRAVEL_MM,
        LEAD_MM,
        MACOS_TICCMD,
        MAX_RPM,
        MAX_TRAVEL_MM,
        MICROSTEPS_PER_REV,
        POLL_SECONDS,
        RAMP_REV_S2,
        RAMP_TIC,
        START_CLEARANCE_STEPS,
        STEPS_PER_MM,
        TIC_SERIAL_NUMBER,
        WINDOWS_TICCMD,
        default_ticcmd_path,
    )
except ImportError:  # running as script inside Syringe_pump/
    from pump_connection import (  # type: ignore
        FAR_END_POLL_SECONDS,
        GUI_RAMP_REV_S2,
        GUI_TRAVEL_MM,
        LEAD_MM,
        MACOS_TICCMD,
        MAX_RPM,
        MAX_TRAVEL_MM,
        MICROSTEPS_PER_REV,
        POLL_SECONDS,
        RAMP_REV_S2,
        RAMP_TIC,
        START_CLEARANCE_STEPS,
        STEPS_PER_MM,
        TIC_SERIAL_NUMBER,
        WINDOWS_TICCMD,
        default_ticcmd_path,
    )

__all__ = [
    "LEAD_MM",
    "MAX_RPM",
    "MAX_TRAVEL_MM",
    "GUI_TRAVEL_MM",
    "GUI_RAMP_REV_S2",
    "STEPS_PER_MM",
    "PumpStopped",
    "Tic",
    "find_ticcmd",
    "homed_pump",
    "jog_pump",
    "run_pump",
    "switch_travel_limits",
    "validate_home",
    "validate_jog",
    "validate_motion",
    "speed_units",
    "ramp_units",
    "settings_namespace",
    "velocity_to_rpm",
]


class PumpStopped(Exception):
    """The operator requested a stop from the control panel."""


def status_fields(output: str) -> dict:
    fields: dict[str, str] = {}
    name = ""
    active_errors: list[str] = []
    for line in output.splitlines():
        if not line or line[0].isspace() or line.startswith("#"):
            if name == "Errors currently stopping the motor" and line.lstrip().startswith("- "):
                active_errors.append(line.lstrip()[2:])
            elif name == "RX pin":
                field, separator, value = line.strip().partition(":")
                if separator and field == "Digital reading":
                    fields["RX digital reading"] = value.strip()
            continue
        name, separator, value = line.partition(":")
        if separator:
            fields[name] = value.strip()
    if active_errors:
        fields["Errors currently stopping the motor"] = ", ".join(active_errors)
    return fields


def speed_units(rpm: float) -> int:
    return round((rpm / 60.0) * MICROSTEPS_PER_REV * 10000)


def ramp_units(revolutions_per_second_squared: float) -> int:
    units = revolutions_per_second_squared * MICROSTEPS_PER_REV * 100
    if not (100 <= units <= 2147483647):
        raise ValueError(
            "Acceleration and deceleration must be positive and within the Tic’s supported range."
        )
    return round(units)


def velocity_to_rpm(velocity_steps_per_s: float) -> float:
    """Convert signed Tic velocity (microsteps / 10000 s) to signed motor RPM."""
    return (float(velocity_steps_per_s) / 10000.0) * 60.0 / MICROSTEPS_PER_REV


def find_ticcmd(requested: str | None = None) -> str:
    executable = (
        requested
        or shutil.which("ticcmd")
        or shutil.which("ticcmd.exe")
    )
    if not executable:
        standard_path = {
            "darwin": MACOS_TICCMD,
            "win32": WINDOWS_TICCMD,
        }.get(sys.platform)
        if standard_path is not None and standard_path.is_file():
            executable = str(standard_path)
        else:
            fallback = default_ticcmd_path()
            if fallback:
                executable = fallback
    if not executable:
        raise RuntimeError(
            "Could not find ticcmd. Install Pololu Tic Software or specify the executable path."
        )
    return executable


def validate_home(approach_rpm: float, search_mm: float) -> None:
    if not ((1 / STEPS_PER_MM) <= search_mm <= MAX_TRAVEL_MM):
        raise ValueError("Startup search must be between one microstep (0.0025 mm) and 48 mm.")
    if not (0 < approach_rpm <= MAX_RPM) or speed_units(approach_rpm) < 1:
        raise ValueError(f"Enter a positive speed of at most {MAX_RPM} RPM.")


def validate_jog(args) -> None:
    if not all(
        (1 / STEPS_PER_MM) <= value <= MAX_TRAVEL_MM
        for value in (args.stroke_mm, args.slow_zone_mm)
    ):
        raise ValueError(
            "Travel distance and slow zone must be between one microstep (0.0025 mm) and 48 mm."
        )
    if not (0 <= args.home_overrun_mm <= args.slow_zone_mm):
        raise ValueError("Switch overrun must be between zero and the slow-zone distance.")
    validate_home(args.approach_rpm, args.startup_search_mm)


def validate_motion(args) -> None:
    if args.cycles is not None and args.cycles < 0:
        raise ValueError("Cycle count must be zero or a positive integer.")
    validate_jog(args)
    if not (0 < args.approach_rpm <= args.rpm <= MAX_RPM):
        raise ValueError(
            f"Set approach speed at or below cruise speed, with cruise at most {MAX_RPM} RPM."
        )


def switch_travel_limits(args) -> tuple[int, int]:
    stroke = round(args.stroke_mm * STEPS_PER_MM)
    allowance = min(
        round(args.home_overrun_mm * STEPS_PER_MM),
        (round(MAX_TRAVEL_MM * STEPS_PER_MM) - stroke) // 2,
    )
    return stroke, allowance


def settings_namespace(**kwargs):
    """Build an args-like namespace with V6 defaults for HTDA / tests."""
    defaults = dict(
        stroke_mm=37.0,
        rpm=30.0,
        approach_rpm=5.0,
        slow_zone_mm=5.0,
        startup_search_mm=5.0,
        home_overrun_mm=0.25,
        acceleration=GUI_RAMP_REV_S2,
        deceleration=GUI_RAMP_REV_S2,
        use_tic_ramps=False,
        cruise_only=False,
        cycles=1,
        ramps=None,
    )
    defaults.update(kwargs)
    if defaults["ramps"] is None and not defaults["use_tic_ramps"]:
        defaults["ramps"] = (
            ramp_units(float(defaults["acceleration"])),
            ramp_units(float(defaults["deceleration"])),
        )
    return SimpleNamespace(**defaults)


class Tic:
    def __init__(
        self,
        executable: str,
        serial: str | None = None,
        stop_event=None,
        on_update=None,
    ):
        self.command = [executable]
        if serial:
            self.command.extend(["-d", serial])
        self.outbound_direction = 1
        self.accel = RAMP_TIC
        self.decel = RAMP_TIC
        self.far_end_poll_seconds = FAR_END_POLL_SECONDS
        self.stop_event = stop_event
        self.on_update = on_update

    def check_stop(self) -> None:
        if self.stop_event is not None and self.stop_event.is_set():
            raise PumpStopped()

    def update(self, kind, value) -> None:
        if self.on_update is not None:
            self.on_update(kind, value)
            return
        if kind == "phase":
            print(value, flush=True)
        elif kind == "cycle_start":
            print(f"Cycle {value}", flush=True)
        elif kind == "stop_error":
            print(value, file=sys.stderr)

    def run(self, *args) -> str:
        cmd = [*self.command, *(str(arg) for arg in args)]
        creationflags = 0
        if (
            sys.platform == "win32"
            and self.stop_event is not None
            and hasattr(subprocess, "CREATE_NO_WINDOW")
        ):
            creationflags = subprocess.CREATE_NO_WINDOW
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=2,
            creationflags=creationflags,
        )
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"ticcmd {args[0] if args else ''} failed: {detail}")
        return result.stdout

    def status(self, *commands) -> dict:
        status = status_fields(self.run(*commands, "--status", "--full"))
        if self.outbound_direction < 0:
            for field in ("Current position", "Current velocity"):
                status[field] = str(-int(status[field]))
        return status

    def set_target(self, position, *commands) -> None:
        # A dwell can let the command timeout drop the Tic into safe start.
        # Exit safe start in the same command that sets the next target.
        self.run(
            *commands,
            "--resume",
            "--reset-command-timeout",
            "--position",
            self.outbound_direction * position,
        )

    def require_standstill(self, action: str) -> None:
        status = self.status("--reset-command-timeout")
        if int(status["Current velocity"]) != 0 or status.get("Homing active") != "No":
            raise RuntimeError(f"Stop the motor before {action} it.")

    def deenergize(self) -> None:
        self.require_standstill("de-energizing")
        if self.status("--deenergize")["Energized"] != "No":
            raise RuntimeError("The Tic did not confirm that the motor was de-energized.")

    def resume(self) -> dict:
        self.check_stop()
        self.run("--resume", "--reset-command-timeout")
        time.sleep(0.03)
        self.check_stop()
        return self.status("--reset-command-timeout")

    def energize_at_rest(self) -> None:
        self.require_standstill("energizing")
        self.run("--halt-and-hold")
        try:
            status = self.resume()
            self.require_ready(status)
        finally:
            holding = self.status("--enter-safe-start")
        if holding["Energized"] != "Yes":
            raise RuntimeError(
                "The Tic released the motor in Safe start. Check its soft error response."
            )

    def check_setup(self, use_tic_ramps: bool = False, ramps=None) -> None:
        settings = status_fields(self.run("--get-settings", "-"))
        if settings["product"].lower() != "t500":
            raise RuntimeError("Select a Tic T500 with --serial.")
        if settings["control_mode"] != "serial":
            raise RuntimeError("Set control mode to Serial / I²C / USB in Tic Control Center.")
        rx = settings.get("rx_config", "").split()
        if "user_input" not in rx:
            raise RuntimeError(
                "Configure RX as User input in Tic Control Center. V6 reads the raw RX pin."
            )
        if any(
            option.startswith("limit_switch_")
            for _pin, config in settings.items()
            if _pin.endswith("_config")
            for option in config.split()
        ):
            raise RuntimeError(
                "Clear the old directional limit configuration in Tic Control Center. "
                "V6 monitors RX in software."
            )
        if settings["auto_homing"] != "false":
            raise RuntimeError("Disable automatic homing so V6 can bound the home search.")
        if settings["soft_error_response"] == "go_to_position":
            raise RuntimeError("Select a soft error response that stops the motor.")
        timeout_ms = int(settings.get("command_timeout", 0))
        self.far_end_poll_seconds = FAR_END_POLL_SECONDS
        if timeout_ms > 0:
            self.far_end_poll_seconds = max(
                POLL_SECONDS, min(FAR_END_POLL_SECONDS, timeout_ms / 4000.0)
            )
        if use_tic_ramps:
            self.accel = int(settings["max_accel"])
            self.decel = int(settings["max_decel"]) or self.accel
            if min(self.accel, self.decel) < 100:
                raise RuntimeError(
                    "The Tic must have positive acceleration and deceleration limits."
                )
        else:
            self.accel, self.decel = ramps if ramps is not None else (RAMP_TIC, RAMP_TIC)

    def require_ready(self, status: dict) -> bool:
        errors = status["Errors currently stopping the motor"]
        if errors != "None" or status["Energized"] != "Yes":
            raise RuntimeError(
                "Tic stopped the motor. Review ticcmd --status (errors: "
                f"{errors or 'listed in status'})."
            )
        if status["Homing active"] != "No":
            raise RuntimeError("Unexpected automatic Tic homing.")
        return self.rx_active(status)

    @staticmethod
    def rx_active(status: dict) -> bool:
        reading = status.get("RX digital reading")
        if reading not in {"0", "1"}:
            raise RuntimeError("ticcmd did not report a valid RX pin Digital reading.")
        return reading == "0"

    # Deprecated alias for callers that still say TX.
    tx_active = rx_active

    def report(self, status: dict, referenced: bool = True) -> None:
        steps = int(status["Current position"])
        velocity = int(status["Current velocity"])
        rx_active = self.rx_active(status)
        if self.on_update is not None:
            self.update(
                "reading",
                (steps, velocity, rx_active, referenced),
            )
            return
        if referenced:
            position = f"{steps / STEPS_PER_MM:.3f} mm"
        else:
            position = f"{steps} steps (unreferenced)"
        print(
            f"  Position {position} | RX {'Active' if rx_active else 'Inactive'}"
            f" | coil current limit {status['Current limit']}"
            f" | VIN {status['VIN voltage']}",
            flush=True,
        )

    def report_ramps(self, status: dict) -> tuple[int, int]:
        limits = (int(status["Max acceleration"]), int(status["Max deceleration"]))
        self.update("active_ramps", limits)
        return limits

    def zero(self) -> None:
        self.check_stop()
        status = self.status("--halt-and-set-position", 0, "--reset-command-timeout")
        self.require_ready(status)
        if (
            status["Current position"] != "0"
            or status["Current velocity"] != "0"
            or status["Position uncertain"] != "No"
        ):
            raise RuntimeError("The Tic did not confirm zero at RX.")
        self.update("phase", "RX reached. Position set to 0 mm.")
        if self.on_update is not None:
            self.report(status, referenced=True)

    def move_leg(
        self,
        start: int,
        target: int,
        rpm: float,
        *,
        startup: bool = False,
        cruise_rpm: float | None = None,
        slow_zone: int = 0,
        allowance: int = 0,
    ) -> int:
        approach_units = speed_units(rpm)
        cruise_units = speed_units(cruise_rpm) if cruise_rpm is not None else approach_units
        approach_speed = approach_units / 10000.0
        cruise_speed = cruise_units / 10000.0
        acceleration = self.accel / 100.0
        deceleration = self.decel / 100.0
        direction = 1 if target > start else -1
        travel = abs(target - start)
        slow_at = travel - allowance - slow_zone
        braking_distance = math.ceil(
            (cruise_speed**2 - approach_speed**2) / (2 * deceleration)
            + (2 * cruise_speed * POLL_SECONDS)
        )
        began = time.monotonic()
        deadline = (
            began
            + travel / max(approach_speed, 1e-9)
            + cruise_speed / max(acceleration, 1e-9)
            + cruise_speed / max(deceleration, 1e-9)
            + 5
        )
        progress_timeout = max(2.0, 3.0 / max(approach_speed, 1e-9))
        last_progress = began
        report_at = began
        furthest = 0
        start_clearance = min(
            START_CLEARANCE_STEPS,
            (travel - allowance + 1) // 2,
        )
        outbound = direction > 0
        if outbound:
            phase = "Move to programmed far end"
        elif startup:
            phase = "Homing to RX"
        else:
            phase = "Approach RX"
        self.update("phase", phase)
        self.check_stop()
        self.set_target(target, "--max-speed", approach_units)
        speed = approach_units
        allow_uncertain = not outbound

        while time.monotonic() < deadline:
            self.check_stop()
            status = self.status("--reset-command-timeout")
            self.check_stop()
            rx_active = self.require_ready(status)
            position = int(status["Current position"])
            distance = direction * (position - start)

            # V6: strict travel window (no poll overshoot). Switch accepted only
            # inside the slow zone (default 5 mm) on return.
            if not (0 <= distance <= travel):
                raise RuntimeError(f"{phase}: Tic position left the commanded range.")

            if not outbound and rx_active:
                if (not startup) and distance < slow_at:
                    raise RuntimeError(
                        f"{phase}: unexpected early RX contact. Check the switch spacing."
                    )
                if self.on_update is not None:
                    self.report(status, referenced=not startup)
                self.zero()
                return position

            if status["Position uncertain"] != "No":
                if not (allow_uncertain or distance <= start_clearance):
                    raise RuntimeError(f"{phase}: the Tic lost its position reference.")
                allow_uncertain = True

            now = time.monotonic()
            if now >= report_at:
                self.report(status, referenced=not startup)
                report_at = now + (0.2 if self.on_update is not None else 1.0)

            if distance == travel and int(status["Current velocity"]) == 0:
                if outbound:
                    if self.on_update is not None:
                        self.report(status, referenced=True)
                    return position
                raise RuntimeError(f"{phase}: travel limit reached before RX triggered.")

            if distance > furthest:
                furthest = distance
                last_progress = now
            elif now - last_progress >= progress_timeout:
                raise RuntimeError(
                    f"{phase}: no Tic step-count progress at "
                    f"{position / STEPS_PER_MM:.3f} mm."
                )

            if cruise_units > approach_units:
                cruising = start_clearance <= distance < (slow_at - braking_distance)
                requested_speed = cruise_units if cruising else approach_units
                if requested_speed != speed:
                    if outbound:
                        phase = "Cruise to far end" if cruising else "Approach far end"
                    else:
                        phase = "Cruise toward RX" if cruising else "Approach RX"
                    self.update("phase", phase)
                    self.check_stop()
                    self.run("--max-speed", requested_speed)
                    speed = requested_speed

            if outbound and distance >= start_clearance:
                poll = self.far_end_poll_seconds
            else:
                poll = POLL_SECONDS
            if self.stop_event is None:
                time.sleep(poll)
            else:
                self.stop_event.wait(poll)

        raise RuntimeError(
            f"{phase}: move timed out after {furthest / STEPS_PER_MM:.3f} mm of travel."
        )


@contextmanager
def homed_pump(tic: Tic, args, search_mm: float | None = None):
    # One move at cruise speed. The old startup-search length crept at
    # approach RPM and halted every few millimetres.
    if search_mm is None:
        search_mm = MAX_TRAVEL_MM
    search = round(search_mm * STEPS_PER_MM)
    tic.check_stop()
    motion_error = None
    try:
        try:
            tic.run("--halt-and-hold")
            tic.check_stop()
            tic.run(
                "--step-mode",
                8,
                "--starting-speed",
                0,
                "--max-accel",
                tic.accel,
                "--max-decel",
                tic.decel,
            )
            ready = tic.resume()
            rx_active = tic.require_ready(ready)
            active_accel, active_decel = tic.report_ramps(ready)
            if (active_accel, active_decel) != (tic.accel, tic.decel):
                raise RuntimeError(
                    "The Tic did not apply the ramp limits. Requested "
                    f"{tic.accel}/{tic.decel}, reported {active_accel}/{active_decel} "
                    "in Tic units."
                )
            if rx_active:
                tic.zero()
            else:
                start = int(ready["Current position"])
                tic.move_leg(
                    start,
                    start - search,
                    args.rpm,
                    startup=True,
                )
            yield
        except Exception:
            motion_error = sys.exc_info()[0]
            raise
    finally:
        try:
            tic.run("--halt-and-hold", "--enter-safe-start")
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            tic.update("stop_error", f"Could not confirm the Tic stop command: {error}")
            if motion_error in (None, PumpStopped):
                raise


def run_pump(tic: Tic, args, home_only: bool = False, far_end_only: bool = False) -> None:
    with homed_pump(
        tic,
        args,
        search_mm=MAX_TRAVEL_MM if home_only else None,
    ):
        if home_only:
            return
        stroke, allowance = switch_travel_limits(args)
        if far_end_only:
            tic.move_leg(0, stroke, args.approach_rpm)
            return
        slow_zone = math.ceil(args.slow_zone_mm * STEPS_PER_MM)
        cycles = (
            range(1, args.cycles + 1)
            if args.cycles
            else itertools.count(1)
        )
        for cycle in cycles:
            tic.update("cycle_start", cycle)
            outward_end = tic.move_leg(0, stroke, args.approach_rpm)
            tic.move_leg(
                outward_end,
                -allowance,
                args.approach_rpm,
                cruise_rpm=args.rpm,
                slow_zone=slow_zone,
                allowance=allowance,
            )
            tic.update("cycle_complete", cycle)


def jog_pump(tic: Tic, args, get_target) -> None:
    """Cursor-driven live movement (V6 desktop panel parity).

    ``get_target`` is a zero-arg callable returning the desired position in
    microsteps. Targets are clamped to ``[0, stroke]``. Returning into the
    slow-zone home window zeros at RX.
    """
    maximum = round(args.stroke_mm * STEPS_PER_MM)
    home_zone = math.ceil(args.slow_zone_mm * STEPS_PER_MM)
    with homed_pump(tic, args):
        tic.check_stop()
        tic.run("--max-speed", speed_units(args.approach_rpm))
        tic.update("phase", "Live movement · drag the cursor to move the pump.")
        tic.update("jog_ready", maximum)
        commanded = 0
        returning = False
        departing_home = True
        allow_uncertain = False
        report_at = 0.0
        while True:
            tic.check_stop()
            status = tic.status("--reset-command-timeout")
            tic.check_stop()
            rx_active = tic.require_ready(status)
            position = int(status["Current position"])

            if not (0 <= position <= maximum):
                raise RuntimeError("Live movement left the configured travel range.")

            if returning and rx_active:
                if position > home_zone:
                    raise RuntimeError("Live movement: unexpected early RX contact.")
                tic.zero()
                commanded = 0
                returning = False
                departing_home = True
                allow_uncertain = False
                tic.update("phase", "Live movement · RX home")
                continue

            if status["Position uncertain"] != "No":
                if not (
                    allow_uncertain
                    or (departing_home and position <= START_CLEARANCE_STEPS)
                ):
                    raise RuntimeError(
                        "Live movement: the Tic lost its position reference. Home again at RX."
                    )
                allow_uncertain = True

            if position >= START_CLEARANCE_STEPS:
                departing_home = False

            target = min(maximum, max(0, int(get_target())))
            if target != commanded:
                tic.check_stop()
                tic.set_target(target)
                commanded = target
                returning = target < position

            now = time.monotonic()
            if now >= report_at:
                tic.report(status, referenced=True)
                report_at = now + 0.1

            if tic.stop_event is None:
                time.sleep(POLL_SECONDS)
            else:
                tic.stop_event.wait(POLL_SECONDS)
