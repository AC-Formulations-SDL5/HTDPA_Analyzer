#!/usr/bin/env python3
"""
Start the HTDA lab stack from one command:

  python run_htda.py

Launches:
  * web_ui/server.py              -- dashboard at http://localhost:8765 + ESP proxy
  * Syringe_pump/main_run_ui.py   -- Tic USB motor (reads Run/Stop from the ESP)

If either child exits, it is restarted (up to 5 times in 60 s). Ctrl+C stops both.
Windows: double-click start_htda.bat. Unattended login: start_htda_autostart.bat
(or set HTDA_UI_OPEN_BROWSER=0).

The two programs do not talk to each other; both talk to the ESP.
The motor will not move unless this launcher (or main_run_ui.py) is running.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UI_SCRIPT = ROOT / "web_ui" / "server.py"
PUMP_SCRIPT = ROOT / "Syringe_pump" / "main_run_ui.py"
UI_PORT = os.environ.get("HTDA_UI_PORT", "8765")
RESTART_WINDOW_S = 60.0
RESTART_MAX = 5
RESTART_BASE_DELAY_S = 0.5

CHILDREN: list[subprocess.Popen] = []


class _Slot:
    def __init__(self, name: str, script: Path) -> None:
        self.name = name
        self.script = script
        self.proc: subprocess.Popen | None = None
        self.restart_times: list[float] = []

    def spawn(self) -> subprocess.Popen:
        old = self.proc
        self.proc = _spawn(self.script)
        if old in CHILDREN:
            CHILDREN.remove(old)
        CHILDREN.append(self.proc)
        threading.Thread(
            target=_relay,
            args=(self.proc.stdout,),
            daemon=True,
            name=f"relay-{self.name}",
        ).start()
        return self.proc

    def _prune(self) -> None:
        now = time.monotonic()
        self.restart_times = [t for t in self.restart_times if now - t < RESTART_WINDOW_S]

    def can_restart(self) -> bool:
        self._prune()
        return len(self.restart_times) < RESTART_MAX

    def delay_s(self) -> float:
        self._prune()
        return min(8.0, RESTART_BASE_DELAY_S * (2 ** len(self.restart_times)))

    def mark_restart(self) -> None:
        self.restart_times.append(time.monotonic())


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


def _lan_urls(port: str) -> list[str]:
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
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        add(sock.getsockname()[0])
        sock.close()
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


def _relay(stream) -> None:
    try:
        for line in iter(stream.readline, ""):
            try:
                sys.stdout.write(line)
            except UnicodeEncodeError:
                enc = getattr(sys.stdout, "encoding", None) or "ascii"
                sys.stdout.write(line.encode(enc, errors="replace").decode(enc))
            sys.stdout.flush()
    except OSError:
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _spawn(script: Path) -> subprocess.Popen:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["HTDA_BUNDLE"] = "1"
    kwargs: dict = dict(
        args=[sys.executable, "-u", str(script)],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
    )
    if os.name == "posix":
        kwargs["start_new_session"] = True
    return subprocess.Popen(**kwargs)


def _stop_all() -> None:
    for p in list(CHILDREN):
        if p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass
    deadline = time.time() + 4
    for p in list(CHILDREN):
        if p.poll() is not None:
            continue
        remaining = max(0.05, deadline - time.time())
        try:
            p.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
            except OSError:
                pass
            p.wait(timeout=2)


def main() -> int:
    if not UI_SCRIPT.is_file() or not PUMP_SCRIPT.is_file():
        _log(f"[launcher] missing scripts under {ROOT}")
        return 1

    _log("HTDA launcher -- dashboard + syringe pump")
    _log(f"  UI:   {UI_SCRIPT.relative_to(ROOT)}")
    _log(f"  Pump: {PUMP_SCRIPT.relative_to(ROOT)}")
    _log(f"  This computer:  http://127.0.0.1:{UI_PORT}")
    lan = _lan_urls(UI_PORT)
    if lan:
        _log("  Other laptops (same Wi-Fi) — bookmark one:")
        for url in lan:
            _log(f"    {url}")
    else:
        _log("  No LAN address found (is Wi-Fi on?)")
    _log("  Then press Start.  Ctrl+C stops both processes")
    _log("  If one process crashes it is restarted (max 5 times per 60 s)")
    _log("")

    ui = _Slot("dashboard", UI_SCRIPT)
    pump = _Slot("pump", PUMP_SCRIPT)
    ui.spawn()
    pump.spawn()

    exit_code = 0
    giving_up = False
    try:
        while not giving_up:
            for slot in (ui, pump):
                proc = slot.proc
                if proc is None or proc.poll() is None:
                    continue
                rc = proc.returncode
                _log(f"[launcher] {slot.name} exited ({rc})")
                if not slot.can_restart():
                    _log(
                        f"[launcher] {slot.name} crashed too many times in "
                        f"{int(RESTART_WINDOW_S)}s; stopping"
                    )
                    exit_code = rc or 1
                    giving_up = True
                    break
                delay = slot.delay_s()
                slot.mark_restart()
                _log(f"[launcher] restarting {slot.name} in {delay:.1f}s")
                time.sleep(delay)
                slot.spawn()
            if not giving_up:
                time.sleep(0.2)
    except KeyboardInterrupt:
        _log("\n[launcher] Ctrl+C -- stopping dashboard and pump")
        exit_code = 0
    finally:
        _stop_all()
        _log("[launcher] stopped")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
