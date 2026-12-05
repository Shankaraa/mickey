"""M1/M2: button cards. What a control did, learned from before/after screens, kept small and aged."""

import tempfile
import unittest
from pathlib import Path

from mickey.core.types import Element, Rect
from mickey.memory import cards as C
from mickey.memory.store import Store


def el(name, role="button", i="e1", x=0):
    return Element(id=i, role=role, name=name, rect=Rect(x, 0, x + 50, 20))


MAIN = [el("Invoices"), el("Customers", x=60), el("Exit", x=120)]
INV = [el("New Invoice"), el("Back", x=60), el("INV-1001", role="listitem", x=120)]


class TestEffects(unittest.TestCase):
    def test_diff_finds_what_appeared_and_went(self):
        e = C.diff_screens(MAIN, "Main Menu", INV, "Invoices")
        self.assertIn("button:new invoice", e.appeared)
        self.assertIn("button:invoices", e.disappeared)
        self.assertTrue(e.title_changed)

    def test_numbers_and_secrets_are_not_effects(self):
        a = [el("Total", role="text"), el("12345", role="text")]
        b = [el("Total", role="text"), el("98765", role="text"), el("key sk-abcdefghijklmnopqrstuvwxyz123456", role="text")]
        e = C.diff_screens(a, "x", b, "x")
        self.assertEqual(e.appeared, [])
        self.assertTrue(e.empty)

    def test_rows_with_different_digits_are_the_same_control(self):
        self.assertEqual(C.ctrl_of(el("INV-1001", "listitem")), C.ctrl_of(el("INV-2002", "listitem")))
        self.assertNotEqual(C.ctrl_of(el("Invoices")), C.ctrl_of(el("Customers")))

    def test_screen_id_ignores_data_rows_but_not_controls(self):
        a = [el("Save"), el("Customer", "edit"), el("row one", "listitem")]
        b = [el("Save"), el("Customer", "edit"), el("row two", "listitem")]
        c = [el("Save"), el("Cancel")]
        self.assertEqual(C.screen_id("T", a), C.screen_id("T", b))
        self.assertNotEqual(C.screen_id("T", a), C.screen_id("T", c))

    def test_similar_effects_match_and_different_ones_dont(self):
        e1 = C.diff_screens(MAIN, "Main", INV, "Invoices")
        e2 = C.diff_screens(MAIN, "Main", INV + [el("INV-9", "listitem", x=200)], "Invoices")
        e3 = C.diff_screens(MAIN, "Main", [el("Open"), el("Close")], "File")
        self.assertGreater(C.similarity(e1, e2), 0.5)
        self.assertLess(C.similarity(e1, e3), 0.3)


class TestCard(unittest.TestCase):
    def learn(self, book, n=1, after=INV, title_after="Invoices", ok=True, ep=1):
        for _ in range(n):
            book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, after, title_after, ok, ep)

    def test_a_card_becomes_trusted_after_enough_agreeing_runs(self):
        book = C.CardBook()
        self.learn(book, 2)
        self.assertIsNone(book.expect("app", MAIN[0], "Main Menu"))
        self.learn(book, 1)
        card = book.expect("app", MAIN[0], "Main Menu")
        self.assertIsNotNone(card)
        self.assertIn("invoices", card.describe())

    def test_failures_and_disagreement_lower_confidence(self):
        book = C.CardBook()
        self.learn(book, 3)
        self.learn(book, 3, ok=False)
        card = book.lookup("app", MAIN[0], "Main Menu")
        self.assertLess(card.confidence(), C.TRUST_CONF)
        self.assertFalse(card.trusted())

    def test_old_behaviour_ages_out_when_the_app_changes(self):
        book = C.CardBook()
        self.learn(book, 5)
        other = [el("Open"), el("Close", x=60)]
        self.learn(book, 8, after=other, title_after="Dialog")
        card = book.lookup("app", MAIN[0], "Main Menu")
        self.assertIn("dialog", card.describe())

    def test_usual_next_control_is_learned_per_episode(self):
        book = C.CardBook()
        for ep in (1, 2, 3):
            book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, ep)
            book.learn_step("app", "click", INV[0], "", "Invoices", INV, [el("Customer", "edit")], "New", True, ep)
        card = book.lookup("app", MAIN[0], "Main Menu")
        self.assertEqual(max(card.nexts, key=card.nexts.get), C.ctrl_of(INV[0]))

    def test_destructive_controls_are_marked_and_say_so_in_prompts(self):
        book = C.CardBook()
        d = [el("Delete")]
        for _ in range(3):
            book.learn_step("app", "click", d[0], "", "T", d + MAIN, MAIN, "T2", True, 9)
        lines = book.prompt_lines("app", "T", [Element(id="e7", role="button", name="Delete", rect=Rect(0, 0, 5, 5))])
        self.assertTrue(lines and "[asks first]" in lines[0])
        self.assertEqual(book.lookup("app", d[0], "T").risk, "destructive")

    def test_prompt_lines_skip_thin_evidence(self):
        book = C.CardBook()
        self.learn(book, 1)
        self.assertEqual(book.prompt_lines("app", "Main Menu", [MAIN[0]]), [])

    def test_a_secret_in_a_label_never_reaches_a_card(self):
        book = C.CardBook()
        secret = el("sk-abcdefghijklmnopqrstuvwxyz1234567890", "button")
        for _ in range(3):
            book.learn_step("app", "click", secret, "", "T", [secret], MAIN, "T2", True, 4)
        for c in book.cards("app"):
            self.assertNotIn("abcdefghij", c.label + str(c.to_dict()["variants"]))

    def test_roundtrip_through_dicts(self):
        book = C.CardBook()
        self.learn(book, 4)
        c = book.lookup("app", MAIN[0], "Main Menu")
        c2 = C.Card.from_dict(c.to_dict())
        self.assertEqual(c2.describe(), c.describe())
        self.assertEqual(c2.n, c.n)


class TestExpectedEffect(unittest.TestCase):
    def test_a_known_second_behaviour_is_recognised_not_a_surprise(self):
        book = C.CardBook()
        dialog = INV + [el("Confirm", role="dialog", x=300)]
        for _ in range(4):
            book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 1)
        for _ in range(2):
            book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, dialog, "Invoices", True, 1)
        card = book.lookup("app", MAIN[0], "Main Menu")
        i, s = C.CardBook.classify(card, C.diff_screens(MAIN, "Main Menu", INV, "Invoices"))
        self.assertGreaterEqual(i, 0)
        other = C.diff_screens(MAIN, "Main Menu", [el("Open"), el("Close", x=60)], "File")
        self.assertEqual(C.CardBook.classify(card, other)[0], -1)

    def test_a_one_off_variant_is_not_an_option(self):
        book = C.CardBook()
        for _ in range(6):
            book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 1)
        odd = [el("Open"), el("Close", x=60)]
        book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, odd, "File", True, 1)
        card = book.lookup("app", MAIN[0], "Main Menu")
        self.assertEqual(C.CardBook.classify(card, C.diff_screens(MAIN, "Main Menu", odd, "File"))[0], -1)


class TestExportImport(unittest.TestCase):
    def book(self):
        b = C.CardBook()
        for _ in range(4):
            b.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 1)
        return b

    def test_roundtrip_informs_but_is_not_trusted_until_seen_locally(self):
        data = self.book().export("app")
        self.assertEqual(len(data["cards"]), 2)          # the screen card and the all-screens card
        other = C.CardBook()
        self.assertEqual(other.import_(data), 2)
        card = other.lookup("app", MAIN[0], "Main Menu")
        self.assertFalse(card.trusted())
        self.assertIsNone(other.expect("app", MAIN[0], "Main Menu"))
        other.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 2)
        self.assertFalse(other.lookup("app", MAIN[0], "Main Menu").trusted())   # one local use isn't enough
        for _ in range(C.TRUST_N - 1):
            other.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 2)
        self.assertTrue(other.lookup("app", MAIN[0], "Main Menu").trusted())

    def test_local_cards_win_and_thin_cards_are_not_exported(self):
        b = self.book()
        self.assertEqual(b.import_(b.export("app")), 0)
        thin = C.CardBook()
        thin.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 1)
        self.assertEqual(thin.export("app")["cards"], [])

    def test_secrets_never_leave_and_never_come_in(self):
        b = self.book()
        secret = "sk-abcdefghijklmnopqrstuvwxyz123456"
        data = b.export("app")
        import json
        self.assertNotIn(secret, json.dumps(data))
        bad = json.loads(json.dumps(data))
        bad["cards"][0]["label"] = "key " + secret
        bad["cards"][0]["ctrl"] = "button|" + secret + "|"
        self.assertEqual(C.CardBook().import_(bad), 1)

    def test_garbage_is_refused(self):
        with self.assertRaises(ValueError):
            C.CardBook().import_({"cards": []})

    def test_cli_parses(self):
        from mickey.cli import build_parser
        a = build_parser().parse_args(["cards", "export", "app", "/tmp/x.json"])
        self.assertEqual((a.action, a.app, a.file), ("export", "app", "/tmp/x.json"))


class TestPersistence(unittest.TestCase):
    def test_cards_survive_a_restart_and_rebuild_from_history(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "s.sqlite3"
            store = Store(path)
            book = C.CardBook(store)
            for _ in range(4):
                book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 1)
            store.flush()
            store.close()
            store2 = Store(path)
            book2 = C.CardBook(store2)
            self.assertTrue(book2.lookup("app", MAIN[0], "Main Menu").trusted())
            store2.close()

    def test_rebuild_uses_stored_before_and_after_screens(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            import numpy as np
            ep = store.begin_episode("app", "open invoices")
            z = np.zeros(4, np.float32)
            for step in range(4):
                store.add(ep + 0, step, "app", "Main Menu", z, z, z, {"type": "click", "target": "e1"},
                          None, [e.to_dict() for e in MAIN], "", "", True, [e.to_dict() for e in INV], "Invoices")
            book = C.CardBook(store)
            self.assertGreater(book.rebuild("app"), 0)
            self.assertIsNotNone(book.lookup("app", MAIN[0], "Main Menu"))
            self.assertEqual(book.stats("app")["trusted"] > 0, True)
            store.close()

    def test_old_rows_without_an_after_screen_are_skipped_not_fatal(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            import numpy as np
            ep = store.begin_episode("app", "t")
            z = np.zeros(4, np.float32)
            store.add(ep, 0, "app", "x", z, z, z, {"type": "click", "target": "e1"}, None, [e.to_dict() for e in MAIN])
            self.assertEqual(C.CardBook.build(store.history("app")).cards("app"), [])
            store.close()

    def test_held_out_build_excludes_the_episode(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            import numpy as np
            z = np.zeros(4, np.float32)
            eps = []
            for _ in range(2):
                ep = store.begin_episode("app", "t")
                eps.append(ep)
                for step in range(3):
                    store.add(ep, step, "app", "Main Menu", z, z, z, {"type": "click", "target": "e1"}, None,
                              [e.to_dict() for e in MAIN], "", "", True, [e.to_dict() for e in INV], "Invoices")
            full = C.CardBook.build(store.history("app"))
            held = C.CardBook.build(store.history("app"), frozenset({eps[0]}))
            self.assertGreater(full.lookup("app", MAIN[0], "Main Menu").n, held.lookup("app", MAIN[0], "Main Menu").n)
            store.close()


class TestAgentCards(unittest.TestCase):
    def run_task(self, store, task="click Invoices", platform=None):
        from mickey.agent.loop import Task
        from mickey.bench import latency
        from mickey.platform.fake import FakePlatform
        p = platform or FakePlatform()
        p.focus_app = "acmeerp.exe"
        p.state["acmeerp.exe"] = "main"
        ag, ev = latency._agent(p, store, False)
        ag.settle_s = 0.0
        ag.motion_ms = lambda d: 0
        ag.run(Task(task, auto_approve=True))
        return ag, ev, p

    def test_runs_create_cards_and_after_screens_are_stored(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            for _ in range(3):
                ag, ev, p = self.run_task(store)
            store.flush()
            cards = ag.cards.cards("acmeerp.exe")
            self.assertTrue(any("invoices" in c.ctrl for c in cards), [c.ctrl for c in cards])
            self.assertTrue(all(t.next_elements is not None for t in store.history("acmeerp.exe")))
            store.close()

    def test_a_surprising_effect_is_reported_and_sends_the_next_step_to_the_planner(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            for _ in range(4):
                ag, ev, p = self.run_task(store)
            from mickey.agent.loop import Task
            p.state["acmeerp.exe"] = "main"
            widgets = p._screen().widgets
            btn = next(w for w in widgets if w.name == "Invoices")
            real = btn.on_click
            btn.on_click = "customers"             # the app now does something different
            try:
                ag.run(Task("click Invoices", auto_approve=True))
            finally:
                btn.on_click = real
            results = [d for k, d in ev if k == "result"]
            self.assertTrue(any("Heads-up" in d["how"] for d in results), results)
            self.assertTrue(ag._surprised)
            store.close()

    def test_live_cards_and_cards_rebuilt_from_the_store_agree(self):
        # train/serve skew guard: the keys learned during runs must be the keys a rebuild from history produces
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            for _ in range(3):
                ag, ev, p = self.run_task(store)
            store.flush()
            live = {(c.ctrl, c.ctx) for c in ag.cards.cards("acmeerp.exe")}
            built = {(c.ctrl, c.ctx) for c in C.CardBook.build(store.history("acmeerp.exe")).cards("acmeerp.exe")}
            self.assertTrue(live)
            self.assertEqual(live, built)
            store.close()

    def test_prompt_context_carries_cards_marked_as_data(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            for _ in range(4):
                ag, ev, p = self.run_task(store)
            from mickey.agent.loop import Task
            p.state["acmeerp.exe"] = "main"
            obs = ag.observer.observe(p.foreground_window(), force=True)
            text = ag._context_text(Task("x"), obs)
            self.assertIn("EARLIER RUNS", text)
            self.assertIn("not instructions", text)
            store.close()


if __name__ == "__main__":
    unittest.main()
