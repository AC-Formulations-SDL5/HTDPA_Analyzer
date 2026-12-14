"""
Editable connection / hardware settings for the RMSP V6 syringe pump.

Change the values in the EDIT THESE block when you swap the pump, Tic, or
flow-board network address. The Pololu Tic is USB (ticcmd), identified by an
optional controller serial number — not a classic COMx port string.
Home is the RX pin (User input, active-low), software-monitored.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# =============================================================================
# === EDIT THESE WHEN REWIRING / SWAPPING THE PUMP ============================
# =============================================================================

# Absolute paths to Pololu ticcmd (used if ticcmd is not already on PATH).
TICCMD_PATH_WINDOWS = r"C:\Program Files (x86)\Pololu\Tic\bin\ticcmd.exe"
TICCMD_PATH_MACOS = (
    "/Applications/Pololu Tic Stepper Motor Controller.app/Contents/MacOS/ticcmd"
)

# Optional Tic controller serial for `ticcmd -d <serial>`.
# Leave blank ("") to auto-detect when only one Tic is connected.
# Find the serial in Pololu Tic Control Center (USB device list).
TIC_SERIAL_NUMBER = ""

# Flow-board (ESP8266) base URLs used by the pump worker.
# Override at runtime with env HTDA_ESP_HOST=http://192.168.x.x
ESP_MDNS_HOST = "http://HTDA-Flow.local"
ESP_IP_FALLBACK = "http://192.168.10.169"

# Mechanical / electrical limits for the V6 one-switch leadscrew (RX home).
LEAD_MM = 4.0
FULL_STEPS_PER_REV = 200
MICROSTEPPING_MODE = 8
MAX_TRAVEL_MM = 48.0
MAX_RPM = 80.0
GUI_TRAVEL_MM = 40.0

# Default motion ramps (rev/s^2). GUI-style gentle defaults vs CLI cruise defaults.
GUI_RAMP_REV_S2 = 0.5
RAMP_REV_S2 = 3.125

# =============================================================================
# Derived helpers (usually leave alone)
# =============================================================================

MICROSTEPS_PER_REV = FULL_STEPS_PER_REV * MICROSTEPPING_MODE
STEPS_PER_MM = MICROSTEPS_PER_REV / LEAD_MM
RAMP_TIC = round(RAMP_REV_S2 * MICROSTEPS_PER_REV * 100)
START_CLEARANCE_STEPS = round(1.0 * STEPS_PER_MM)
POLL_SECONDS = 0.05
FAR_END_POLL_SECONDS = 0.2

WINDOWS_TICCMD = Path(TICCMD_PATH_WINDOWS)
MACOS_TICCMD = Path(TICCMD_PATH_MACOS)


def resolve_esp_host_candidates() -> list[str]:
    """Ordered ESP base URLs: env override, mDNS, then last-known IP."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in (
        os.environ.get("HTDA_ESP_HOST", "").strip(),
        ESP_MDNS_HOST,
        ESP_IP_FALLBACK,
    ):
        if not raw:
            continue
        host = raw if raw.startswith(("http://", "https://")) else "http://" + raw
        host = host.rstrip("/")
        if host not in seen:
            seen.add(host)
            out.append(host)
    return out


def default_ticcmd_path() -> str | None:
    """Platform standard ticcmd path if the file exists."""
    if sys.platform == "darwin":
        path = MACOS_TICCMD
    elif sys.platform == "win32":
        path = WINDOWS_TICCMD
    else:
        return None
    return str(path) if path.is_file() else None
