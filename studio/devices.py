"""The lights Studio plays on, all behind one interface: status, power, brightness, play, and a preview tile.

Twinkly lights are found by themselves: they answer a broadcast. Govee curtains are listed by address, because
finding them needs a port that another program (Home Assistant's Govee integration, for one) may already hold.
"""
import concurrent.futures as cf
import json
import os
import threading
import time
import urllib.request

from PIL import Image

from . import govee as G
from . import twinkly as T

MODES = {"color": "a solid color", "effect": "a built-in effect", "rt": "live frames", "playlist": "a playlist",
         "demo": "the demo"}


class TwinklyLights:
    """Twinkly lights of any kind. Their shape decides how a GIF lands on them: the 32x32 panels pixel for pixel,
    mapped lights by where each LED hangs, unmapped ones as stripes along the string."""
    kind = "twinkly"

    def __init__(self, ip, about):
        self.ip, self.about = ip, about
        self.id = "twinkly-" + (about["mac"] or ip)
        self.t = T.Twinkly(ip)
        self.lock = threading.Lock()
        self.shape, self.spots = None, None

    def run(self, fn):
        """The lights take one request at a time."""
        with self.lock:
            return fn(self.t)

    def moved(self, ip, about):
        """Seen again, maybe at a new address (the router decides), maybe renamed in the Twinkly app."""
        with self.lock:
            self.about = about
            if ip != self.ip:
                self.ip, self.t = ip, T.Twinkly(ip)

    def read_layout(self):
        """Read where the LEDs are. A map made in the Twinkly app since the last read shows up here."""
        self.shape, self.spots = self.run(lambda t: (t.read_layout().shape(), t.spots()))

    def describe(self):
        return {"id": self.id, "kind": self.kind, "name": self.about["name"], "ip": self.ip, "leds": self.about["leds"],
                "product": self.about["product"], "shape": self.shape or "grid",
                "spots": [[round(u, 3), round(v, 3)] for u, v in self.spots] if self.spots else None}

    def status(self):
        mode, bright = self.run(lambda t: (t._call("/led/mode", timeout=4), t._call("/led/out/brightness", timeout=4)))
        m = mode.get("mode")
        return {"online": True, "on": m != "off", "brightness": bright.get("value"), "movie": m == "movie",
                "playing": None if m == "off" else mode.get("name") if m == "movie" else MODES.get(m, m)}

    def power(self, on):
        self.run(lambda t: t.set_mode("movie" if on else "off"))

    def brightness(self, pct):
        self.run(lambda t: t.set_brightness(pct))

    def play(self, seq, fps, name, gamma, owned):
        """Store the movie on the lights and play it. Returns push()'s answer (its unique_id, what it removed)."""
        def go(t):
            t.set_gamma(gamma)
            data = t.movie(seq)                             # reads the layout afresh
            self.shape, self.spots = t.shape(), t.spots()
            return t.push(data, len(seq), fps, name, owned=owned)
        return self.run(go)

    def tile(self, img):
        """What these lights show for one frame, for the preview: the 32x32 frame itself, or one pixel per LED."""
        if self.shape in (None, "grid"):
            return img
        return Image.frombytes("RGB", (len(self.t._spots), 1), self.t.dot_colors(img))


LIGHTS = os.environ.get("LIGHTS_URL", "http://127.0.0.1:8098")


def take_curtain(ip):
    """A curtain shows whatever was streamed to it last, so two programs streaming at once make it strobe between
    them. Before streaming, ask the Lights app (which streams the Mood drift) to let go of this curtain."""
    try:
        req = urllib.request.Request(LIGHTS + "/api/yield", json.dumps({"ip": ip, "to": "Twinkly Studio"}).encode())
        urllib.request.urlopen(req, timeout=1.5).close()
    except Exception:
        pass                                                # Lights isn't installed or isn't running: nothing to ask


class Curtain:
    """Govee Curtain Lights (H70B1) with LAN Control on. They take 20 colors over the network, one per strand, and
    nothing is stored on them: frames are streamed while Studio runs. They don't say whether they're on."""
    kind = "curtain"
    shape = "bars"
    spots = None

    def __init__(self, ip, name="Curtain"):
        self.ip, self.name = ip, name
        self.id = "govee-" + ip
        self.s = G.Streamer(ip)
        self.on, self.level = None, None                   # what Studio last set; unknown until then

    def describe(self):
        return {"id": self.id, "kind": self.kind, "name": self.name, "ip": self.ip, "leds": G.STRANDS,
                "product": "H70B1", "shape": self.shape, "spots": None}

    def status(self):
        return {"online": None, "on": self.on, "brightness": self.level, "playing": self.s.label}

    def power(self, on):
        if not on:
            self.s.stop()
        self.s.dev.power(on)
        self.on = bool(on)

    def brightness(self, pct):
        self.s.dev.brightness(pct)
        self.level = int(pct)

    def play(self, seq, fps, name, gamma, owned=None):
        src, fps = G.gif_source(seq, fps, gamma)
        take_curtain(self.ip)
        self.s.dev.power(True)
        self.on = True
        self.s.play(src, fps, name)
        return {"fps": fps}

    def let_go(self):
        """Another program is about to stream to this curtain: stop ours, leave the curtain on."""
        self.s.stop()

    def tile(self, img):
        out = Image.new("RGB", (G.STRANDS, 1))
        out.putdata(G.bars(img))
        return out


class Devices:
    def __init__(self, twinkly_ips=(), govee_ips=()):
        self.lock = threading.Lock()
        self.listed = list(twinkly_ips)
        self.all = {}                                       # id -> device
        for ip in govee_ips:
            c = Curtain(ip, "Curtain" if len(govee_ips) == 1 else "Curtain " + ip.rsplit(".", 1)[-1])   # the tab carries a Govee badge
            self.all[c.id] = c
        self.scanned = 0

    def scan(self):
        """Find Twinkly lights: new ones, and new addresses or names of ones already found."""
        for ip in sorted(set(T.discover(self.listed)) | set(self.listed)):
            try:
                about = T.Twinkly(ip).about()
            except Exception:
                continue                                    # a listed address that isn't answering
            did = "twinkly-" + (about["mac"] or ip)
            with self.lock:
                d = self.all.get(did)
                if d is None:
                    d = self.all[did] = TwinklyLights(ip, about)
            d.moved(ip, about)
            try:
                d.read_layout()
            except Exception:
                pass
        self.scanned = time.time()

    def get(self, did):
        with self.lock:
            d = self.all.get(did)
        if d is None:
            raise ValueError("no such lights (they may have been unplugged): look for them again")
        return d

    def listing(self):
        """Every device with its status, asked in parallel so one that isn't answering doesn't hold up the rest."""
        with self.lock:
            devs = sorted(self.all.values(), key=lambda d: (d.kind != "twinkly", d.describe()["name"].lower()))

        def one(d):
            out = d.describe()
            try:
                out.update(d.status())
            except Exception as e:
                out.update(online=False, on=None, brightness=None, playing=None, error=str(e)[:160])
            return out
        if not devs:
            return []
        with cf.ThreadPoolExecutor(max_workers=min(8, len(devs))) as ex:
            return list(ex.map(one, devs))
