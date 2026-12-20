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
    def test_every_mood_is_a_transparent_square_pick(self):
        for mood in ("busy", "ask", "happy", "done"):
            img = c.render("", mood)
            self.assertEqual(img.size, (c.SIZE, c.SIZE))
            self.assertEqual(img.mode, "RGBA")
            alpha = img.getchannel("A")
            self.assertEqual(alpha.getpixel((0, 0)), 0, "the corners are see-through")
            self.assertEqual(alpha.getpixel((c.SIZE // 2, c.SIZE // 2)), 255, "the middle of the pick is solid")

    def test_the_point_is_at_the_top_centre_where_TIP_says(self):
        img = c.render("", "busy")
        alpha = img.getchannel("A")
        top = next(y for y in range(c.SIZE) if max(alpha.getpixel((x, y)) for x in range(c.SIZE)) > 128)
        xs = [x for x in range(c.SIZE) if alpha.getpixel((x, top + 1)) > 128]
        self.assertLessEqual(abs(top - c.TIP[1]), 3)
        self.assertLessEqual(abs(sum(xs) / len(xs) - c.TIP[0]), 3)

    def test_ask_and_done_carry_a_badge_and_busy_does_not(self):
        def corner(mood):                                            # the bottom-right quarter, where the badge sits
            im = c.render("", mood).crop((c.SIZE * 3 // 5, c.SIZE * 3 // 5, c.SIZE, c.SIZE))
            return set(im.getdata())
        amber, green = (255, 138, 76, 255), (76, 195, 138, 255)
        self.assertIn(amber, corner("ask"))
        self.assertIn(green, corner("happy"))
        self.assertNotIn(amber, corner("busy"))
        self.assertNotIn(green, corner("busy"))

    def test_the_pick_keeps_its_brown_in_every_state(self):
        for mood in ("busy", "ask", "happy"):
            px = c.render("", mood).getpixel((c.SIZE // 2 - 12, c.SIZE // 2 + 6))
            self.assertTrue(px[0] > px[1] > px[2], (mood, px))        # brown: red > green > blue

    def test_a_missing_sprite_falls_back_to_a_plain_pick(self):
        saved = dict(c._SPRITES)
        c._SPRITES.clear()
        try:
            with mock.patch("mickey.ui.iconset.DIR", __import__("pathlib").Path("/nonexistent")):
                img = c.render("", "busy")
            self.assertEqual(img.size, (c.SIZE, c.SIZE))
            self.assertIsNotNone(img.getbbox())
        finally:
            c._SPRITES.clear(); c._SPRITES.update(saved)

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
