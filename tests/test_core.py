"""Unit tests for the pieces that don't need a desktop. Stdlib unittest only: `python -m unittest discover tests`."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp(prefix="mickey-test-"))

from mickey.core.types import Action, Element, Observation, Rect, WindowInfo  # noqa: E402


def el(i, role, name, rect, **kw):
    return Element(id=f"e{i}", role=role, name=name, rect=Rect(*rect), **kw)


def obs_of(elements, title="App - Main", app="app.exe", rect=(0, 0, 800, 600)):
    return Observation(window=WindowInfo(handle=1, title=title, app=app, rect=Rect(*rect)), elements=elements,
                       cursor=(0, 0))


class TestTypes(unittest.TestCase):
    def test_rect_math(self):
        a, b = Rect(0, 0, 10, 10), Rect(5, 5, 15, 15)
        self.assertEqual(a.intersect(b).area, 25)
        self.assertAlmostEqual(a.iou(b), 25 / 175)
        self.assertTrue(a.contains(0, 0))
        self.assertFalse(a.contains(10, 10))
        self.assertEqual(Rect.from_list(a.to_list()), a)

    def test_action_roundtrip(self):
        a = Action(type="type", target="e3", text="hello", reason="r")
        self.assertEqual(Action.from_dict(a.to_dict()).text, "hello")

    def test_element_roundtrip(self):
        e = el(1, "button", "Save", (1, 2, 3, 4), value="x")
        self.assertEqual(Element.from_dict(e.to_dict()).rect, e.rect)


class TestIds(unittest.TestCase):
    def test_relocate_survives_resize_and_rename(self):
        from mickey.perception.ids import make_locator, relocate
        a = [el(1, "button", "OK", (700, 550, 760, 580)), el(2, "button", "Cancel", (620, 550, 690, 580)),
             el(3, "text", "Name", (10, 10, 60, 30))]
        loc = make_locator(a[0], a, Rect(0, 0, 800, 600))
        # the window got wider: OK moved with the bottom-right corner
        b = [el(1, "text", "Name", (10, 10, 60, 30)), el(2, "button", "Cancel", (820, 650, 890, 680)),
             el(3, "button", "OK", (900, 650, 960, 680))]
        found, score = relocate(loc, b, Rect(0, 0, 1000, 700))
        self.assertIsNotNone(found)
        self.assertEqual(found.name, "OK")

    def test_relocate_refuses_when_gone(self):
        from mickey.perception.ids import make_locator, relocate
        a = [el(1, "button", "Delete", (10, 10, 60, 30)), el(2, "button", "Back", (100, 10, 160, 30))]
        loc = make_locator(a[0], a, Rect(0, 0, 800, 600))
        found, _ = relocate(loc, [el(1, "button", "Export", (300, 300, 360, 330))], Rect(0, 0, 800, 600))
        self.assertIsNone(found)

    def test_assign_ids_reading_order(self):
        from mickey.perception.ids import assign_ids
        out = assign_ids([el(0, "button", "B", (200, 10, 250, 30)), el(0, "button", "A", (10, 10, 50, 30)),
                          el(0, "button", "C", (10, 100, 50, 130))])
        self.assertEqual([e.name for e in out], ["A", "B", "C"])
        self.assertEqual([e.id for e in out], ["e1", "e2", "e3"])


class TestMerge(unittest.TestCase):
    def test_label_names_edit_and_inside_text_is_value(self):
        from mickey.perception.merge import merge
        ocr = [Element(id="", role="text", name="Customer", rect=Rect(10, 10, 80, 30), source="ocr"),
               Element(id="", role="text", name="Globex", rect=Rect(110, 12, 160, 28), source="ocr")]
        det = [Element(id="", role="edit", name="", rect=Rect(100, 8, 300, 32), source="detector")]
        out = merge([], ocr, det)
        edits = [e for e in out if e.role == "edit"]
        self.assertEqual(len(edits), 1)
        self.assertEqual(edits[0].name, "Customer")
        self.assertEqual(edits[0].value, "Globex")

    def test_a11y_wins(self):
        from mickey.perception.merge import merge
        a11y = [Element(id="", role="button", name="Save", rect=Rect(0, 0, 100, 30), source="a11y")]
        det = [Element(id="", role="button", name="", rect=Rect(1, 1, 99, 29), source="detector")]
        self.assertEqual(len(merge(a11y, [], det)), 1)


class TestScorer(unittest.TestCase):
    def setUp(self):
        self.o = obs_of([el(1, "button", "Save", (10, 500, 90, 530)), el(2, "button", "Save As...", (100, 500, 200, 530)),
                         el(3, "button", "Cancel", (700, 500, 790, 530)),
                         el(4, "listitem", "Row A", (10, 50, 400, 70)), el(5, "listitem", "Row B", (10, 72, 400, 92)),
                         el(6, "listitem", "Row C", (10, 94, 400, 114))])

    def test_exact_name_local(self):
        from mickey.grounding import scorer
        r = scorer.score("click cancel", self.o)
        self.assertEqual(r.decision, "local")
        self.assertEqual(r.best.name, "Cancel")

    def test_ordinal(self):
        from mickey.grounding import scorer
        r = scorer.score("open the third row", self.o)
        self.assertEqual(r.best.name, "Row C")

    def test_parse_query_keeps_label_verbs(self):
        from mickey.grounding import scorer
        verb, obj, _o, _d = scorer.parse_query("save")
        self.assertIn("save", obj)


class TestSafety(unittest.TestCase):
    def test_luhn_and_verhoeff(self):
        from mickey.agent.safety import find_secrets
        self.assertIn("card number", find_secrets("pay with 4111 1111 1111 1111 now"))
        self.assertNotIn("card number", find_secrets("order 4111 1111 1111 1112"))
        self.assertIn("Aadhaar number", find_secrets("aadhaar 2341 2341 2346"))   # valid Verhoeff checksum
        self.assertNotIn("Aadhaar number", find_secrets("2341 2341 2345"))

    def test_redact(self):
        from mickey.agent.safety import redact
        self.assertNotIn("4111", redact("card 4111111111111111"))

    def test_destructive_confirm_and_blocked_app(self):
        from mickey.agent.safety import BLOCK, CONFIRM, Gate, GateContext
        g = Gate()
        o = obs_of([el(1, "button", "Delete", (10, 10, 80, 40))])
        v = g.check(Action(type="click", target="e1"), o, GateContext(task="tidy up", app_known=True))
        self.assertEqual(v.decision, CONFIRM)
        o2 = obs_of([el(1, "button", "Open", (10, 10, 80, 40))], app="KeePassXC")
        self.assertEqual(g.check(Action(type="click", target="e1"), o2, GateContext(task="x")).decision, BLOCK)

    def test_window_close_button_asks_first(self):
        from mickey.agent.safety import ALLOW, CONFIRM, Gate, GateContext
        o = obs_of([el(1, "button", "close button", (10, 10, 30, 30))])
        v = Gate().check(Action(type="click", target="e1"), o, GateContext(task="close this tab", app_known=True))
        self.assertEqual(v.decision, CONFIRM)
        self.assertIn("window_close", v.tags)
        o2 = obs_of([el(2, "button", "Close", (300, 300, 360, 330))])
        self.assertEqual(Gate().check(Action(type="click", target="e2"), o2,
                                      GateContext(task="close the panel", app_known=True)).decision, ALLOW)

    def test_secret_not_from_user_is_blocked(self):
        from mickey.agent.safety import BLOCK, Gate, GateContext
        o = obs_of([el(1, "edit", "Card", (10, 10, 200, 40))])
        v = Gate().check(Action(type="type", target="e1", text="4111111111111111"), o,
                         GateContext(task="fill the form", user_text="fill the form", app_known=True))
        self.assertEqual(v.decision, BLOCK)

    def test_stale_target_blocked(self):
        from mickey.agent.safety import BLOCK, Gate, GateContext
        v = Gate().check(Action(type="click", target="e9"), obs_of([]), GateContext(task="x"))
        self.assertEqual(v.decision, BLOCK)

    def test_deny_keys(self):
        from mickey.agent.safety import BLOCK, Gate, GateContext
        v = Gate().check(Action(type="key", text="super+r"), obs_of([]), GateContext(task="x"))
        self.assertIn(v.decision, (BLOCK, "confirm"))


class TestPlannerValidate(unittest.TestCase):
    def test_rejects_unknown_ids_and_types(self):
        from mickey.agent.planner import validate
        o = obs_of([el(1, "button", "Save", (10, 10, 80, 40))])
        self.assertEqual(validate({"type": "click", "target": "e1"}, o).target, "e1")
        with self.assertRaises(ValueError):
            validate({"type": "click", "target": "e99"}, o)
        with self.assertRaises(ValueError):
            validate({"type": "rm -rf"}, o)

    def test_type_cannot_target_a_window_titlebar_label(self):
        from mickey.agent.planner import validate
        o = obs_of([el(1, "text", "ry )", (221, 33, 291, 61), source="ocr")], rect=(221, 33, 1423, 834))
        with self.assertRaises(ValueError):
            validate({"type": "type", "target": "e1", "text": "hi from mickey"}, o)

    def test_screen_text_wraps_and_redacts(self):
        from mickey.agent.planner import screen_text
        o = obs_of([el(1, "text", "card 4111111111111111", (10, 10, 300, 40))])
        s = screen_text(o)
        self.assertTrue(s.startswith("<screen"))
        self.assertNotIn("4111111111111111", s)


class TestSlots(unittest.TestCase):
    def test_slot_map(self):
        from mickey.memory.slots import slot_map
        self.assertEqual(slot_map("export invoice INV-1001 as pdf", "export INV-1003 to pdf")["1001"], "1003")
        m = slot_map("create a new invoice for Globex amount 500", "make a new invoice for Initech of 320")
        self.assertEqual(m.get("Globex"), "Initech")
        self.assertEqual(m.get("500"), "320")
        self.assertEqual(slot_map("save the document as report", "save this document as report"), {})

    def test_transfer_targets_new_row(self):
        from mickey.memory.slots import transfer
        a, loc, changed = transfer({"type": "click", "reason": "Open INV-1001"},
                                   {"role": "text", "name": "inv 0 globex", "literal": "inv 1001 globex"},
                                   "export invoice INV-1001", "export invoice INV-1003")
        self.assertTrue(changed)
        self.assertEqual(loc["contains"], "inv 1003")
        self.assertEqual(a["reason"], "Open INV-1003")

    def test_intent_mismatch_has_zero_similarity(self):
        from mickey.memory.baseline import task_sim
        self.assertEqual(task_sim("delete invoice INV-1002", "export invoice INV-1001 as pdf"), 0.0)
        self.assertGreater(task_sim("export INV-1003 to pdf", "export invoice INV-1001 as pdf"), 0.3)


class TestWorldModel(unittest.TestCase):
    def test_learns_better_than_identity(self):
        import numpy as np
        from mickey.world.model import WorldModel
        rng = np.random.default_rng(0)
        S = rng.normal(size=(120, 40)).astype(np.float32)
        A = np.eye(4, dtype=np.float32)[rng.integers(0, 4, 120)]
        W = rng.normal(size=(4, 40)).astype(np.float32)
        S2 = S + A @ W
        m = WorldModel(40, 4, latent=16, hidden=32)
        rep = m.train(S, A, S2, epochs=150, groups=np.arange(120) // 6)
        self.assertLess(rep.val_loss, rep.identity_val_loss)
        ok, _ = m.in_distribution(m.encode(S[:1])[0])
        self.assertTrue(ok)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "m.npz"
            m.save(p)
            m2 = WorldModel.load(p)
            np.testing.assert_allclose(m2.predict(m.encode(S[:1])[0], A[:2]), m.predict(m.encode(S[:1])[0], A[:2]),
                                       rtol=1e-4, atol=1e-5)


class TestLLMHelpers(unittest.TestCase):
    def test_parse_json_loose(self):
        from mickey.core.llm import parse_json_loose
        self.assertEqual(parse_json_loose('```json\n{"type": "done"}\n```')["type"], "done")
        self.assertEqual(parse_json_loose('Sure! {"a": 1} hope that helps')["a"], 1)

    def test_unavailable_without_key(self):
        from mickey.core.llm import LLMClient
        self.assertFalse(LLMClient("", "", "").available)


class TestStore(unittest.TestCase):
    def test_only_confirmed_episodes_train(self):
        import numpy as np
        from mickey.memory.store import Store
        with tempfile.TemporaryDirectory() as td:
            s = Store(Path(td) / "s.db")
            e1 = s.begin_episode("app", "t1")
            e2 = s.begin_episode("app", "t2")
            for ep in (e1, e2):
                s.add(ep, 0, "app", "title", np.zeros(4, np.float32), np.ones(4, np.float32), np.zeros(2, np.float32),
                      {"type": "click"}, None, [], "a", "b")
                s.end_episode(ep, None)
            self.assertEqual(len(s.training("app")), 0)   # self-verified alone is never learned from
            s.mark(e1, True)
            self.assertEqual(len(s.training("app")), 1)
            s.close()


class TestLinuxHelpers(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "linux only")
    def test_pure_helpers(self):
        from mickey.platform.linux import char_to_lkey, map_cursor_name, parse_portal_response
        self.assertEqual(map_cursor_name("xterm"), "ibeam")
        self.assertEqual(map_cursor_name("hand2"), "hand")
        self.assertEqual(map_cursor_name("sb_h_double_arrow"), "resize")
        self.assertEqual(char_to_lkey("A"), (30, True))
        self.assertEqual(char_to_lkey("?"), (53, True))
        self.assertEqual(parse_portal_response(
            "Response (uint32 0, {'uri': <'file:///tmp/a%20b.png'>})"), "/tmp/a b.png")
        self.assertEqual(parse_portal_response("Response (uint32 1, {})"), None)


class TestParseCombo(unittest.TestCase):
    def test_combo(self):
        from mickey.platform.base import parse_combo
        self.assertEqual(parse_combo("Shift+Ctrl+S"), ["ctrl", "shift", "s"])
        self.assertEqual(parse_combo("cmd+return"), ["super", "enter"])
        with self.assertRaises(ValueError):
            parse_combo("ctrl+shift")


class TestReviewFixes(unittest.TestCase):
    """Regression tests for the second adversarial review."""

    def test_key_aliases_hit_deny_list(self):
        from mickey.agent.safety import BLOCK, Gate, GateContext
        for k in ("Win+R", "windows+r", "cmd+r"):
            self.assertEqual(Gate().check(Action(type="key", text=k), obs_of([]), GateContext(task="x")).decision, BLOCK)

    def test_newline_in_text_is_checked_like_enter(self):
        from mickey.agent.safety import CONFIRM, Gate, GateContext
        o = obs_of([el(1, "edit", "Message", (10, 10, 200, 40))])
        v = Gate().check(Action(type="type", target="e1", text="pay now\n"), o,
                         GateContext(task="type pay now", user_text="type pay now\n", app_known=False))
        self.assertEqual(v.decision, CONFIRM)
        self.assertIn("risky_key", v.tags)

    def test_redact_passwords_and_tokens(self):
        from mickey.agent.safety import redact
        out = redact("password: hunter2 token ab12cd34ef56gh78ij90kl12mn34 card 4111 1111 1111 1111 ok")
        self.assertNotIn("hunter2", out)
        self.assertNotIn("ab12cd34", out)
        self.assertTrue(out.endswith(" ok"))
        self.assertEqual(redact("Open INV-1003 and export"), "Open INV-1003 and export")

    def test_slot_apply_is_single_pass(self):
        from mickey.memory.slots import apply, slot_map
        m = slot_map("copy 1001 to 1003", "copy 1003 to 1005")
        self.assertEqual(apply("Move 1001 after 1003", m), "Move 1003 after 1005")

    def test_relocate_refuses_exact_ties(self):
        from mickey.perception.ids import Locator, relocate
        loc = Locator(role="listitem", name="inv #", literal="inv 1003", contains="1003")
        els = [el(1, "listitem", "INV-1003", (10, 10, 200, 30)), el(2, "listitem", "INV-1003", (10, 40, 200, 60))]
        found, _ = relocate(loc, els, Rect(0, 0, 800, 600))
        self.assertIsNone(found)

    def test_auto_approve_skips_only_low_stakes(self):
        from mickey.agent.loop import AUTO_APPROVABLE
        self.assertNotIn("destructive_label", AUTO_APPROVABLE)
        self.assertNotIn("untrusted_text", AUTO_APPROVABLE)
        self.assertNotIn("secret_from_user", AUTO_APPROVABLE)

    def test_input_listeners_multiplex(self):
        from mickey.platform.fake import FakePlatform
        p = FakePlatform()
        got_a, got_b = [], []
        self.assertTrue(p.start_input_monitor(got_a.append))
        self.assertTrue(p.start_input_monitor(got_b.append))
        p.stop_input_monitor(got_b.append)
        p._dispatch_input({"kind": "key", "key": "esc"})
        self.assertEqual(len(got_a), 1)
        self.assertEqual(len(got_b), 0)

    def test_stale_answer_ignored_but_cancel_counts(self):
        from mickey.agent.loop import Agent
        ag = Agent.__new__(Agent)
        import threading
        ag._answer, ag._answer_ev, ag._prompt_id = None, threading.Event(), 5
        ag.respond(True, 4)
        self.assertFalse(ag._answer_ev.is_set())
        ag.respond(None, 4)
        self.assertTrue(ag._answer_ev.is_set())

    def test_verify_ignores_ticking_clock(self):
        from mickey.agent.verify import verify
        b = obs_of([el(1, "button", "Go", (10, 10, 80, 40)), el(2, "text", "12:01", (700, 0, 760, 20))])
        a = obs_of([el(1, "button", "Go", (10, 10, 80, 40)), el(2, "text", "12:02", (700, 0, 760, 20))])
        self.assertFalse(verify(Action(type="click", target="e1"), b, a).ok)


if __name__ == "__main__":
    unittest.main()
