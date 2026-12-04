import unittest
from unittest import mock

from studio import devices as D
from studio import twinkly as T

ABOUT = {"192.168.0.105": {"name": "Twinkly Dots", "product": "TWD060STP", "leds": 60, "mac": "c05d898b5e95"},
         "192.168.0.120": {"name": "Twinkly Dots", "product": "TWD060STP", "leds": 60, "mac": "c05d898b5e95"},
         "192.168.0.220": {"name": "Twinkly Squares", "product": "TWQ064STW", "leds": 1024, "mac": "a0b765c69809"}}


class Found(unittest.TestCase):
    def setUp(self):
        self.answering = ["192.168.0.105", "192.168.0.220"]
        for p in (mock.patch.object(T, "discover", lambda also=(): list(self.answering)),
                  mock.patch.object(T.Twinkly, "about", lambda t: ABOUT[t.ip]),
                  mock.patch.object(D.TwinklyLights, "read_layout", lambda d: None)):
            p.start()
            self.addCleanup(p.stop)

    def test_twinkly_lights_are_found_by_themselves_and_curtains_are_listed(self):
        ds = D.Devices(govee_ips=["192.168.0.136"])
        ds.scan()
        self.assertEqual(sorted((d.kind, d.ip) for d in ds.all.values()),
                         [("curtain", "192.168.0.136"), ("twinkly", "192.168.0.105"), ("twinkly", "192.168.0.220")])

    def test_lights_keep_their_place_when_the_router_moves_them(self):
        ds = D.Devices()
        ds.scan()
        self.answering = ["192.168.0.120", "192.168.0.220"]
        ds.scan()
        dots = ds.get("twinkly-c05d898b5e95")
        self.assertEqual((len(ds.all), dots.ip, dots.t.ip), (2, "192.168.0.120", "192.168.0.120"))

    def test_lights_that_dont_answer_dont_hold_up_the_rest(self):
        ds = D.Devices()
        ds.scan()
        def status(d):
            if d.ip == "192.168.0.105":
                raise OSError("timed out")
            return {"online": True, "on": True, "brightness": 55, "movie": True, "playing": "Ember"}
        with mock.patch.object(D.TwinklyLights, "status", status):
            got = {d["name"]: (d["online"], d["playing"]) for d in ds.listing()}
        self.assertEqual(got, {"Twinkly Dots": (False, None), "Twinkly Squares": (True, "Ember")})

    def test_an_unknown_device_is_a_plain_error(self):
        with self.assertRaises(ValueError):
            D.Devices().get("twinkly-gone")


class Patterns(unittest.TestCase):
    def test_every_pattern_in_every_palette_loops_seamlessly(self):
        from studio import patterns as P
        for p in P.PATTERNS:
            for c in P.PALETTES:
                fr = P.frames(p, c, 20)
                self.assertTrue(all(im.size == (20, 1) for im, _ in fr))
                if len(fr) > 1:                             # the step from the last frame back to the first is no
                    px = [list(im.getdata()) for im, _ in fr]   # bigger than the biggest step inside the loop
                    step = lambda a, b: max(abs(x - y) for u, v in zip(a, b) for x, y in zip(u, v))
                    inside = max(step(px[i], px[i + 1]) for i in range(len(px) - 1))
                    self.assertLessEqual(step(px[-1], px[0]), inside + 2, (p, c))

    def test_pattern_ids(self):
        from studio import patterns as P
        self.assertEqual(P.parse("pattern/pulse/ruby"), ("pulse", "ruby"))
        self.assertIsNone(P.parse("samples/Ember.gif"))
        self.assertRaises(ValueError, P.parse, "pattern/pulse/nope")


if __name__ == "__main__":
    unittest.main()
