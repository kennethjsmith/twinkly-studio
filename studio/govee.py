#!/usr/bin/env python3
"""Govee over the local network (LAN Control must be on for the device in the Govee app).

Curtain Lights V1 (H70B1) take 20 colors over the network, one per strand, so a GIF plays as 20 vertical
color bars. Unlike the Twinkly panels nothing is stored on the curtain: frames are streamed for as long as
this program runs.

Usage:  python -m studio.govee <ip> off | color R G B PCT
"""
import base64
import json
import math
import socket
import sys
import threading
import time

from PIL import Image

STRANDS = 20
PORT = 4003
MAX_FPS = 20


class Govee:
    def __init__(self, ip):
        self.ip = ip
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def cmd(self, cmd, data):
        self.sock.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(), (self.ip, PORT))

    def power(self, on):
        self.cmd("turn", {"value": 1 if on else 0})

    def brightness(self, pct):
        self.cmd("brightness", {"value": max(1, min(100, int(pct)))})

    def color(self, r, g, b):
        self.cmd("colorwc", {"color": {"r": r, "g": g, "b": b}, "colorTemInKelvin": 0})

    def _razer(self, body):
        x = 0
        for v in body:
            x ^= v
        self.cmd("razer", {"pt": base64.b64encode(bytes(body) + bytes([x])).decode()})

    def stream(self, on):
        self._razer([0xBB, 0x00, 0x01, 0xB1, 1 if on else 0])

    def frame(self, colors):
        """colors: STRANDS (r, g, b) tuples, left to right."""
        n = len(colors)
        body = [0xBB, 0x00, 2 + 3 * n, 0xB0, 0x00, n]
        for c in colors:
            body += [int(c[0]), int(c[1]), int(c[2])]
        self._razer(body)


class Streamer:
    """Keeps sending frames to one curtain from a background thread until stopped or replaced."""

    def __init__(self, ip):
        self.dev = Govee(ip)
        self.lock = threading.Lock()
        self.source = None            # callable(seconds) -> list of STRANDS colors
        self.fps = 10
        self.label = None
        self.thread = None
        self.arm = False

    def play(self, source, fps, label):
        with self.lock:
            self.source, self.fps, self.label, self.arm = source, max(1, min(MAX_FPS, fps)), label, True
            if not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()

    def stop(self):
        with self.lock:
            self.source, self.label = None, None
        t = self.thread
        if t and t is not threading.current_thread():
            t.join(timeout=2)

    def _run(self):
        t0 = time.monotonic()
        last_on = 0
        try:
            while True:
                with self.lock:
                    src, fps, arm = self.source, self.fps, self.arm
                    self.arm = False
                if src is None:
                    break
                now = time.monotonic()
                # Anything else commanding the curtain (the Govee app, Google) drops it out of streaming, and it then
                # ignores frames. Start streaming on every play, and remind it every ten minutes (each reminder
                # blanks the curtain for an instant, so not more often).
                if arm or now - last_on > 600:
                    self.dev.stream(True)
                    last_on = now
                self.dev.frame(src(now - t0))
                time.sleep(1.0 / fps)
        except OSError:
            pass
        finally:
            try:
                self.dev.stream(False)
            except OSError:
                pass


def bars(img):
    """One color per strand, left to right: the picture squeezed to STRANDS columns (before gamma)."""
    px = img.convert("RGB").resize((STRANDS, 1), Image.BOX).load()
    return [px[x, 0] for x in range(STRANDS)]


def gif_source(seq, fps, gamma=2.2):
    """Frames from twinkly.to_constant_rate -> (source, fps): each frame squeezed to one color per strand."""
    step = max(1, math.ceil(fps / MAX_FPS))
    lut = [round(255 * (v / 255) ** gamma) for v in range(256)]
    rows = []
    for img in seq[::step]:
        rows.append([tuple(lut[v] for v in c) for c in bars(img)])
    fps = max(1, round(fps / step))
    return (lambda t: rows[int(t * fps) % len(rows)]), fps


if __name__ == "__main__":
    ip, what = sys.argv[1], sys.argv[2]
    if what == "off":
        Govee(ip).power(False)
    elif what == "color":
        g = Govee(ip)
        g.power(True); time.sleep(0.3); g.color(*map(int, sys.argv[3:6])); time.sleep(0.3); g.brightness(int(sys.argv[6]))
