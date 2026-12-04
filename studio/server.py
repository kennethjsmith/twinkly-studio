#!/usr/bin/env python3
"""Twinkly Studio web app: browse a GIF library, push to the Twinkly panels, control brightness/speed/power.

Runs on the Mac for testing and inside Home Assistant as a local app (ingress, port 8099).
All URLs in the page are relative, so it works behind Home Assistant's ingress path.
"""
import datetime as dt
import json
import mimetypes
import os
import shutil
import threading
import time
import urllib.parse
import urllib.request
import zoneinfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import io
from PIL import Image, ImageEnhance

from . import adaptive as A
from . import govee as G
from . import library_tools as L
from . import twinkly as T

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
SEED = os.environ.get("STUDIO_SEED", "")
MAX_UPLOAD = 20 * 1024 * 1024


def option(key, env, default=""):
    """A setting from the Home Assistant Configuration tab, else from the environment."""
    try:
        with open("/data/options.json") as f:
            v = json.load(f).get(key)
            if v:
                return v
    except (OSError, ValueError):
        pass
    return os.environ.get(env, default)


def twinkly_ip():
    return option("twinkly_ip", "TWINKLY_IP", T.IP)


class Device:
    """One shared connection to the panels; calls are serialized (the device handles one at a time)."""

    def __init__(self, ip):
        self.ip = ip
        self.t = T.Twinkly(ip)
        self.lock = threading.Lock()

    def run(self, fn):
        with self.lock:
            return fn(self.t)


DEVICE = None
CURTAIN = None            # G.Streamer for the Govee curtain, or None when govee_ip isn't set
MOOD_LAMPS = []           # Govee lamps/bulbs that turn red with Mood lights
ADAPTIVE = None           # A.Adaptive for the lamps that follow the evening, or None when there are none
INFO_CACHE = {}


def safe_path(rel):
    """Resolve a library-relative path, refusing anything that escapes the library."""
    root = os.path.realpath(L.LIB)
    full = os.path.realpath(os.path.join(root, rel))
    if not full.startswith(root + os.sep) or not full.lower().endswith(".gif"):
        raise ValueError("bad path")
    return full


def gif_meta(full):
    key = (full, os.path.getmtime(full))
    if key not in INFO_CACHE:
        try:
            INFO_CACHE[key] = L.gif_info(full)
        except Exception:
            INFO_CACHE[key] = {"size": [0, 0], "frames": 0, "loop_ms": 0}
    return INFO_CACHE[key]


def library():
    cats = []
    for cat in sorted(os.listdir(L.LIB)):
        d = os.path.join(L.LIB, cat)
        if not os.path.isdir(d) or cat.startswith("_"):
            continue
        items = []
        for fn in sorted(os.listdir(d), key=str.lower):
            if fn.lower().endswith(".gif"):
                meta = gif_meta(os.path.join(d, fn))
                items.append({"id": "%s/%s" % (cat, fn), "name": fn[:-4], "frames": meta["frames"], "loop_ms": meta["loop_ms"]})
        cats.append({"name": cat, "items": items})
    return {"categories": cats}


def seed_library():
    """First start inside Home Assistant: copy the bundled GIFs into the persistent share folder."""
    os.makedirs(L.LIB, exist_ok=True)
    if SEED and os.path.isdir(SEED) and not any(os.scandir(L.LIB)):
        for name in os.listdir(SEED):
            src = os.path.join(SEED, name)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(L.LIB, name))


def status():
    st = T.load_state()
    out = {"online": False, "now": st.get("now"), "ip": DEVICE.ip,
           "govee": {"ip": CURTAIN.dev.ip, "playing": CURTAIN.label} if CURTAIN else None,
           "mood": bool(CURTAIN or MOOD_LAMPS), "adaptive": ADAPTIVE.status() if ADAPTIVE else None}
    try:
        def q(t):
            return {"mode": t._call("/led/mode"), "bright": t._call("/led/out/brightness")}
        d = DEVICE.run(q)
        out.update(online=True, power=d["mode"].get("mode") != "off", playing=d["mode"].get("name"),
                   brightness=d["bright"].get("value"))
        if st.get("now"):
            out["matches"] = out["playing"] == st["now"].get("device_name", st["now"]["name"])
    except Exception as e:
        out["error"] = str(e)[:200]
    return out


def play(body):
    full = safe_path(body["id"])
    speed = max(0.1, min(5.0, float(body.get("speed", 1.0))))
    gamma = max(1.0, min(3.5, float(body.get("gamma", 2.2))))
    sat = max(0.0, min(3.0, float(body.get("saturation", 1.0))))
    fit = body.get("fit", "contain")
    frames = T.load_gif(full, fit if fit in ("contain", "stretch") else "contain")
    seq, fps = T.to_constant_rate(frames, speed)
    if sat != 1.0:
        seq = [ImageEnhance.Color(i).enhance(sat) for i in seq]
    name = os.path.splitext(os.path.basename(full))[0][:40]

    def go(t):
        t.set_gamma(gamma)
        data = b"".join(t.encode_frame(i) for i in seq)
        st = T.load_state()
        r = t.push(data, len(seq), fps, name, owned=set(st.get("owned", [])))
        st["owned"] = [u for u in st.get("owned", []) if u not in r["removed"]] + [r["unique_id"]]
        st["now"] = {"id": body["id"], "name": name, "device_name": name[:T.MAX_NAME].strip(), "speed": speed, "gamma": gamma, "saturation": sat, "fit": fit}
        T.save_state(st)
        return {"ok": True, "frames": len(seq), "fps": fps}
    return DEVICE.run(go)


def need_curtain():
    if not CURTAIN:
        raise ValueError("no curtain address: set GOVEE_IP (Mac) or govee_ip in the app's Configuration tab")
    return CURTAIN


def govee_play(body):
    """Stream a GIF to the Govee curtain as 20 color bars (one per strand)."""
    c = need_curtain()
    full = safe_path(body["id"])
    speed = max(0.1, min(5.0, float(body.get("speed", 1.0))))
    gamma = max(1.0, min(3.5, float(body.get("gamma", 2.2))))
    sat = max(0.0, min(3.0, float(body.get("saturation", 1.0))))
    seq, fps = T.to_constant_rate(T.load_gif(full, "stretch"), speed)
    if sat != 1.0:
        seq = [ImageEnhance.Color(i).enhance(sat) for i in seq]
    src, fps = G.gif_source(seq, fps, gamma)
    c.dev.power(True)
    c.play(src, fps, os.path.splitext(os.path.basename(full))[0][:40])
    return {"ok": True, "fps": fps}


def mood(body):
    """Mood lights: warm slow drift on the curtain, the mood lamps red at 30%."""
    on = bool(body.get("on", True))
    if CURTAIN:
        if on:
            CURTAIN.dev.power(True)
            CURTAIN.dev.brightness(G.MOOD_BRIGHTNESS)
            CURTAIN.play(G.mood_source, 10, "Mood lights")
        else:
            CURTAIN.stop()
            CURTAIN.dev.power(False)
    if ADAPTIVE:
        ADAPTIVE.pause(MOOD_LAMPS)                           # Mood lights wins for the rest of the evening
    for ip in MOOD_LAMPS:
        if on:
            G.mood_lamp(ip)
        else:
            G.Govee(ip).power(False)
    if not CURTAIN and not MOOD_LAMPS:
        raise ValueError("nothing to light: set govee_ip and/or mood_lamps")
    return {"ok": True}


def where():
    """(latitude, longitude, time zone) from Home Assistant when running there, else STUDIO_LAT / STUDIO_LON and
    this computer's time zone. Latitude and longitude are None when nobody has said where the lamps are."""
    lat = lon = None
    tz = dt.datetime.now().astimezone().tzinfo
    token = os.environ.get("SUPERVISOR_TOKEN")
    if token:
        try:
            req = urllib.request.Request("http://supervisor/core/api/config", headers={"Authorization": "Bearer " + token})
            with urllib.request.urlopen(req, timeout=10) as r:
                cfg = json.load(r)
            lat, lon = float(cfg["latitude"]), float(cfg["longitude"])
            tz = zoneinfo.ZoneInfo(cfg["time_zone"])
        except Exception as e:
            print("adaptive: couldn't read the home's location from Home Assistant (%s)" % str(e)[:120], flush=True)
    try:
        lat, lon = float(os.environ["STUDIO_LAT"]), float(os.environ["STUDIO_LON"])
    except (KeyError, ValueError):
        pass
    return lat, lon, tz


def clock(text, default):
    try:
        h, m = text.strip().split(":")
        return max(0, min(23, int(h))), max(0, min(59, int(m)))
    except (ValueError, AttributeError):
        return default


def adaptive_store():
    def save(d):
        st = T.load_state()
        st["adaptive"] = d
        T.save_state(st)
    return (lambda: T.load_state().get("adaptive") or {}), save


PREVIEW_CACHE = {}
PREVIEW_COLS = 20


def preview(query):
    """Sprite sheet (PREVIEW_COLS frames per row, 32x32 each) of the frames the panels will play, plus fps.
    Gamma is left out on purpose: it only compensates for LEDs, so the screen should show the intended colors."""
    q = lambda k, d: (query.get(k) or [d])[0]
    full = safe_path(q("id", ""))
    speed = max(0.1, min(5.0, float(q("speed", "1"))))
    sat = max(0.0, min(3.0, float(q("saturation", "1"))))
    fit = q("fit", "contain")
    key = (full, os.path.getmtime(full), speed, sat, fit)
    if key not in PREVIEW_CACHE:
        frames = T.load_gif(full, fit if fit in ("contain", "stretch") else "contain")
        seq, fps = T.to_constant_rate(frames, speed)
        eff = (sum(d for _, d in frames) / 1000.0) / (len(seq) / fps)        # speed the panels can really reach
        if sat != 1.0:
            seq = [ImageEnhance.Color(i).enhance(sat) for i in seq]
        rows = -(-len(seq) // PREVIEW_COLS)
        sheet = Image.new("RGB", (PREVIEW_COLS * T.GRID, rows * T.GRID), (0, 0, 0))
        for i, im in enumerate(seq):
            sheet.paste(im, ((i % PREVIEW_COLS) * T.GRID, (i // PREVIEW_COLS) * T.GRID))
        buf = io.BytesIO()
        sheet.save(buf, "PNG")
        if len(PREVIEW_CACHE) > 40:
            PREVIEW_CACHE.pop(next(iter(PREVIEW_CACHE)))
        PREVIEW_CACHE[key] = (buf.getvalue(), len(seq), fps, eff)
    return PREVIEW_CACHE[key]


def upload(query, raw):
    cat = L.safe_name((query.get("category") or ["unsorted"])[0]).rsplit(".", 1)[0].lower().replace(" ", "-") or "unsorted"
    name = L.safe_name((query.get("name") or ["upload.gif"])[0])
    d = os.path.join(L.LIB, cat)
    os.makedirs(d, exist_ok=True)
    dest = os.path.join(d, name)
    i = 2
    while os.path.exists(dest):
        b, e = os.path.splitext(name)
        dest = os.path.join(d, "%s-%d%s" % (b, i, e))
        i += 1
    tmp = dest + ".part"
    with open(tmp, "wb") as f:
        f.write(raw)
    try:
        L.gif_info(tmp)                                   # must open as an image
    except Exception:
        os.remove(tmp)
        raise ValueError("that file isn't a readable GIF")
    os.replace(tmp, dest)
    return {"ok": True, "id": "%s/%s" % (cat, os.path.basename(dest))}


def trash(body):
    full = safe_path(body["id"])
    td = os.path.join(L.LIB, "_trash")
    os.makedirs(td, exist_ok=True)
    dest = os.path.join(td, "%d-%s" % (time.time(), os.path.basename(full)))
    shutil.move(full, dest)                               # never deletes: it moves to library/_trash
    return {"ok": True}


class Handler(BaseHTTPRequestHandler):
    server_version = "TwinklyStudio/0.1"

    def log_message(self, fmt, *a):
        pass

    def _send(self, code, payload, ctype="application/json", extra=None):
        data = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if ctype == "application/json" else "max-age=300")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        try:
            if path in ("/", "/index.html"):
                with open(os.path.join(STATIC, "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            if path == "/api/library":
                return self._send(200, library())
            if path == "/api/status":
                return self._send(200, status())
            if path == "/api/preview":
                png, n, fps, eff = preview(urllib.parse.parse_qs(u.query))
                return self._send(200, png, "image/png", {"X-Frames": str(n), "X-Fps": str(fps), "X-Cols": str(PREVIEW_COLS), "X-Effective": "%.2f" % eff,
                                                         "Cache-Control": "no-store"})
            if path.startswith("/gif/"):
                full = safe_path(path[5:])
                with open(full, "rb") as f:
                    return self._send(200, f.read(), "image/gif")
            self._send(404, {"error": "not found"})
        except (ValueError, FileNotFoundError):
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(500, {"error": str(e)[:300]})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_UPLOAD:
                return self._send(413, {"error": "file too large"})
            raw = self.rfile.read(n) if n else b""
            if path == "/api/upload":
                return self._send(200, upload(urllib.parse.parse_qs(u.query), raw))
            body = json.loads(raw or b"{}")
            if path == "/api/play":
                return self._send(200, play(body))
            if path == "/api/govee/play":
                return self._send(200, govee_play(body))
            if path == "/api/mood":
                return self._send(200, mood(body))
            if path == "/api/adaptive":
                if not ADAPTIVE:
                    raise ValueError("no lamps to adapt: set adaptive_lamps or mood_lamps (Mac: ADAPTIVE_LAMPS / MOOD_LAMPS)")
                ADAPTIVE.set_enabled(bool(body.get("on")))
                return self._send(200, {"ok": True, "adaptive": ADAPTIVE.status()})
            if path == "/api/govee/power":
                c = need_curtain()
                if not body.get("on"):
                    c.stop()
                c.dev.power(bool(body.get("on")))
                return self._send(200, {"ok": True})
            if path == "/api/govee/brightness":
                need_curtain().dev.brightness(int(body["value"]))
                return self._send(200, {"ok": True})
            if path == "/api/power":
                DEVICE.run(lambda t: t.set_mode("movie" if body.get("on") else "off"))
                return self._send(200, {"ok": True})
            if path == "/api/brightness":
                v = max(0, min(100, int(body["value"])))
                DEVICE.run(lambda t: t.set_brightness(v))
                return self._send(200, {"ok": True})
            if path == "/api/trash":
                return self._send(200, trash(body))
            self._send(404, {"error": "not found"})
        except (ValueError, KeyError) as e:
            self._send(400, {"error": str(e)[:300]})
        except Exception as e:
            self._send(500, {"error": str(e)[:300]})


def main():
    global DEVICE, CURTAIN, MOOD_LAMPS, ADAPTIVE
    DEVICE = Device(twinkly_ip())
    gip = option("govee_ip", "GOVEE_IP")
    CURTAIN = G.Streamer(gip) if gip else None
    MOOD_LAMPS = [x.strip() for x in option("mood_lamps", "MOOD_LAMPS").replace(";", ",").split(",") if x.strip()]
    lamps = [x.strip() for x in option("adaptive_lamps", "ADAPTIVE_LAMPS").replace(";", ",").split(",") if x.strip()] or MOOD_LAMPS
    if lamps:
        lat, lon, tz = where()
        load, save = adaptive_store()
        ADAPTIVE = A.Adaptive(lamps, tz, lat, lon, clock(option("wind_down", "WIND_DOWN"), (22, 30)), load, save)
        ADAPTIVE.start()
        print("Adaptive lamps %s: %s, %s" % (", ".join(lamps), "on" if ADAPTIVE.enabled else "off",
              "sunset from the home's location" if lat is not None else "location unknown, assuming an 18:00 sunset"), flush=True)
    seed_library()
    host = os.environ.get("STUDIO_HOST", "127.0.0.1")       # Home Assistant's image sets 0.0.0.0 for ingress
    port = int(os.environ.get("STUDIO_PORT", "8099"))
    print("Twinkly Studio: panels at %s, curtain at %s, mood lamps %s, library %s, listening on %s:%d"
          % (DEVICE.ip or "(not set)", gip or "(not set)", ", ".join(MOOD_LAMPS) or "(none)", L.LIB, host, port), flush=True)
    if not DEVICE.ip:
        print("warning: " + T.NO_IP, flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
