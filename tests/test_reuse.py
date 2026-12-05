"""L4: the settled screen read for verification is the next step's input, so it isn't read twice."""

import itertools
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mickey.agent.loop import Task
from mickey.bench import run as R
from mickey.bench.scenarios import scenarios
from mickey.core.config import SpeedConfig
from mickey.core.scripted_llm import ScriptedLLM
from mickey.memory.store import Store
from mickey.platform.fake import FakePlatform


def run_scenario(name, speed=None):
    sc = next(s for s in scenarios() if s.name == name)
    with tempfile.TemporaryDirectory() as td:
        store = Store(Path(td) / "s.sqlite3")
        p = FakePlatform()
        p.focus_app = sc.app
        p.state[sc.app] = sc.start
        ag, ev = R._agent(p, store, ScriptedLLM(sc.rules))
        if speed is not None:
            ag.apply_speed(speed)
        stop = R._auto_answer(ag, ev)
        r = ag.run(Task(sc.task))
        stop.set()
        out = (r, sc.success(p), ag.reused_observations, [dict(s["ms"]) for s in ag.step_log])
        store.close()
    return out


class TestReuse(unittest.TestCase):
    def test_off_by_default_so_nothing_changes(self):
        r, ok, reused, _ = run_scenario("export_INV-1001")
        self.assertTrue(ok)
        self.assertEqual(reused, 0)

    def test_lean_without_adaptive_never_reuses(self):
        r, ok, reused, _ = run_scenario("export_INV-1001", SpeedConfig(lean=True, adaptive=False))
        self.assertTrue(ok)
        self.assertEqual(reused, 0)

    def test_adaptive_reuses_the_verified_screen_and_still_succeeds(self):
        r, ok, reused, stages = run_scenario("export_INV-1001", SpeedConfig(lean=True, adaptive=True))
        self.assertTrue(ok, r)
        self.assertGreaterEqual(reused, 2, stages)
        # a reused step has no observe stage at all
        self.assertTrue(any("observe" not in s for s in stages[1:]))

    def test_every_multi_step_scenario_still_succeeds_when_reusing(self):
        for name in ("new_invoice", "export_INV-1002", "save_as"):
            r, ok, _, _ = run_scenario(name, SpeedConfig(lean=True, adaptive=True))
            self.assertTrue(ok, (name, r))

    def test_typing_and_new_dialogs_are_never_reused(self):
        from mickey.agent.loop import Agent
        from mickey.agent.settle import Settled
        from mickey.core.types import Action, Element, Observation, Rect, WindowInfo
        ag = type("A", (), {"reuse_after_s": 0.5, "_CONTAINERS": Agent._CONTAINERS})()
        win = WindowInfo("w", "T", "app", Rect(0, 0, 100, 100))
        b = Observation(win, [Element("e1", "button", "OK", Rect(0, 0, 10, 10))], (0, 0))
        d = Observation(win, b.elements + [Element("e2", "dialog", "Confirm", Rect(0, 0, 50, 50))], (0, 0))
        st = Settled(None, True, True, 120, 5, "settled")
        ok = type("C", (), {"ok": True})()
        f = lambda a, after: Agent._reusable(ag, a, b, after, st, ok)   # noqa: E731
        self.assertTrue(f(Action(type="click", target="e1"), b))
        self.assertFalse(f(Action(type="type", target="e1", text="x"), b))
        self.assertFalse(f(Action(type="key", text="enter"), b))
        self.assertFalse(f(Action(type="click", target="e1"), d))
        moved = Observation(WindowInfo("w", "T", "app", Rect(5, 0, 105, 100)), b.elements, (0, 0))
        self.assertFalse(f(Action(type="click", target="e1"), moved))

    def test_a_stale_reuse_window_forces_a_fresh_read(self):
        sc = next(s for s in scenarios() if s.name == "export_INV-1001")
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            p = FakePlatform()
            p.focus_app = sc.app
            p.state[sc.app] = sc.start
            ag, ev = R._agent(p, store, ScriptedLLM(sc.rules))
            ag.apply_speed(SpeedConfig(lean=True, adaptive=True))
            ag.reuse_after_s = 1e-9                       # anything older than that is stale
            stop = R._auto_answer(ag, ev)
            # Windows' clock ticks about every 15 ms, so two reads can share a tick and look "fresh". Make time move.
            clock = itertools.count(0, 0.001)
            with mock.patch("mickey.agent.loop.time.monotonic", side_effect=lambda: next(clock)):
                ag.run(Task(sc.task))
            stop.set()
            self.assertEqual(ag.reused_observations, 0)
            self.assertTrue(sc.success(p))
            store.close()


if __name__ == "__main__":
    unittest.main()
