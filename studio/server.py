#!/usr/bin/env python3
"""Twinkly Studio web app: a GIF library, and every light it can play them on, each with its own preview, power,
brightness and settings.

Runs on a Mac and inside Home Assistant as a local app (ingress, port 8099). All URLs in the page are relative, so it
works behind Home Assistant's ingress path. In Home Assistant the app shares the host's network (to find Twinkly
lights by broadcast), so it answers only Home Assistant's own sidebar and the host itself.

There is no login, so two more checks keep other websites out (a page anywhere can make the browser send requests
to an address on your network): requests that change something must come from Studio's own page or from a program,
never from another site's page; and outside Home Assistant the address asked for must be this computer's own.
"""
import io
import ipaddress
import json
import os
import shutil
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageEnhance

from . import devices as D
from . import library_tools as L
from . import patterns as P
from . import twinkly as T

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
SEED = os.environ.get("STUDIO_SEED", "")
MAX_UPLOAD = 20 * 1024 * 1024
IN_HA = os.path.exists("/data/options.json")
TRUSTED = ("127.0.0.1", "::1", "172.30.32.2")           # in Home Assistant: the host itself, and its ingress
PAGE_HEADER = "X-Twinkly-Studio"                        # the page sends it with every request that changes something
HOSTNAMES = {h.strip().lower() for h in os.environ.get("STUDIO_HOSTNAMES", "").split(",") if h.strip()}
RESCAN = 300                                            # seconds between looks for Twinkly lights
DEVICES = None
STATE_LOCK = threading.Lock()
INFO_CACHE = {}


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


def ips(text):
    return [x.strip() for x in str(text).replace(";", ",").split(",") if x.strip()]


def host_name(value):
    """'Studio.local:8099' -> 'studio.local', '[::1]:8099' -> '::1'."""
    v = (value or "").strip().lower()
    if v.startswith("["):
        return v[1:].split("]")[0]
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


def known_host(value):
    """Is this Host header a name for this computer that no outside website can take? An address, localhost, a
    name on the local network (studio.local, or without dots), or one listed in STUDIO_HOSTNAMES. Refusing other
    names stops DNS rebinding: a site whose own name is made to point here, so the browser treats its page as ours."""
    name = host_name(value)
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    return name == "localhost" or "." not in name or name.endswith((".local", ".localhost")) or name in HOSTNAMES


def own_request(headers):
    """May this request change something? Yes from a program (the Lights app, a script): those send neither Origin
    nor Sec-Fetch-Site, which a browser adds by itself to every POST. From a browser, only Studio's own page may:
    it sends PAGE_HEADER, which the browser won't let another site's page add (that needs a permission request this
    server never grants); failing that, the browser must say the page is ours (same-origin, and an Origin that is
    the address the request was sent to, as seen here or by the proxy in front)."""
    origin, site = headers.get("Origin"), headers.get("Sec-Fetch-Site")
    if origin is None and site is None:
        return True
    if headers.get(PAGE_HEADER):
        return True
    if site not in (None, "same-origin"):
        return False
    if origin is None:
        return True
    asked = {h.strip().lower() for k in ("Host", "X-Forwarded-Host") for h in (headers.get(k) or "").split(",")}
    try:
        netloc = urllib.parse.urlsplit(origin).netloc.lower()
    except ValueError:
        return False
    return bool(netloc) and netloc in asked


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
    """Inside Home Assistant: copy the bundled GIFs into the persistent share folder on the first start, and later
    any sample an update brings. A sample once added isn't added again, so one you remove stays removed."""
    os.makedirs(L.LIB, exist_ok=True)
    if not (SEED and os.path.isdir(SEED)):
        return
    if not any(os.scandir(L.LIB)):
        for name in os.listdir(SEED):
            src = os.path.join(SEED, name)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(L.LIB, name))
    src, dst = os.path.join(SEED, "samples"), os.path.join(L.LIB, "samples")
    if not os.path.isdir(src):
        return
    with STATE_LOCK:
        st = T.load_state()
        seeded = set(st.get("seeded", []))
        for fn in sorted(os.listdir(src)):
            if fn.lower().endswith(".gif") and fn not in seeded:
                os.makedirs(dst, exist_ok=True)
                if not os.path.exists(os.path.join(dst, fn)):
                    shutil.copy2(os.path.join(src, fn), os.path.join(dst, fn))
                seeded.add(fn)
        st["seeded"] = sorted(seeded)
        T.save_state(st)


# ---- devices ---------------------------------------------------------------
def remembered():
    return T.load_state().get("devices", {})


def remember(did, now):
    with STATE_LOCK:
        st = T.load_state()
        st.setdefault("devices", {}).setdefault(did, {})["now"] = now
        T.save_state(st)


def devices():
    """Every light, its status, and what Studio last sent it (`now`, with the settings it was sent with)."""
    mem = remembered()
    out = []
    for d in DEVICES.listing():
        now = (mem.get(d["id"]) or {}).get("now")
        d["now"] = now
        d["mine"] = bool(now and d.get("playing") and d["playing"] in (now["name"], now.get("device_name")))
        out.append(d)
    return {"devices": out, "scanned": DEVICES.scanned, "listed": DEVICES.listed}


def settings(body):
    num = lambda k, d, lo, hi: max(lo, min(hi, float(body.get(k, d))))
    return {"speed": num("speed", 1.0, 0.1, 5.0), "gamma": num("gamma", 2.2, 1.0, 3.5), "saturation": num("saturation", 1.0, 0.0, 3.0),
            "fit": body.get("fit") if body.get("fit") in ("contain", "stretch") else "contain"}


def source(pid, dev):
    """What to play: (key for caches, name, pattern or None). A pattern id is 'pattern/<pattern>/<palette>'; anything
    else is a GIF in the library."""
    pat = P.parse(pid)
    if pat:
        if dev.shape in (None, "grid"):
            raise ValueError("patterns are for lights in a line; the panels play GIFs")
        return ("pattern",) + pat, "%s %s" % (pat[0].capitalize(), pat[1].capitalize()), pat
    full = safe_path(pid)
    return (full, os.path.getmtime(full)), os.path.splitext(os.path.basename(full))[0][:40], None


def render(full, dev, s, pat=None):
    """The GIF (or pattern) as frames at the device's constant rate. Only the panel grid keeps proportions; on
    anything else the picture fills the space the lights cover."""
    if pat:
        frames = P.frames(pat[0], pat[1], dev.describe()["leds"])
    else:
        frames = T.load_gif(full, s["fit"] if dev.shape in (None, "grid") else "stretch")
    seq, fps = T.to_constant_rate(frames, s["speed"])
    if s["saturation"] != 1.0:
        seq = [ImageEnhance.Color(i).enhance(s["saturation"]) for i in seq]
    return frames, seq, fps


def play(body):
    dev = DEVICES.get(body.get("device"))
    key, name, pat = source(body["id"], dev)
    s = settings(body)
    _, seq, fps = render(key[0], dev, s, pat)
    if dev.kind == "twinkly":
        with STATE_LOCK:                                    # the list of movies Studio made spans every device
            st = T.load_state()
            r = dev.play(seq, fps, name, s["gamma"], set(st.get("owned", [])))
            st["owned"] = [u for u in st.get("owned", []) if u not in r["removed"]] + [r["unique_id"]]
            T.save_state(st)
    else:
        fps = dev.play(seq, fps, name, s["gamma"])["fps"]
    remember(dev.id, {"id": body["id"], "name": name, "device_name": name[:T.MAX_NAME].strip(), **s})
    return {"ok": True, "frames": len(seq), "fps": fps}


PREVIEW_CACHE = {}
PREVIEW_COLS = 20


def preview(query):
    """What one device will show, frame by frame, as a sprite sheet: 32x32 tiles for the panel grid (PREVIEW_COLS to a
    row), or one row per frame with a pixel per LED (or per curtain strand). Gamma is left out on purpose: it only
    compensates for LEDs, so the screen should show the intended colors."""
    q = lambda k, d: (query.get(k) or [d])[0]
    dev = DEVICES.get(q("device", ""))
    src, _, pat = source(q("id", ""), dev)
    s = settings({"speed": q("speed", "1"), "saturation": q("saturation", "1"), "fit": q("fit", "contain")})
    key = src + (dev.id, dev.shape, len(dev.spots or ()), s["speed"], s["saturation"], s["fit"])
    if key not in PREVIEW_CACHE:
        frames, seq, fps = render(src[0], dev, s, pat)
        eff = (sum(d for _, d in frames) / 1000.0) / (len(seq) / fps)        # the speed the lights can really reach
        tiles = [dev.tile(im) for im in seq]
        w, h = tiles[0].size
        cols = PREVIEW_COLS if h > 1 else 1
        sheet = Image.new("RGB", (cols * w, -(-len(tiles) // cols) * h), (0, 0, 0))
        for i, im in enumerate(tiles):
            sheet.paste(im, ((i % cols) * w, (i // cols) * h))
        buf = io.BytesIO()
        sheet.save(buf, "PNG")
        if len(PREVIEW_CACHE) > 40:
            PREVIEW_CACHE.pop(next(iter(PREVIEW_CACHE)))
        PREVIEW_CACHE[key] = (buf.getvalue(), {"X-Frames": str(len(seq)), "X-Fps": str(fps), "X-Cols": str(cols),
                                               "X-W": str(w), "X-H": str(h), "X-Effective": "%.2f" % eff})
    return PREVIEW_CACHE[key]


def scanner():
    while True:
        try:
            DEVICES.scan()
        except Exception as e:
            print("scan: %s" % str(e)[:200], flush=True)
        time.sleep(RESCAN)


# ---- library -----------------------------------------------------------------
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
    server_version = "TwinklyStudio"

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

    def refused(self, changes=False):
        """Why this request isn't answered (an error message), or None when it is."""
        if IN_HA:
            if self.client_address[0] not in TRUSTED:
                return "open Twinkly Studio from the Home Assistant sidebar"
        elif not known_host(self.headers.get("Host")):
            return "open Twinkly Studio by this computer's own address (or list this name in STUDIO_HOSTNAMES)"
        if changes and not own_request(self.headers):
            return "this came from another website's page, not from Twinkly Studio"
        return None

    def do_GET(self):
        no = self.refused()
        if no:
            return self._send(403, {"error": no})
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        try:
            if path in ("/", "/index.html"):
                with open(os.path.join(STATIC, "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            if path == "/api/library":
                return self._send(200, library())
            if path == "/api/patterns":
                return self._send(200, P.listing())
            if path == "/api/devices":
                return self._send(200, devices())
            if path == "/api/preview":
                png, headers = preview(urllib.parse.parse_qs(u.query))
                return self._send(200, png, "image/png", dict(headers, **{"Cache-Control": "no-store"}))
            if path.startswith("/gif/"):
                full = safe_path(path[5:])
                with open(full, "rb") as f:
                    return self._send(200, f.read(), "image/gif")
            self._send(404, {"error": "not found"})
        except (ValueError, FileNotFoundError) as e:
            self._send(404, {"error": str(e)[:300] or "not found"})
        except Exception as e:
            self._send(500, {"error": str(e)[:300]})

    def do_POST(self):
        no = self.refused(changes=True)
        if no:
            return self._send(403, {"error": no})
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
            if path == "/api/yield":                        # from the Lights app, before it streams to a curtain
                for d in list(DEVICES.all.values()):
                    if d.kind == "curtain" and d.ip == body.get("ip"):
                        d.let_go()
                return self._send(200, {"ok": True})
            if path == "/api/power":
                DEVICES.get(body.get("device")).power(bool(body.get("on")))
                return self._send(200, {"ok": True})
            if path == "/api/brightness":
                DEVICES.get(body.get("device")).brightness(max(1, min(100, int(body["value"]))))
                return self._send(200, {"ok": True})
            if path == "/api/scan":
                DEVICES.scan()
                return self._send(200, devices())
            if path == "/api/trash":
                return self._send(200, trash(body))
            self._send(404, {"error": "not found"})
        except (ValueError, KeyError) as e:
            self._send(400, {"error": str(e)[:300]})
        except Exception as e:
            self._send(500, {"error": str(e)[:300]})


def main():
    global DEVICES
    DEVICES = D.Devices(ips(option("twinkly_ips", "TWINKLY_IPS")), ips(option("govee_ips", "GOVEE_IPS") or option("govee_ip", "GOVEE_IP")))   # govee_ip: the setting's name before 0.6
    seed_library()
    threading.Thread(target=scanner, daemon=True).start()
    host = os.environ.get("STUDIO_HOST", "127.0.0.1")       # Home Assistant's image sets 0.0.0.0
    port = int(os.environ.get("STUDIO_PORT", "8099"))
    print("Twinkly Studio: finding Twinkly lights by themselves%s%s; library %s; listening on %s:%d"
          % (", also asking " + ", ".join(DEVICES.listed) if DEVICES.listed else "",
             "; Govee curtains at " + ", ".join(d.ip for d in DEVICES.all.values()) if DEVICES.all else "",
             L.LIB, host, port), flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
