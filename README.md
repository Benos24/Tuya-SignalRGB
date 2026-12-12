# Tuya RGBIC → SignalRGB (WLED emulation)

This project exposes the Tuya RGBIC controller as a WLED-compatible network device. SignalRGB uses its native WLED integration; the bridge translates incoming WLED UDP pixel frames into the controller's already-validated Tuya DP61 per-segment commands.

## Hardware profile

- Tuya controller: `192.168.11.201`
- Device ID: `bf42cc113603f3039f7eex`
- 20 independently addressed zones / 200 LEDs represented to SignalRGB
- Tuya protocol: 3.3
- DP61 per-zone payload format: validated on this controller

## Install

1. Install Python 3.14 and open PowerShell in this folder.
2. Run `py -3.14 -m pip install -r requirements.txt`
3. Open `tuya_wled_bridge.py` and replace `PUT_YOUR_LOCAL_KEY_HERE` with the local key already used in your `test_tuya.py` script. Do not publish that key.
4. Run PowerShell as Administrator (port 80 is required for WLED discovery):
   `py -3.14 tuya_wled_bridge.py`
5. In SignalRGB, open Devices → WLED / Lighting Services → Add device by IP and enter the **PC's LAN IP** (not the Tuya controller IP). Link the 200-LED device to the canvas.

## Network

Allow inbound TCP port 80 and UDP port 21324 in Windows Firewall on the private network. The bridge and SignalRGB must run on the same PC.

## Important performance note

The controller has been confirmed to accept individual DP61 commands for all 20 zones. The bridge rate-limits updates to 4 frames/second to avoid flooding the Tuya controller. This is not a 30/60 FPS guarantee. It sends only when the frame changes.

## Diagnostics

The console reports HTTP/UDP startup and DP61 send errors. The bridge uses the local key only on the PC; never commit it to GitHub.
