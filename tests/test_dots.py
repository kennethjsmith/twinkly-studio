import unittest

from PIL import Image

from studio import twinkly as T


class FakeLights(T.Twinkly):
    """A Twinkly that answers /led/layout/full from a given layout and records nothing else."""

    def __init__(self, layout):
        super().__init__("0.0.0.0")
        self.layout = layout
        self.set_gamma(1.0)                                 # keep colors as they are, to compare them

    def _call(self, path, *a, **k):
        assert path == "/led/layout/full", path
        return self.layout


def quarters():
    """32x32: red top-left, green top-right, blue bottom-left, white bottom-right."""
    img = Image.new("RGB", (32, 32))
    for x in range(32):
        for y in range(32):
            img.putpixel((x, y), [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)][(y >= 16) * 2 + (x >= 16)])
    return img


def leds(frame):
    return [tuple(frame[i:i + 3]) for i in range(0, len(frame), 3)]


class Dots(unittest.TestCase):
    def test_mapped_dots_take_the_color_where_they_hang(self):
        corners = [{"x": -1, "y": 1, "z": 0}, {"x": 1, "y": 1, "z": 0}, {"x": -1, "y": 0, "z": 0}, {"x": 1, "y": 0, "z": 0}]
        t = FakeLights({"source": "2d", "coordinates": corners})          # y grows upward: y=1 is the top
        self.assertEqual(leds(t.movie([quarters()])), [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)])
        self.assertTrue(t.mapped)

    def test_unmapped_dots_play_vertical_stripes_along_the_string(self):
        line = [{"x": -1 + 2 * i / 59, "y": i / 59, "z": 0} for i in range(60)]
        t = FakeLights({"source": "linear", "synthesized": True, "coordinates": line})
        out = leds(t.movie([quarters()]))
        self.assertEqual(len(out), 60)
        self.assertEqual(out[0], (128, 0, 128))             # left half: red above blue
        self.assertEqual(out[-1], (128, 255, 128))          # right half: green above white
        self.assertFalse(t.mapped)

    def test_the_panel_grid_is_still_pixel_for_pixel(self):
        grid = [{"x": c / 31, "y": 1 - r / 31, "z": 0} for r in range(32) for c in range(32)]
        t = FakeLights({"source": "2d", "coordinates": grid})
        out = leds(t.movie([quarters()]))
        self.assertEqual((len(out), out[0], out[31], out[-1]), (1024, (255, 0, 0), (0, 255, 0), (255, 255, 255)))


if __name__ == "__main__":
    unittest.main()
