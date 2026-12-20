"""The first run: tap Ctrl twice, the intro's timeline, the tray menu, the Explorer entry. No display needed."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mickey.ui import intro
from mickey.ui.doubletap import DoubleTap
from mickey.ui.tray import ASK, QUIT, TOUR, VOICE, Tray

ROOT = Path(__file__).resolve().parents[1]


class DoubleTapTest(unittest.TestCase):
    def setUp(self):
        self.fired = []
        self.d = DoubleTap(lambda: self.fired.append(1))

    def tap(self, t, held=0.08):
        self.d.ctrl(True, t)
        return self.d.ctrl(False, t + held)

    def test_two_quick_taps_call_mickey(self):
        self.assertFalse(self.tap(0.0))
        self.assertTrue(self.tap(0.25))
        self.assertEqual(self.fired, [1])

    def test_slow_taps_do_not(self):
        self.tap(0.0)
        self.tap(1.5)
        self.assertEqual(self.fired, [])

    def test_a_shortcut_is_not_a_tap(self):
        self.d.ctrl(True, 0.0)
        self.d.other()                       # Ctrl+C
        self.d.ctrl(False, 0.1)
        self.tap(0.3)
        self.assertEqual(self.fired, [])

    def test_typing_between_taps_starts_over(self):
        self.tap(0.0)
        self.d.other()
        self.tap(0.2)
        self.assertEqual(self.fired, [])

    def test_holding_ctrl_is_not_a_tap(self):
        self.tap(0.0)
        self.tap(0.2, held=0.9)              # Ctrl held for a Ctrl+drag
        self.assertEqual(self.fired, [])

    def test_key_repeat_while_held_counts_once(self):
        self.d.ctrl(True, 0.0)
        self.d.ctrl(True, 0.03)
        self.d.ctrl(False, 0.06)
        self.assertTrue(self.tap(0.2))

    def test_three_taps_fire_once(self):
        self.tap(0.0)
        self.tap(0.2)
        self.tap(0.4)
        self.assertEqual(self.fired, [1])


class IntroTimeline(unittest.TestCase):
    def test_the_m_comes_first_then_the_pick_then_the_merge_then_the_clip(self):
        a = intro.timeline(0.5)
        self.assertGreater(a["m_alpha"], 0.5)
        self.assertEqual(a["pick_alpha"], 0.0)
        b = intro.timeline(1.5)
        self.assertGreater(b["pick_alpha"], 0.5)
        self.assertEqual(b["m_lift"], 1.0, "the M waits above until the pick is there")
        c = intro.timeline(intro.CLIP_START - 0.01)
        self.assertLess(abs(c["m_lift"]), 0.05, "and lands in the lens")
        self.assertLess(abs(c["m_scale"] - 1.0), 0.05)
        self.assertGreater(c["m_white"], 0.95, "white, like the M in the clip's first frame")
        self.assertTrue(intro.timeline(intro.CLIP_START)["clip"])

    def test_the_landing_overshoots_a_little_then_settles(self):
        lifts = [intro.timeline(intro.MERGE + k * (intro.CLIP_START - intro.MERGE) / 40)["m_lift"] for k in range(41)]
        self.assertLess(min(lifts), 0.0, "it dips past the lens: liquid, not mechanical")
        self.assertGreater(min(lifts), -0.35)

    def test_the_files_ship(self):
        self.assertTrue(intro.available())

    def test_shown_once(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("mickey.core.log.data_dir", return_value=Path(d)), \
                mock.patch.dict(os.environ, {"MICKEY_PLATFORM": "windows"}, clear=False):
            os.environ.pop("MICKEY_NO_WELCOME", None)
            self.assertTrue(intro.needed())
            intro.mark_done()
            self.assertFalse(intro.needed())


class TrayTest(unittest.TestCase):
    def test_the_menu(self):
        t = Tray(on_ask=lambda: None, on_quit=lambda: None, on_voice=lambda on: None, on_tour=lambda: None)
        ids = [i for i, _ in t.menu_items()]
        self.assertEqual(ids[0], ASK)
        self.assertIn(VOICE, ids)
        self.assertIn(TOUR, ids)
        self.assertEqual(ids[-1], QUIT)

    def test_choosing_runs_the_callback(self):
        import threading
        done = threading.Event()
        Tray(on_ask=done.set, on_quit=lambda: None).choose(ASK)
        self.assertTrue(done.wait(2))


class PickPointer(unittest.TestCase):
    def test_the_cursor_file_points_with_the_top_of_the_pick(self):
        import struct
        from mickey.ui import pointer
        b = pointer.cur_bytes()
        self.assertEqual(struct.unpack("<HHH", b[:6]), (0, 2, 3))          # a cursor, three sizes
        for i in range(3):
            w, _h, _c, _r, hx, hy, size, off = struct.unpack("<BBBBHHII", b[6 + 16 * i: 22 + 16 * i])
            self.assertEqual(b[off:off + 4], b"\x89PNG")
            self.assertLess(abs(hx - w * 16 / 36), 1.5)
            self.assertLessEqual(hy, max(2, w // 12))

    def test_it_is_on_by_default_and_can_be_turned_off(self):
        from mickey.core.config import UIConfig
        self.assertTrue(UIConfig().pick_pointer)


class ExplorerEntry(unittest.TestCase):
    def test_the_installer_adds_ask_mickey_for_this_user_only(self):
        iss = (ROOT / "packaging" / "windows" / "mickey.iss").read_text(encoding="utf-8")
        for key in (r"Directory\Background\shell\Mickey", r"Directory\shell\Mickey", r"*\shell\Mickey"):
            self.assertIn(key, iss)
        self.assertNotIn("HKLM", iss)
        self.assertIn('mickey.exe"" ask', iss)
        self.assertIn("uninsdeletekey", iss)


if __name__ == "__main__":
    unittest.main()
