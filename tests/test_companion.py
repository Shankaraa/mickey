"""The companion's geometry and drawing (ui/companion.py). No display needed."""

import math
import os
import unittest
from unittest import mock

from mickey.core.config import UIConfig
from mickey.core.types import Rect
from mickey.ui import companion as c

SCREEN = (0, 0, 1920, 1080)


class ParkTest(unittest.TestCase):
    def test_tip_rests_just_below_right_of_the_target_centre(self):
        x, y = c.park_point([100, 200, 200, 240], SCREEN)
        tip = (x + c.TIP[0], y + c.TIP[1])
        self.assertEqual(tip, (150 + c.PARK_OFFSET, 220 + c.PARK_OFFSET))

    def test_accepts_a_rect_object(self):
        self.assertEqual(c.park_point(Rect(100, 200, 200, 240), SCREEN), c.park_point([100, 200, 200, 240], SCREEN))

    def test_stays_on_screen_at_every_edge(self):
        for rect in ([1900, 1060, 1920, 1080], [0, 0, 4, 4], [1910, 0, 1920, 10], [-50, -50, -10, -10]):
            x, y = c.park_point(rect, SCREEN)
            self.assertTrue(0 <= x <= SCREEN[2] - c.SIZE and 0 <= y <= SCREEN[3] - c.SIZE, (rect, x, y))


class FlightTest(unittest.TestCase):
    def test_travel_time_is_bounded_and_grows_with_distance(self):
        short = c.travel_ms((0, 0), (40, 0))
        long_ = c.travel_ms((0, 0), (1800, 900))
        self.assertGreaterEqual(short, c.TRAVEL_MIN_MS)
        self.assertLessEqual(long_, c.TRAVEL_MAX_MS)
        self.assertLess(short, long_)

    def test_reduce_motion_and_tiny_hops_jump(self):
        self.assertEqual(c.travel_ms((0, 0), (900, 900), reduce_motion=True), 0)
        self.assertEqual(c.travel_ms((10, 10), (11, 12)), 0)
        self.assertEqual(c.flight_path((0, 0), (500, 300), 0), [(500, 300)])

    def test_path_ends_exactly_at_the_target_with_one_point_per_frame(self):
        pts = c.flight_path((0, 0), (800, 400), 240)
        self.assertEqual(pts[-1], (800, 400))
        self.assertEqual(len(pts), 15)

    def test_it_slows_down_as_it_arrives(self):
        pts = [(0, 0)] + c.flight_path((0, 0), (1000, 0), 320)
        steps = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
        self.assertGreater(steps[0], 4 * steps[-1])

    def test_the_arc_bows_upward_whichever_way_it_flies(self):
        for start, end in (((0, 500), (1000, 500)), ((1000, 500), (0, 500))):
            pts = c.flight_path(start, end, 320)
            self.assertLess(min(y for _, y in pts), 500, (start, end))

    def test_never_overshoots_the_screen_box_spanned_by_the_trip_plus_the_bow(self):
        pts = c.flight_path((100, 100), (900, 700), 300)
        for x, y in pts:
            self.assertTrue(-200 <= x <= 1100 and -200 <= y <= 900)


class DrawTest(unittest.TestCase):
    def test_every_mood_draws_a_transparent_square_image(self):
        for mood in ("busy", "ask", "happy"):
            img = c.render("#7c9cff", mood)
            self.assertEqual(img.size, (c.SIZE, c.SIZE))
            self.assertEqual(img.mode, "RGBA")
            alpha = img.getchannel("A")
            self.assertEqual(alpha.getpixel((c.SIZE - 1, 0)), 0, "the corner away from the arrow is see-through")
            self.assertEqual(alpha.getpixel((10, 18)), 255, "the body is solid")

    def test_mickey_keeps_his_own_fur_in_every_state(self):
        fur = c._hex(c.PALETTE["F"])
        x, y = c.MARGIN + 6 * c.PX, c.MARGIN + 9 * c.PX         # an art pixel inside the body
        for colour, mood in (("#7c9cff", "busy"), ("#f5b14c", "ask"), ("#4cc38a", "happy")):
            self.assertEqual(c.render(colour, mood).getpixel((x, y)), fur, mood)

    def test_the_badge_carries_the_state_colour_and_busy_has_none(self):
        def has(img, colour):
            return c._hex(colour) in set(img.getdata())
        self.assertTrue(has(c.render("#f5b14c", "ask"), "#f5b14c"))
        self.assertTrue(has(c.render("#4cc38a", "happy"), "#4cc38a"))
        self.assertFalse(has(c.render("#7c9cff", "busy"), "#7c9cff"))

    def test_art_uses_only_mickeys_palette_and_fits_the_window(self):
        for mood in ("busy", "ask", "happy"):
            grid = c.art(mood)
            self.assertTrue(set("".join(grid)) <= set(c.PALETTE) | {"."}, mood)
            self.assertLessEqual(c.MARGIN + (max(map(len, grid)) + 1) * c.PX, c.SIZE)
            self.assertLessEqual(c.MARGIN + (len(grid) + 1) * c.PX, c.SIZE)
        self.assertEqual(c.art()[0][0], "O", "the tip is the top-left art pixel, which TIP points at")
        self.assertEqual(c.TIP, (c.MARGIN, c.MARGIN))

    def test_every_state_maps_to_a_theme_colour_and_a_mood(self):
        from mickey.ui import theme
        for st, colour in c.COLOUR_FOR_STATE.items():
            self.assertTrue(getattr(theme.DARK, colour).startswith("#"))
            self.assertIn(c.MOOD_FOR_STATE[st], ("busy", "ask", "happy"))


class SwitchTest(unittest.TestCase):
    def test_on_by_default_and_off_by_config_or_env(self):
        with mock.patch.dict(os.environ, {"MICKEY_COMPANION": ""}):
            self.assertTrue(c.enabled(UIConfig()))
            self.assertFalse(c.enabled(UIConfig(companion=False)))
        with mock.patch.dict(os.environ, {"MICKEY_COMPANION": "0"}):
            self.assertFalse(c.enabled(UIConfig()))


if __name__ == "__main__":
    unittest.main()
