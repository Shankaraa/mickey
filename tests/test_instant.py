"""Instant commands: a one-line request that needs no model and no screen read runs at once, through the same gate."""

import tempfile
import unittest
from unittest import mock
from pathlib import Path

from mickey.agent import instant
from mickey.agent.loop import Task
from mickey.bench import run as R
from mickey.bench.scenarios import scenarios
from mickey.core.config import SpeedConfig
from mickey.core.scripted_llm import ScriptedLLM
from mickey.memory.store import Store
from mickey.platform.fake import FakePlatform


class TestGrammar(unittest.TestCase):
    def kinds(self, text, **kw):
        p = instant.parse(text, **kw)
        return None if p is None else p.steps

    def test_scroll(self):
        self.assertEqual(self.kinds("scroll down"), [("scroll", -3)])
        self.assertEqual(self.kinds("Please scroll up 5"), [("scroll", 5)])
        self.assertEqual(self.kinds("scroll down a bit"), [("scroll", -1)])
        self.assertEqual(self.kinds("scroll down a lot"), [("scroll", -10)])
        self.assertEqual(self.kinds("scroll down 999"), [("scroll", -30)])

    def test_pages_and_tabs_and_zoom(self):
        self.assertEqual(self.kinds("page down"), [("key", "pagedown")])
        self.assertEqual(self.kinds("scroll up two pages"), [("key", "pageup")] * 2)
        self.assertEqual(self.kinds("next tab"), [("key", "ctrl+tab")])
        self.assertEqual(self.kinds("previous tab"), [("key", "ctrl+shift+tab")])
        self.assertEqual(self.kinds("zoom in"), [("key", "ctrl+=")])
        self.assertEqual(self.kinds("undo"), [("key", "ctrl+z")])

    def test_browser_shortcuts_only_in_a_browser(self):
        self.assertIsNone(self.kinds("go back"))
        self.assertEqual(self.kinds("go back", is_browser=True), [("key", "alt+left")])
        self.assertEqual(self.kinds("reload the page", is_browser=True), [("key", "ctrl+r")])

    def test_again_needs_a_recent_scroll(self):
        self.assertIsNone(self.kinds("again"))
        self.assertEqual(self.kinds("again", last_scroll=-3), [("scroll", -3)])
        self.assertEqual(self.kinds("a little more", last_scroll=-4), [("scroll", -2)])

    def test_press_a_chord(self):
        self.assertEqual(self.kinds("press ctrl+shift+s"), [("key", "ctrl+shift+s")])
        self.assertEqual(self.kinds("press F5"), [("key", "f5")])

    def test_phrases_that_only_look_like_commands_go_to_the_model(self):
        for t in ("scroll down to the invoices", "press the save button", "press save", "open the settings and scroll down",
                  "scroll down and click Save", "undo the last invoice I created", "find Jev on this page",
                  "go back to the inbox", "again", "", "x" * 80, "press ctrl+banana", "press ctrl+"):
            self.assertIsNone(instant.parse(t, is_browser=True), t)


class Rig:
    def __init__(self, td):
        self.sc = next(s for s in scenarios() if s.name == "export_INV-1001")
        self.store = Store(Path(td) / "s.sqlite3")
        self.p = FakePlatform()
        self.ag, self.ev = R._agent(self.p, self.store, ScriptedLLM(self.sc.rules))
        self.ag.apply_speed(SpeedConfig(lean=True, adaptive=True))
        self.p.focus_app = self.sc.app
        self.p.state[self.sc.app] = self.sc.start
        self.reads = 0
        real = self.ag.observer.observe

        def counting(*a, **k):
            self.reads += 1
            return real(*a, **k)
        self.ag.observer.observe = counting

    def events(self, kind):
        return [e for e in self.p.events if e["kind"] == kind]

    def close(self):
        self.store.close()


class TestRuns(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.rig = Rig(self._td.name)
        self.ag = self.rig.ag

    def tearDown(self):
        self.rig.close()
        self._td.cleanup()

    def test_scroll_runs_with_no_screen_read_and_no_model(self):
        r = self.ag.run(Task("scroll down"))
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.rig.reads, 0)
        self.assertEqual([e["dy"] for e in self.rig.events("scroll")], [-3])
        self.assertIn("instant", r["summary"])
        self.assertEqual(self.ag.instant_stats["ran"], 1)

    def test_again_repeats_the_last_scroll(self):
        self.ag.run(Task("scroll up 2"))
        self.ag.run(Task("again"))
        self.assertEqual([e["dy"] for e in self.rig.events("scroll")], [2, 2])

    def test_a_safe_chord_runs_and_a_risky_one_is_handed_back_before_anything_happens(self):
        self.assertTrue(self.ag.run(Task("press ctrl+t"))["ok"])
        self.assertEqual([e["combo"] for e in self.rig.events("key")], ["ctrl+t"])
        win = self.ag.p.foreground_window()
        before = len(self.rig.events("key"))
        out = instant.try_instant(self.ag, Task("press alt+f4"), win, 0.0)
        self.assertIsNone(out)                                    # the gate wanted a confirmation: normal path
        self.assertEqual(self.ag.instant_stats["gate"], 1)
        self.assertEqual(len(self.rig.events("key")), before)

    def test_off_switch(self):
        self.ag.instant_enabled = False
        with mock.patch.object(instant, "try_instant") as t, mock.patch.object(self.ag, "_run_episode", return_value={"ok": True}):
            self.ag.run(Task("scroll down"))
        t.assert_not_called()

    def test_guide_mode_is_never_instant(self):
        win = self.ag.p.foreground_window()
        self.assertIsNone(instant.try_instant(self.ag, Task("scroll down", mode="guide"), win, 0.0))

    def test_stop_before_acting(self):
        win = self.ag.p.foreground_window()
        real = self.ag.kill.arm
        self.ag.kill.arm = lambda: (real(), self.ag.kill.trip("test stop"))
        out = instant.try_instant(self.ag, Task("scroll down"), win, 0.0)
        self.assertEqual(self.rig.events("scroll"), [])
        self.assertFalse(out["ok"])


if __name__ == "__main__":
    unittest.main()
