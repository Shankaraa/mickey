"""Muscle memory, phase 1: reflexes are learned and listed, with strict safety rules, and never act."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from mickey.bench import run as R
from mickey.bench.scenarios import scenarios
from mickey.core.config import SpeedConfig
from mickey.core.scripted_llm import ScriptedLLM
from mickey.core.types import Element, Observation, Rect, WindowInfo
from mickey.agent.loop import Task
from mickey.memory import reflex as rx
from mickey.memory.reflex import Reflex, ReflexBook
from mickey.memory.store import Store
from mickey.platform.fake import FakePlatform

WIN = Rect(100, 100, 1100, 700)


def shot(color=(40, 40, 40), mark=True):
    im = Image.new("RGB", (1000, 600), (230, 230, 230))
    d = ImageDraw.Draw(im)
    d.rectangle([900, 6, 990, 38], fill=color)
    if mark:
        d.line([930, 12, 960, 32], fill=(255, 255, 255), width=4)
    return im


def obs_with(el, screenshot=None, win=WIN):
    w = WindowInfo(handle=1, title="Notes", app="notes.exe", rect=win)
    return Observation(window=w, elements=[el], cursor=(0, 0), screenshot=screenshot)


def close_btn(name="Minimise", rect=Rect(1000, 106, 1092, 138), role="button"):
    return Element(id="e1", role=role, name=name, rect=rect)


class TestGeometry(unittest.TestCase):
    def test_a_top_right_control_is_measured_from_the_right_and_top(self):
        h, dx, v, dy = rx.anchor_of(Rect(1000, 106, 1092, 138), WIN)
        self.assertEqual((h, v), ("r", "t"))
        self.assertEqual((dx, dy), (8, 6))

    def test_it_stays_in_place_when_the_window_is_resized(self):
        a = rx.anchor_of(Rect(1000, 106, 1092, 138), WIN)
        wide = Rect(100, 100, 1500, 700)                       # same corner button, wider window
        b = rx.anchor_of(Rect(1400, 106, 1492, 138), wide)
        self.assertEqual(rx.anchor_gap(a, b), 0)

    def test_a_different_edge_is_far_away(self):
        self.assertGreater(rx.anchor_gap(("r", 8, "t", 6), ("l", 8, "t", 6)), 1000)

    def test_the_look_is_stable_and_notices_a_redraw(self):
        r = Rect(1000, 106, 1092, 138)
        a, b = rx.fingerprint(shot(), r, WIN), rx.fingerprint(shot(), r, WIN)
        self.assertEqual(a, b)
        self.assertLessEqual(rx.look_gap(a, b), 0)
        self.assertGreater(rx.look_gap(a, rx.fingerprint(shot(mark=False), r, WIN)), 0)
        self.assertEqual(rx.fingerprint(None, r, WIN), "")
        self.assertEqual(rx.look_gap("", a), 64)


class TestLookIsHardToFake(unittest.TestCase):
    def test_a_flat_patch_or_a_recolour_never_passes_for_a_detailed_look(self):
        r = Rect(1000, 106, 1092, 138)
        real = rx.fingerprint(shot(), r, WIN)
        self.assertGreaterEqual(rx.detail(real), rx.MIN_DETAIL)
        self.assertLess(rx.FIRE_BITS, rx.MIN_DETAIL)            # so a featureless patch can never be "close enough"
        flat_same_colour = Image.new("RGB", (1000, 600), (40, 40, 40))
        flat_magenta = Image.new("RGB", (1000, 600), (250, 0, 250))
        for cover in (flat_same_colour, flat_magenta):
            self.assertGreater(rx.look_gap(real, rx.fingerprint(cover, r, WIN)), rx.FIRE_BITS)

    def test_a_recoloured_button_with_the_same_shape_is_a_different_look(self):
        r = Rect(1000, 106, 1092, 138)
        self.assertGreater(rx.look_gap(rx.fingerprint(shot(), r, WIN), rx.fingerprint(shot((200, 30, 30)), r, WIN)),
                           rx.FIRE_BITS)

    def test_a_featureless_look_is_not_fireable(self):
        flat = Reflex("a", "c", "x", "Thing", "button", "safe", ("r", 1, "t", 1), (90, 30), (1, 1),
                      "0" * 20 + "888", 9.0, 9.0)
        self.assertTrue(flat.hot)
        self.assertFalse(flat.fireable)

    def test_an_old_or_malformed_look_is_far_away(self):
        self.assertEqual(rx.look_gap("0" * 16, "0" * 16), 64)
        self.assertEqual(rx.detail("0" * 16), 0)


class TestHot(unittest.TestCase):
    def test_hot_only_after_several_clean_uses(self):
        book, el, o = ReflexBook(), close_btn(), obs_with(close_btn(), shot())
        for i in range(3):
            r = book.learn_step("notes.exe", "click", el, o, True)
        self.assertFalse(r.hot)
        for i in range(3):
            r = book.learn_step("notes.exe", "click", el, o, True)
        self.assertTrue(r.hot)
        self.assertEqual(book.hot("notes.exe")[0].label, "Minimise")

    def test_a_flaky_control_is_never_hot(self):
        book, el, o = ReflexBook(), close_btn(), obs_with(close_btn(), shot())
        for ok in (True, False) * 6:
            r = book.learn_step("notes.exe", "click", el, o, ok)
        self.assertFalse(r.hot)

    def test_a_moved_control_starts_again(self):
        book = ReflexBook()
        for _ in range(6):
            r = book.learn_step("notes.exe", "click", close_btn(), obs_with(close_btn(), shot()), True)
        self.assertTrue(r.hot)
        moved = close_btn(rect=Rect(900, 106, 992, 138))      # 100 px to the left
        r = book.learn_step("notes.exe", "click", moved, obs_with(moved, shot()), True)
        self.assertFalse(r.hot)
        self.assertEqual(r.looks, 2)

    def test_a_redrawn_control_starts_again(self):
        book = ReflexBook()
        for _ in range(6):
            r = book.learn_step("notes.exe", "click", close_btn(), obs_with(close_btn(), shot()), True)
        r = book.learn_step("notes.exe", "click", close_btn(), obs_with(close_btn(), shot((250, 20, 20), mark=False)), True)
        self.assertFalse(r.hot)

    def test_without_a_screenshot_it_is_never_hot(self):
        book = ReflexBook()
        for _ in range(8):
            r = book.learn_step("notes.exe", "click", close_btn(), obs_with(close_btn(), None), True)
        self.assertFalse(r.hot)


class TestSafety(unittest.TestCase):
    def learn(self, el, action="click"):
        return ReflexBook().learn_step("notes.exe", action, el, obs_with(el, shot()), True)

    def test_destructive_controls_never_get_a_reflex(self):
        for name in ("Delete", "Send", "Pay now", "Delete all files"):
            self.assertIsNone(self.learn(close_btn(name)), name)

    def test_secrets_are_never_remembered(self):
        self.assertIsNone(self.learn(close_btn("sk-abcdefghijklmnopqrstuvwx1234567890")))

    def test_editable_fields_never_get_a_reflex(self):
        for role in ("edit", "combobox", "document"):
            self.assertIsNone(self.learn(close_btn("Name", role=role)), role)

    def test_only_clicks_are_learned(self):
        for kind in ("type", "key", "scroll", "right_click", "move"):
            self.assertIsNone(self.learn(close_btn(), kind), kind)

    def test_a_control_outside_its_window_is_ignored(self):
        self.assertIsNone(self.learn(close_btn(rect=Rect(2000, 2000, 2090, 2030))))

    def test_a_hot_flag_cannot_survive_a_destructive_mark(self):
        r = Reflex("a", "c", "x", "Thing", "button", "destructive", ("r", 1, "t", 1), (1, 1), (1, 1), "0" * 23, 9.0, 9.0)
        self.assertFalse(r.hot)


class TestPersistence(unittest.TestCase):
    def test_saved_and_loaded_again_then_forgotten(self):
        with tempfile.TemporaryDirectory() as td:
            s = Store(Path(td) / "s.sqlite3")
            book = ReflexBook(s)
            for _ in range(6):
                book.learn_step("notes.exe", "click", close_btn(), obs_with(close_btn(), shot()), True)
            s.flush()
            again = ReflexBook(s)                              # a new book reads it back from the database
            got = again.reflexes("notes.exe")
            self.assertEqual(len(got), 1)
            self.assertTrue(got[0].hot)
            self.assertEqual(got[0].where(), "top-right (8,6)")
            self.assertEqual(again.apps(), ["notes.exe"])
            self.assertEqual(again.forget("notes.exe"), 1)
            self.assertEqual(ReflexBook(s).reflexes("notes.exe"), [])
            s.close()

    def test_store_forget_removes_reflexes_too(self):
        with tempfile.TemporaryDirectory() as td:
            s = Store(Path(td) / "s.sqlite3")
            book = ReflexBook(s)
            book.learn_step("notes.exe", "click", close_btn(), obs_with(close_btn(), shot()), True)
            s.flush()
            s.forget("notes.exe")
            self.assertEqual(ReflexBook(s).reflexes("notes.exe"), [])
            s.close()

    def test_it_stores_no_text_and_no_picture(self):
        import json
        r = ReflexBook().learn_step("notes.exe", "click", close_btn("Save"), obs_with(close_btn("Save"), shot()), True)
        blob = json.dumps(r.to_dict())
        self.assertLess(len(blob), 500)                        # a hash and numbers, not an image
        self.assertNotIn("PNG", blob)


class TestInTheAgent(unittest.TestCase):
    def test_a_real_run_on_the_simulated_desktop_records_reflexes_and_acts_the_same(self):
        sc = next(s for s in scenarios() if s.name == "export_INV-1001")
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            p = FakePlatform()
            p.focus_app = sc.app
            p.state[sc.app] = sc.start
            ag, ev = R._agent(p, store, ScriptedLLM(sc.rules))
            ag.apply_speed(SpeedConfig(lean=True, adaptive=True))
            stop = R._auto_answer(ag, ev)
            ag.run(Task(sc.task))
            stop.set()
            self.assertTrue(sc.success(p))                     # muscle memory phase 1 changes nothing about the run
            store.flush()
            self.assertGreaterEqual(len(ag.reflexes.reflexes(sc.app)), 1)
            self.assertEqual(ag.reflexes.hot(sc.app), [])      # one run is nowhere near enough
            store.close()


if __name__ == "__main__":
    unittest.main()
