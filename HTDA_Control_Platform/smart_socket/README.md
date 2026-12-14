# Teckin smart strip (4 outlets + USB)

This folder talks to the wall strip over the **lab Wi-Fi**. It does **not** use the Smart Life cloud during normal use.

Sockets **1–4** run along the brick; **5** is USB. The lab PC and the flow board stay on separately. Do not turn the **syringe-pump** outlet Off while the pump is moving.

---

## What you do once (pairing)

Do this on the **lab PC**, on the **same Wi-Fi as the plug**. Close the Smart Life app while testing so it does not fight Python.

### 1. Install the helper

Open **Command Prompt**. Go to this project folder (the same place you already run `python run_htda.py`):

```text
cd path\to\HTD-PA
python -m pip install tinytuya
```

### 2. Find the plug on Wi-Fi

```text
python -m tinytuya scan
```

Wait up to a minute. Copy the plug’s **ID** (long code) and **IP** (like `192.168.10.50`).

- Finds nothing: PC and plug are on different Wi-Fi, or the plug is off. Fix that first.
- Finds a device but says **No local key**: that is normal. Continue.

### 3. Tuya website (one-time)

This is a free website, not the phone app. The phone app stays as-is.

1. On the lab PC browser open [https://iot.tuya.com](https://iot.tuya.com) and create a fr ee account.
2. **Cloud → Create Cloud Project**. Name it `HTDA`. Industry: Smart Home.
3. **Data Center:** pick the region that matches the Smart Life app (often **Western America** or **Central Europe**). Wrong region = no devices later.
4. When it asks which APIs to add, include **IoT Core**.
5. Open the project → **Devices** → **Link Tuya App Account** (wording varies).
6. Choose **Smart Life**, scan the **QR code with the Smart Life app**, confirm on the phone.
7. You should now see the Teckin plug in the device list. If the list is empty, the data center is wrong — delete the project, recreate it with another region, re-link.
8. On **Overview**, copy:
   - **Access ID / Client ID**
   - **Access Secret / Client Secret**

Stop and take a screenshot if any step fails. Do not guess.

### 4. Pull the local key

Still in Command Prompt, in the project folder:

```text
python -m tinytuya wizard
```

Paste Access ID and Access Secret. Say **yes** if it asks about linking the app. You want four values:

- `id`
- `key` (secret, like a password)
- `ip`
- `version` (`3.3`, `3.4`, or `3.5`)

Keep them in a notes file on the lab PC. Do not commit them to git.

If you ever **re-add the plug in Smart Life**, the key changes and you must run the wizard again.

### 5. Save the four values

Copy the example file and paste your numbers:

```text
copy smart_socket\device.json.example smart_socket\device.json
```

Then open `smart_socket\device.json` in Notepad and replace the placeholders. Save.

`device.json` is gitignored. Do not put the key in `device.json.example`.

### 6. Prove it before using the dashboard

```text
python -m smart_socket.socket_control status
```

You want `"ok": true` and a `"switches"` object with `1`–`5` true/false. Then test one socket (example: outlet 3):

```text
python -m smart_socket.socket_control on 3
python -m smart_socket.socket_control off 3
```

Watch that socket’s LED. If this fails, the dashboard Power buttons cannot work yet.

---

## After pairing: dashboard

Start as usual (`python run_htda.py`). The topbar lightning **Power** button opens the sheet (five outlet rows). **Start** / **Stop** live in the topbar; compact Heater / Pump switches appear after you assign those roles.

- Click a name to rename (saved on the lab PC; phones on Tailscale see the same name).
- Set **role** to Heater or Syringe pump to match the cable. One of each.
- Manual **Off** on the syringe-pump row is blocked while a run is in progress. Auto-off may still cut that outlet after a graceful stop.
- **Start** is blocked if Heater or Syringe pump is assigned and that row is Off.
- Turning an outlet On does **not** start an experiment.

**Auto-off** is one countdown on the lab PC, not in the browser. Arm hours/minutes and check which outlets to cut (or **Select all**). Every Tailscale client shows the same remaining time from `GET /socket/status`. The PC must stay awake.

Always-on lab PC and phone access: [web_ui/README.md](../web_ui/README.md) (Always-on and Remote access sections).
