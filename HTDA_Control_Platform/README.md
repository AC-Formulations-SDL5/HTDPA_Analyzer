# HTDA Control Platform (revision)

This folder holds the laboratory control software developed during manuscript revision. A single PC-hosted web dashboard runs the whole HTDPA bench:

![HTDA control dashboard, Home tab (dummy data)](../media/HTDA_Control_Dashboard.png)

Screenshots of the Opentrons and Plate Reader tabs, also with dummy data, are in the [top-level README](../README.md#lab-control-platform-revision).

| Subsystem | What it does | Code |
| --- | --- | --- |
| **Camera and live-streaming** | A Raspberry Pi Zero 2 W camera, connected to the lab PC over one USB cable, streams MJPEG at 720p (15/30/56 fps). Every browser viewing the **Livestream** tab shares one stream. Focus and exposure can be changed while streaming. | [`camera/`](camera/), `web_ui/camera.js`, `/camera*` routes in `web_ui/server.py` |
| **OT-2 control and protocol editing** | The **Opentrons** tab lets you plan an experiment, then generates and checks a protocol and uploads it to the OT-2 through its HTTP API (port 31950). From there you can run, pause and stop it and watch its commands as they execute. A bank of calibration tests covers tips, lid, resin block, sample, media and a single cycle. | `web_ui/ot_planner.py`, `ot_compile.py`, `ot_session.py`, `ot_robot.py`, `otentrons.js`; [`OT_Protocls/`](OT_Protocls/), [`LabWare/`](LabWare/) |
| **Plate reader connection and visualization** | The **Plate Reader** tab drives a BioTek Epoch 2 through Gen5 (Windows COM): connect, tray, rectangular well selection and absorbance reads. It plots the results and exports them as CSV. The **Process Data** tab turns OD readings into % release that accounts for removed samples. | `web_ui/plate_reader_session.py`, [`plate_reader/biotek_driver/`](plate_reader/biotek_driver/), `web_ui/release.js` |
| **New pump and its dashboard** | The RMSP V6 leadscrew syringe pump is driven by a Pololu Tic T500 over USB, with one home limit switch. In the dashboard you set its motion parameters, start and stop runs, and watch flow rate and temperature from 4 channels live. Flow is recorded to CSV on the PC. A smart power strip switches the heater and pump outlets and can turn them off on a timer. | [`Syringe_pump/`](Syringe_pump/), [`FlowSensor_UI_ESP8266/`](FlowSensor_UI_ESP8266/), [`smart_socket/`](smart_socket/), `web_ui/app.js`, `web_ui/flow_recording.py` |

```text
Browser ──> lab PC :8765 (web_ui/server.py)
              ├─> ESP8266 flow board (flow, temperature, pump state)
              ├─> Raspberry Pi camera (USB gadget, 10.12.194.1:8000)
              ├─> OT-2 robot server (:31950)
              ├─> Gen5 / Epoch 2 plate reader (COM, same PC)
              └─> smart power strip (local Wi-Fi)
Syringe_pump/main_run_ui.py ──> ESP pump state ──> Tic T500 (USB) ──> pump motor
```

## Run

On the Windows PC connected to the instruments, from this folder:

```powershell
python -m pip install -r requirements.txt
python run_htda.py          # or double-click start_htda.bat
```

Then open <http://localhost:8765>. The launcher starts the dashboard and the pump process, and restarts either one if it crashes.

## Setup guides

Set up each piece of hardware once, using the guide written for it:

- [`web_ui/README.md`](web_ui/README.md): starting the dashboard, the tabs, pump operation, power and auto-off, keeping the PC on unattended, and remote access over Tailscale.
- [`camera/README.md`](camera/README.md): setting up the Raspberry Pi camera (USB gadget mode) and installing the streaming service.
- [`OT_Protocls/calibration/README.md`](OT_Protocls/calibration/README.md): the OT-2 calibration test bank and the operator's acceptance checklist.
- [`smart_socket/README.md`](smart_socket/README.md): pairing the smart power strip.

## Tests

These tests use mocks and do not need any instruments connected.

```powershell
python -m unittest Syringe_pump.test_pump_safety
cd web_ui; python -m unittest test_flow_recording test_plate_reader_wells test_shared_controls test_ot_calibration
```

At this snapshot, 7 checks in `test_ot_calibration` fail. They fail in the same way in the source repository, so copying did not cause them. One check finds that the committed calibration `.py` files have a text-encoding error (the dash in "channels 1–6" is garbled) and no longer match what the dashboard generates. The other finds that the hash of the bundled Greiner plate definition differs from the value pinned in the test. The dashboard generates its own calibration protocols, so it is not affected. The garbled dash comes from `ot_compile.py --write-test-bank`: it writes the files with `write_text()` and no `encoding="utf-8"`, so Windows saves them in its default code page. Use the **Download** button on the Opentrons tab to get a correct standalone test.

## Provenance

This folder is a snapshot of the laboratory repository `AC-Formulations-SDL5/HTD-PA`, branch `ianV3`, commit `d954d3b` (2026-12-11). It keeps the original layout so that every relative path still works. It differs from the source in these ways:

- The Wi-Fi name and password in `FlowSensor_UI_ESP8266/FlowSensor_UI_ESP8266.ino` are replaced with placeholders. Enter your own before flashing the board.
- Compiled Python caches and live runtime state (`web_ui/data/pump_live.json`) are removed.
- The superseded V4 pump driver (`pump_tic_v4.py`), early pump test scripts (`test1.py` to `test3.py`), a flow-rate notebook, an experiment log, and CAD duplicates of files already in [`../CAD_files/`](../CAD_files/) are left out.
- `pywin32` is added to `requirements.txt`, because the plate-reader connection needs it.

Local secrets and runtime data stay out of version control: `smart_socket/device.json`, plate-reader logs, and everything under `web_ui/data/` except `.gitkeep`.
