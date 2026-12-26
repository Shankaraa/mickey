"""Scrolling belongs to the window under the mouse, not to the one that was clicked last."""
import tempfile
import time
import unittest

import numpy as np
from PIL import Image

from mickey.agent import instant, look
from mickey.agent.loop import Task
from mickey.core.types import Rect, WindowInfo
from tests.test_instant import Rig


class _Page:
    """A page `size` notches long in the window under the pointer: the picture depends on where it is scrolled to."""

    def __init__(self, p, size=200, at=0):
        self.p, self.size, self.at = p, size, at
        rng = np.random.default_rng(1)
        self.rows = rng.integers(0, 255, (size + 2000, 1), dtype="uint8")
        p.shows_scroll = True
        p.capture = self.capture
        real = p._wheel

        def wheel(dx, dy):
            real(dx, dy)
            self.at = max(0, min(self.size, self.at - dy))
        p._wheel = wheel

    def capture(self, r):
        return Image.fromarray(np.repeat(self.rows[self.at:self.at + r.height], r.width, axis=1))


class TestLook(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.rig = Rig(self._td.name)
        self.ag, self.p = self.rig.ag, self.rig.p
        self.other = WindowInfo(handle="page", title="A web page", app="chrome.exe", rect=Rect(300, 100, 1200, 700), pid=77, wclass="x")
        self.p._cursor = (700, 300)
        self.at = {(700, 300): self.other}
        self.p.window_at = lambda x, y: self.at.get((x, y), self.under(x, y))
        self.under = lambda x, y: self.other
        self.focused = []
        self.p.focus_window = lambda w: self.focused.append(w) or True

    def tearDown(self):
        self.ag.glide.stop()
        self.rig.close()
        self._td.cleanup()

    def dys(self):
        return [e["dy"] for e in self.rig.events("scroll")]

    def _wait(self, cond, s=5.0):
        end = time.monotonic() + s
        while not cond() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(cond())

    def test_the_page_under_the_mouse_scrolls_and_the_clicked_window_is_left_alone(self):
        fg = self.p.foreground_window()
        r = self.ag.run(Task("Scroll down.", context={"window": fg}))     # the context still says: the window clicked last
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.dys(), [-3])
        self.assertEqual(self.p.cursor_pos(), (700, 300))
        self.assertEqual(self.focused, [])                                # nothing was brought in front

    def test_the_mouse_on_mickeys_bar_scrolls_the_app_behind_and_comes_back(self):
        bar = WindowInfo(handle="bar", title="", app="mickey.exe", rect=Rect(500, 600, 900, 660), pid=5, wclass="Tk")
        self.p.excluded_windows.add("bar")
        self.p._cursor = (700, 640)
        self.under = lambda x, y: bar if bar.rect.contains(x, y) else self.other
        moves = []
        real = self.p._move
        self.p._move = lambda x, y: (moves.append((x, y)), real(x, y))
        self.assertTrue(self.ag.run(Task("scroll up"))["ok"])
        self.assertEqual(self.dys(), [3])
        self.assertIn((700, 580), moves)                                  # just above the bar
        self.assertEqual(self.p.cursor_pos(), (700, 640))

    def test_it_says_so_when_nothing_moved(self):
        page = _Page(self.p, at=200)
        r = self.ag.run(Task("scroll down"))
        self.assertFalse(r["ok"])
        self.assertIn("Nothing moved", r["summary"])
        self.assertTrue(self.ag.run(Task("scroll up"))["ok"])
        self.assertEqual(page.at, 197)

    def test_scroll_to_the_top_goes_there_with_the_wheel_and_stops(self):
        page, ends = _Page(self.p, size=900, at=900), []
        self.ag.glide.on_end = ends.append
        for said in ("Scroll to the top.", "keep scrolling to the top", "scroll all the way up", "top"):
            page.at = 900
            self.assertTrue(self.ag.run(Task(said))["ok"])
            self._wait(lambda: not self.ag.glide.active)
            self.assertEqual(page.at, 0, said)
        self.assertEqual(self.rig.events("key"), [])
        self.assertEqual(ends[-1], "That's the top.")

    def test_keep_scrolling_until_stop(self):
        page = _Page(self.p, size=1500)
        self.assertTrue(self.ag.run(Task("Keep scrolling. Keep scrolling."))["ok"])
        self.assertTrue(self.ag.glide.active)
        self._wait(lambda: page.at >= 3)
        self.assertFalse(self.ag.glide.tell("what a nice day"))
        self.assertTrue(self.ag.glide.tell("faster"))
        self.assertEqual(self.ag.glide.speed, "fast")
        self.assertTrue(self.ag.glide.tell("Okay, stop."))
        at = page.at
        time.sleep(0.5)
        self.assertEqual(page.at, at)

    def test_it_keeps_the_direction_and_a_new_request_ends_it(self):
        page = _Page(self.p, size=1500, at=700)
        self.ag.run(Task("scroll up"))
        self.ag.run(Task("keep going"))
        self._wait(lambda: page.at <= 695)
        self.ag.run(Task("scroll down"))
        self.assertFalse(self.ag.glide.active)

    def test_your_own_click_or_key_ends_it_but_mickeys_wheel_does_not(self):
        _Page(self.p, size=1500)
        self.ag.run(Task("keep scrolling"))
        self.ag.glide._input({"kind": "scroll", "synthetic": True})
        self.ag.glide._input({"kind": "move", "synthetic": False})
        self.assertTrue(self.ag.glide.active)
        self.ag.glide._input({"kind": "click", "synthetic": False})
        self.assertFalse(self.ag.glide.active)

    def test_go_to_the_top_in_the_window_you_type_in_still_moves_the_caret(self):
        self.under = lambda x, y: self.p.foreground_window()
        self.at = {}
        self.ag.run(Task("go to the top"))
        self.assertEqual([e["combo"] for e in self.rig.events("key")], ["ctrl+home"])

    def test_phrases(self):
        def kinds(t, **k):
            p = instant.parse(t, **k)
            return p and p.steps
        self.assertEqual(kinds("keep scrolling"), [("glide", (None, "normal"))])
        self.assertEqual(kinds("keep scrolling up slowly"), [("glide", ("up", "slow"))])
        self.assertEqual(kinds("scroll down slowly"), [("glide", ("down", "slow"))])
        self.assertEqual(kinds("scroll down"), [("scroll", -3)])
        self.assertEqual(kinds("scroll"), [("scroll", -3)])
        self.assertEqual(kinds("scroll till the end of the page"), [("key", "ctrl+end")])
        for t in ("keep going", "keep scrolling until you see the invoice", "keep the scroll", "scroll to the invoices", "don't stop"):
            self.assertIsNone(instant.parse(t), t)
        for t in ("Keep scrolling. Keep scrolling.", "scroll all the way down"):
            self.assertTrue(instant.is_bare(t), t)

    def test_a_spoken_stop_that_was_written_down_wrong_still_stops(self):
        for t in ("Stop.", "Done.", "No.", "Don't.", "Stunk.", "Okay, stop.", "That's enough."):
            self.assertTrue(look.means_stop(t, spoken=True), t)
        for t in ("Down.", "up", "faster", "Slower.", "you", "", "nice weather today", "keep scrolling"):
            self.assertFalse(look.means_stop(t, spoken=True), t)
        self.assertFalse(look.means_stop("calculator"))                   # typed: a request, not a stop

    def test_misheard(self):
        from mickey.voice import _heard_as
        self.assertEqual(_heard_as("Stand down."), "scroll down.")
        self.assertEqual(_heard_as("Keeps body."), "keep scrolling")
        for t in ("stand up for your rights", "keep calling me", "school is down the road"):
            self.assertEqual(_heard_as(t), t)


class TestHeard(unittest.TestCase):
    def test_stop_needs_no_name_while_it_scrolls_and_is_ignored_otherwise(self):
        from tests.test_always_listen import _app, _hear
        app, posted = _app()
        told = []
        app.agent.glide = type("G", (), {"active": True, "tell": lambda s, t, spoken=False: told.append(t) or True})()
        _hear(app, "Stop.")
        self.assertEqual((told, posted), (["Stop."], []))
        type(app.agent.glide).active = False
        _hear(app, "Stop.")
        self.assertEqual((told, posted), (["Stop."], []))


if __name__ == "__main__":
    unittest.main()
