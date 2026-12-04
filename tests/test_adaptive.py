import datetime as dt
import unittest
import zoneinfo

from studio import adaptive as A

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
LAT, LON = 47.6, -122.33                                    # Seattle: 3 Dec 2026 sunset is 16:19 PST
at = lambda h, m, day=3: dt.datetime(2026, 12, day, h, m, tzinfo=TZ)


class Sun(unittest.TestCase):
    def test_winter_sunset(self):
        s = A.sunset(dt.date(2026, 12, 3), LAT, LON).astimezone(TZ)
        self.assertLess(abs((s - at(16, 19)).total_seconds()), 240)

    def test_summer_sunset(self):
        s = A.sunset(dt.date(2026, 6, 21), LAT, LON).astimezone(TZ)
        self.assertLess(abs((s - dt.datetime(2026, 6, 21, 21, 11, tzinfo=TZ)).total_seconds()), 240)

    def test_polar_night_has_no_sunset(self):
        self.assertIsNone(A.sunset(dt.date(2026, 12, 21), 78.2, 15.6))


class Schedule(unittest.TestCase):
    def t(self, *a, **k):
        return A.target(at(*a, **k), TZ, LAT, LON)

    def test_daytime_is_left_alone(self):
        self.assertIsNone(self.t(12, 0))
        self.assertIsNone(self.t(15, 30))

    def test_evening_runs_white_yellow_orange_red(self):
        self.assertEqual(self.t(15, 35), {"kelvin": 2700, "brightness": 31})
        self.assertEqual(self.t(16, 30), {"kelvin": 2700, "brightness": 100})
        names = [A.describe(self.t(h, m)).split(" ")[0] for h, m in ((17, 0), (19, 45), (22, 45))]
        self.assertEqual(names, ["yellow", "orange", "red"])

    def test_after_midnight_still_last_night(self):
        self.assertEqual(self.t(1, 0, day=4), {"rgb": [255, 0, 0], "brightness": 30})
        self.assertIsNone(self.t(5, 0, day=4))

    def test_brightness_never_rises_after_sunset_and_steps_are_small(self):
        prev, t = None, at(16, 30)
        while t < at(23, 59):
            p = A.target(t, TZ, LAT, LON)
            if prev:
                self.assertLessEqual(p["brightness"], prev["brightness"])
                self.assertLessEqual(prev["brightness"] - p["brightness"], 1)
            prev, t = p, t + dt.timedelta(seconds=A.TICK)

    def test_midsummer_sunset_after_wind_down_stays_ordered(self):
        sch = A.stops(dt.date(2026, 6, 21), TZ, LAT, LON, wind_down=(21, 0))
        self.assertEqual([t for t, _, _ in sch], sorted(t for t, _, _ in sch))
        self.assertEqual(A.target(dt.datetime(2026, 6, 21, 23, 30, tzinfo=TZ), TZ, LAT, LON, (21, 0))["rgb"], [255, 0, 0])

    def test_unknown_location_assumes_18_00(self):
        self.assertEqual(A.stops(dt.date(2026, 12, 3), TZ)[1][0], at(18, 0))


class Loop(unittest.TestCase):
    def make(self, seen):
        self.sent, self.saved = [], {}
        a = A.Adaptive(["a", "b"], TZ, LAT, LON, load=lambda: {"enabled": True}, save=self.saved.update, query=lambda ips: {i: seen[i] for i in ips if i in seen})
        a._send = lambda ip, plan, last: self.sent.append((ip, plan))
        return a

    def test_sends_once_then_only_on_change(self):
        a = self.make({})
        a.tick(at(16, 30)); a.tick(at(16, 31))
        self.assertEqual([ip for ip, _ in self.sent], ["a", "b"])
        a.tick(at(17, 30))
        self.assertEqual(len(self.sent), 4)

    def test_lamp_changed_by_hand_is_left_until_the_next_evening(self):
        seen = {}
        a = self.make(seen)
        a.tick(at(16, 30))
        echo = lambda p: {"onOff": 1, "brightness": p["brightness"], "colorTemInKelvin": p.get("kelvin", 0),
                          "color": dict(zip("rgb", p.get("rgb", (0, 0, 0))))}
        seen["a"] = echo(self.sent[0][1])                   # a shows what it was sent; b was switched off by hand
        seen["b"] = dict(echo(self.sent[1][1]), onOff=0)
        a.tick(at(18, 0))
        seen["a"] = echo(self.sent[-1][1])
        a.tick(at(19, 0))
        self.assertEqual([ip for ip, _ in self.sent], ["a", "b", "a", "a"])
        self.assertEqual(self.saved["paused"], {"b": "2026-12-03"})
        del seen["a"], seen["b"]
        a.tick(at(16, 30, day=4))
        self.assertEqual([ip for ip, _ in self.sent][-2:], ["a", "b"])

    def test_off_does_nothing_and_on_again_takes_lamps_back(self):
        a = self.make({})
        a.enabled = False
        a.tick(at(18, 0))
        self.assertEqual(self.sent, [])
        a.pause(["a", "b"])
        a.set_enabled(True)
        self.assertEqual(a.paused, {})


if __name__ == "__main__":
    unittest.main()
