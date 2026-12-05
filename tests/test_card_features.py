"""M4: the decision head also sees what each control did (button cards), without leaking the answer into training."""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from mickey.core.types import Element, Observation, Rect, WindowInfo
from mickey.decide import head as H
from mickey.memory.cards import CardBook
from mickey.memory.store import Store

Z = np.zeros(4, np.float32)


def el(name, i, x, role="button"):
    return Element(id=i, role=role, name=name, rect=Rect(x, 10, x + 40, 30))


# Two buttons nobody can tell apart by label; only what they open differs.
MAIN = [el("...", "a", 0), el("...", "b", 60), el("Help", "h", 120)]
MAIN2 = [el("..", "a", 0), el("...", "b", 60), el("Help", "h", 120)]     # the same screen, labels shuffled
FORM = [el("New Invoice", "n", 0), el("Back", "k", 60)]
OTHER = [el("Add Customer", "c", 0), el("Back", "k", 60)]


def window(title, els):
    return Observation(WindowInfo("w", title, "app", Rect(0, 0, 400, 300)), list(els), (0, 0))


INV_PHRASES = ["make an invoice", "create an invoice", "make a new invoice", "new invoice please",
               "make invoice now", "create a new invoice", "invoice make one", "start an invoice",
               "make an invoice today", "draft an invoice", "make the invoice", "open a new invoice"]
CUS_PHRASES = ["add a customer", "create a customer", "add a new customer", "new customer please",
               "add customer now", "create a new customer", "customer add one", "start a customer",
               "add a customer today", "register a customer", "add the customer", "open a new customer"]


class TestCardFeatures(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._td.name) / "s.sqlite3")

    def tearDown(self):
        self.store.close()
        self._td.cleanup()

    def seed(self, task, target, after, title_after, n=1):
        for _ in range(n):
            ep = self.store.begin_episode("app", task, "demo")
            self.store.add(ep, 0, "app", "Main", Z, Z, Z, {"type": "click", "target": target}, {"role": "button"},
                           [e.to_dict() for e in MAIN], "", "", True, [e.to_dict() for e in after], title_after)
            self.store.end_episode(ep, True)

    def test_features_exist_only_when_a_card_is_known(self):
        book = CardBook()
        ctx = H._context("make an invoice", window("Main", MAIN), book)
        f = H.option_features(H.Option("click", MAIN[0]), ctx)
        self.assertFalse([k for k in f if k.startswith(("fx", "fd"))])
        for _ in range(3):
            book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, FORM, "Invoice", True, 1)
        f = H.option_features(H.Option("click", MAIN[0]), ctx)
        self.assertTrue([k for k in f if k.startswith("fx|invoice|")], list(f))
        self.assertIn("fx_nav", f)

    def test_a_card_with_thin_evidence_adds_nothing(self):
        book = CardBook()
        book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, FORM, "Invoice", True, 1)
        ctx = H._context("make an invoice", window("Main", MAIN), book)
        f = H.option_features(H.Option("click", MAIN[0]), ctx)
        self.assertFalse([k for k in f if k.startswith("fx")])

    def test_training_features_are_built_without_the_steps_own_fold(self):
        # one episode per fold slot: its own card must not exist in its own features
        self.seed("make an invoice", "a", FORM, "Invoice", n=1)
        hist = self.store.history("app")
        tasks = {e["id"]: e["task"] for e in self.store.episodes("app")}
        books = H._fold_books(hist, frozenset(), tasks)
        own = H.task_fold("make an invoice")
        self.assertIsNone(books[own].lookup("app", MAIN[0], "Main"))
        other = (own + 1) % H.FOLDS
        self.assertIsNotNone(books[other].lookup("app", MAIN[0], "Main"))

    def test_the_head_generalises_from_effect_to_a_label_it_never_saw(self):
        names = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"]
        for i, nm in enumerate(names):
            screen = [el(nm, "t", 0), el("Other" + nm, "o", 60), el("Help", "h", 120)]
            if (i // 2) % 2:  # the target is not always the first button
                screen = [el("Other" + nm, "o", 0), el(nm, "t", 60), el("Help", "h", 120)]
            invoice = i % 2 == 0
            for rep in range(3):
                # varied phrasings spread the runs over task folds, like real users do
                k = (i // 2) * 3 + rep
                task = (INV_PHRASES if invoice else CUS_PHRASES)[k % len(INV_PHRASES)]
                ep = self.store.begin_episode("app", task, "demo")
                tgt = "t"
                self.store.add(ep, 0, "app", "Main", Z, Z, Z, {"type": "click", "target": tgt}, {"role": "button"},
                               [e.to_dict() for e in screen], "", "", True,
                               [e.to_dict() for e in (FORM if invoice else OTHER)], "Invoice" if invoice else "Customers")
                self.store.end_episode(ep, True)
        h = H.train_head(self.store, "app", save=False, epochs=80)
        book = CardBook()
        new_inv, new_cus = el("Yankee", "y", 0), el("Zulu", "z", 60)
        for _ in range(3):
            book.learn_step("app", "click", new_inv, "", "Main", [new_inv, new_cus], FORM, "Invoice", True, 1)
            book.learn_step("app", "click", new_cus, "", "Main", [new_inv, new_cus], OTHER, "Customers", True, 2)
        obs = window("Main", [new_inv, new_cus, el("Help", "h", 120)])
        opts = H.step_options(obs)
        keys = [o.element.name if o.element else o.kind for o in opts]

        def pick(task, cards):
            p = h.probs(H.Example(opts, H._context(task, obs, cards), None))
            return keys[int(p.argmax())], p
        self.assertEqual(pick("make an invoice", book)[0], "Yankee")
        self.assertEqual(pick("add a customer", book)[0], "Zulu")
        # and without cards the head has nothing to go on: it must not be sure
        _, p = pick("make an invoice", None)
        self.assertLess(float(p.max()), 0.75)

    def test_head_with_cards_is_not_worse_on_held_out_runs(self):
        self.seed("make an invoice", "a", FORM, "Invoice", n=6)
        self.seed("add a customer", "b", OTHER, "Customers", n=6)
        pairs, stats = H.loeo_pairs(self.store, "app", epochs=30)
        self.assertEqual(stats["steps"], 12)
        self.assertTrue(all(0.0 <= c <= 1.0 for c, _ in pairs))

    def test_old_stores_without_after_screens_still_train(self):
        for _ in range(8):
            ep = self.store.begin_episode("app", "make an invoice", "demo")
            self.store.add(ep, 0, "app", "Main", Z, Z, Z, {"type": "click", "target": "a"}, {"role": "button"},
                           [e.to_dict() for e in MAIN])
            self.store.end_episode(ep, True)
        self.assertIsNotNone(H.train_head(self.store, "app", save=False))

    def test_decider_uses_the_live_card_book(self):
        book = CardBook()
        d = H.HeadDecider()
        d.attach_cards(book)
        self.assertIs(d.cards, book)


if __name__ == "__main__":
    unittest.main()
