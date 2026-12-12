#!/usr/bin/env python3
# Tuya RGBIC -> WLED UDP emulator -> SignalRGB
# Tested protocol constants are based on the user's confirmed DP61 segment tests.
import base64, json, logging, socket, threading, time, colorsys, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import tinytuya

PC_BIND = "0.0.0.0"
HTTP_PORT = 80
WLED_UDP_PORT = 21324
TUYA_IP = "192.168.11.201"
TUYA_ID = "bf42cc113603f3039f7eex"
TUYA_LOCAL_KEY = os.environ.get("TUYA_LOCAL_KEY", "")
TUYA_VERSION = 3.3
SEGMENTS = 20
LED_COUNT = 200
FRAME_MIN_INTERVAL = 0.25

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("TuyaWLED")

latest = [[0, 0, 0] for _ in range(SEGMENTS)]
latest_lock = threading.Lock()
last_frame = None
last_send = 0.0
tuya_device = None
device_lock = threading.Lock()
running = True

def rgb_to_hsv1000(rgb):
    r, g, b = [max(0, min(255, int(x))) / 255.0 for x in rgb]
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return int(round(h * 360)) % 360, int(round(s * 1000)), int(round(v * 1000))

def segment_payload(index, rgb):
    h, s, v = rgb_to_hsv1000(rgb)
    frame = bytes([0, 1, 0, 20, 1]) + h.to_bytes(2, "big") + s.to_bytes(2, "big") + v.to_bytes(2, "big") + bytes([0x81, index + 1])
    return base64.b64encode(frame).decode("ascii")

def connect_tuya():
    global tuya_device
    if not TUYA_LOCAL_KEY:
        raise RuntimeError("Renseigne TUYA_LOCAL_KEY dans tuya_wled_bridge.py.")
    d = tinytuya.Device(TUYA_ID, TUYA_IP, TUYA_LOCAL_KEY)
    d.set_version(TUYA_VERSION)
    d.set_socketPersistent(True)
    d.set_socketTimeout(1.5)
    tuya_device = d
    log.info("Contrôleur Tuya configuré : %s / %s", TUYA_IP, TUYA_ID)
    try:
        d.set_value(20, True, nowait=True)
        d.set_value(21, "colour", nowait=True)
    except Exception as e:
        log.warning("Initialisation Tuya : %s", e)

def parse_wled_packet(data):
    # WLED realtime UDP: DRGB=2, DNRGB=4.
    # DRGB: [2, timeout, RGB...]
    # DNRGB: [4, timeout, offset_hi, offset_lo, RGB...]
    if len(data) >= 5 and data[0] == 2:
        offset, payload = 0, data[2:]
    elif len(data) >= 7 and data[0] == 4:
        offset = (data[2] << 8) | data[3]
        payload = data[4:]
    else:
        return
    if len(payload) < 3:
        return
    with latest_lock:
        for p in range(0, len(payload) - 2, 3):
            led = offset + p // 3
            if led >= LED_COUNT:
                break
            zone = min(SEGMENTS - 1, led * SEGMENTS // LED_COUNT)
            latest[zone] = [payload[p], payload[p + 1], payload[p + 2]]

def udp_receiver():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((PC_BIND, WLED_UDP_PORT))
    log.info("Réception WLED UDP sur %d", WLED_UDP_PORT)
    while running:
        try:
            data, addr = s.recvfrom(65535)
            parse_wled_packet(data)
            if data and data[0] in (2, 4):
                with latest_lock:
                    snapshot = [c[:] for c in latest]
                log.info("UDP WLED reçu de %s : type=%d, %d octets, zones 1/20=%s/%s", addr[0], data[0], len(data), snapshot[0], snapshot[-1])
        except OSError:
            break
        except Exception:
            log.exception("Erreur paquet WLED")
    s.close()

def tuya_sender():
    global last_frame, last_send
    while running:
        time.sleep(0.01)
        now = time.monotonic()
        if now - last_send < FRAME_MIN_INTERVAL:
            continue
        with latest_lock:
            frame = [c[:] for c in latest]
        signature = tuple(tuple(c) for c in frame)
        if signature == last_frame:
            continue
        last_send = now
        try:
            with device_lock:
                for i, color in enumerate(frame):
                    tuya_device.set_value(61, segment_payload(i, color), nowait=True)
            last_frame = signature
            log.info("DP61 transmis : 20 zones | zone 1=%s | zone 20=%s", frame[0], frame[-1])
        except Exception as e:
            log.error("Envoi DP61 échoué : %s", e)
            try:
                with device_lock:
                    tuya_device.close()
                    tuya_device.set_socketPersistent(True)
            except Exception:
                pass

class WLEDHandler(BaseHTTPRequestHandler):
    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path.startswith("/json/info"):
            self._json({"品牌":"Tuya RGBIC","brand":"WLED","product":"Tuya RGBIC 20-zone bridge","name":"Tuya RGBIC 20 Zones","leds":{"count":LED_COUNT,"rgbw":False,"wv":False},"wifi":{"rssi":-30,"signal":100},"ver":"0.14.0","vid":230," leds":LED_COUNT})
        elif self.path.startswith("/json/state"):
            self._json({"on":True,"bri":255,"live":True,"seg":[{"id":0,"start":0,"stop":LED_COUNT,"len":LED_COUNT,"col":[[255,255,255]]}]})
        else:
            self._json({"brand":"WLED","name":"Tuya RGBIC 20 Zones"})
    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length else b"{}"
            state = json.loads(body.decode("utf-8")) if body else {}
            colors = []
            for seg in state.get("seg", []):
                for color in seg.get("col", []):
                    if isinstance(color, list) and len(color) >= 3:
                        colors.append([int(color[0]), int(color[1]), int(color[2])])
            if colors:
                with latest_lock:
                    for i in range(SEGMENTS):
                        latest[i] = colors[min(i, len(colors) - 1)][:]
                log.info("HTTP WLED reçu : %d couleur(s), première=%s", len(colors), colors[0])
            else:
                log.info("HTTP WLED POST reçu sans couleur exploitable : %s", body[:300].decode("utf-8", "replace"))
            self._json({"success":True})
        except Exception as e:
            log.exception("Erreur HTTP WLED POST")
            self._json({"success":False,"error":str(e)})
    def log_message(self, fmt, *args):
        log.debug("HTTP " + fmt, *args)

def main():
    connect_tuya()
    threading.Thread(target=udp_receiver, daemon=True).start()
    threading.Thread(target=tuya_sender, daemon=True).start()
    server = ThreadingHTTPServer((PC_BIND, HTTP_PORT), WLEDHandler)
    log.info("WLED HTTP actif sur le port %d. Dans SignalRGB, ajouter WLED avec l'IP du PC.", HTTP_PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        try:
            tuya_device.close()
        except Exception:
            pass

if __name__ == "__main__":
    main()
