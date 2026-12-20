"""The pick's face (mickey/ui/pickface.py): everything Mickey shows happens inside the gold disc."""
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

    def test_the_disc_changes_colour_for_done_error_and_asking(self):
        def centre_colour(face):
            px = disc_pixels(pf.render(face, 128), 128, shrink=0.95)
            vals, counts = np.unique(px[:, :3], axis=0, return_counts=True)
            return tuple(vals[counts.argmax()])
        self.assertEqual(centre_colour("done"), (76, 195, 138))
        self.assertEqual(centre_colour("error"), (232, 90, 90))
        self.assertEqual(centre_colour("asking"), (255, 138, 76))
        self.assertEqual(centre_colour("idle"), (255, 206, 84))
        self.assertEqual(centre_colour("listening"), (255, 206, 84))

    def test_the_bars_follow_the_voice(self):
        def ink(level):
            px = disc_pixels(pf.render("listening", 128, t=0.4, level=level), 128)
            return int(((px[:, :3].sum(axis=1)) < 200).sum())
        quiet, medium, loud = ink(0.0), ink(0.5), ink(1.0)
        self.assertLess(quiet, medium)
        self.assertLess(medium, loud)

    def test_the_bars_move_with_time_and_the_ring_turns(self):
        self.assertTrue(differs(pf.render("listening", 96, t=0.0, level=0.7), pf.render("listening", 96, t=0.2, level=0.7)))
        self.assertTrue(differs(pf.render("thinking", 96, t=0.0), pf.render("thinking", 96, t=0.15)))
        self.assertFalse(differs(pf.render("thinking", 96, t=0.0), pf.render("thinking", 96, t=0.0)))
        a, b = pf.render("thinking", 96, t=0.0), pf.render("thinking", 96, t=2.0)
        self.assertTrue(differs(a, b), "a full turn per ~1.1 s means two seconds is not the same frame")

    def test_a_glyph_never_leaves_the_disc(self):
        size = 160
        cx, cy, r = pf.disc_of(size)
        yy, xx = np.mgrid[0:size, 0:size]
        outside = np.hypot(xx + 0.5 - cx, yy + 0.5 - cy) > r * 1.12
        ref = np.asarray(pf.render("stopped", size), np.int32)          # a small glyph well inside the disc: the pick round it is the reference
        for f in ("listening", "thinking", "asking", "done", "error", "locked"):
            for t, lv in ((0.0, 1.0), (0.37, 1.0), (1.1, 0.4)):
                got = np.asarray(pf.render(f, size, t=t, level=lv), np.int32)
                self.assertLessEqual(int(np.abs(got - ref)[outside].max()), 2, f"{f} (t={t}) drew outside the disc")

    def test_the_disc_and_the_m_are_big_enough_to_read_at_pointer_size(self):
        cx, cy, r = pf.disc_of(64, 0.9)
        self.assertGreaterEqual(2 * r, 20, "the disc is at least 20 px across in a 64 px pointer")
        self.assertGreater(pf._assets()[2]["m_ratio"], 1.0, "the M is wider than the disc, like the logo")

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
