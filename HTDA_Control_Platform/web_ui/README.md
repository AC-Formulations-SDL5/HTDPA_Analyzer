# HTDA Flow Dashboard (PC-hosted UI)

The live dashboard runs on the **lab PC**, not on the ESP. Edit `index.html`, `style.css`, or `app.js` and refresh the browser — no Arduino re-flash for UI tweaks.

Phase 2 applies the HTDA warm glassmorphism theme (DM Sans, frosted cards, orange accent). Start both processes with `python run_htda.py` from the repo root.

After changing **ESP API handlers** in `FlowSensor_UI_ESP8266/web.h`, flash the board once.

## Startup (every session)

1. Power the flow board (ESP on Wi‑Fi as `HTDA-Flow.local`).
2. From the **repo root**, start dashboard + pump together:
   ```bash
   python run_htda.py
   ```
   Windows: double-click `start_htda.bat`. On this PC open **http://localhost:8765** (browser may open automatically).

3. If the Teckin strip is set up, use the topbar **Heater** / **Pump** switches (after assigning those roles in Power), then press **Start**.

4. If the Raspberry Pi camera is set up (`camera/README.md`), open **Livestream → Show live view**. Stop or leave that tab when you are done. The picture is off until you press Show on that computer.

Other laptops on the **same lab Wi-Fi** can use the LAN URL printed at startup (IP and/or `http://<this-PC-name>.local:8765`). Bookmark one of those; it stays usable as long as this PC is on the network with the dashboard running. `localhost` only works on the machine that launched `run_htda.py`.

To run the two programs separately (debugging):

```bash
python web_ui/server.py
python Syringe_pump/main_run_ui.py
```

Pump motion requires `main_run_ui.py` (via the launcher or on its own). The dashboard serializes each Start, validates settings and assigned outlet power, then sends one ESP `/run` request; the ESP rejects a busy pump, opens the run log, and only then sets pump state to RUNNING. Stop requests immediate Tic halt + safe-start and recording stop; the ESP closes the log when the motor process reports IDLE. The motor script is what talks to the Tic over USB. Pump cycle logs appear in the same launcher terminal as `[pump]` / `[tic]` lines.

### RMSP V4 one-switch pump

The syringe axis is the **RMSP V4** leadscrew (4 mm lead, max stroke **48 mm**). Homing uses a single **TX** limit switch (active-low). Soft far end is the programmed stroke. All motion params (cruise / approach RPM, slow zone, startup search, overrun, accel/decel) are in the dashboard **Settings** gear under **V4 motion / homing**. Faults from `check_setup` or motion abort show in red under **Pump Status**.

**Edit connections** in [`Syringe_pump/pump_connection.py`](../Syringe_pump/pump_connection.py): `TICCMD_PATH_WINDOWS` / `TICCMD_PATH_MACOS`, optional `TIC_SERIAL_NUMBER` (`ticcmd -d`), and ESP host fallbacks. The Tic is USB via `ticcmd` (serial number), not a classic COMx string. Override the ESP URL with `HTDA_ESP_HOST`.

**Tic Control Center checklist (one-time):**
- Product: Tic T500, control mode Serial / I²C / USB
- TX = only limit switch, **Active high cleared** (active-low home)
- Automatic homing **disabled**
- Soft error response must **stop** the motor (not go-to-position)

After changing ESP pump fields in `FlowSensor_UI_ESP8266/web.h`, **reflash** the flow board so Settings sync works.

If either the dashboard or the pump process crashes, `run_htda.py` restarts that process (up to 5 times in 60 seconds). Ctrl+C still stops both.

If you clicked **Yes** after a run, last-run flow/temperature QC is loaded from the ESP CSV (`GET /api/last_run_qc`).

## Power (4 outlets + USB)

The lightning **Power** button in the topbar opens a glass sheet with five switches: sockets **1–4** along the brick, **5 = USB**. The lab PC and flow board stay on separately. Key Metrics stays full width under the plots. There is no extra page tab.

- **Topbar:** **Start** / **Stop** stay visible (including on a phone). Compact **Heater** and **Pump** switches always show; assign those roles in Power or tap a missing control to open the sheet. Status pills report flow-board reachability and each channel’s I2C link (`OK` / `No data`). If auto-off is armed, an **Auto-off H:MM:SS** chip shows the same countdown as every other browser; tap it (or the lightning icon) to open the Power sheet. Gear and logo are unchanged.
- Rename any outlet on the sheet; pick a **role** (Spare / Heater / Syringe pump / USB). Names and roles are stored on this lab PC (`web_ui/data/outlets.json`) so LAN and Tailscale browsers share the same labels.
- At most one outlet can be Heater and one Syringe pump (choosing a new one clears the old).
- Manual **Off** for the Syringe pump outlet is blocked while the pump is running (HTTP 409). Other outlets are not. Auto-off is allowed to cut the pump outlet after a graceful stop.
- **Start** is checked and serialized on the dashboard PC. It is blocked if the pump is not confirmed IDLE, or if an assigned Heater or Syringe pump outlet is Off or unreachable. If you have not set those roles yet, outlet checks are skipped.
- Turning an outlet On does **not** start an experiment.

### Auto-off

One timer, not five clocks. In the Power sheet, pick hours and minutes, check which outlets to cut (**Select all** is available), then **Arm auto-off**. Default checks are the Heater and Syringe pump outlets if those roles are set.

The deadline lives on the **lab PC** (`web_ui/data/power_timer.json`). Browsers only arm, cancel, and display `remaining_s` from `GET /socket/status` (the same 1 s poll as everything else). Phone clocks do not matter. Tailscale clients see the same remaining time.

When the timer fires, the dashboard requests a graceful pump stop and waits up to 120 s for confirmed IDLE before switching selected outlets. If IDLE cannot be confirmed, the pump outlet is left On and the partial failure is shown to every browser. Other selected outlets can still turn Off when the pump role identifies its outlet; if no pump outlet is assigned, selected outlets stay On because the motor's power source is unknown. Cancel clears the deadline without cutting power.

Duration must be between **1 minute** and **72 hours**. Confirm copy warns that outlets will still cut if a run is going.

The lab PC must stay awake: Windows sleep pauses this countdown. See **Always-on** below.

Pairing (one-time, on the lab PC) is in **[smart_socket/README.md](../smart_socket/README.md)**. You need `tinytuya` and a gitignored `smart_socket/device.json`.

```bash
python -m pip install tinytuya
python -m smart_socket.socket_control status
python -m smart_socket.socket_control on 3
python -m smart_socket.socket_control off 3
```

Until `device.json` exists, Power rows stay disabled and Start/Stop still work.

## Tabs

| Tab | Role |
|-----|------|
| **Home** | Live flow, pump, logging, Key Metrics (Start/Stop and Power are in the topbar) |
| **Livestream** | USB Pi camera. Show/Stop and Low/Medium/High quality are shared across browsers; leaving the tab or closing one browser only detaches that viewer. Gear applies focus/exposure live |
| **Plate Reader** | Epoch 2 connect / tray / absorbance (Gen5 on this PC) |
| **Opentrons** | OT-2 plan, run, and calibration test bank |
| **Process Data** | Manual OD + sampling-corrected %release (WATER curve) |
| **History** | Saved experiments on this lab PC (`web_ui/data/experiments.json`) |
| **Demo** | Beginner-friendly visual guide and links for connecting remotely over Tailscale from phones, tablets, and laptops |

After the pump returns to **IDLE** (Stop or finished cycles), an unskippable prompt asks if you have spectroscopy data, then whether to open Process Data.

### Opentrons Calibration Tests

The Opentrons tab includes tip pickup, lid removal/replacement (slot 3 ↔ slot 6
only), single-channel sample/dispense, media refill, and a single-cycle test.
They use the same deck and movement routines as the experiment, with inspection
pauses and a separate 30-300 uL water-transfer setting. Confirm each test's
physical starting state before launch; use the existing Run panel controls for
inspection pauses. Connect/Disconnect are a soft dashboard claim—Disconnect
frees the session after a finished or failed run so you can reconnect; use Stop
if the robot is still moving. Live robot runs still block launching another
protocol. Starting a test clears experiment calibration acceptance and deck
confirmation; passing a test never accepts them automatically. Website Stop is
not an emergency stop.

Download any test directly from the tab, or use the committed, self-contained
[protocol bank and calibration guide](../OT_Protocls/calibration/README.md).
Standard robot calibration remains in the Opentrons App. Per-run labware offsets
from that App are not automatically transferred to dashboard-created runs.
The official Greiner 382 uL plate definition is bundled in the repository and
embedded in tests, experiments, and setup protocols. Verify the physical plate
matches its listed catalogue numbers before use. The bank guide includes the
upstream source, repeatable simulator checks, and an operator acceptance checklist.

Release math (v4, single endpoint plate read immediately after CH4 n=24):

1. Reconstruct the well as if read at collection: `A_well = OD_raw / (1 - k * sqrt(elapsed))`, `k = 0.005144 min^(-1/2)`, `elapsed = T_read - t_collection`, `T_read = 24 * interval + 1.5`.
2. Subtract the t=0 per-channel blank (no decay applied to the blank). Round `A0 = A_well - blank` to 3 decimal places.
3. `C = A0 / 0.12696` (WATER OLS through origin; PBS unused).
4. `Q_n = V * C_n + 0.25 * sum(C_prev)`; `% release = Q_n / 250 * 100`.

Characterization plots on Process Data show the origin-anchored standard curve (R² = 0.965) and the joint decay model (R² = 0.9997). Q+/Q- and temperature are QC only.

## Always-on (Windows lab PC)

Do this on the PC that runs `start_htda.bat`. No extra software.

1. Keep the PC on **wall power**.
2. **Settings → System → Power**:
   - Sleep when plugged in: **Never**
   - Screen off: your choice
   - Hibernate: **Off**
3. **Control Panel → Power Options → Change plan settings → Change advanced power settings**:
   - Sleep → Sleep after: **Never**; Hibernate after: **Never**; Allow hybrid sleep: **Off**
   - USB settings → USB selective suspend: **Disabled** (stops the Tic motor vanishing)
4. Auto-start at login:
   - Press Win+R, type `shell:startup`, Enter
   - Make a shortcut to **`start_htda_autostart.bat`** in that folder
   - Or Task Scheduler → Create Task → trigger **At log on** → action: that same `.bat` file, “Start in” = the repo folder
5. Optional: Windows auto-login for the lab account, so a power blip comes back unattended. Only if the lab is comfortable with that.

**Test:** reboot, wait two minutes, open http://localhost:8765. Dashboard and pump should both be running. The autostart `.bat` sets `HTDA_UI_OPEN_BROWSER=0` so a browser does not pop on the bench. Auto-off only counts while this PC is awake.

Do **not** install NSSM or a Windows service. The Tic USB motor does not work reliably as a background service.

Keep a physical wall cut-off or E-stop for the heater/pump that does not depend on this website.

## Remote access (Tailscale)

The dashboard has **no password**. Do not port-forward or put it on a public URL.

1. On the lab PC, install [Tailscale](https://tailscale.com/download) and sign in (university email is fine).
2. On your phone and laptop, install Tailscale and sign in to the **same** account.
3. In Tailscale on the lab PC, note the machine name (example: `lab-pc`).
4. From your phone on cellular (not lab Wi-Fi), open `http://lab-pc:8765` (use the real name). Same dashboard as in the lab, including the Power sheet, topbar Start/Stop, the auto-off countdown (the lab PC is counting, not the phone), and **Livestream** after you press Show on that phone.

You can also open the **Demo** tab in the dashboard for an interactive, step-by-step connection guide with 1-click link copying and download links for iOS, Android, Mac, and Windows.

If the page does not load: on the phone Tailscale app, confirm both devices show as connected.

## Environment

| Variable | Default | Purpose |
|----------|---------|---------|
| `HTDA_ESP_HOST` | (auto) | Force ESP base URL, e.g. `http://192.168.10.171` |
| `HTDA_CAM_HOST` | `http://10.12.194.1:8000` | Force Pi camera base URL (USB gadget) |
| `HTDA_UI_PORT` | `8765` | Dashboard port |
| `HTDA_UI_OPEN_BROWSER` | `1` | Set `0` to skip auto-open (use `start_htda_autostart.bat`) |

Windows: double-click `start_htda.bat` (both, opens browser). `start_htda_autostart.bat` is the unattended version. `web_ui/start_ui.bat` starts the dashboard only.

Python extra for Power: `tinytuya` (`pip install -r requirements.txt`).

## Architecture

```text
Browser → localhost:8765 (this PC), LAN IP, or Tailscale name:8765
       → ESP /api, /pump/*, /start, /stop, …
       → Teckin strip /socket/*  (outlets 1-4 + USB; timer on this PC)
       → GET /camera  (Pi USB gadget at 10.12.194.1:8000; only while Show is on)
main_run_ui.py → ESP /api/pump (direct, parallel)
              → Tic USB (motor)
```

`http://HTDA-Flow.local` serves API only plus a short text landing page.
