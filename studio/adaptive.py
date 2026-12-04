#!/usr/bin/env python3
"""Adaptive lamps: Govee bulbs that follow the evening.

They come on warm white before sunset and brighten as daylight goes, turn yellow, then orange, and end the night
dim red. A lamp someone changes by hand (the Govee app, Mood lights, a switch) is left alone until the next
evening, or until Adaptive is turned off and on again.

Usage:  python -m studio.adaptive LAT LON [YYYY-MM-DD]     # print that evening's schedule
"""
import datetime as dt
import math
import sys
import threading
import time

from . import govee as G

KELVIN = 2700                  # the bulbs' warmest white (H6006 clamps anything lower to 2700)
LEAD = 45                      # minutes before sunset the lamps come on
DAY_ENDS = 4                   # an evening runs until 04:00 the next morning
TICK = 30                      # seconds between updates
FALLBACK_SUNSET = (18, 0)      # used when the location isn't known, or the sun doesn't set


def sunset(day, lat, lon):
    """Sunset on a calendar day as a UTC datetime, or None when the sun doesn't set (polar day/night)."""
    n = day.toordinal() + 1721425 - 2451545                 # days since J2000 at noon
    j = n - lon / 360.0
    m = math.radians((357.5291 + 0.98560028 * j) % 360)
    c = 1.9148 * math.sin(m) + 0.02 * math.sin(2 * m) + 0.0003 * math.sin(3 * m)
    lam = math.radians((math.degrees(m) + c + 180 + 102.9372) % 360)
    transit = 2451545.0 + j + 0.0053 * math.sin(m) - 0.0069 * math.sin(2 * lam)
    decl = math.asin(math.sin(lam) * math.sin(math.radians(23.4397)))
    phi = math.radians(lat)
    cosw = (math.sin(math.radians(-0.833)) - math.sin(phi) * math.sin(decl)) / (math.cos(phi) * math.cos(decl))
    if not -1 <= cosw <= 1:
        return None
    jd = transit + math.degrees(math.acos(cosw)) / 360.0
    return dt.datetime.fromtimestamp((jd - 2440587.5) * 86400, dt.timezone.utc)


def evening_of(now):
    """The calendar day an aware local time's evening belongs to: 01:00 still counts as last night."""
    return (now - dt.timedelta(hours=DAY_ENDS)).date()


def stops(day, tz, lat=None, lon=None, wind_down=(22, 30)):
    """The evening's schedule: [(local time, color, brightness %)], color = Kelvin (int) or (r, g, b)."""
    s = sunset(day, lat, lon) if lat is not None and lon is not None else None
    s = s.astimezone(tz) if s else dt.datetime.combine(day, dt.time(*FALLBACK_SUNSET), tz)
    b = dt.datetime.combine(day, dt.time(*wind_down), tz)
    m = lambda t, mins: t + dt.timedelta(minutes=mins)
    turn = m(s, 30)                                         # white hands over to color: the one visible step
    mid = max(turn, turn + (b - turn) / 2)
    raw = [(m(s, -LEAD), KELVIN, 30),                       # on, low: there is still daylight
           (s, KELVIN, 100),                                # sunset: full warm white
           (turn, KELVIN, 100),
           (turn, (255, 170, 60), 100),                     # yellow
           (mid, (255, 110, 10), 80),                       # orange
           (b, (255, 45, 0), 50),                           # wind-down: red-orange
           (m(b, 60), (255, 0, 0), 30)]                     # late: red, the same as Mood lights
    out = []
    for t, color, pct in raw:                               # midsummer: sunset can pass wind-down; keep the order
        out.append((max(t, out[-1][0]) if out else t, color, pct))
    return out


def target(now, tz, lat=None, lon=None, wind_down=(22, 30)):
    """What the lamps should show at an aware time: {"kelvin" or "rgb", "brightness"}, or None in the daytime."""
    now = now.astimezone(tz)
    sch = stops(evening_of(now), tz, lat, lon, wind_down)
    if now < sch[0][0]:
        return None
    for (t0, c0, p0), (t1, c1, p1) in zip(sch, sch[1:]):
        if t0 <= now < t1:
            f = (now - t0) / (t1 - t0)
            if isinstance(c0, tuple) and isinstance(c1, tuple):
                color = tuple(round(a + (b - a) * f) for a, b in zip(c0, c1))
            else:
                color = c0
            return _plan(color, p0 + (p1 - p0) * f)
    return _plan(sch[-1][1], sch[-1][2])


def _plan(color, pct):
    out = {"brightness": max(1, min(100, round(pct)))}
    out["rgb" if isinstance(color, tuple) else "kelvin"] = list(color) if isinstance(color, tuple) else color
    return out


def describe(plan):
    if not plan:
        return "waiting for dusk"
    if "kelvin" in plan:
        name = "warm white"
    else:
        g = plan["rgb"][1]
        name = "yellow" if g >= 140 else "orange" if g >= 60 else "red"
    return "%s %d%%" % (name, plan["brightness"])


def matches(st, plan):
    """Is a lamp's reported state still what we last sent it?"""
    if not st.get("onOff") or abs(st.get("brightness", 0) - plan["brightness"]) > 1:
        return False
    if "kelvin" in plan:
        return st.get("colorTemInKelvin") == plan["kelvin"]
    c = st.get("color") or {}
    return [c.get("r"), c.get("g"), c.get("b")] == list(plan["rgb"]) and not st.get("colorTemInKelvin")


class Adaptive:
    """Background loop that keeps the lamps on the evening's schedule."""

    def __init__(self, lamps, tz, lat=None, lon=None, wind_down=(22, 30), load=None, save=None, query=G.status):
        self.lamps, self.tz, self.lat, self.lon, self.wind_down = list(lamps), tz, lat, lon, wind_down
        self.load, self.save, self.query = load or (lambda: {}), save or (lambda d: None), query
        self.lock = threading.Lock()
        self.sent = {}                 # ip -> the plan last sent this evening
        self.plan = None
        self.readback = None           # do the lamps answer status requests? (None = not tried yet)
        d = self.load()
        self.enabled = bool(d.get("enabled"))
        self.paused = dict(d.get("paused") or {})          # ip -> the evening (ISO date) it was changed by hand

    def _store(self):
        self.save({"enabled": self.enabled, "paused": self.paused})

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception as e:                          # a lamp off the network must not end the loop
                print("adaptive: %s" % str(e)[:200], flush=True)
            time.sleep(TICK)

    def set_enabled(self, on):
        """Turning it on (again) also takes back any lamp that was changed by hand."""
        with self.lock:
            self.enabled, self.paused, self.sent = bool(on), {}, {}
            self._store()
        if on:
            self.tick()

    def pause(self, ips):
        """Hand these lamps to something else (Mood lights) for the rest of the evening."""
        with self.lock:
            ev = evening_of(dt.datetime.now(self.tz)).isoformat()
            for ip in ips:
                if ip in self.lamps:
                    self.paused[ip] = ev
                    self.sent.pop(ip, None)
            self._store()

    def tick(self, now=None):
        now = now or dt.datetime.now(self.tz)
        with self.lock:
            ev = evening_of(now.astimezone(self.tz)).isoformat()
            if any(v != ev for v in self.paused.values()):  # a new evening: every lamp is ours again
                self.paused = {k: v for k, v in self.paused.items() if v == ev}
                self._store()
            self.plan = plan = target(now, self.tz, self.lat, self.lon, self.wind_down)
            if not plan:
                self.sent = {}
            if not self.enabled or not plan:
                return
            mine = [ip for ip in self.lamps if ip not in self.paused]
            seen = self.query([ip for ip in mine if ip in self.sent]) if any(ip in self.sent for ip in mine) else {}
            if seen:
                self.readback = True
            elif any(ip in self.sent for ip in mine) and self.readback is None:
                self.readback = False
            for ip in mine:
                last = self.sent.get(ip)
                if last and ip in seen and not matches(seen[ip], last):
                    self.paused[ip] = ev
                    self.sent.pop(ip, None)
                    self._store()
                    print("adaptive: %s was changed by hand, leaving it alone until tomorrow" % ip, flush=True)
                    continue
                if last != plan:
                    self._send(ip, plan, last)
                    self.sent[ip] = plan

    def _send(self, ip, plan, last):
        g = G.Govee(ip)
        if not last:
            g.power(True)
            time.sleep(0.3)
        if not last or (plan.get("kelvin"), plan.get("rgb")) != (last.get("kelvin"), last.get("rgb")):
            g.kelvin(plan["kelvin"]) if "kelvin" in plan else g.color(*plan["rgb"])
            time.sleep(0.3)
        if not last or plan["brightness"] != last["brightness"]:
            g.brightness(plan["brightness"])

    def status(self):
        with self.lock:
            return {"enabled": self.enabled, "lamps": self.lamps, "paused": sorted(self.paused),
                    "plan": self.plan, "label": describe(self.plan), "located": self.lat is not None,
                    "readback": self.readback}


if __name__ == "__main__":
    lat, lon = float(sys.argv[1]), float(sys.argv[2])
    tz = dt.datetime.now().astimezone().tzinfo
    day = dt.date.fromisoformat(sys.argv[3]) if len(sys.argv) > 3 else evening_of(dt.datetime.now(tz))
    for t, color, pct in stops(day, tz, lat, lon):
        print(t.strftime("%a %H:%M"), ("%dK" % color) if isinstance(color, int) else "rgb%s" % (color,), "%d%%" % pct)
