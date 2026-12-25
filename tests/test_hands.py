"""Hand gestures: palm to stop, swipe to scroll, pinch to click. Pure geometry on 21 points, so no camera is needed."""
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

from mickey import eye, hands
from mickey.core.types import Element, Rect


def hand(cx=0.5, cy=0.5, fingers=(1, 1, 1, 1), thumb_out=True, gap=0.9):
    """21 points of a hand about 0.2 of the picture tall: wrist at the bottom, fingers up. gap = thumb-index gap / hand size."""
    P = [N(x=cx, y=cy) for _ in range(21)]
    size = 0.1
    P[0] = N(x=cx, y=cy + size)
    P[9] = N(x=cx, y=cy)                                          # middle knuckle: wrist-to-knuckle is the hand size
    P[5], P[13], P[17] = N(x=cx - 0.04, y=cy), N(x=cx + 0.03, y=cy + 0.005), N(x=cx + 0.06, y=cy + 0.015)
    for (tip, pip), up in zip(((8, 6), (12, 10), (16, 14), (20, 18)), fingers):
        px = {8: cx - 0.04, 12: cx, 16: cx + 0.03, 20: cx + 0.06}[tip]
        P[pip] = N(x=px, y=cy - 0.03)
        P[tip] = N(x=px, y=cy - (0.12 if up else 0.0))            # an extended finger reaches far from the wrist
    P[3] = N(x=cx - 0.07, y=cy + 0.05)
    P[4] = N(x=cx - (0.12 if thumb_out else 0.045), y=cy + 0.03)
    if gap < 0.5:                                                 # a pinch: the thumb tip goes to the index tip
        P[4] = N(x=P[8].x - gap * size, y=P[8].y)
    return P


class TestEngine(unittest.TestCase):
    def run_frames(self, frames, dt=1 / 15):
        e, out, t = hands.GestureEngine(), [], 100.0
        for f in frames:
            out += e.feed(f, t)
            t += dt
        return out

    def test_an_open_palm_held_still_means_stop_once(self):
        self.assertEqual(self.run_frames([hand()] * 20), ["stop"])

    def test_a_palm_that_only_passes_by_is_not_a_stop(self):
        self.assertEqual(self.run_frames([hand()] * 4), [])
        moving = [hand(cx=0.2 + 0.03 * i) for i in range(20)]
        self.assertNotIn("stop", self.run_frames(moving))

    def test_a_fist_or_a_pointing_finger_is_not_a_stop(self):
        self.assertEqual(self.run_frames([hand(fingers=(0, 0, 0, 0), thumb_out=False)] * 20), [])
        self.assertEqual(self.run_frames([hand(fingers=(1, 0, 0, 0))] * 20), [])

    def test_swipe_up_and_down(self):
        up = [hand(cy=0.7 - 0.04 * i, fingers=(1, 1, 0, 0), thumb_out=False) for i in range(8)]
        down = [hand(cy=0.2 + 0.04 * i, fingers=(1, 1, 0, 0), thumb_out=False) for i in range(8)]
        self.assertEqual(self.run_frames(up), ["scroll_up"])
        self.assertEqual(self.run_frames(down), ["scroll_down"])

    def test_a_sideways_wave_or_a_slow_drift_does_not_scroll(self):
        side = [hand(cx=0.2 + 0.05 * i, fingers=(1, 1, 0, 0), thumb_out=False) for i in range(8)]
        slow = [hand(cy=0.7 - 0.004 * i, fingers=(1, 1, 0, 0), thumb_out=False) for i in range(40)]
        self.assertEqual(self.run_frames(side), [])
        self.assertEqual(self.run_frames(slow), [])

    def test_pinch_clicks_once_and_needs_to_open_again(self):
        frames = [hand(fingers=(1, 1, 0, 0), thumb_out=False)] * 4 + [hand(fingers=(1, 0, 0, 0), thumb_out=False, gap=0.1)] * 10
        self.assertEqual(self.run_frames(frames), ["click"])

    def test_a_hand_that_starts_already_pinched_for_a_blink_is_ignored_when_it_lost_the_hand(self):
        e = hands.GestureEngine()
        self.assertEqual(e.feed(None, 1.0), [])
        self.assertEqual(e.feed(hand(gap=0.1), 1.0 + 0.02), [])      # no open hand seen before: not a click


class TestSnap(unittest.TestCase):
    def el(self, i, x, y, name, role="Button", w=80, h=30):
        return Element(id=i, role=role, name=name, rect=Rect(x, y, x + w, y + h))

    def test_the_gaze_snaps_to_the_nearest_control_not_the_raw_point(self):
        els = [self.el("a", 900, 480, "Save"), self.el("b", 1300, 700, "Cancel")]
        self.assertEqual(hands.snap(els, (1000, 520)).name, "Save")         # 20 px off, in between: the near one
        self.assertEqual(hands.snap(els, (940, 495)).name, "Save")          # looking straight at it

    def test_nothing_clickable_near_means_no_click(self):
        self.assertIsNone(hands.snap([], (500, 500)))
        self.assertIsNone(hands.snap([self.el("a", 1500, 900, "Far")], (300, 200)))
        self.assertIsNone(hands.snap([self.el("p", 0, 0, "Pane", role="Pane", w=1800, h=1000)], (500, 500)))

    def test_unnamed_and_disabled_controls_are_skipped(self):
        dead = self.el("d", 480, 480, "Save")
        dead.enabled = False
        self.assertIsNone(hands.snap([dead], (500, 500)))
        self.assertIsNone(hands.snap([self.el("n", 480, 480, "")], (500, 500)))


class TestModel(unittest.TestCase):
    def test_a_wrong_download_is_thrown_away(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"MICKEY_HOME": d}):
            with self.assertRaises(eye.EyeUnavailable):
                hands.ensure_model(download=lambda url, dest: dest.write_bytes(b"nope"))
            self.assertFalse(hands.model_path().exists())

    def test_the_hand_model_hash_is_pinned_as_a_sha256(self):
        self.assertEqual(len(hands.HAND_SHA256), 64)


if __name__ == "__main__":
    unittest.main()
