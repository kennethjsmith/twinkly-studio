#!/usr/bin/env python3
"""Library helpers for Twinkly Studio: safe names, themed folders, duplicate detection, catalog."""
import hashlib, json, os, re, shutil, sys, unicodedata
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("STUDIO_LIBRARY", os.path.join(ROOT, "library"))

# first matching rule wins; anything else goes to "unsorted" for you to sort
RULES = [
    ("halloween",   [r"halloween", r"pumpkin", r"skull", r"crow", r"lantern", r"evil", r"eyeball", r"ghost(?!busters)"]),
    ("anime",       [r"sailor"]),
    ("video-games", [r"pokemon", r"pikachu", r"vulpix", r"eevee", r"cubone", r"ditto", r"kirby", r"zelda", r"\blink\d*\b",
                     r"fusion", r"mario", r"metroid", r"piplup", r"sonic", r"minecraft"]),
    ("movies-tv",   [r"ghostbusters", r"grinch"]),
    ("seasonal",    [r"autumn", r"mushroom", r"firework", r"snow", r"xmas", r"christmas", r"thanksgiving"]),
    ("animals",     [r"\bcat\b", r"axolotl", r"\bfox\b", r"\bdog\b", r"\bbird\b"]),
    ("abstract",    [r"m\.? ?e\.?\]?", r"texture", r"radar", r"abstract", r"party light", r"moonlight", r"chill",
                     r"rotated", r"tabp", r"squares", r"\bb x\b"]),
]

def safe_name(fn):
    base, ext = os.path.splitext(fn)
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    base = re.sub(r"\(\d+\)", "", base)                 # " (1)" duplicates from browsers
    base = re.sub(r"[^A-Za-z0-9+&#.\- ]+", " ", base)
    base = re.sub(r"\s+", " ", base).strip(" ._-") or "untitled"
    return base + ".gif"

def category(fn):
    low = fn.lower()
    for cat, keys in RULES:
        if any(re.search(k, low) for k in keys):
            return cat
    return "unsorted"

def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def gif_info(path):
    im = Image.open(path)
    n = getattr(im, "n_frames", 1)
    total = 0
    for i in range(n):
        im.seek(i); total += im.info.get("duration", 100) or 100
    return {"size": list(im.size), "frames": n, "loop_ms": total}
