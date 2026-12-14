# HTDA bench camera (USB)

This folder talks to the **Raspberry Pi in the 3D-printed camera mount**. That board is its own tiny computer with a ribbon camera. It is **not** a USB webcam.

USB here means: one cable carries **power and a tiny network**. You log in over that cable. The Pi still takes the picture. Steps 1–6 are USB login. Step 7 gives the Pi internet. Steps 8–10 put the live picture on the **Livestream** tab.

Do this on the **lab PC** (Windows). You can prove login on the Mac you used for Imager first, then repeat on the lab PC.

---

## If anything fails

**Stop at the step that broke. Do not skip ahead or guess.**

Record the following and send it to the lab maintainer:

1. The **step number**
2. The **exact command** you ran (if any)
3. The **full error text** (copy and paste; a screenshot is fine if there is no text)

That is enough to diagnose the problem.

---

## What “connected” looks like

USB login is done when **all** of these are true:

- The Pi is plugged into the lab PC with **one USB cable**
- Windows shows a new Ethernet-style adapter for the Pi
- `ssh camera@10.12.194.1` (or `htdpacam.local`) lets you type commands on the Pi
- `rpicam-hello --list-cameras` lists a camera

Livestream is done when `http://10.12.194.1:8000/health` shows `"ok": true` and **Livestream → Show live view** shows a picture.

---

## Before you start

Write these down from Imager (you already set them):

- **Hostname:** `htdpacam` (this card)
- **Username:** `camera`
- **Password:** the password you typed

Also:

- The board is a **Raspberry Pi Zero 2 W**. It has **two** lookalike **micro-USB** sockets next to mini-HDMI.
- For USB login you must use the socket **next to mini-HDMI** (often labelled **USB**). The corner socket (**PWR**) is power only. The computer will never see the Pi if you use PWR.
- Use a **data** cable. Charge-only cables fail this setup.
- Plug **directly into the computer**, not a cheap hub.
- **Do not** power the Pi from Teckin USB (outlet 5). That outlet can switch off.
- Leave **Raspberry Pi Connect** off. That is a cloud remote-desktop product, not this livestream.

---

## 1. Turn on USB gadget on the SD card

Imager did **not** show a Gadget switch. We add two lines on the card **before** the Pi boots for real.

1. Unplug the Pi if it is powered.
2. Take the microSD out of the Pi.
3. Put the card in the computer (the Mac you used for Imager is fine).
4. A disk named **`bootfs`** should appear. Open it.
5. Open the file **`user-data`** in TextEdit (Mac) or Notepad (Windows).

Look at the bottom of the file.

**If you already see a line `rpi:`**, add the gadget line **under** it with **two spaces** (not a tab):

```yaml
rpi:
  enable_usb_gadget: true
```

**If there is no `rpi:` line**, paste this at the **very end** of the file:

```yaml
rpi:
  enable_usb_gadget: true
```

6. Save. Eject **`bootfs`**. Put the card back in the Pi.

If you already pasted those lines before the first boot, skip this step.

If you are unsure, have the lab maintainer check the whole `user-data` file. Spaces matter.

---

## 2. Install the Windows USB driver (lab PC, once)

Windows does not include this driver. Do this **once** on the lab PC, **before** you plug the Pi in.

1. On the lab PC, download **`rpi-usb-gadget-driver-setup.exe`** from:  
   [https://github.com/raspberrypi/rpi-usb-gadget/releases](https://github.com/raspberrypi/rpi-usb-gadget/releases)
2. Run the installer. Allow it if Windows asks.
3. You do not need to reboot unless the installer says so.

**Mac only (optional test):** macOS usually needs no driver. Skip this step on the Mac.

---

## 3. Plug in the Pi

1. Confirm the microSD is fully seated.
2. Plug the cable into the Pi’s **USB** socket (next to mini-HDMI), **not** PWR.
3. Plug the other end into a USB port on the **lab PC**.
4. Wait **2–3 minutes** the first time. The green light should flicker. One extra reboot on first boot is normal. Do not unplug it while it is busy.

You should **not** need a second power cable.

---

## 4. Check that the computer sees the Pi

### Lab PC (Windows)

1. Right-click the Start button → **Device Manager**.
2. Open **Network adapters**.
3. You want a new line like **Raspberry Pi USB Remote NDIS Network Device** or **USB Ethernet/RNDIS Gadget**.

If you see a yellow warning on an “Unknown device”: the driver from step 2 is missing. Install it, unplug the Pi, plug it back in, wait a minute.

You can also press **Win + R**, type `ncpa.cpl`, Enter. A new Ethernet adapter should appear.

### Mac (optional)

**System Settings → Network**. A new USB / Ethernet gadget should show as connected.

---

## 5. Log in (this is the real test)

On the lab PC open **Command Prompt** or **PowerShell**. This card uses username **`camera`**.

Try the name first:

```text
ssh camera@htdpacam.local
```

Windows often cannot find `.local` names. That is OK. Use the USB address next:

```text
ssh camera@10.12.194.1
```

- First time: it asks about a fingerprint. Type **`yes`** (the full word) and Enter.
- Then type the Imager **password**. Nothing will appear as you type. Enter.

**Good:** a prompt like `camera@htdpacam:` appears. You are on the Pi. Stay in this window for step 6.

**“No such host” / “could not resolve”:** use `10.12.194.1` as above.

**Connection timed out / connection refused:** wait another minute, confirm step 4, confirm the cable is in **USB** not **PWR**, try the other micro-USB if needed, then record the error (see **If anything fails**).

**Permission denied:** username or password does not match Imager. Try again slowly. Do not try random other IP addresses on the lab Wi-Fi.

---

## 6. Check the ribbon camera

Still in the SSH window (you are typing **on the Pi** now):

```text
rpicam-hello --list-cameras
```

You want a listed sensor (names like `imx219` or `imx708` are fine). Then:

```text
rpicam-hello -t 2000 --nopreview
```

No window is expected. No error = the camera is talking.

**“No cameras available”:** unplug the Pi, reseat the ribbon (metal contacts toward the green board, latch clicked down), plug back in, wait two minutes, SSH again, rerun the list command.

If `rpicam-hello` is not found, record that message (see **If anything fails**).

Type `exit` when you want to leave SSH.

---

## Pass table

| Check | Pass looks like |
|--------|------------------|
| Gadget lines on the card | `user-data` contains `enable_usb_gadget: true` |
| Cable | micro-USB **next to HDMI**, data cable, lab PC USB port |
| Windows driver | RNDIS / Raspberry Pi USB Ethernet in Device Manager |
| SSH | login at `10.12.194.1` or `htdpacam.local` |
| Camera | `rpicam-hello --list-cameras` prints a sensor |

When the table passes, continue with step 7. This lab’s Pi uses username **`camera`**, hostname **`htdpacam`**, and USB address **`10.12.194.1`**.

---

## 7. Give the Pi internet (needed for `apt`)

USB is a private cable to the lab PC. The Pi **cannot** reach `deb.debian.org` until it also has internet. If `sudo apt` prints **Temporary failure resolving**, stop. Do not keep rerunning `apt`.

Stay in SSH (`ssh camera@10.12.194.1`). Leave the USB cable plugged in.

Join the **same Wi‑Fi as HTDA-Flow** (not eduroam):

```text
sudo nmcli radio wifi on
sudo nmcli device wifi list
sudo nmcli device wifi connect "WIFI_NAME" password "WIFI_PASSWORD"
```

Put the real Wi‑Fi name and password in the quotes. Then:

```text
ping -c 3 8.8.8.8
ping -c 3 deb.debian.org
```

You want replies, not `Network is unreachable`. Then go to step 8.

**If `nmcli` errors:** record the full output (see **If anything fails**). Do not fight Windows Sharing to get this working.

Windows **Sharing** (Wi‑Fi → Raspberry Pi Ethernet) is optional and often locks the dropdown on **Ethernet 2** / **Ethernet 3**. Do **not** pick **Tailscale**. If Sharing is already stuck on Ethernet 2, **leave it**. Unticking it is not required. Wi‑Fi on the Pi is enough.

---

## 8. Install the streamer on the Pi

Still in SSH:

```text
sudo apt update
sudo apt install -y python3-picamera2 --no-install-recommends
```

**If it says `camera is not in the sudoers file`:** stop and report that error to the lab maintainer. Imager set `sudo: null` on this card, and we have to fix sudo before apt will work.

**If it says Temporary failure resolving:** go back to step 7. The Pi still has no internet.

Leave that SSH window open.

On the **lab PC**, in a **second** PowerShell or Command Prompt, from the HTD-PA folder:

```text
scp camera\stream.py camera@10.12.194.1:stream.py
```

Type the Pi password. Back in SSH:

```text
python3 stream.py
```

You want a line like `Streaming on port 8000`. Leave it running.

On the lab PC browser open:

- `http://10.12.194.1:8000/health` — short JSON with `"ok": true`
- `http://10.12.194.1:8000/stream.mjpg?q=low` — live picture

Stop the test with **Ctrl+C** in SSH before step 9.

If `python3 stream.py` errors, record the full traceback (see **If anything fails**).

---

## 9. Start the streamer on every power-up

Still in SSH:

```text
sudo nano /etc/systemd/system/htda-cam.service
```

Paste **everything** in `camera/htda-cam.service` from this repo (user is already `camera`). Then Ctrl+O, Enter, Ctrl+X.

```text
sudo systemctl enable --now htda-cam
sudo systemctl status htda-cam
```

You want `active (running)`. Press **q** to leave status.

Unplug the Pi, plug it back into the lab PC USB port, wait about a minute, and open the `/health` URL again. It should work **without** SSH.

If status is `failed`:

```text
sudo journalctl -u htda-cam -n 50 --no-pager
```

Record that output (see **If anything fails**).

---

## 10. Dashboard (lab PC)

1. Start as usual: `python run_htda.py` (or `start_htda.bat`).
2. Open **http://localhost:8765**.
3. Open the **Livestream** tab.
4. Leave quality on **Low** first (720p at 15 fps). Press **Show live view**. Other browsers on the Livestream tab join the same live view (refresh included). Switch Low/Medium/High while live; they stay 720p full view at 15/30/56 fps. The gear next to those buttons applies focus and exposure immediately. Press **Stop** to leave this browser only.

The Pi camera goes idle about 10 seconds after the last viewer stops. Stop on one computer does not stop the others.

If the tab says the Pi is not reachable, set the USB address and restart the dashboard:

```text
set HTDA_CAM_HOST=http://10.12.194.1:8000
python run_htda.py
```

Remote viewing uses the dashboard + Tailscale (`web_ui/README.md`). Do **not** port-forward port 8000. Do **not** open `10.12.194.1:8000` from a phone off the lab PC.

---

## Updating the streamer (Pi already set up)

Copy the new file **first**, then reload the dashboard. The old Livestream tab still works with the new `stream.py`. The new gear needs this copy.

On the lab PC, from the HTD-PA folder:

```text
scp camera\stream.py camera@10.12.194.1:stream.py
```

Then SSH and restart:

```text
ssh camera@10.12.194.1
sudo systemctl restart htda-cam
sudo systemctl status htda-cam
```

Reload **http://localhost:8765**. `/health` should still show `"ok": true` with the camera idle.

**Rollback:** copy the previous `stream.py` back to `/home/camera/stream.py` and run `sudo systemctl restart htda-cam` again.

---

## Do not do these

- Do not port-forward port 8000
- Do not turn on Raspberry Pi Connect
- Do not expect Windows Camera / Zoom to see this device
- Do not leave Show on if you do not need the picture (USB and the Pi stay quieter)

---

## Files in this folder

| File | Where it runs |
|------|----------------|
| `README.md` | You (this walkthrough) |
| `stream.py` | The Pi (`/home/camera/stream.py`) |
| `htda-cam.service` | The Pi (`/etc/systemd/system/htda-cam.service`) |

The lab PC side is `GET /camera`, `GET /camera/status`, `GET|POST /camera/controls`, and `POST /camera/refocus` in `web_ui/server.py`, plus the **Livestream** tab.
