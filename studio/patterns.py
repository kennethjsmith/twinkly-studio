"""Patterns for lights in a line (the Dots, a curtain's strands): made here instead of taken from a GIF.

A pattern is a way of moving (Pulse, Wave, Comet...) and a palette is the colors it moves in. Each is rendered as
a seamless loop of frames one pixel high and one pixel per light, which then travels the same road as a GIF:
stored on Twinkly lights as a movie, streamed to a curtain.
"""
import colorsys
import math
import random

from PIL import Image

LOOP_S = 12                    # seconds in one loop at 1x speed
FPS = 20

PALETTES = {                   # name -> colors the pattern moves through, in a circle
    "ruby": [(255, 0, 90), (190, 0, 50), (255, 50, 130)],
    "champagne": [(255, 190, 120), (255, 150, 80), (255, 215, 165)],
    "ember": [(255, 60, 0), (255, 125, 10), (200, 20, 0)],
    "sunset": [(255, 60, 80), (255, 140, 20), (150, 40, 200)],
    "ocean": [(0, 120, 255), (0, 220, 200), (40, 60, 255)],
    "forest": [(20, 200, 60), (140, 220, 20), (0, 150, 90)],
    "ice": [(170, 215, 255), (255, 255, 255), (110, 170, 255)],
    "rainbow": None,
}


def color(palette, x):
    """The palette's color at x, where x goes around a circle of length 1."""
    x %= 1.0
    stops = PALETTES[palette]
    if stops is None:
        return tuple(round(255 * v) for v in colorsys.hsv_to_rgb(x, 1.0, 1.0))
    f = x * len(stops)
    a, b = stops[int(f) % len(stops)], stops[(int(f) + 1) % len(stops)]
    return tuple(a[k] + (b[k] - a[k]) * (f - int(f)) for k in range(3))


def _wave(x):
    return 0.5 + 0.5 * math.sin(2 * math.pi * x)


# Each pattern: (t, i, n, r) -> (level 0-1, palette position). t runs 0-1 over the loop, i is the light, r holds
# that light's own random numbers. Whole numbers of cycles per loop are what make the loop seamless.
def pulse(t, i, n, r):
    """Every light breathing at its own pace: the twinkle of the Twinkly app's Pulse."""
    return 0.08 + 0.92 * _wave(r["k"] * t + r["a"]) ** 1.6, r["b"] * 0.35


def wave(t, i, n, r):
    """Brightness rolling along the string."""
    return 0.1 + 0.9 * _wave(2 * i / n - 3 * t) ** 1.5, i / n * 0.5 + t


def flow(t, i, n, r):
    """The palette sliding along the string, all lights lit."""
    return 1.0, i / n + t


def comet(t, i, n, r):
    """Two bright heads chasing each other, with fading tails."""
    lvl = 0.0
    for head in (3 * t * n, 3 * t * n + n / 2):
        lvl = max(lvl, math.exp(-((head - i) % n) / (n / 9.0)))
    return 0.04 + 0.96 * lvl, i / n * 0.3 + t


def sparkle(t, i, n, r):
    """A dim glow with sudden sparks that fade."""
    lvl = 0.12
    for s in r["sparks"]:
        lvl += math.exp(-((t - s) % 1.0) * LOOP_S / 0.45)
    return min(1.0, lvl), r["b"] * 0.5


def candle(t, i, n, r):
    """An unsteady flicker, each light on its own."""
    lvl = 0.55 + 0.25 * math.sin(2 * math.pi * (3 * t + r["a"])) + 0.14 * math.sin(2 * math.pi * (7 * t + r["b"])) \
        + 0.06 * math.sin(2 * math.pi * (13 * t + r["c"]))
    return max(0.05, min(1.0, lvl)), r["b"] * 0.25


def breathe(t, i, n, r):
    """All the lights rising and falling together while the color drifts."""
    return 0.12 + 0.88 * (0.5 - 0.5 * math.cos(2 * math.pi * 2 * t)), i / n * 0.25 + t


def glow(t, i, n, r):
    """Steady: the palette spread along the string."""
    return 1.0, i / n


PATTERNS = {"pulse": pulse, "wave": wave, "flow": flow, "comet": comet, "sparkle": sparkle, "candle": candle,
            "breathe": breathe, "glow": glow}


def parse(pid):
    """'pattern/pulse/ruby' -> ('pulse', 'ruby'), or None when it isn't a pattern id."""
    parts = str(pid).split("/")
    if len(parts) != 3 or parts[0] != "pattern":
        return None
    if parts[1] not in PATTERNS or parts[2] not in PALETTES:
        raise ValueError("no such pattern")
    return parts[1], parts[2]


def frames(pattern, palette, n):
    """[(image n wide and 1 high, duration in ms)] for one loop, in the shape twinkly.load_gif returns."""
    fn, rnd = PATTERNS[pattern], random.Random(pattern)     # the same lights sparkle the same way every time
    rs = [{"a": rnd.random(), "b": rnd.random(), "c": rnd.random(), "k": rnd.choice((2, 3, 3, 4, 5)),
           "sparks": [rnd.random() for _ in range(3)]} for _ in range(n)]
    count = 1 if pattern == "glow" else LOOP_S * FPS
    out = []
    for f in range(count):
        t = f / count
        img = Image.new("RGB", (n, 1))
        px = []
        for i in range(n):
            lvl, where = fn(t, i, n, rs[i])
            px.append(tuple(round(c * lvl) for c in color(palette, where)))
        img.putdata(px)
        out.append((img, 1000 // FPS))
    return out


def listing():
    return {"patterns": [{"id": k, "about": (v.__doc__ or "").strip()} for k, v in PATTERNS.items()], "palettes": [
        {"id": k, "colors": ["#%02x%02x%02x" % tuple(round(c) for c in color(k, x / 5.0)) for x in range(5)]} for k in PALETTES]}
