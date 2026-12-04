#!/usr/bin/env python3
"""Twinkly Studio core: turn GIFs into Twinkly movies and push them.

The panels (TWQ064STW, 1024 LEDs) describe themselves as a 32x32 grid through
/xled/v1/led/layout/full, so we map each LED index to a (column, row) from the
device's own coordinates instead of assuming how the 16 squares are wired.
Other Twinkly lights (Dots, strings) report the map made with the Twinkly app's
camera there, and each LED takes the picture's color where it hangs.

Set the lights' IP address in TWINKLY_IP (find it in the Twinkly app or your router).

Usage (see README.md):  python -m studio.twinkly info | convert | push | list | delete | on | off | brightness | corner
"""
import argparse
import base64
import json
import math
import os
import re
import socket
import sys
import time
import uuid
import urllib.request
import urllib.error
from math import gcd
from functools import reduce

from PIL import Image, ImageEnhance, ImageSequence

IP = os.environ.get("TWINKLY_IP", "")
NO_IP = ("no panel address: set TWINKLY_IP (Mac) or twinkly_ip in the app's Configuration tab (Home Assistant)")
GRID = 32
MIN_DELAY_MS = 25          # device tops out at 40 fps
MAX_NAME = 15            # longest movie name the panels accept
MAX_FRAMES = 600           # keep movies small; device capacity is ~2700 frames


class TwinklyError(Exception):
    pass


def discover(also=(), timeout=1.5):
    """Find Twinkly lights on the network: the addresses that answer a broadcast on UDP 5555. `also` are
    addresses to ask directly; their /24 networks are asked too, because on a Mac the plain broadcast may leave by
    the wrong network interface or not at all."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    found = set()
    try:
        for to in ["255.255.255.255"] + sorted({ip.rsplit(".", 1)[0] + ".255" for ip in also}) + list(also):
            try:
                s.sendto(b"\x01discover", (to, 5555))
            except OSError:
                pass
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            s.settimeout(max(0.01, end - time.monotonic()))
            try:
                data, (ip, _) = s.recvfrom(256)
            except OSError:
                break
            if data[4:6] == b"OK":                          # 4 bytes of address, OK, then the name
                found.add(ip)
    finally:
        s.close()
    return sorted(found)


def nice(name):
    """'twinkly_dots' -> 'Twinkly Dots': names from the Twinkly app arrive with dashes or underscores for spaces."""
    return " ".join(w[:1].upper() + w[1:] for w in re.split(r"[-_\s]+", name) if w)


class Twinkly:
    def __init__(self, ip=IP):
        self.ip = ip
        self.base = "http://%s/xled/v1" % ip
        self.token = None
        self._order = self._spots = None    # panel grid: (col, row) per LED; other lights: (u, v) per LED
        self.mapped = None                  # False for lights never mapped with the Twinkly app's camera
        self.set_gamma(2.2)

    def set_gamma(self, gamma):
        """LEDs are linear, screens are not: without this, colors look washed out."""
        self.gamma = gamma
        self._lut = bytes(round(255 * (v / 255) ** gamma) for v in range(256))

    # ---- low level -------------------------------------------------
    def _call(self, path, data=None, raw=None, method=None, auth=True, timeout=10, _retry=True):
        if not self.ip:
            raise TwinklyError(NO_IP)
        body = None
        headers = {}
        if raw is not None:
            body = raw
            headers["Content-Type"] = "application/octet-stream"
        elif data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if auth and self.token:
            headers["X-Auth-Token"] = self.token
        m = method or ("POST" if body is not None else "GET")
        req = urllib.request.Request(self.base + path, data=body, method=m, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                txt = r.read().decode() or "{}"
        except urllib.error.HTTPError as e:
            if e.code == 401 and auth and _retry:          # something else (Home Assistant) logged in: our token died
                self.login()
                return self._call(path, data=data, raw=raw, method=method, auth=auth, timeout=timeout, _retry=False)
            raise TwinklyError("%s %s -> HTTP %s %s" % (m, path, e.code, e.read()[:200]))
        try:
            return json.loads(txt)
        except ValueError:
            return {}

    def login(self):
        r = self._call("/login", {"challenge": base64.b64encode(os.urandom(32)).decode()}, auth=False)
        self.token = r["authentication_token"]
        self._call("/verify", {"challenge-response": r["challenge-response"]})
        return self

    # ---- layout -----------------------------------------------------
    def read_layout(self):
        """Where the LEDs are, as the device reports them. The panels describe a 32x32 grid: LED i at (col, row).
        Other lights (Dots, strings) report the map made with the Twinkly app's camera, kept as (u, v) from 0 to 1
        across the lights' own extent, v = 0 at the top. Never mapped, they report a made-up straight line
        (source "linear"), so only the order along the string is known."""
        lay = self._call("/led/layout/full")
        pts = lay["coordinates"]
        xs = sorted({round(p["x"], 4) for p in pts})
        ys = sorted({round(p["y"], 4) for p in pts}, reverse=True)   # y grows upward
        self.mapped = lay.get("source") != "linear"
        if len(pts) == GRID * GRID and len(xs) == GRID and len(ys) == GRID:
            xi = {v: i for i, v in enumerate(xs)}
            yi = {v: i for i, v in enumerate(ys)}
            self._order, self._spots = [(xi[round(p["x"], 4)], yi[round(p["y"], 4)]) for p in pts], None
        else:
            x0, y1 = min(p["x"] for p in pts), max(p["y"] for p in pts)
            w, h = (max(p["x"] for p in pts) - x0) or 1, (y1 - min(p["y"] for p in pts)) or 1
            self._order, self._spots = None, [((p["x"] - x0) / w, (y1 - p["y"]) / h) for p in pts]
        return self

    def shape(self):
        """'grid' (the 32x32 panels, pixel for pixel), 'map' (lights mapped with the Twinkly app's camera) or
        'line' (never mapped: only the order along the string is known)."""
        if self._order is None and self._spots is None:
            self.read_layout()
        return "grid" if self._order else "map" if self.mapped else "line"

    def spots(self):
        """(u, v) for each LED of mapped lights, from 0 to 1 across their extent, v = 0 at the top."""
        return self._spots if self.shape() == "map" else None

    def led_order(self):
        """List where entry i is the (col,row) of LED i. row 0 = top."""
        if self._order is None and self._spots is None:
            self.read_layout()
        if self._order is None:
            raise TwinklyError("these lights are %d LEDs, not the %dx%d panel grid" % (len(self._spots), GRID, GRID))
        return self._order

    def encode_frame(self, img):
        """32x32 RGB image -> 3072 bytes in LED order."""
        px = img.load()
        out = bytearray()
        for col, row in self.led_order():
            out += bytes(px[col, row][:3])
        return bytes(out).translate(self._lut)

    def dot_colors(self, img):
        """32x32 RGB image -> the color of each LED of lights that aren't the panel grid, before gamma. Mapped,
        each LED shows the picture where it hangs, softened a little (a few dozen LEDs can't show pixel art).
        Never mapped, LED i shows the average of the i-th vertical stripe, first LED on the left."""
        n = len(self._spots)
        if self.mapped:
            side = max(8, min(GRID, round(2 * math.sqrt(n))))
            px = img.resize((side, side), Image.BOX).load()
            return b"".join(bytes(px[min(side - 1, int(u * side)), min(side - 1, int(v * side))][:3]) for u, v in self._spots)
        px = img.resize((n, 1), Image.BOX).load()
        return b"".join(bytes(px[i, 0][:3]) for i in range(n))

    def encode_dots(self, img):
        return self.dot_colors(img).translate(self._lut)

    def movie(self, seq):
        """Every frame in LED order, for whichever lights these are. Reads the layout afresh, so a map made in the
        Twinkly app since the last movie counts."""
        self.read_layout()
        enc = self.encode_frame if self._order else self.encode_dots
        return b"".join(enc(img) for img in seq)

    # ---- device actions ---------------------------------------------
    def about(self):
        """What the lights say about themselves, without a login: their name in the Twinkly app, product code,
        number of LEDs and MAC address."""
        g = self._call("/gestalt", auth=False, timeout=4)
        return {"name": nice(g.get("device_name") or "") or "Twinkly lights", "product": g.get("product_code") or "",
                "leds": g.get("number_of_led") or 0, "mac": (g.get("mac") or "").replace(":", "").lower()}

    def info(self):
        g = self._call("/gestalt", auth=False)
        return {"name": g.get("device_name"), "leds": g.get("number_of_led"), "fw": self._call("/fw/version").get("version"),
                "mode": self._call("/led/mode").get("mode"),
                "brightness": self._call("/led/out/brightness").get("value"),
                "movies": self._call("/movies")}

    def set_mode(self, mode):
        return self._call("/led/mode", {"mode": mode})

    def set_brightness(self, pct):
        return self._call("/led/out/brightness", {"mode": "enabled", "type": "A", "value": int(pct)})

    def list_movies(self):
        return self._call("/movies").get("movies", [])

    def delete_movie(self, movie_id):
        return self._call("/movies/%s" % movie_id, method="DELETE")

    def set_current(self, movie_id):
        self._call("/movies/current", {"id": movie_id})
        return self.set_mode("movie")

    def make_room(self, owned):
        """The panels only delete their NEWEST movie. Remove the newest movies that this tool created
        (never the ones from the Twinkly app), after switching playback to something else."""
        movies = self.list_movies()
        trailing = []
        for m in reversed(movies):
            if str(m.get("unique_id", "")).lower() in owned:
                trailing.append(m)
            else:
                break
        if not trailing:
            return []
        keep = [m for m in movies if m not in trailing]
        if keep:                                            # never delete what is playing
            self._call("/movies/current", {"id": keep[0]["id"]})
        for m in trailing:
            self.delete_movie(m["id"])
        return [m["unique_id"] for m in trailing]

    def push(self, frames_bytes, n_frames, fps, name, owned=None):
        """Upload one movie and make it the current one. `owned` = set of lowercase unique_ids this tool created."""
        name = (name or "Studio")[:MAX_NAME].strip() or "Studio"      # the panels refuse names longer than 15 characters
        removed = self.make_room(owned or set())
        uid = str(uuid.uuid4())
        r = self._call("/movies/new", {"name": name, "unique_id": uid, "descriptor_type": "rgb_raw",
                                       "leds_per_frame": len(frames_bytes) // (3 * n_frames), "frames_number": n_frames, "fps": fps})
        self._call("/movies/full", raw=frames_bytes, timeout=60)
        if r.get("id") is not None:
            self._call("/movies/current", {"id": r["id"]})
        else:
            self._call("/movies/current", {"unique_id": uid})
        self.set_mode("movie")
        r["unique_id"] = str(r.get("unique_id", uid)).lower()
        r["removed"] = [x.lower() for x in removed]
        return r


# ---- small state file (which movies this tool owns) ----------------------
STATE = os.path.join(os.environ.get("STUDIO_DATA", os.path.expanduser("~/.local/share/twinkly-studio")), "state.json")


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"owned": []}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


# ---- GIF handling ----------------------------------------------------
def load_gif(path, fit="contain"):
    """Return [(32x32 RGB image, duration_ms), ...] composited on black."""
    im = Image.open(path)
    frames = []
    for fr in ImageSequence.Iterator(im):
        dur = fr.info.get("duration", im.info.get("duration", 100)) or 100
        rgba = fr.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
        bg.alpha_composite(rgba)
        rgb = bg.convert("RGB")
        w, h = rgb.size
        if (w, h) != (GRID, GRID):
            if fit == "stretch":
                tgt = (GRID, GRID)
                scaled = rgb.resize(tgt, Image.NEAREST if w % GRID == 0 and h % GRID == 0 else Image.LANCZOS)
                canvas = scaled
            else:  # contain: keep aspect ratio, black bars
                s = min(GRID / w, GRID / h)
                tw, th = max(1, round(w * s)), max(1, round(h * s))
                scaled = rgb.resize((tw, th), Image.NEAREST if w % tw == 0 and h % th == 0 else Image.LANCZOS)
                canvas = Image.new("RGB", (GRID, GRID), (0, 0, 0))
                canvas.paste(scaled, ((GRID - tw) // 2, (GRID - th) // 2))
        else:
            canvas = rgb
        frames.append((canvas, max(dur, 10)))
    return frames


def to_constant_rate(frames, speed=1.0):
    """The device plays at one fixed fps, so repeat frames to honor each GIF frame's own duration."""
    durs = [max(10, d / speed) for _, d in frames]
    base = max(MIN_DELAY_MS, reduce(gcd, [int(round(d)) for d in durs]))
    seq = []
    for (img, _), d in zip(frames, durs):
        seq += [img] * max(1, round(d / base))
    if len(seq) > MAX_FRAMES:                       # too long: thin evenly and slow the base rate to keep timing
        k = math.ceil(len(seq) / MAX_FRAMES)
        seq = seq[::k]
        base *= k
    fps = max(1, round(1000 / base))
    return seq, fps


def contact_sheet(frames, path, scale=8, cols=8):
    n = len(frames)
    rows = math.ceil(n / cols)
    sheet = Image.new("RGB", (cols * (GRID * scale + 4), rows * (GRID * scale + 4)), (40, 40, 40))
    for i, (img, _) in enumerate(frames):
        sheet.paste(img.resize((GRID * scale, GRID * scale), Image.NEAREST),
                    ((i % cols) * (GRID * scale + 4), (i // cols) * (GRID * scale + 4)))
    sheet.save(path)


def corner_test():
    """32x32 test card: red top-left, green top-right, blue bottom-left, white bottom-right on dim grey."""
    img = Image.new("RGB", (GRID, GRID), (8, 8, 8))
    for x in range(6):
        for y in range(6):
            img.putpixel((x, y), (255, 0, 0))
            img.putpixel((GRID - 1 - x, y), (0, 255, 0))
            img.putpixel((x, GRID - 1 - y), (0, 0, 255))
            img.putpixel((GRID - 1 - x, GRID - 1 - y), (255, 255, 255))
    return [(img, 1000)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    c = sub.add_parser("convert"); c.add_argument("gif"); c.add_argument("--out", default="preview.png"); c.add_argument("--fit", default="contain", choices=["contain", "stretch"])
    p = sub.add_parser("push"); p.add_argument("gif"); p.add_argument("--name"); p.add_argument("--speed", type=float, default=1.0); p.add_argument("--gamma", type=float, default=2.2); p.add_argument("--saturation", type=float, default=1.0); p.add_argument("--fit", default="contain", choices=["contain", "stretch"])
    sub.add_parser("list")
    d = sub.add_parser("delete"); d.add_argument("id")
    sub.add_parser("on"); sub.add_parser("off")
    b = sub.add_parser("brightness"); b.add_argument("percent", type=int)
    sub.add_parser("corner")
    a = ap.parse_args()

    if a.cmd == "convert":                                   # offline: no device needed
        fr = load_gif(a.gif, a.fit); seq, fps = to_constant_rate(fr)
        contact_sheet(fr, a.out)
        print("%d GIF frames -> %d device frames at %d fps (%.1fs loop); preview: %s" % (len(fr), len(seq), fps, len(seq) / fps, a.out))
        return

    t = Twinkly().login()
    if a.cmd == "info":
        print(json.dumps(t.info(), indent=1))
    elif a.cmd == "list":
        for m in t.list_movies(): print(m)
    elif a.cmd == "delete":
        print(t.delete_movie(a.id))
    elif a.cmd in ("on", "off"):
        print(t.set_mode("movie" if a.cmd == "on" else "off"))
    elif a.cmd == "brightness":
        print(t.set_brightness(a.percent))
    elif a.cmd in ("push", "corner"):
        if a.cmd == "corner":
            fr, name, speed = corner_test(), "Studio corner test", 1.0
        else:
            fr, name, speed = load_gif(a.gif, a.fit), (a.name or os.path.splitext(os.path.basename(a.gif))[0]), a.speed
        seq, fps = to_constant_rate(fr, speed)
        if a.cmd == "push":
            t.set_gamma(a.gamma)
            if a.saturation != 1.0:
                seq = [ImageEnhance.Color(i).enhance(a.saturation) for i in seq]
        data = t.movie(seq)
        print("pushing %r: %d frames @ %d fps, %d bytes" % (name, len(seq), fps, len(data)))
        st = load_state()
        r = t.push(data, len(seq), fps, name, owned=set(st["owned"]))
        st["owned"] = [u for u in st["owned"] if u not in r["removed"]] + [r["unique_id"]]
        save_state(st)
        print(r)


if __name__ == "__main__":
    try:
        main()
    except TwinklyError as e:
        sys.exit("error: %s" % e)
