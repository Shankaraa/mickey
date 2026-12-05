"""L2: exact pixel change tracking and incremental perception."""

import unittest

from PIL import Image, ImageDraw

from mickey.perception import live
from mickey.perception.observer import Observer
from mickey.platform.fake import FakePlatform


def blank(w=320, h=200, c=(240, 240, 240)):
    return Image.new("RGB", (w, h), c)


class TestDirtyBoxes(unittest.TestCase):
    def test_identical_images_have_no_dirty_boxes(self):
        self.assertEqual(live.dirty_boxes(blank(), blank()), [])
        self.assertTrue(live.same(blank(), blank()))

    def test_single_pixel_change_is_found(self):
        b = blank()
        b.putpixel((130, 70), (239, 240, 240))          # one level in one channel: still a change
        self.assertFalse(live.same(blank(), b))
        boxes = live.dirty_boxes(blank(), b)
        self.assertEqual(len(boxes), 1)
        l, t, r, bt = boxes[0]
        self.assertTrue(l <= 130 < r and t <= 70 < bt)

    def test_size_change_or_missing_image_means_unknown(self):
        self.assertIsNone(live.dirty_boxes(blank(), blank(100, 100)))
        self.assertIsNone(live.dirty_boxes(None, blank()))
        self.assertFalse(live.same(None, blank()))

    def test_two_distant_changes_stay_two_boxes_and_neighbours_merge(self):
        a = blank(640, 400)
        b = blank(640, 400)
        ImageDraw.Draw(b).rectangle((10, 10, 30, 30), fill=(0, 0, 0))
        ImageDraw.Draw(b).rectangle((600, 350, 620, 380), fill=(0, 0, 0))
        self.assertEqual(len(live.dirty_boxes(a, b)), 2)
        ImageDraw.Draw(b).rectangle((40, 10, 60, 30), fill=(0, 0, 0))   # next to the first
        self.assertEqual(len(live.dirty_boxes(a, b)), 2)

    def test_boxes_stay_inside_the_image(self):
        b = blank(100, 70)
        b.putpixel((99, 69), (0, 0, 0))
        for box in live.dirty_boxes(blank(100, 70), b):
            self.assertTrue(0 <= box[0] < box[2] <= 100 and 0 <= box[1] < box[3] <= 70)

    def test_rgba_and_rgb_compare(self):
        self.assertTrue(live.same(blank().convert("RGBA"), blank()))


class TestIncrementalObserver(unittest.TestCase):
    def setUp(self):
        self.p = FakePlatform()
        self.p.focus_app = "acmeerp.exe"        # a legacy app with no accessibility: pixels only

    @staticmethod
    def sig(obs):
        return sorted((e.role, e.name, tuple(e.rect.to_list())) for e in obs.elements)

    def full(self):
        o = Observer(self.p)
        o.incremental = False
        return o.observe(force=True)

    def test_incremental_equals_full_read_on_every_screen(self):
        o = Observer(self.p)
        for scr in ("main", "invoices", "invoice_1001", "new_invoice", "exported", "main", "invoices"):
            self.p.state["acmeerp.exe"] = scr
            self.assertEqual(self.sig(o.observe(force=True)), self.sig(self.full()), scr)
        self.assertGreater(o.stats["incremental"] + o.stats["exact_hits"], 0)

    def test_unchanged_screen_is_an_exact_hit_even_when_forced(self):
        o = Observer(self.p)
        a = o.observe(force=True)
        b = o.observe(force=True)
        self.assertEqual(o.stats["exact_hits"], 1)
        self.assertEqual(self.sig(a), self.sig(b))

    def test_a_typed_value_is_never_hidden_by_the_cache(self):
        self.p.focus_app = "notes"
        self.p.state["notes"] = "doc"
        o = Observer(self.p)
        o.observe(force=True)
        self.p._type_text("hello")
        self.p.focused_widget = None
        after = o.observe(force=True)
        self.assertEqual(self.sig(after), self.sig(self.full()))

    def test_invalidate_keeps_pixels_but_not_the_fingerprint_shortcut(self):
        o = Observer(self.p)
        o.observe(force=True)
        win = self.p.foreground_window()
        o.invalidate(win)
        o.observe(win)                       # not forced, but invalidated: it can only be reused by exact comparison
        self.assertEqual(o.stats["cache_hits"], 0)

    def test_window_that_moved_is_read_in_full(self):
        o = Observer(self.p)
        o.observe(force=True)
        app = self.p._app("acmeerp.exe")
        l, t, r, b = app.rect
        app.rect = (l + 30, t + 20, r + 30, b + 20)
        before = o.stats["full_reads"]
        got = o.observe(force=True)
        self.assertEqual(o.stats["full_reads"], before + 1)
        self.assertEqual(self.sig(got), self.sig(self.full()))

    def test_cached_elements_are_not_shared_between_observations(self):
        o = Observer(self.p)
        a = o.observe(force=True)
        a.elements[0].name = "TAMPERED"
        b = o.observe(force=True)
        self.assertNotEqual(b.elements[0].name, "TAMPERED")

    def test_supplied_screenshot_is_used_instead_of_a_second_capture(self):
        o = Observer(self.p)
        win = self.p.foreground_window()
        shot = self.p.capture(win.rect)
        calls = []
        real = self.p.capture
        self.p.capture = lambda *a, **k: (calls.append(1), real(*a, **k))[1]
        o.observe(win, shot=shot)
        self.assertEqual(calls, [])
        o.observe(win, shot=Image.new("RGB", (5, 5)))   # wrong size: ignored, captured normally
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
