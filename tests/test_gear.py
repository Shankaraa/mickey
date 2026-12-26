"""The mic as a gear stick: up, middle, left, middle, up again in one press, and only where you let go counts."""
import gc
import math
import time
import unittest

from mickey.ui.gear import GearStick


def tearDownModule():
    gc.collect()                                        # Tk objects must be freed on this thread (see test_mic_toggle)


def _walk(g, *points, n=12):
    """Moves the hand through the points in small steps; returns the slots passed, without repeats."""
    seen, (x, y) = [], getattr(g, "_hand", (g.ox, g.oy))
    for tx, ty in points:
        for i in range(1, n + 1):
            s = g.move(x + (tx - x) * i / n, y + (ty - y) * i / n)
            if not seen or seen[-1] != s:
                seen.append(s)
        x, y = tx, ty
    g._hand = (x, y)
    return seen


class TestStick(unittest.TestCase):
    def test_up_middle_left_middle_up_without_letting_go(self):
        for scale in (1.0, 1.25, 1.5, 2.0):
            g, k = GearStick(500, 900, scale), scale
            seen = _walk(g, (500, 900 - 38 * k), (500, 900), (500 - 38 * k, 900), (500, 900), (500, 900 - 38 * k))
            self.assertEqual(seen, [None, "up", None, "left", None, "up"])
            self.assertEqual(g.release(), "up")

    def test_all_four_ways(self):
        for way, (x, y) in {"up": (0, -38), "down": (0, 38), "left": (-38, 0), "right": (38, 0)}.items():
            g = GearStick(0, 0)
            _walk(g, (x, y))
            self.assertEqual(g.release(), way)

    def test_back_in_the_middle_nothing_is_chosen_and_it_is_not_a_click(self):
        g = GearStick(0, 0)
        _walk(g, (0, -38), (0, 0))
        self.assertIsNone(g.release())
        self.assertTrue(g.dragged)

    def test_a_small_shake_is_still_a_click(self):
        g = GearStick(0, 0)
        _walk(g, (3, -4), (-2, 2))
        self.assertFalse(g.dragged)

    def test_pulling_much_too_far_still_comes_back_at_once(self):
        g = GearStick(0, 0)
        _walk(g, (0, -300))
        self.assertEqual(g.slot, "up")
        _walk(g, (0, -260))                             # 40 back from the end is the middle, not 300
        self.assertIsNone(g.slot)
        _walk(g, (-38, -260))
        self.assertEqual(g.release(), "left")

    def test_a_crooked_hand(self):
        g = GearStick(0, 0)
        _walk(g, (22, -40), (24, -4))                   # up with a lean to the right, and down again
        self.assertIsNone(g.slot)
        g = GearStick(0, 0)
        _walk(g, (0, -40), (-40, 0))                    # cutting the corner from up to left
        self.assertEqual(g.release(), "left")

    def test_the_edge_of_a_slot_does_not_flicker(self):
        g = GearStick(0, 0)
        _walk(g, (0, -27))
        self.assertEqual({g.move(0, -y) for y in (25, 27, 24, 26, 22, 27)}, {"up"})

    def test_the_button_goes_through_the_middle_and_never_cuts_the_corner(self):
        g = GearStick(0, 0)
        g.move(0, -40)
        for _ in range(40):
            g.step(0.016)
        self.assertLess(abs(g.ky + g.TRAVEL), 1)
        g.move(-40, 0)
        worst = 0.0
        for _ in range(60):
            g.step(0.016)
            worst = max(worst, min(abs(g.kx), abs(g.ky)))
        self.assertLess(worst, 4)
        self.assertLess(math.hypot(g.kx + g.TRAVEL, g.ky), 1)

    def test_it_springs_home_quickly_and_rests(self):
        g = GearStick(0, 0)
        g.move(0, -40)
        for _ in range(30):
            g.step(0.016)
        g.release()
        n = 0
        while g.step(0.016):
            n += 1
            self.assertLess(n, 60)
        self.assertEqual((g.kx, g.ky), (0.0, 0.0))

    def test_a_slow_computer_does_not_throw_the_button_around(self):
        g = GearStick(0, 0)
        g.move(-40, 0)
        for _ in range(30):
            g.step(0.5)
            self.assertLess(abs(g.kx), g.TRAVEL * 1.5)


class TestOnTheBar(unittest.TestCase):
    """The same, with real press / move / release events on the real bar."""

    def setUp(self):
        from tests.test_mic_toggle import _overlay
        self.ov, self.calls = _overlay(), []
        self.ov.on_mic = lambda: self.calls.append("mic")
        self.ov.on_lock = lambda m: self.calls.append(m)
        self.ov.on_eye = lambda on: self.calls.append(("eye", on))
        self._wait(0.4)                                 # the bar finishes sliding in

    def _wait(self, s):
        t = time.monotonic()
        while time.monotonic() - t < s:
            self.ov.root.update()
            time.sleep(0.005)

    def tearDown(self):
        try:
            self.ov.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def _event(self, name, dx, dy):
        ov = self.ov
        c, (cx, cy, d), k = ov.bar_g.c, ov._mic_geo, ov._u(100) / 100
        x, y = int(cx + dx * k), int(cy + dy * k)
        c.event_generate(name, x=x, y=y, rootx=1000 + int(dx * k), rooty=1000 + int(dy * k), state=0x100 if "Press" not in name else 0)
        ov.root.update()

    def _pull(self, *points):
        self._event("<Motion>", 0, 0)
        self._event("<ButtonPress-1>", 0, 0)
        x = y = 0
        for tx, ty in points:
            for i in range(1, 9):
                self._event("<B1-Motion>", x + (tx - x) * i / 8, y + (ty - y) * i / 8)
            x, y = tx, ty
        self.at = (x, y)

    def _let_go(self, wait=0.7):
        self._event("<ButtonRelease-1>", *self.at)
        self._wait(wait)

    def test_up_left_up_then_let_go_keeps_listening(self):
        self._pull((0, -38), (0, 0), (-38, 0), (0, 0), (0, -38))
        self.assertEqual(self.calls, [])                # passing the third eye never starts the camera
        self.assertEqual(self.ov.entry.get(), self.ov.MIC_READY)
        self._let_go()
        self.assertEqual(self.calls, ["listen"])
        self.assertIsNone(self.ov._gear)
        self.assertFalse(self.ov.bar_g.c.find_withtag("gear"))
        self._pull((0, 38))
        self._let_go()
        self.assertEqual(self.calls, ["listen", "off"])

    def test_left_then_middle_changes_nothing(self):
        home = self.ov.bar_g.c.bbox(self.ov._mic_tag)
        self._pull((-38, 0), (0, 0))
        self._let_go()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.ov.bar_g.c.bbox(self.ov._mic_tag), home)
        self.assertEqual(self.ov.entry.get(), self.ov.PLACEHOLDER)

    def test_the_third_eye_left_on_right_off(self):
        self._pull((0, -38), (0, 0), (-38, 0))
        self._let_go()
        self.assertEqual(self.calls, [("eye", True)])
        self.ov._handle("eye", {"state": "on"})
        self._pull((38, 0))
        self._let_go()
        self.assertEqual(self.calls[-1], ("eye", False))

    def test_a_tap_is_still_a_tap(self):
        self._pull()
        self._let_go(0.1)
        self.assertEqual(self.calls, ["mic"])

    def test_pulling_down_does_not_put_the_bar_away(self):
        self._pull((0, 38))
        self._let_go()
        self.assertTrue(self.ov.docked)
        self.assertEqual(self.calls, [])

    def test_a_repaint_in_the_middle_of_a_pull_keeps_the_hand(self):
        self._pull((0, -38), (0, 0))
        self.ov._paint_bar(self.ov._bar_w)
        for x in range(0, 39, 3):
            self._event("<B1-Motion>", -x, 0)
        self.at = (-38, 0)
        self._let_go()
        self.assertEqual(self.calls, [("eye", True)])

    def test_mickey_starting_to_work_ends_the_pull(self):
        self._pull((-38, 0))
        self.ov._handle("state", {"state": "thinking", "text": "Thinking"})
        self._let_go()
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
