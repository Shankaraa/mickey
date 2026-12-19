"""Muscle memory, bigger: a shortcut or a short chain of clicks that always worked is replayed with a glance."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mickey.agent import habit_path
from mickey.agent.loop import Task
from mickey.bench import run as R
from mickey.core.config import SpeedConfig
from mickey.core.scripted_llm import ScriptedLLM
from mickey.memory.habits import HabitBook, Link, phrase_of
from mickey.memory.store import Store
from mickey.platform.fake import FakePlatform

APP = "notes"
CHAIN_RULES = [
    (r"open save as", r"^Notes - untitled$", {"type": "click", "name": r"Save As\.\.\.", "reason": "Choose Save As"}),
    (r"open save as", r"^Notes - untitled$", {"type": "click", "name": r"File", "reason": "Open File menu"}),
    (r"open save as", r"^Save As$", {"type": "done", "text": "Opened."}),
]
KEY_RULES = [
    (r"save as", r"^Notes - untitled$", {"type": "key", "text": "ctrl+s", "reason": "Save As shortcut"}),
    (r"save as", r"^Save As$", {"type": "done", "text": "Opened."}),
]


class Rig:
    def __init__(self, td, rules, task, warm=4):
        self.task = task
        self.store = Store(Path(td) / "s.sqlite3")
        self.p = FakePlatform()
        self.ag, self.ev = R._agent(self.p, self.store, ScriptedLLM(rules))
        self.ag.apply_speed(SpeedConfig(lean=True, adaptive=True))
        self.stop = R._auto_answer(self.ag, self.ev)
        self.reads = 0
        real = self.ag.observer.observe

        def counting(*a, **k):
            self.reads += 1
            return real(*a, **k)
        self.ag.observer.observe = counting
        self.results = []
        for _ in range(warm):
            self.fresh()
            self.results.append(self.ag.run(Task(task)))
        self.after_normal = self.screen()
        self.ag.habit_enabled = True
        self.ag.habit_stats.clear()

    def fresh(self):
        self.p.focus_app = APP
        self.p.state[APP] = "doc"

    def screen(self):
        return repr(self.p.state[APP])

    def run(self, text=None):
        self.fresh()
        self.reads = 0
        return self.ag.run(Task(text or self.task))

    def close(self):
        self.stop.set()
        self.store.close()


class Base(unittest.TestCase):
    rules, task = CHAIN_RULES, "open save as"

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.rig = Rig(self._td.name, self.rules, self.task)

    def tearDown(self):
        self.rig.close()
        self._td.cleanup()

    @property
    def stats(self):
        return dict(self.rig.ag.habit_stats)


class TestChain(Base):
    def test_it_learned_from_clean_repeats_only(self):
        self.assertTrue(all(r["ok"] for r in self.rig.results), self.rig.results)
        c = self.rig.ag.habits.chain_for(APP, self.task, "Notes - untitled")
        self.assertIsNotNone(c)
        self.assertEqual([l.label for l in c.links], ["File", "Save As..."])

    def test_a_hot_chain_runs_as_one_move_without_reading_the_screen(self):
        r = self.rig.run()
        self.assertTrue(r["ok"], r["summary"])
        self.assertIn("habit", r["summary"])
        self.assertEqual(self.stats, {"chain": 1})
        self.assertEqual(self.rig.reads, 0)
        self.assertEqual(self.rig.screen(), self.rig.after_normal)

    def test_off_unless_asked_for(self):
        with mock.patch.dict("os.environ", {"MICKEY_HABITS": ""}):
            self.assertFalse(habit_path.enabled())
        with mock.patch.dict("os.environ", {"MICKEY_HABITS": "1"}):
            self.assertTrue(habit_path.enabled())
        self.rig.ag.habit_enabled = False
        r = self.rig.run()
        self.assertTrue(r["ok"])
        self.assertEqual(self.stats, {})
        self.assertGreater(self.rig.reads, 0)

    def test_a_moved_button_hands_back_before_anything_is_clicked(self):
        c = self.rig.ag.habits.chain_for(APP, self.task, "Notes - untitled")
        c.links[0].fp = "f" * 20 + "000"          # the first button looks different now
        r = self.rig.run()
        self.assertTrue(r["ok"])                  # the careful path did it
        self.assertEqual(self.stats.get("mismatch"), 1)
        self.assertNotIn("habit", r["summary"])
        self.assertGreater(self.rig.reads, 0)

    def test_a_changed_second_button_stops_with_an_honest_account(self):
        c = self.rig.ag.habits.chain_for(APP, self.task, "Notes - untitled")
        c.links[1].fp = "f" * 20 + "000"
        r = self.rig.run()
        self.assertFalse(r["ok"])
        self.assertIn("1 of 2", r["summary"])
        self.assertEqual(self.stats.get("stopped"), 1)

    def test_the_gate_still_decides(self):
        from mickey.agent.safety import CONFIRM, Verdict
        with mock.patch.object(self.rig.ag.gate, "check", return_value=Verdict(CONFIRM, "check", ["x"])):
            r = habit_path.try_habit(self.rig.ag, Task(self.task), self.rig.p.foreground_window(), 0.0) \
                if self.rig.p.foreground_window() else None
        self.assertIsNone(r)

    def test_unrelated_wording_does_not_fire(self):
        r = self.rig.run("open file")
        self.assertEqual(self.stats.get("chain"), None)


class TestShortcut(Base):
    rules, task = KEY_RULES, "save as"

    def test_learned_and_fired_without_a_read(self):
        s = self.rig.ag.habits.shortcut_for(APP, self.task, "Notes - untitled")
        self.assertIsNotNone(s)
        self.assertEqual(s.combo, "ctrl+s")
        r = self.rig.run("please save as")
        self.assertTrue(r["ok"], r["summary"])
        self.assertEqual(self.stats, {"shortcut": 1})
        self.assertEqual(self.rig.reads, 0)
        self.assertEqual(self.rig.screen(), self.rig.after_normal)

    def test_no_visible_effect_is_reported_and_not_retried(self):
        with mock.patch.object(self.rig.ag, "_execute"):
            r = self.rig.run()
        self.assertFalse(r["ok"])
        self.assertIn("couldn't confirm", r["summary"])
        self.assertEqual(self.stats.get("unconfirmed"), 1)


class TestBook(unittest.TestCase):
    def test_phrase_masks_digits_and_refuses_secrets_and_destructive(self):
        self.assertEqual(phrase_of("Please save as report 12"), "save as report #")
        self.assertEqual(phrase_of("delete all files"), "")
        self.assertEqual(phrase_of("file return for ABCDE1234F"), "")
        self.assertEqual(phrase_of("x" * 200), "")

    def test_a_different_combo_starts_the_count_again(self):
        b = HabitBook()
        for _ in range(4):
            b.learn_shortcut(APP, "save", "ctrl+s", "T", True)
        self.assertIsNotNone(b.shortcut_for(APP, "save", "T"))
        b.learn_shortcut(APP, "save", "ctrl+shift+s", "T", True)
        self.assertIsNone(b.shortcut_for(APP, "save", "T"))

    def test_a_failure_is_never_learned_and_a_destructive_link_is_refused(self):
        b = HabitBook()
        self.assertIsNone(b.learn_shortcut(APP, "save", "ctrl+s", "T", False))
        links = [Link("Open", "button", ("l", 5, "t", 5), (20, 10), ""), Link("Delete all", "button", ("l", 5, "t", 40), (20, 10), "")]
        self.assertIsNone(b.learn_chain(APP, "tidy up", links, "T", True))

    def test_persisted_and_forgotten(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "s.sqlite3")
            b = HabitBook(st)
            for _ in range(4):
                b.learn_shortcut(APP, "save", "ctrl+s", "T", True)
            st.flush()
            b2 = HabitBook(st)
            self.assertIsNotNone(b2.shortcut_for(APP, "save", "T"))
            st.forget(APP)
            self.assertIsNone(HabitBook(st).shortcut_for(APP, "save", "T"))
            st.close()


if __name__ == "__main__":
    unittest.main()
