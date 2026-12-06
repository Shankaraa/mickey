"""Muscle memory, phase 2: a hot reflex is used with a glance, and every doubt hands back to the careful path."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import ImageDraw

from mickey.agent import reflex_path
from mickey.agent.loop import Task
from mickey.agent.safety import CONFIRM, Verdict
from mickey.bench import run as R
from mickey.bench.scenarios import scenarios
from mickey.core.config import SpeedConfig
from mickey.core.scripted_llm import ScriptedLLM
from mickey.core.types import Rect
from mickey.memory import reflex as rx
from mickey.memory.reflex import Reflex, ReflexBook
from mickey.memory.store import Store
from mickey.platform.fake import FakePlatform

TASK = "click Invoices"


class Rig:
    """A simulated desktop and an agent that has clicked "Invoices" often enough for it to be a hot reflex."""

    def __init__(self, td, warm=7):
        self.sc = next(s for s in scenarios() if s.name == "export_INV-1001")
        self.store = Store(Path(td) / "s.sqlite3")
        self.p = FakePlatform()
        self.ag, self.ev = R._agent(self.p, self.store, ScriptedLLM(self.sc.rules))
        self.ag.apply_speed(SpeedConfig(lean=True, adaptive=True))
        self.stop = R._auto_answer(self.ag, self.ev)
        self.reads = 0
        real = self.ag.observer.observe

        def counting(*a, **k):
            self.reads += 1
            return real(*a, **k)
        self.ag.observer.observe = counting
        self.clicks = 0
        real_exec = self.ag._execute

        def counting_exec(a, obs):
            self.clicks += 1 if a.type == "click" else 0
            return real_exec(a, obs)
        self.ag._execute = counting_exec
        for _ in range(warm):
            self.fresh()
            self.normal_result = self.ag.run(Task(TASK))
        self.after_normal = self.screen()
        self.ag.reflex_stats.clear()

    def fresh(self):
        self.p.focus_app = self.sc.app
        self.p.state[self.sc.app] = self.sc.start

    def screen(self):
        return repr(self.p.state[self.sc.app])

    def run(self):
        self.fresh()
        self.reads = self.clicks = 0
        return self.ag.run(Task(TASK))

    def close(self):
        self.stop.set()
        self.store.close()


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.rig = Rig(self._td.name)
        self.rig.ag.reflex_enabled = True

    def tearDown(self):
        self.rig.close()
        self._td.cleanup()

    @property
    def stats(self):
        return dict(self.rig.ag.reflex_stats)


class TestFires(Base):
    def test_the_control_became_a_hot_reflex(self):
        hot = self.rig.ag.reflexes.hot(self.rig.sc.app)
        self.assertEqual([r.label for r in hot], ["Invoices"])

    def test_a_hot_reflex_clicks_without_reading_the_screen_and_gets_the_same_result(self):
        r = self.rig.run()
        self.assertTrue(r["ok"], r["summary"])
        self.assertIn("muscle memory", r["summary"])
        self.assertEqual(self.stats, {"fired": 1})
        self.assertEqual(self.rig.reads, 0)                         # no full read of the screen at all
        self.assertEqual(self.rig.clicks, 1)
        self.assertEqual(self.rig.screen(), self.rig.after_normal)  # the app ended up exactly where the careful path left it

    def test_it_is_off_unless_asked_for(self):
        with mock.patch.dict(os.environ, {"MICKEY_REFLEX": ""}):
            self.assertFalse(reflex_path.enabled())
        with mock.patch.dict(os.environ, {"MICKEY_REFLEX": "1"}):
            self.assertTrue(reflex_path.enabled())
        self.rig.ag.reflex_enabled = False
        r = self.rig.run()
        self.assertTrue(r["ok"])
        self.assertEqual(self.stats, {})
        self.assertGreater(self.rig.reads, 0)                       # the careful path read the screen

    def test_the_bar_wording_does_not_matter(self):
        self.rig.fresh()
        r = self.rig.ag.run(Task("please click the Invoices button"))
        self.assertTrue(r["ok"])
        self.assertEqual(self.stats.get("fired"), 1)


class TestHandsBack(Base):
    def assert_careful_path(self, r, key):
        self.assertTrue(r["ok"], r["summary"])
        self.assertNotIn("muscle memory", r["summary"])
        self.assertEqual(self.stats.get(key), 1)
        self.assertNotIn("fired", self.stats)
        self.assertGreater(self.rig.reads, 0)
        self.assertEqual(self.rig.clicks, 1)                        # exactly one click, made by the careful path

    def test_something_on_top_of_the_control_means_no_reflex(self):
        real = self.rig.ag.observer._capture
        calls = {"n": 0}

        def covered(rect):
            img = real(rect)
            calls["n"] += 1
            if calls["n"] == 1:                                    # the reflex's own patch only
                d = ImageDraw.Draw(img)
                d.rectangle([0, 0, img.width, img.height], fill=(250, 0, 250))
            return img
        with mock.patch.object(self.rig.ag.observer, "_capture", side_effect=covered):
            r = self.rig.run()
        self.assert_careful_path(r, "mismatch")

    def test_a_window_title_it_was_not_learned_in_means_no_reflex(self):
        for r in self.rig.ag.reflexes.reflexes(self.rig.sc.app):
            r.titles = ["some other screen"]
        r = self.rig.run()
        self.assertTrue(r["ok"], r["summary"])
        self.assertNotIn("muscle memory", r["summary"])
        self.assertEqual(self.stats, {})                            # not even a candidate: just the careful path
        self.assertGreater(self.rig.reads, 0)
        self.assertEqual(self.rig.clicks, 1)

    def test_the_gate_saying_anything_but_allow_means_no_reflex(self):
        real = self.rig.ag.gate.check
        seen = {"n": 0}

        def check(a, obs, ctx):
            seen["n"] += 1
            if seen["n"] == 1:
                return Verdict(CONFIRM, "needs a look")
            return real(a, obs, ctx)
        with mock.patch.object(self.rig.ag.gate, "check", side_effect=check):
            r = self.rig.run()
        self.assert_careful_path(r, "gate")

    def test_an_error_before_clicking_hands_back(self):
        real = self.rig.ag.observer._capture
        state = {"n": 0}

        def flaky(rect):
            state["n"] += 1
            if state["n"] == 1:
                raise RuntimeError("grab failed")
            return real(rect)
        with mock.patch.object(self.rig.ag.observer, "_capture", side_effect=flaky):
            r = self.rig.run()
        self.assertTrue(r["ok"], r["summary"])
        self.assertEqual(self.rig.clicks, 1)
        self.assertGreater(self.rig.reads, 0)

    def test_a_stop_before_clicking_clicks_nothing(self):
        self.rig.fresh()
        self.rig.ag.kill.trip("test stop")
        self.rig.clicks = 0
        with mock.patch.object(self.rig.ag.kill, "reset"):         # keep the trip (run() resets it at the start)
            r = self.rig.ag.run(Task(TASK))
        self.assertFalse(r["ok"])
        self.assertEqual(self.rig.clicks, 0)


class TestNeverClicksTwice(Base):
    def test_if_the_click_cannot_be_confirmed_it_says_so_and_does_not_retry(self):
        with mock.patch.object(reflex_path, "_verify", return_value=(False, "no visible effect")):
            r = self.rig.run()
        self.assertFalse(r["ok"])
        self.assertIn("won't click again", r["summary"])
        self.assertEqual(self.rig.clicks, 1)
        self.assertEqual(self.stats, {"unconfirmed": 1})
        reflex = self.rig.ag.reflexes.reflexes(self.rig.sc.app)[0]
        self.assertLess(reflex.success, 1.0)                       # and the reflex got weaker

    def test_an_error_after_clicking_ends_the_task_and_does_not_retry(self):
        with mock.patch.object(reflex_path, "_settled", side_effect=RuntimeError("camera fell off")):
            r = self.rig.run()
        self.assertFalse(r["ok"])
        self.assertIn("won't click again", r["summary"])
        self.assertEqual(self.rig.clicks, 1)
        self.assertEqual(self.rig.reads, 0)                        # the careful path never started


class TestMatching(unittest.TestCase):
    def reflex(self, label, role="button", titles=("main",), ctrl=None):
        return Reflex("app", ctrl or f"{role}|{label.lower()}|", "app", label, role, "safe", ("r", 8, "t", 6),
                      (90, 30), (1000, 600), "f" * 23, 9.0, 9.0, titles=list(titles))

    def book(self, *reflexes):
        b = ReflexBook()
        b._apps["app"] = {(r.ctrl, r.ctx + str(i)): r for i, r in enumerate(reflexes)}
        return b

    def test_the_name_has_to_match_exactly_one_hot_reflex(self):
        b = self.book(self.reflex("Save"), self.reflex("Save As"))
        self.assertEqual([r.label for r in b.candidates("app", "Main", ["save"])], ["Save"])
        self.assertEqual(b.candidates("app", "Main", ["save", "as"])[0].label, "Save As")
        self.assertEqual(b.candidates("app", "Main", ["sav"]), [])

    def test_two_controls_with_the_same_name_are_ambiguous(self):
        b = self.book(self.reflex("Save", ctrl="a"), self.reflex("Save", ctrl="b"))
        self.assertEqual(len(b.candidates("app", "Main", ["save"])), 2)   # the caller refuses to fire on > 1

    def test_only_plain_controls_can_fire(self):
        for role in ("checkbox", "radio", "edit", "combobox", "listitem", "icon"):
            self.assertEqual(self.book(self.reflex("Save", role=role)).candidates("app", "Main", ["save"]), [], role)
        for role in rx.FIRE_ROLES:
            self.assertEqual(len(self.book(self.reflex("Save", role=role)).candidates("app", "Main", ["save"])), 1, role)

    def test_a_reflex_not_hot_or_destructive_is_never_a_candidate(self):
        cold = self.reflex("Save")
        cold.n = 1.0
        bad = self.reflex("Delete")
        bad.risk = "destructive"
        self.assertEqual(self.book(cold, bad).candidates("app", "Main", ["save"]), [])
        self.assertEqual(self.book(cold, bad).candidates("app", "Main", ["delete"]), [])

    def test_the_place_is_rebuilt_from_the_window_edges(self):
        win = Rect(100, 100, 1100, 700)
        a = rx.anchor_of(Rect(1000, 106, 1092, 138), win)
        self.assertEqual(rx.rect_from_anchor(a, (92, 32), win), Rect(1000, 106, 1092, 138))
        wider = Rect(100, 100, 1500, 700)                           # resized: still top-right
        self.assertEqual(rx.rect_from_anchor(a, (92, 32), wider), Rect(1400, 106, 1492, 138))

    def test_fire_is_stricter_than_learning(self):
        self.assertLess(rx.FIRE_BITS, rx.LOOK_BITS)


if __name__ == "__main__":
    unittest.main()
