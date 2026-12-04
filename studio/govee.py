#!/usr/bin/env python3
"""Govee over the local network (LAN Control must be on for the device in the Govee app).

Curtain Lights V1 (H70B1) take 20 colors over the network, one per strand, so a GIF plays as 20 vertical
color bars. Unlike the Twinkly panels nothing is stored on the curtain: frames are streamed for as long as
this program runs. Lamps and bulbs get plain power / brightness / color.

Usage:  python -m studio.govee <ip> mood | off | color R G B PCT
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
STATUS_PORT = 4002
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

    def kelvin(self, k):
        """White at a color temperature (the H6006 bulb takes 2700-6500 and clamps the rest)."""
        self.cmd("colorwc", {"color": {"r": 0, "g": 0, "b": 0}, "colorTemInKelvin": int(k)})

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


_STATUS = {"sock": None, "lock": threading.Lock()}


def status(ips, timeout=1.5):
    """Ask lamps for their state: {ip: {"onOff", "brightness", "color", "colorTemInKelvin"}} for those that answer.
    Govee devices always answer to UDP port 4002, so that port must be free here (in Home Assistant it is mapped
    in config.yaml). If it isn't, nothing answers and this returns {}."""
    out = {}
    with _STATUS["lock"]:
        try:
            if _STATUS["sock"] is None:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("", STATUS_PORT))
                _STATUS["sock"] = s
            s = _STATUS["sock"]
            s.settimeout(0)
            try:
                while True:                                 # drop answers left over from an earlier call
                    s.recvfrom(4096)
            except OSError:
                pass
            for ip in ips:
                s.sendto(json.dumps({"msg": {"cmd": "devStatus", "data": {}}}).encode(), (ip, PORT))
            end = time.monotonic() + timeout
            while len(out) < len(ips) and time.monotonic() < end:
                s.settimeout(max(0.05, end - time.monotonic()))
                try:
                    raw, addr = s.recvfrom(4096)
                    msg = json.loads(raw).get("msg", {})
                except (socket.timeout, ValueError):
                    continue
                if addr[0] in ips and msg.get("cmd") == "devStatus":
                    out[addr[0]] = msg.get("data") or {}
        except OSError:
            pass
    return out


class Streamer:
    """Keeps sending frames to one curtain from a background thread until stopped or replaced."""

    def __init__(self, ip):
        self.dev = Govee(ip)
        self.lock = threading.Lock()
        self.source = None            # callable(seconds) -> list of STRANDS colors
        self.fps = 10
        self.label = None
        self.thread = None

    def play(self, source, fps, label):
        with self.lock:
            self.source, self.fps, self.label = source, max(1, min(MAX_FPS, fps)), label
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
                    src, fps = self.source, self.fps
                if src is None:
                    break
                now = time.monotonic()
                if not last_on:                             # arm once: every repeat blanks the curtain for an instant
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


def gif_source(seq, fps, gamma=2.2):
    """Frames from twinkly.to_constant_rate -> (source, fps): each frame squeezed to one color per strand."""
    step = max(1, math.ceil(fps / MAX_FPS))
    lut = [round(255 * (v / 255) ** gamma) for v in range(256)]
    rows = []
    for img in seq[::step]:
        px = img.convert("RGB").resize((STRANDS, 1), Image.BOX).load()
        rows.append([tuple(lut[v] for v in px[x, 0]) for x in range(STRANDS)])
    fps = max(1, round(fps / step))
    return (lambda t: rows[int(t * fps) % len(rows)]), fps


def mood_source(t):
    """Warm, slow drift: deep red through amber, each strand breathing gently. Nothing repeats quickly."""
    out = []
    for i in range(STRANDS):
        warm = 0.5 + 0.5 * math.sin(2 * math.pi * (t / 45 + i / STRANDS * 0.8))
        level = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(2 * math.pi * (t / 71 - i / STRANDS * 0.5) + 1.3))
        out.append((round(255 * level), round((18 + 70 * warm) * level), round(6 * warm * level)))
    return out


MOOD_BRIGHTNESS = 35
LAMP_COLOR, LAMP_BRIGHTNESS = (255, 0, 0), 30


def mood_lamp(ip):
    g = Govee(ip)
    g.power(True)
    time.sleep(0.3)
    g.color(*LAMP_COLOR)
    time.sleep(0.3)
    g.brightness(LAMP_BRIGHTNESS)


if __name__ == "__main__":
    ip, what = sys.argv[1], sys.argv[2]
    if what == "mood":
        s = Streamer(ip)
        s.dev.power(True)
        s.dev.brightness(MOOD_BRIGHTNESS)
        s.play(mood_source, 10, "Mood lights")
        print("mood lights running; Ctrl-C to stop")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            s.stop()
    elif what == "off":
        Govee(ip).power(False)
    elif what == "color":
        g = Govee(ip)
        g.power(True); time.sleep(0.3); g.color(*map(int, sys.argv[3:6])); time.sleep(0.3); g.brightness(int(sys.argv[6]))
