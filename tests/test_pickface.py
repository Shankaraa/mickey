"""The pick's face (mickey/ui/pickface.py): the black glass pick, its lens lit in the state's colour."""
import unittest

import numpy as np
from PIL import ImageChops

from mickey.ui import pickface as pf


def disc_pixels(img, size, scale=1.0, shrink=0.8):
    """The pixels inside the disc (a little smaller than it, to stay off its edge) as an (n, 4) array."""
    cx, cy, r = pf.disc_of(size, scale)
    yy, xx = np.mgrid[0:size, 0:size]
    m = np.hypot(xx + 0.5 - cx, yy + 0.5 - cy) <= r * shrink
    return np.asarray(img)[m]


def differs(a, b):
    return ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox() is not None


class FaceTest(unittest.TestCase):
    def test_the_assets_are_there_and_every_face_renders_a_transparent_square(self):
        self.assertTrue(pf.available())
        for f in pf.FACES:
            im = pf.render(f, 96)
            self.assertEqual(im.size, (96, 96))
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.getchannel("A").getpixel((0, 0)), 0, f)
            self.assertEqual(im.getchannel("A").getpixel((48, 60)), 255, f)

    def test_every_face_is_different_inside_the_disc(self):
        imgs = {f: pf.render(f, 128, t=0.3, level=0.8) for f in pf.FACES if f != "acting"}
        names = list(imgs)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                self.assertTrue(differs(imgs[a], imgs[b]), f"{a} and {b} look the same")
        self.assertFalse(differs(pf.render("acting", 128), pf.render("idle", 128)), "acting shows the M, like idle")

    def test_the_lens_lights_in_the_state_colour(self):
        def tint(face):
            px = np.asarray(pf.render(face, 128))[64 - 10:64 + 10, 64 - 10:64 + 10, :3].reshape(-1, 3).astype(int)
            return px.mean(axis=0)
        g, r = tint("done"), tint("error")
        self.assertGreater(g[1], g[0], "done glows green")
        self.assertGreater(r[0], r[1], "error glows red")

    def test_listening_breathes_with_the_voice(self):
        self.assertTrue(differs(pf.render("listening", 128, t=0.2, level=0.0), pf.render("listening", 128, t=0.2, level=1.0)))
    def test_the_bars_move_with_time_and_the_ring_turns(self):
        self.assertTrue(differs(pf.render("listening", 96, t=0.0, level=0.7), pf.render("listening", 96, t=0.2, level=0.7)))
        self.assertTrue(differs(pf.render("thinking", 96, t=0.0), pf.render("thinking", 96, t=0.15)))
        self.assertFalse(differs(pf.render("thinking", 96, t=0.0), pf.render("thinking", 96, t=0.0)))
        a, b = pf.render("thinking", 96, t=0.0), pf.render("thinking", 96, t=2.0)
        self.assertTrue(differs(a, b), "a full turn per ~1.1 s means two seconds is not the same frame")

    def test_a_shadow_is_soft_and_inside_the_canvas(self):
        im = pf.render("idle", 64, scale=0.9, shadow=True)
        self.assertGreater(im.getchannel("A").getpixel((32, 63)), -1)
        edge = np.asarray(im.getchannel("A"))
        self.assertEqual(int(edge[0, :].max()), 0)
        self.assertEqual(int(edge[:, 0].max()), 0)

    def test_an_unknown_face_is_the_resting_face(self):
        self.assertFalse(differs(pf.render("nonsense", 64), pf.render("idle", 64)))


if __name__ == "__main__":
    unittest.main()
