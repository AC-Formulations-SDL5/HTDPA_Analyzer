"""Gen5 plate-reader session.

COM calls stay on one background thread. HTTP handlers only read the
snapshot or enqueue a command.
"""

from __future__ import annotations

import csv
import gc
import json
import queue
import re
import sys
import threading
from datetime import datetime
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent
ROOT = UI_DIR.parent
PLATE_READER_DIR = ROOT / "plate_reader"
DATA_DIR = UI_DIR / "data"
CONFIG_FILE = DATA_DIR / "plate_reader.json"
READS_DIR = DATA_DIR / "plate_reads"

COMMANDS = frozenset({
    "connect",
    "disconnect",
    "carrier_out",
    "carrier_in",
    "start_read",
    "abort_read",
})
COMMAND_WAIT_S = 20.0
WELL_RE = re.compile(r"^([A-H])([1-9]|1[0-2])$")
FULL_PLATE_COUNT = 96

DEFAULT_CONFIG = {
    "reader_name": "Epoch 2",
    "communication": "usb",
    "com_port": None,
    "baud_rate": 38400,
    "reader_serial": 24011019,
}


def _blank_snapshot() -> dict:
    return {
        "connected": False,
        "link": "Disconnected",
        "reader": "—",
        "reader_code": None,
        "tray": "Unknown",
        "busy": False,
        "ready": False,
        "reading": False,
        "csv_ready": False,
        "csv_name": "",
        "plate": None,
        "last_command": "",
        "error": None,
    }


def _log(msg: str) -> None:
    print(f"[plate] {msg}", flush=True)


def _as_int(value, label: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label} is missing in {CONFIG_FILE.name}.")
    try:
        return int(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{label} in {CONFIG_FILE.name} must be an integer.") from e


def load_config() -> dict:
    """Read plate_reader.json, creating a placeholder file when it is absent."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.is_file():
        CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
        raise ValueError(
            f"Created {CONFIG_FILE.name}. Set com_port (serial) or reader_serial (usb), then connect again."
        )
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{CONFIG_FILE.name} is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{CONFIG_FILE.name} must be a JSON object.")

    reader_name = str(data.get("reader_name") or DEFAULT_CONFIG["reader_name"]).strip()
    communication = str(data.get("communication") or "serial").strip().lower()
    if communication not in ("serial", "usb"):
        raise ValueError("communication must be 'serial' or 'usb'.")

    baud_raw = data.get("baud_rate", DEFAULT_CONFIG["baud_rate"])
    baud_rate = int(DEFAULT_CONFIG["baud_rate"]) if baud_raw in (None, "") else _as_int(baud_raw, "baud_rate")
    com_port = None
    reader_serial = None
    if communication == "serial":
        com_port = _as_int(data.get("com_port"), "com_port")
    else:
        reader_serial = _as_int(data.get("reader_serial"), "reader_serial")

    return {
        "reader_name": reader_name,
        "communication": communication,
        "com_port": com_port,
        "baud_rate": baud_rate,
        "reader_serial": reader_serial,
    }


def _import_biotek():
    plate_dir = str(PLATE_READER_DIR)
    if plate_dir not in sys.path:
        sys.path.insert(0, plate_dir)
    from biotek_driver import Biotek

    return Biotek


def _load_builders():
    plate_dir = str(PLATE_READER_DIR)
    if plate_dir not in sys.path:
        sys.path.insert(0, plate_dir)
    from biotek_driver.xml_builders.partial_plate_builder import build_bti_partial_plate_xml
    from biotek_driver.xml_builders.procedure_builder import build_absorbance_procedure_xml
    from biotek_driver.xml_builders.protocol_builder import build_bti_protocol_xml

    return {
        "procedure": build_absorbance_procedure_xml,
        "protocol": build_bti_protocol_xml,
        "partial": build_bti_partial_plate_xml,
    }


def _not_ready_message(code: int) -> str:
    if code == -1:
        return "Reader is busy."
    if code == -2 or code == -513:
        return "Reader is not communicating." if code == -2 else "Reader is not communicating (-513)."
    if code == -3:
        return "Reader is not configured."
    return f"Reader is not ready ({code})."


def _comm_failure_message(code: int) -> str:
    if code == -513:
        return "Reader is not communicating (-513)."
    try:
        plate_dir = str(PLATE_READER_DIR)
        if plate_dir not in sys.path:
            sys.path.insert(0, plate_dir)
        from biotek_driver.utils.bti_status_codes import get_error_message
        text = get_error_message(code)
    except Exception:
        text = f"Reader communication failed ({code})."
    if text.startswith("Unknown error code"):
        return f"Reader is not communicating ({code})."
    return f"{text} ({code})."


def validate_protocol(payload: dict | None) -> dict:
    """Check wavelengths and wells before a read is queued."""
    if not isinstance(payload, dict):
        raise ValueError("Protocol is missing.")
    raw_waves = payload.get("wavelengths")
    if not isinstance(raw_waves, list) or not raw_waves:
        raise ValueError("Add at least one wavelength.")
    wavelengths = []
    for wave in raw_waves:
        if isinstance(wave, bool):
            raise ValueError("Wavelengths must be integers from 200 to 999.")
        try:
            number = int(wave)
        except (TypeError, ValueError) as e:
            raise ValueError("Wavelengths must be integers from 200 to 999.") from e
        if number < 200 or number > 999:
            raise ValueError("Wavelengths must be integers from 200 to 999.")
        wavelengths.append(number)

    raw_wells = payload.get("wells")
    if not isinstance(raw_wells, list) or not raw_wells:
        raise ValueError("Select at least one well.")
    wells = []
    for well in raw_wells:
        text = str(well or "").strip().upper()
        if not WELL_RE.match(text):
            raise ValueError(f"Invalid well: {well}.")
        if text not in wells:
            wells.append(text)
    if len(wells) != FULL_PLATE_COUNT and _rectangle(wells) is None:
        raise ValueError("Select one rectangular block of wells. The reader scans a single block per read.")
    return {
        "wavelengths": wavelengths,
        "wells": wells,
        "full_plate": len(wells) == FULL_PLATE_COUNT,
    }


def _rectangle(wells: list[str]) -> tuple[str, str] | None:
    coords = []
    for well in wells:
        coords.append((ord(well[0]) - ord("A"), int(well[1:])))
    unique = set(coords)
    rows = [row for row, _col in unique]
    cols = [col for _row, col in unique]
    row0, row1 = min(rows), max(rows)
    col0, col1 = min(cols), max(cols)
    if len(unique) != (row1 - row0 + 1) * (col1 - col0 + 1):
        return None
    return f"{chr(ord('A') + row0)}{col0}", f"{chr(ord('A') + row1)}{col1}"


def _at(values, index):
    if not isinstance(values, list) or index >= len(values):
        return None
    return values[index]


def _indexes_are_zero_based(rows, cols) -> bool:
    """Gen5 sends 0–7 and 0–11. A 1-based batch never contains 0."""
    for value in list(rows or []) + list(cols or []):
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number <= 0:
            return True
    return False


def _well_label(row, col, zero_based: bool) -> str:
    try:
        row_n = int(row)
        col_n = int(col)
    except (TypeError, ValueError):
        return ""
    if zero_based:
        row_n += 1
        col_n += 1
    if row_n < 1 or row_n > 8 or col_n < 1 or col_n > 12:
        return ""
    return f"{chr(ord('A') + row_n - 1)}{col_n}"


def _absorbance_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _plate_map(points: list[tuple], wavelengths: list) -> dict | None:
    """Group measured absorbances by wavelength and well."""
    order = []
    for nm in wavelengths:
        if nm not in order:
            order.append(nm)
    wells_by_nm: dict = {}
    for well, nm, value in points:
        number = _absorbance_number(value)
        if number is None or not well:
            continue
        if nm not in wells_by_nm:
            wells_by_nm[nm] = {}
            if nm not in order:
                order.append(nm)
        wells_by_nm[nm][str(well)] = number
    if not order:
        return None
    return {
        "wavelengths": order,
        "values": {str(nm): dict(wells_by_nm.get(nm) or {}) for nm in order},
    }


def _csv_absorbance(number) -> str:
    text = f"{float(number):.6f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-") else "0"


def _write_plate_csv(writer, points: list[tuple], wavelengths: list) -> None:
    """One 8x12 block per wavelength, with a footer naming that wavelength."""
    plate = _plate_map(points, wavelengths) or {"wavelengths": list(wavelengths), "values": {}}
    order = plate["wavelengths"] or list(wavelengths)
    if not order:
        order = [""]
    for index, nm in enumerate(order):
        if index:
            writer.writerow([])
        cells = (plate["values"] or {}).get(str(nm), {})
        writer.writerow([""] + list(range(1, 13)))
        for row in "ABCDEFGH":
            line = [row]
            for col in range(1, 13):
                line.append(_csv_absorbance(cells[f"{row}{col}"]) if f"{row}{col}" in cells else "")
            writer.writerow(line)
        writer.writerow(["Absorbance (nm)", nm])


def _wavelength_nm(index, wavelengths: list[int]):
    try:
        number = int(index)
    except (TypeError, ValueError):
        return wavelengths[0] if len(wavelengths) == 1 else ""
    if 1 <= number <= len(wavelengths):
        return wavelengths[number - 1]
    if 0 <= number < len(wavelengths):
        return wavelengths[number]
    return ""


class PlateReaderSession:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._reader = None
        self._pending_tray: str | None = None
        self._expect_eject = False
        self._experiment = None
        self._plate = None
        self._monitor = None
        self._wavelengths: list[int] = []
        self._points: list[tuple] = []
        self._protocol_xml = ""
        self._aborting = False
        self._snap = _blank_snapshot()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="gen5-com", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=8.0)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._snap)

    def submit(self, command: str, payload: dict | None = None, timeout: float = COMMAND_WAIT_S) -> tuple[int, dict]:
        command = (command or "").strip()
        if command not in COMMANDS:
            snap = self.snapshot()
            msg = "Unknown command." if command else "Missing command."
            snap["error"] = msg
            snap["last_command"] = msg
            return 400, snap
        spec = None
        if command == "start_read":
            try:
                spec = validate_protocol(payload)
            except ValueError as e:
                snap = self.snapshot()
                snap["error"] = str(e)
                snap["last_command"] = str(e)
                return 400, snap
            snap = self.snapshot()
            if snap.get("reading") or self._monitor is not None:
                snap["error"] = "A read is already in progress."
                snap["last_command"] = snap["error"]
                return 409, snap
            if not snap.get("ready"):
                snap["error"] = "Reader is not ready."
                snap["last_command"] = snap["error"]
                return 409, snap
        item = {"command": command, "done": threading.Event(), "status": 200, "spec": spec}
        self._queue.put(item)
        if not item["done"].wait(timeout):
            snap = self.snapshot()
            if not snap.get("last_command"):
                snap["last_command"] = "Command still running"
            return 200, snap
        return int(item["status"]), self.snapshot()

    def _loop(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    item = self._queue.get(timeout=1.0)
                except queue.Empty:
                    self._refresh()
                    continue
                try:
                    self._handle(item)
                except Exception as e:
                    _log(f"command failed: {e}")
                    self._update(error=str(e), last_command=str(e), busy=False, ready=False)
                    item["status"] = 500
                finally:
                    item["done"].set()
        finally:
            self._release_reader()

    def _handle(self, item: dict) -> None:
        command = item["command"]
        if command == "connect":
            item["status"] = self._connect()
        elif command == "disconnect":
            item["status"] = self._disconnect()
        elif command == "carrier_out":
            item["status"] = self._carrier("out")
        elif command == "carrier_in":
            item["status"] = self._carrier("in")
        elif command == "start_read":
            item["status"] = self._start_read(item.get("spec") or {})
        elif command == "abort_read":
            item["status"] = self._abort_read()

    def _update(self, **fields) -> None:
        with self._lock:
            self._snap.update(fields)

    def _connect(self) -> int:
        if self._reader is not None:
            self._refresh()
            self._update(last_command="Already connected.")
            return 200
        try:
            cfg = load_config()
        except (OSError, ValueError) as e:
            msg = str(e)
            _log(msg)
            self._update(
                connected=False,
                link="Disconnected",
                reader="—",
                reader_code=None,
                busy=False,
                ready=False,
                error=msg,
                last_command=msg,
            )
            return 200
        self._update(last_command="Connecting…", error=None, busy=True, ready=False)
        try:
            Biotek = _import_biotek()
            self._reader = Biotek(
                reader_name=cfg["reader_name"],
                com_port=cfg["com_port"],
                baud_rate=cfg["baud_rate"],
                reader_serial=cfg["reader_serial"],
                communication=cfg["communication"],
            )
            comm_code = int(getattr(self._reader, "communication_code", 1))
            if comm_code != 1:
                msg = _comm_failure_message(comm_code)
                _log(msg)
                self._release_reader()
                self._update(
                    connected=False,
                    link="Not communicating",
                    reader="—",
                    reader_code=comm_code,
                    busy=False,
                    ready=False,
                    error=msg,
                    last_command=msg,
                )
                return 200
        except Exception as e:
            self._release_reader()
            gc.collect()
            msg = str(e)
            _log(f"connect failed: {msg}")
            self._update(
                connected=False,
                link="Disconnected",
                reader="—",
                reader_code=None,
                busy=False,
                ready=False,
                error=msg,
                last_command=msg,
            )
            return 200
        self._pending_tray = None
        self._expect_eject = False
        self._update(connected=True, tray="Unknown", last_command="Connected", error=None)
        self._refresh()
        _log("connected")
        return 200

    def _disconnect(self) -> int:
        if self._monitor is not None or self._experiment is not None:
            self._drain()
            self._write_outputs()
        kept_ready = bool(self.snapshot().get("csv_ready"))
        kept_name = self.snapshot().get("csv_name") or ""
        kept_plate = self.snapshot().get("plate")
        self._release_reader()
        snap = _blank_snapshot()
        snap["last_command"] = "Disconnected"
        snap["csv_ready"] = kept_ready
        snap["csv_name"] = kept_name
        snap["plate"] = kept_plate
        with self._lock:
            self._snap = snap
        _log("disconnected")
        return 200

    def _release_reader(self) -> None:
        """Drop the Gen5 COM object on this thread so Gen5 can exit."""
        self._close_experiment()
        reader = self._reader
        self._reader = None
        self._pending_tray = None
        self._expect_eject = False
        if reader is None:
            return
        app = getattr(reader, "app", None)
        if app is not None:
            app._com_object = None
            reader.app = None
        del reader
        del app
        gc.collect()
        try:
            import pythoncom
            pythoncom.CoUninitialize()
        except Exception as e:
            _log(f"release reader: {e}")
        _log("released reader")

    def _carrier(self, direction: str) -> int:
        if self._reader is None:
            msg = "Reader is not connected."
            self._update(error=msg, last_command=msg, ready=False, busy=False)
            return 409
        try:
            code = int(self._reader.get_reader_status())
        except Exception as e:
            msg = str(e)
            self._update(link="Not communicating", error=msg, last_command=msg, ready=False, busy=False)
            return 409
        self._note_status(code)
        if code != 0:
            msg = _not_ready_message(code)
            self._update(error=msg, last_command=msg, ready=False)
            return 409
        opening = direction == "out"
        self._expect_eject = False
        self._pending_tray = direction
        self._update(
            tray="Moving",
            busy=True,
            ready=False,
            reader="Busy",
            error=None,
            last_command="Opening tray" if opening else "Closing tray",
        )
        try:
            if opening:
                self._reader.app.carrier_out()
            else:
                # Empty-tray test: CarrierIn, not CarrierInEx with a plate type.
                self._reader.app.carrier_in()
        except Exception as e:
            self._pending_tray = None
            msg = str(e)
            _log(msg)
            self._update(error=msg, last_command=msg, busy=False)
            self._refresh()
            return 500
        self._refresh()
        snap = self.snapshot()
        if snap.get("tray") in ("Open", "Closed"):
            self._update(last_command="Tray open" if opening else "Tray closed", error=None)
        return 200

    def _refresh(self) -> None:
        if self._reader is None:
            return
        if self._poll_read():
            return
        try:
            code = int(self._reader.get_reader_status())
        except Exception as e:
            self._update(
                link="Not communicating",
                reader="—",
                busy=False,
                ready=False,
                error=str(e),
            )
            return
        self._note_status(code)

    def _note_status(self, code: int) -> None:
        link = "Connected"
        reader = "Idle"
        busy = False
        error = None
        tray = None
        last_command = None
        if code == 0:
            if self._pending_tray == "out":
                tray = "Open"
                self._pending_tray = None
                self._expect_eject = False
            elif self._pending_tray == "in":
                tray = "Closed"
                self._pending_tray = None
                self._expect_eject = False
            elif self._expect_eject:
                # This Gen5 ejects the carrier when a read finishes. It does not report position.
                tray = "Open"
                self._expect_eject = False
                last_command = "Read complete. Tray opened."
        elif code == -1:
            reader = "Busy"
            busy = True
            if self._pending_tray or self._expect_eject:
                tray = "Moving"
            if self._expect_eject and not self._pending_tray and self.snapshot().get("tray") != "Moving":
                last_command = "Read complete. Tray opening."
        elif code == -2:
            link = "Not communicating"
            reader = "—"
            error = "Reader is not communicating."
        elif code == -3:
            link = "Not communicating"
            reader = "—"
            error = "No reader has been configured."
        else:
            reader = "—"
            error = f"Reader status {code}."
        fields = {
            "connected": True,
            "link": link,
            "reader": reader,
            "reader_code": code,
            "busy": busy or self._pending_tray is not None,
            "ready": code == 0 and self._pending_tray is None and self._monitor is None,
            "error": error,
        }
        if tray:
            fields["tray"] = tray
        if last_command:
            fields["last_command"] = last_command
        self._update(**fields)

    def _start_read(self, spec: dict) -> int:
        if self._reader is None or self._monitor is not None:
            msg = "Reader is not ready." if self._reader is None else "A read is already in progress."
            self._update(error=msg, last_command=msg, ready=False)
            return 409
        try:
            code = int(self._reader.get_reader_status())
        except Exception as e:
            msg = str(e)
            self._update(link="Not communicating", error=msg, last_command=msg, ready=False, busy=False)
            return 409
        if code != 0:
            msg = _not_ready_message(code)
            self._update(error=msg, last_command=msg, ready=False)
            return 409

        self._wavelengths = list(spec.get("wavelengths") or [])
        self._points = []
        self._aborting = False
        self._protocol_xml = ""
        experiment = None
        try:
            builders = _load_builders()
            procedure = builders["procedure"](
                use_lid=False,
                wavelengths=self._wavelengths,
                wells="Full Plate",
                well_selection=None if spec.get("full_plate") else "Runtime",
            )
            if procedure.lstrip().startswith("<?xml"):
                procedure = procedure.split("?>", 1)[1].lstrip()
            self._protocol_xml = builders["protocol"](
                protocol_type="Standard",
                custom_procedure_xml=procedure,
            )
            self._reader.app.data_export_enabled = True
            experiment = self._reader.app.new_experiment_ex(1, self._protocol_xml)
            self._experiment = experiment
            plates = experiment.plates
            plate = plates.add() if plates is not None else None
            if plate is None:
                raise RuntimeError("Gen5 did not add a plate.")
            self._plate = plate
            if not spec.get("full_plate"):
                block = _rectangle(spec.get("wells") or [])
                if block:
                    partial = builders["partial"](single_block=True, first_well=block[0], last_well=block[1])
                else:
                    partial = builders["partial"](single_block=False, wells=spec.get("wells") or [])
                plate.set_partial_plate(partial)
            monitor = plate.start_read()
            if monitor is None:
                raise RuntimeError("Gen5 did not start the read.")
            self._monitor = monitor
        except Exception as e:
            msg = str(e)
            _log(f"start read failed: {msg}")
            self._close_experiment()
            self._update(error=msg, last_command=msg, reading=False, busy=False, ready=False)
            self._refresh()
            return 200

        self._update(
            reading=True,
            busy=True,
            ready=False,
            reader="Reading",
            error=None,
            last_command="Read started",
            plate=None,
        )
        _log("read started")
        return 200

    def _abort_read(self) -> int:
        if self._plate is None or self._monitor is None:
            msg = "No read is in progress."
            self._update(error=msg, last_command=msg)
            return 409
        try:
            self._aborting = True
            self._plate.abort_read()
        except Exception as e:
            self._aborting = False
            msg = str(e)
            self._update(error=msg, last_command=msg)
            return 500
        self._update(last_command="Aborting read", error=None, reading=True, busy=True, ready=False)
        return 200

    def _poll_read(self) -> bool:
        if self._monitor is None:
            return False
        self._drain()
        try:
            active = bool(self._monitor.read_in_progress)
        except Exception as e:
            _log(f"read monitor: {e}")
            active = False
        if active:
            self._update(reading=True, busy=True, ready=False, reader="Reading", error=None)
            return True
        label = "Read aborted" if self._aborting else "Read complete"
        self._aborting = False
        self._finish_read(label)
        return True

    def _finish_read(self, label: str) -> None:
        self._drain()
        self._monitor = None
        csv_name = self._write_outputs()
        self._close_experiment()
        self._expect_eject = label == "Read complete"
        fields = {"reading": False, "last_command": label, "error": None}
        if csv_name:
            fields["csv_ready"] = True
            fields["csv_name"] = csv_name
        self._update(**fields)
        if self._reader is not None:
            try:
                self._note_status(int(self._reader.get_reader_status()))
            except Exception as e:
                _log(f"status after read: {e}")
            self._update(reading=False, error=None)
        _log(label)

    def _publish_plate(self) -> None:
        plate = _plate_map(self._points, self._wavelengths)
        if plate is not None:
            self._update(plate=plate)

    def _drain(self) -> None:
        plate = self._plate
        if plate is None:
            return
        changed = False
        for _ in range(30):
            try:
                _status, data = plate.get_raw_data()
            except Exception as e:
                _log(f"raw data: {e}")
                if changed:
                    self._publish_plate()
                return
            if not isinstance(data, dict):
                break
            values = data.get("value") or []
            if not values:
                break
            rows = data.get("row") or []
            cols = data.get("column") or []
            indexes = data.get("wavelength_index") or []
            zero_based = _indexes_are_zero_based(rows, cols)
            for i, value in enumerate(values):
                if value is None or value == "":
                    continue
                well = _well_label(_at(rows, i), _at(cols, i), zero_based)
                if not well:
                    continue
                self._points.append((well, _wavelength_nm(_at(indexes, i), self._wavelengths), value))
                changed = True
        if changed:
            self._publish_plate()

    def _write_outputs(self) -> str:
        READS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_path = READS_DIR / f"{stamp}.csv"
        try:
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                _write_plate_csv(csv.writer(handle), self._points, self._wavelengths)
            if self._protocol_xml:
                (READS_DIR / f"{stamp}.xml").write_text(self._protocol_xml, encoding="utf-8")
        except OSError as e:
            _log(f"csv write failed: {e}")
            return ""
        self._publish_plate()
        _log(f"wrote {csv_path.name} ({len(self._points)} points)")
        return csv_path.name

    def _close_experiment(self) -> None:
        experiment = self._experiment
        self._experiment = None
        self._plate = None
        self._monitor = None
        self._aborting = False
        if experiment is None:
            return
        try:
            experiment.close()
        except Exception as e:
            _log(f"close experiment: {e}")

    def csv_file(self, name: str | None = None) -> Path | None:
        with self._lock:
            stored = self._snap.get("csv_name") or ""
        chosen = Path(str(name or stored)).name
        if not chosen or Path(chosen).suffix.lower() != ".csv":
            return None
        path = (READS_DIR / chosen).resolve()
        if path.parent != READS_DIR.resolve() or not path.is_file():
            return None
        return path


SESSION = PlateReaderSession()


def start() -> None:
    try:
        if not CONFIG_FILE.is_file():
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
            _log(f"wrote {CONFIG_FILE}")
    except OSError as e:
        _log(f"config write failed: {e}")
    SESSION.start()


def stop() -> None:
    SESSION.stop()


def snapshot() -> dict:
    return SESSION.snapshot()


def submit(command: str, payload: dict | None = None) -> tuple[int, dict]:
    return SESSION.submit(command, payload)


def csv_file(name: str | None = None) -> Path | None:
    return SESSION.csv_file(name)
