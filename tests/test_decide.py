"""Tests for the fast typed decision layer (mickey/decide)."""

import os
import random
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp(prefix="mickey-test-"))

from mickey.core.llm import LLMError, parse_top_logprobs  # noqa: E402
from mickey.core.types import Action, Element, Observation, Rect, WindowInfo  # noqa: E402
from mickey.decide.calibrate import (CalibrationStore, OutcomeLog, at_threshold, brier, calibrate,  # noqa: E402
                                     ece, fit_platt, apply_platt)
from mickey.decide.head import DecisionHead, Example, HeadDecider, _context, step_options  # noqa: E402
from mickey.decide.layer import DecideLayer  # noqa: E402
from mickey.decide.logits import LABELS, LogitDecider, label_probs  # noqa: E402
from mickey.decide.options import build_options, executed_key  # noqa: E402


def _obs(names, title="Shop - Orders", app="shop.exe"):
    els = [Element(f"e{i + 1}", "button", n, Rect(20, 40 + 30 * i, 140, 64 + 30 * i)) for i, n in enumerate(names)]
    return Observation(window=WindowInfo(app, title, app, Rect(0, 0, 800, 600)), elements=els, cursor=(0, 0))


class FakeClient:
    available = True

    def __init__(self, probs=None, fail=False):
        self.probs = probs or {}
        self.fail = fail
        self.calls = []

    def first_token_probs(self, messages, top=20, model=None):
        self.calls.append(messages)
        if self.fail:
            raise LLMError("no logprobs")
        return self.probs


class TestLogprobParsing(unittest.TestCase):
    def test_chat_shape_merges_stripped_tokens(self):
        body = {"choices": [{"logprobs": {"content": [{"token": "B", "logprob": -0.1, "top_logprobs": [
            {"token": "B", "logprob": -0.2}, {"token": " B", "logprob": -2.0}, {"token": "A", "logprob": -3.0}]}]}}]}
        p = parse_top_logprobs(body)
        self.assertAlmostEqual(p["B"], 2.718281828 ** -0.2 + 2.718281828 ** -2.0, places=4)
        self.assertIn("A", p)

    def test_legacy_shape_and_missing(self):
        p = parse_top_logprobs({"choices": [{"logprobs": {"top_logprobs": [{"C": -0.5}]}}]})
        self.assertIn("C", p)
        with self.assertRaises(KeyError):
            parse_top_logprobs({"choices": [{"message": {"content": "A"}}]})

    def test_label_probs_constrains_to_schema(self):
        self.assertEqual(LABELS[:3], ["B", "C", "D"])                        # "A" and "I" are words, not labels
        p = label_probs({"c": 0.5, "C.": 0.2, "Z": 0.2, "hello": 0.1}, 3)   # Z is not a valid label for 3 options
        self.assertEqual(len(p), 3)
        self.assertAlmostEqual(p[1], 0.7, places=4)
        self.assertEqual(p[0], 0.0)
        self.assertIsNone(label_probs({"hello": 0.99}, 3))
        # mass outside the labels stays as uncertainty: never renormalised up
        self.assertAlmostEqual(max(label_probs({"B": 0.2, "sure": 0.8}, 3)), 0.2)


class TestCalibration(unittest.TestCase):
    def test_platt_fixes_overconfidence(self):
        rng = random.Random(0)
        pairs = []
        for _ in range(400):
            true_p = rng.uniform(0.3, 0.9)
            raw = min(0.999, true_p + 0.1 + 0.5 * (true_p - 0.3))     # overconfident
            pairs.append((raw, rng.random() < true_p))
        a, b = fit_platt(pairs)
        cal = [(apply_platt(p, a, b), y) for p, y in pairs]
        self.assertLess(ece(cal), ece(pairs))
        self.assertLessEqual(brier(cal), brier(pairs) + 1e-9)

    def test_trust_needs_precision_coverage_and_data(self):
        # Trust needs the Wilson 95% lower bound of precision >= 0.95: with no mistakes that takes 73+ confident
        # decisions (30 perfect ones only bound precision at 0.89, so they no longer earn trust).
        good = [(0.95, True)] * 80 + [(0.4, False)] * 10
        self.assertTrue(calibrate(good, 0.85).trusted)
        self.assertFalse(calibrate([(0.95, True)] * 30 + [(0.4, False)] * 10, 0.85).trusted)   # too little evidence
        self.assertFalse(calibrate(good[:10], 0.85).trusted)                    # too few outcomes
        bad = [(0.95, True)] * 20 + [(0.95, False)] * 10
        self.assertFalse(calibrate(bad, 0.85).trusted)                          # 67% precision
        cov, prec = at_threshold([(0.9, True), (0.5, False)], 0.85)
        self.assertEqual((cov, prec), (0.5, 1.0))

    def test_stores_roundtrip(self):
        d = Path(tempfile.mkdtemp())
        cs = CalibrationStore(d / "c.json")
        cs.put("head", "app", calibrate([(0.95, True)] * 80, 0.85))     # 80: enough for the Wilson bound
        self.assertTrue(CalibrationStore(d / "c.json").get("head", "app").trusted)
        self.assertFalse(CalibrationStore(d / "c.json").get("logits", "app").trusted)
        ol = OutcomeLog(d / "o.jsonl")
        ol.add("head", "app", 1, 0.9, True, False)
        ol.add("head", "app", 2, 0.8, False, True)
        self.assertEqual(len(ol.pairs("head", "app")), 2)
        self.assertEqual(ol.pairs("head", "app", {2}), [(0.9, True)])


class TestOptions(unittest.TestCase):
    def test_options_and_executed_key(self):
        obs = _obs(["Orders", "New Order", "Delete"])
        opts = build_options(obs)
        self.assertEqual([o.kind for o in opts], ["click"] * 3 + ["done", "other"])
        self.assertEqual(executed_key(Action(type="click", target="e2"), obs), opts[1].key())
        self.assertEqual(executed_key(Action(type="type", target="e2", text="x"), obs), "other|")
        self.assertEqual(executed_key(Action(type="done"), obs), "done|")


class TestHead(unittest.TestCase):
    def test_learns_task_word_to_element(self):
        names = ["Orders", "Customers", "Reports", "Settings", "Help"]
        tasks = {"Orders": "open the orders list", "Customers": "show customers", "Reports": "view monthly reports"}
        ex = []
        for rep in range(4):
            shuffled = names[rep:] + names[:rep]     # positions change, names don't
            obs = _obs(shuffled)
            opts = step_options(obs)
            for target, task in tasks.items():
                y = next(i for i, o in enumerate(opts) if o.element is not None and o.element.name == target)
                ex.append(Example(opts, _context(task, obs), y))
        h = DecisionHead()
        loss = h.fit(ex, epochs=30)
        self.assertLess(loss, 0.3)
        obs = _obs(["Help", "Reports", "Customers", "Orders", "Settings"])
        opts = step_options(obs)
        p = h.probs(Example(opts, _context("show customers", obs), None))
        self.assertEqual(opts[int(p.argmax())].element.name, "Customers")

    def test_save_load_and_familiarity(self):
        h = DecisionHead()
        h.w[5] = 1.5
        h.tasks = ["export invoice 1 as pdf"]
        path = Path(tempfile.mkdtemp()) / "h.npz"
        h.save(path)
        h2 = DecisionHead.load(path)
        self.assertEqual(float(h2.w[5]), 1.5)
        self.assertGreater(h2.familiarity("export invoice 7 as pdf"), 0.2)
        self.assertEqual(h2.familiarity("delete invoice 7"), 0.0)       # a different intent never borrows


class _StubBackend:
    def __init__(self, name, answer_idx, conf, inline=True, familiar=True):
        self.name, self.inline = name, inline
        self.answer_idx, self.conf, self.familiar = answer_idx, conf, familiar
        self.asked = 0

    def available(self, app=""):
        return True

    def decide(self, task, obs, history=None):
        from mickey.decide.options import Decision
        self.asked += 1
        opts = build_options(obs)
        probs = [0.0] * len(opts)
        probs[self.answer_idx] = self.conf
        return Decision(opts, probs, self.name, 1.0, "stub", {"familiar": self.familiar})


class TestLayer(unittest.TestCase):
    def _layer(self, backend, trusted):
        d = Path(tempfile.mkdtemp())
        cs = CalibrationStore(d / "c.json")
        if trusted:
            cs.put(backend.name, "shop.exe", calibrate([(0.95, True)] * 80 + [(0.3, False)] * 5, 0.85))
        return DecideLayer([backend], 0.85, cs, OutcomeLog(d / "o.jsonl")), d

    def test_shadow_until_trusted_then_acts(self):
        obs = _obs(["Orders", "New Order"])
        b = _StubBackend("head", 1, 0.97)
        layer, d = self._layer(b, trusted=False)
        layer.begin(1)
        self.assertIsNone(layer.propose("new order", obs, 1, 0))
        layer.outcome(1, 0, executed_key(Action(type="click", target="e2"), obs), True)
        self.assertEqual(layer.outcomes.pairs("head", "shop.exe"), [(0.97, True)])
        layer2, _ = self._layer(_StubBackend("head", 1, 0.97), trusted=True)
        p = layer2.propose("new order", obs, 1, 0)
        self.assertIsNotNone(p)
        self.assertEqual((p.source, p.action.type, p.action.target), ("decide", "click", "e2"))

    def test_never_acts_on_other_low_conf_or_unfamiliar(self):
        obs = _obs(["Orders", "New Order"])
        for b in (_StubBackend("head", 3, 0.99),                     # "other"
                  _StubBackend("head", 1, 0.5),                      # low confidence
                  _StubBackend("head", 1, 0.99, familiar=False)):    # an intent it never learned
            layer, _ = self._layer(b, trusted=True)
            self.assertIsNone(layer.propose("x", obs, 1, 0))

    def test_asked_once_per_step_and_act_false(self):
        obs = _obs(["Orders", "New Order"])
        b = _StubBackend("head", 1, 0.97)
        layer, _ = self._layer(b, trusted=True)
        self.assertIsNone(layer.propose("new order", obs, 1, 0, act=False))
        self.assertIsNone(layer.propose("new order", obs, 1, 0))      # already asked for this step
        self.assertEqual(b.asked, 1)

    def test_duplicates_and_done_never_act(self):
        obs = _obs(["Open", "Open", "Open", "Close"])                    # three identical rows
        opts = build_options(obs)
        self.assertEqual(opts[0].dups, 3)
        layer, _ = self._layer(_StubBackend("head", 0, 0.99), trusted=True)
        self.assertIsNone(layer.propose("open", obs, 1, 0))
        layer, _ = self._layer(_StubBackend("head", 2, 0.99), trusted=True)   # index 2 = "done" here
        self.assertEqual(opts[2].kind, "done")
        self.assertIsNone(layer.propose("open", obs, 1, 0))

    def test_rejection_counts_and_leaky_sources_dont(self):
        obs = _obs(["Orders", "New Order"])
        layer, _ = self._layer(_StubBackend("head", 1, 0.97), trusted=True)
        layer.begin(5)
        p = layer.propose("new order", obs, 5, 0)
        layer.mark_acted(5, 0, "head")
        layer.outcome(5, 0, executed_key(p.action, obs), False, source="decide", rejected=True)
        layer.propose("new order", obs, 5, 1, act=False)
        layer.outcome(5, 1, executed_key(Action(type="click", target="e2"), obs), True, source="replay")
        self.assertEqual(layer.outcomes.pairs("head", "shop.exe", confirmed=set()), [(0.97, False)])

    def test_live_mistakes_revoke_held_out_trust(self):
        from mickey.decide.calibrate import live_check
        c = calibrate([(0.95, True)] * 80 + [(0.3, False)] * 5, 0.85, how="held-out episodes (9)")
        self.assertTrue(c.trusted)
        self.assertTrue(live_check(c, [(0.95, True)] * 5).trusted)
        self.assertFalse(live_check(c, [(0.95, False), (0.96, False)]).trusted)

    def test_late_background_answer_from_old_run_is_dropped(self):
        obs = _obs(["Orders"])
        layer, _ = self._layer(_StubBackend("head", 0, 0.9), trusted=False)
        layer.begin(2)
        layer.propose("orders", obs, 1, 0)        # episode 1 is over
        self.assertEqual(layer._pending, {})

    def test_wrong_answer_logged_as_wrong(self):
        obs = _obs(["Orders", "New Order"])
        layer, _ = self._layer(_StubBackend("head", 0, 0.9), trusted=False)
        layer.begin(7)
        layer.propose("new order", obs, 7, 2)
        layer.outcome(7, 2, executed_key(Action(type="click", target="e2"), obs), True)
        self.assertEqual(layer.outcomes.pairs("head", "shop.exe"), [(0.9, False)])

    def test_network_backend_shadows_in_background(self):
        obs = _obs(["Orders", "New Order", "Delete"])
        cli = FakeClient({"C": 0.9, "B": 0.05})
        ld = LogitDecider(cli)
        layer, _ = self._layer(ld, trusted=False)
        layer.begin(3)
        self.assertIsNone(layer.propose("new order", obs, 3, 0))
        layer.drain()
        layer.outcome(3, 0, executed_key(Action(type="click", target="e2"), obs), True)
        self.assertEqual(len(cli.calls), 1)
        self.assertEqual(layer.outcomes.pairs("logits", "shop.exe"), [(0.9, True)])


class TestLogitDecider(unittest.TestCase):
    def test_reads_label_and_redacts(self):
        obs = _obs(["Orders", "Card 4111 1111 1111 1111", "Delete"])
        cli = FakeClient({"B": 0.8, "C": 0.1})
        d = LogitDecider(cli).decide("open orders", obs)
        self.assertEqual(d.answer.element.name, "Orders")
        self.assertAlmostEqual(d.confidence, 0.8, places=4)
        prompt = cli.calls[0][1]["content"]
        self.assertNotIn("4111", prompt)
        self.assertIn("B. click button", prompt)

    def test_caps_options_and_backs_off(self):
        obs = _obs([f"Item {i}" for i in range(40)] + ["Orders"])
        cli = FakeClient({"B": 0.9})
        ld = LogitDecider(cli, max_options=20)
        d = ld.decide("open orders", obs)
        self.assertLessEqual(len(d.options), 20)
        self.assertTrue(any(o.element is not None and o.element.name == "Orders" for o in d.options))
        long = _obs(["Pay " + "x" * 50 + " 4111 1111 1111 1111"])           # a secret past the 60-char cut
        LogitDecider(cli).decide("pay", long)
        self.assertNotIn("4111", cli.calls[-1][1]["content"])
        bad = LogitDecider(FakeClient(fail=True))
        for _ in range(3):
            self.assertIsNone(bad.decide("x", obs))
        self.assertFalse(bad.available())


class TestHeadDeciderInterface(unittest.TestCase):
    def test_no_head_no_answer(self):
        self.assertIsNone(HeadDecider().decide("x", _obs(["A", "B"], app="never-seen.exe")))


if __name__ == "__main__":
    unittest.main()
