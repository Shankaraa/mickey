"""Regression tests for the decide-layer / world-model review fixes (engineer B)."""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp(prefix="mickey-test-"))

import numpy as np  # noqa: E402

from mickey.core.types import Action, Element, Observation, Rect, WindowInfo  # noqa: E402
from mickey.decide import calibrate as C  # noqa: E402
from mickey.decide import head as H  # noqa: E402
from mickey.decide.calibrate import CalibrationStore, OutcomeLog, calibrate, live_check  # noqa: E402
from mickey.decide.layer import DecideLayer  # noqa: E402
from mickey.decide.options import MAX_ELEMENTS, Decision, build_options, candidates, executed_key  # noqa: E402
from mickey.world import planner as WP  # noqa: E402
from mickey.world.model import OOD_MAX_LATENTS, WorldModel  # noqa: E402


def _obs(names, title="Shop - Orders", app="shop.exe", role="button"):
    els = [Element(f"e{i + 1}", role, n, Rect(20, 40 + 30 * i, 140, 64 + 30 * i)) for i, n in enumerate(names)]
    return Observation(window=WindowInfo(app, title, app, Rect(0, 0, 800, 600)), elements=els, cursor=(0, 0))


class _Stub:
    """A backend that answers option `idx` with `conf`, reporting `model` as its model hash."""

    def __init__(self, name="head", idx=1, conf=0.97, model="", inline=True):
        self.name, self.idx, self.conf, self.model, self.inline = name, idx, conf, model, inline
        self.forgot = []

    def available(self, app=""):
        return True

    def decide(self, task, obs, history=None):
        opts = build_options(obs)
        probs = [0.0] * len(opts)
        probs[self.idx] = self.conf
        return Decision(opts, probs, self.name, 1.0, "stub", {"familiar": True, "model": self.model})

    def forget(self, app):
        self.forgot.append(app)


def _tmp() -> Path:
    return Path(tempfile.mkdtemp())


# --- 1. calibration ----------------------------------------------------------------------------------------------
class TestCalibrationHonesty(unittest.TestCase):
    def test_all_correct_data_keeps_identity_and_low_raw_stays_low(self):
        pairs = [(0.3, True)] * 25 + [(0.95, True)] * 25
        c = calibrate(pairs, 0.85)
        self.assertEqual((c.a, c.b), (1.0, 0.0))             # fewer than 3 negatives: identity map
        self.assertAlmostEqual(c.apply(0.3), 0.3, places=6)
        self.assertFalse(c.trusted)                          # 25 confident right answers: Wilson bound ~0.87

    def test_smoothed_targets_bound_the_intercept(self):
        pairs = [(0.3, True)] * 60 + [(0.3, False)] * 3
        a, b = C.fit_platt(pairs)
        self.assertLess(C.apply_platt(0.3, a, b), 0.99)      # targets are (N+ + 1)/(N+ + 2), never 1.0

    def test_trust_uses_wilson_bound_on_raw_threshold_decisions(self):
        self.assertLess(C.wilson_lower(30, 30), 0.95)
        self.assertGreaterEqual(C.wilson_lower(80, 80), 0.95)
        self.assertTrue(calibrate([(0.95, True)] * 80 + [(0.3, False)] * 10, 0.85).trusted)
        # low raw confidences can't be lifted into the acting band by the map: they're judged raw
        lifted = [(0.5, True)] * 200 + [(0.5, False)] * 3
        c = calibrate(lifted, 0.85)
        self.assertFalse(c.trusted)
        self.assertFalse(c.acts(0.5))


# --- 2. retrained head under old trust -----------------------------------------------------------------------------
class TestHeadCalibrationBinding(unittest.TestCase):
    def test_layer_refuses_when_model_hash_differs(self):
        d = _tmp()
        cs = CalibrationStore(d / "c.json")
        c = calibrate([(0.97, True)] * 80 + [(0.3, False)] * 5, 0.85)
        c.model_hash = "abc"
        cs.put("head", "shop.exe", c)
        obs = _obs(["Orders", "New Order"])
        ok = DecideLayer([_Stub(model="abc")], 0.85, cs, OutcomeLog(d / "o.jsonl"))
        self.assertIsNotNone(ok.propose("new order", obs, 1, 0))
        bad = DecideLayer([_Stub(model="zzz")], 0.85, cs, OutcomeLog(d / "o.jsonl"))
        self.assertIsNone(bad.propose("new order", obs, 1, 0))

    def test_calibration_written_before_head_saved_and_bound_to_it(self):
        order = []
        d = _tmp()
        cs = CalibrationStore(d / "c.json")
        fake_head = H.DecisionHead()
        fake_head.w[3] = 1.0
        fake_head.trained_at = 123.0
        real_put = cs.put

        def put(*a, **k):
            order.append("cal")
            real_put(*a, **k)

        with mock.patch.object(H, "train_head", return_value=fake_head) as th, \
                mock.patch.object(H, "loeo_pairs", return_value=([(0.9, True)] * 5, {"episodes": 3, "steps": 5})), \
                mock.patch.object(H.DecisionHead, "save", lambda self, p: order.append("save")), \
                mock.patch.object(cs, "put", side_effect=put):
            out = H.train_and_calibrate(object(), "shop.exe", cal_store=cs, save=True)
        self.assertEqual(th.call_args.kwargs.get("save"), False)        # never saved before calibration
        self.assertEqual(order, ["cal", "save"])
        self.assertEqual(out[0].model_hash, fake_head.digest())
        self.assertEqual(out[0].model_at, 123.0)

    def test_digest_survives_save_and_load(self):
        h = H.DecisionHead()
        h.w[7] = -0.5
        h.trained_at = time.time()
        p = _tmp() / "h.npz"
        h.save(p)
        self.assertEqual(H.DecisionHead.load(p).digest(), h.digest())


# --- 3 & 5 & 15. world planner ------------------------------------------------------------------------------------
class _FakeStore:
    def __init__(self, used=()):
        self.used = list(used)

    def state_key(self, app):
        return (len(self.used),)

    def training(self, app=None, exclude_episode=None):
        class T:
            pass
        out = []
        for role, name in self.used:
            t = T()
            t.action = {"type": "click", "target": "x"}
            t.locator = {"role": role, "name": name}
            out.append(t)
        return out

    def episodes(self, app=None):
        return []


def _tiny_model(seed=0):
    rng = np.random.default_rng(seed)
    m = WorldModel(12, 3, latent=4, hidden=8, seed=seed)
    S = rng.normal(size=(30, 12)).astype(np.float32)
    A = np.eye(3, dtype=np.float32)[rng.integers(0, 3, 30)]
    m.train(S, A, S + 0.1, epochs=5)
    return m


class TestWorldTrust(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"MICKEY_HOME": self.home})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_trust_bound_to_model_and_lapses_on_retrain(self):
        wp = WP.WorldPlanner(_FakeStore())
        m1 = _tiny_model(0)
        wp.grant("app", m1)
        self.assertTrue(wp.trusted("app"))
        self.assertTrue(WP.WorldPlanner(_FakeStore()).trust["app"]["model_hash"])
        wp.set_model("app", _tiny_model(1))                 # retrained: a different model
        self.assertFalse(wp.trusted("app"))
        wp2 = WP.WorldPlanner(_FakeStore())
        wp2.trust["legacy"] = {"trusted": True}             # an old entry without a hash
        wp2.set_model("legacy", m1)
        self.assertFalse(wp2.trusted("legacy"))

    def test_two_failures_in_a_row_revoke_and_persist(self):
        wp = WP.WorldPlanner(_FakeStore())
        wp.grant("app", _tiny_model(0))
        wp.record_outcome("app", False)
        wp.record_outcome("app", True)                      # resets the streak
        wp.record_outcome("app", False)
        self.assertTrue(wp.trusted("app"))
        wp.record_outcome("app", False)
        self.assertFalse(wp.trusted("app"))
        self.assertTrue(WP.load_trust()["app"]["revoked"])
        wp.grant("app")                                      # a fresh benchmark grant clears it
        self.assertTrue(wp.trusted("app"))

    def test_only_demo_action_or_used_controls_can_act(self):
        obs = _obs(["Orders", "Delete All"])
        wp = WP.WorldPlanner(_FakeStore(used=[("button", "orders")]))
        demo = Action(type="click", target="e1")
        self.assertTrue(wp._actable(Action(type="click", target="e1"), None, obs, "shop.exe"))     # used before
        self.assertFalse(wp._actable(Action(type="click", target="e2"), None, obs, "shop.exe"))    # never touched
        self.assertTrue(wp._actable(Action(type="click", target="e2"), Action(type="click", target="e2"),
                                    obs, "shop.exe"))                                              # the demo's step
        self.assertFalse(wp._actable(Action(type="key", text="enter"), demo, obs, "shop.exe"))      # raw key

    def test_world_uses_the_shared_candidate_filter(self):
        self.assertFalse(hasattr(WP, "_CLICKY"))
        self.assertIs(WP.click_candidates, candidates)


class TestSlotMargin(unittest.TestCase):
    def test_slot_branch_requires_margin(self):
        """With the slot-transferred row tied with an unrelated control, the old code proposed at 0.66+;
        now the margin over non-sibling candidates must hold."""
        obs = _obs(["INV-1001", "INV-1002", "Settings"], role="listitem")
        m = mock.Mock()
        m.encode.side_effect = lambda S: np.zeros((np.atleast_2d(S).shape[0], 2), np.float32)
        m.in_distribution.return_value = (True, 0.0)
        tr = mock.Mock(episode=1, next_state=np.zeros(3), state=np.zeros(3),
                       action={"type": "click", "target": "e1"}, locator={"role": "listitem"})
        store = mock.Mock()
        store.episodes.return_value = [{"id": 1, "task": "open INV-1001", "success": 1, "source": "agent"}]
        store.episode.return_value = [tr]
        wp = WP.WorldPlanner(store)

        def mat(a, loc, o, src, demo_task="", task=""):
            return Action(type="click", target="e2" if demo_task else "e1", source=src)

        def run(dists):
            m.predict.side_effect = lambda z, A: np.array([[d, 0.0] for d in dists[:A.shape[0]]], np.float32)
            with mock.patch.object(WP, "materialize", side_effect=mat):
                return wp.propose("open INV-1002", obs, model=m, state=np.zeros(3))
        # candidate order: demo (e2), e1, e2(dup removed), e3 -> uniq = [e2, e1, e3]
        self.assertIsNone(run([1.0, 1.0, 1.0]))              # tied with Settings: no margin, no proposal
        p = run([0.2, 0.2, 1.0])                             # sibling row tied (ignored), Settings far behind
        self.assertIsNotNone(p)
        self.assertEqual(p.action.target, "e2")


# --- 6. logits backend --------------------------------------------------------------------------------------------
class TestLiveRefit(unittest.TestCase):
    def test_time_split_and_real_total(self):
        d = _tmp()
        cs = CalibrationStore(d / "c.json")
        ol = OutcomeLog(d / "o.jsonl")
        for i in range(100):
            ol.add("logits", "shop.exe", 1, 0.95, True, False, "llm")
        for i in range(400):
            ol.add_abstain("logits", "shop.exe", 1, "llm")
        store = mock.Mock()
        store.episodes.return_value = [{"id": 1, "success": 1}]       # the user confirmed the run
        layer = DecideLayer([_Stub("logits", inline=False)], 0.85, cs, ol, store=store)
        c = layer.refit("shop.exe")["logits"]
        self.assertIn("judged on newer", c.how)
        # half the evidence (250 steps) is judged; the 100 answers are all in the older half → nothing judged above
        self.assertFalse(c.trusted)
        self.assertEqual(ol.total("logits", "shop.exe"), 500)
        # the same answers, newest: judged on the newer half, coverage over the real total (100 of 250) → trusted
        ol2 = OutcomeLog(d / "o2.jsonl")
        for i in range(150):
            ol2.add_abstain("logits", "shop.exe", 1, "llm")
        for i in range(100):
            ol2.add("logits", "shop.exe", 1, 0.95, True, False, "llm")
        for i in range(250):
            ol2.add("logits", "shop.exe", 1, 0.95, True, False, "llm")
        cs2 = CalibrationStore(d / "c2.json")
        c2 = DecideLayer([_Stub("logits", inline=False)], 0.85, cs2, ol2, store=store).refit("shop.exe")["logits"]
        self.assertTrue(c2.trusted, c2)
        self.assertAlmostEqual(c2.coverage, 1.0)

    def test_live_check_runs_on_outcomes_since_fit(self):
        d = _tmp()
        cs = CalibrationStore(d / "c.json")
        c = calibrate([(0.95, True)] * 100 + [(0.3, False)] * 5, 0.85, how="live outcomes (105)")
        c.fitted_at = time.time() - 1
        cs.put("logits", "shop.exe", c)
        ol = OutcomeLog(d / "o.jsonl")
        ol.add("logits", "shop.exe", 1, 0.95, False, True, "decide", rejected=True)
        ol.add("logits", "shop.exe", 1, 0.96, False, True, "decide", rejected=True)
        out = DecideLayer([_Stub("logits", inline=False)], 0.85, cs, ol).refit("shop.exe")
        self.assertFalse(out["logits"].trusted)
        self.assertTrue(out["logits"].revoked)


# --- 7. revoked head stays revoked ---------------------------------------------------------------------------------
class TestRevocationSticks(unittest.TestCase):
    def test_retrain_does_not_clear_revocation_until_live_evidence(self):
        prev = calibrate([(0.95, True)] * 80 + [(0.3, False)] * 5, 0.85)
        prev = live_check(prev, [(0.95, False), (0.95, False)])
        self.assertTrue(prev.revoked)
        new = calibrate([(0.95, True)] * 80 + [(0.3, False)] * 5, 0.85)
        self.assertFalse(C.carry_revocation(new, prev, []).trusted)
        new = calibrate([(0.95, True)] * 80 + [(0.3, False)] * 5, 0.85)
        self.assertFalse(C.carry_revocation(new, prev, [(0.95, True)] * 9).trusted)
        new = calibrate([(0.95, True)] * 80 + [(0.3, False)] * 5, 0.85)
        lifted = C.carry_revocation(new, prev, [(0.95, True)] * C.REVOKE_CLEAR)
        self.assertTrue(lifted.trusted)
        self.assertEqual(lifted.revoked, "")

    def test_lifted_by_live_outcomes_in_refit_and_not_re_revoked(self):
        d = _tmp()
        cs = CalibrationStore(d / "c.json")
        ol = OutcomeLog(d / "o.jsonl")
        c = calibrate([(0.97, True)] * 80 + [(0.3, False)] * 5, 0.85, how="held-out episodes (9)")
        c.fitted_at = time.time() - 10
        cs.put("head", "shop.exe", c)
        store = mock.Mock()
        store.episodes.return_value = [{"id": 1, "success": 1}]
        layer = DecideLayer([_Stub()], 0.85, cs, ol, store=store)
        for _ in range(2):
            ol.add("head", "shop.exe", 1, 0.97, False, True, "decide", rejected=True)
        self.assertFalse(layer.refit("shop.exe")["head"].trusted)
        time.sleep(0.15)
        with mock.patch.object(C.time, "time", return_value=time.time() + 5):
            for _ in range(C.REVOKE_CLEAR):
                ol.add("head", "shop.exe", 1, 0.97, True, False, "llm")
            self.assertTrue(layer.refit("shop.exe")["head"].trusted)
        self.assertTrue(layer.refit("shop.exe")["head"].trusted)      # the old mistakes don't revoke it again

    def test_train_and_calibrate_carries_revocation(self):
        d = _tmp()
        cs = CalibrationStore(d / "c.json")
        old = live_check(calibrate([(0.95, True)] * 80 + [(0.3, False)] * 5, 0.85, how="held-out episodes (5)"),
                         [(0.95, False)] * 2)
        cs.put("head", "shop.exe", old)
        h = H.DecisionHead()
        store = mock.Mock()
        store.episodes.return_value = []
        with mock.patch.object(H, "train_head", return_value=h), \
                mock.patch.object(H, "loeo_pairs", return_value=([(0.95, True)] * 80 + [(0.3, False)] * 5,
                                                                  {"episodes": 9, "steps": 85})):
            c, _s, _h = H.train_and_calibrate(store, "shop.exe", cal_store=cs, save=False)
        self.assertTrue(c.earned)
        self.assertFalse(c.trusted)
        self.assertTrue(c.revoked)


# --- 8. held-out labels only from verified steps ------------------------------------------------------------------
class TestHeldOutVerified(unittest.TestCase):
    def test_failed_steps_are_not_labels(self):
        from mickey.memory.store import Transition
        obs = _obs(["Orders", "New Order"])
        els = [e.to_dict() for e in obs.elements]

        def tr(step, ok):
            return Transition(step, 1, step, "shop.exe", "Shop", np.zeros(3), np.zeros(3), np.zeros(3),
                              {"type": "click", "target": "e2"}, None, els, "", "", ok=ok)
        store = mock.Mock()
        store.history.return_value = []
        store.episodes.return_value = [{"id": 1, "task": "new order", "success": 1, "source": "agent"}]
        store.episode.return_value = [tr(0, True), tr(1, False), tr(2, False)]
        h = H.DecisionHead()
        h.tasks = ["new order"]
        with mock.patch.object(H, "train_head", return_value=h):
            _pairs, stats = H.loeo_pairs(store, "shop.exe")
        self.assertEqual(stats["steps"], 1)


# --- 9. OOD memory ------------------------------------------------------------------------------------------------
class TestOODBounded(unittest.TestCase):
    def test_chunked_threshold_matches_dense(self):
        rng = np.random.default_rng(0)
        Z = rng.normal(size=(300, 6)).astype(np.float32)
        d = ((Z[:, None, :] - Z[None, :, :]) ** 2).sum(-1)
        np.fill_diagonal(d, np.inf)
        dense = float(np.percentile(np.sqrt(d.min(1)), 95)) * 1.25 + 1e-6
        self.assertAlmostEqual(WorldModel._ood(Z), dense, places=4)

    def test_latents_capped(self):
        rng = np.random.default_rng(1)
        n = OOD_MAX_LATENTS + 300
        S = rng.normal(size=(n, 10)).astype(np.float32)
        A = np.eye(2, dtype=np.float32)[rng.integers(0, 2, n)]
        m = WorldModel(10, 2, latent=4, hidden=8)
        m.train(S, A, S, epochs=1)
        self.assertEqual(m.train_latents.shape[0], OOD_MAX_LATENTS)


# --- 10. train/serve skew -----------------------------------------------------------------------------------------
class TestServeTruncation(unittest.TestCase):
    def test_runtime_sees_same_elements_as_storage(self):
        obs = _obs([f"Item {i}" for i in range(MAX_ELEMENTS + 40)])
        self.assertEqual(len(H.serve_obs(obs).elements), MAX_ELEMENTS)
        hd = H.HeadDecider()
        h = H.DecisionHead()
        h.tasks = ["open item"]
        hd.set_head("shop.exe", h)
        d = hd.decide("open item", obs)
        self.assertTrue(all(o.element is None or int(o.element.id[1:]) <= MAX_ELEMENTS for o in d.options))
        self.assertEqual(d.extra["model"], h.digest())


# --- 11. ordinals -------------------------------------------------------------------------------------------------
class TestOrdinalScorer(unittest.TestCase):
    def setUp(self):
        from mickey.grounding import scorer
        self.scorer = scorer
        e = lambda i, role, name, r: Element(f"e{i}", role, name, Rect(*r))  # noqa: E731
        self.o = Observation(window=WindowInfo(1, "App", "app.exe", Rect(0, 0, 800, 600)), cursor=(0, 0), elements=[
            e(1, "button", "Save", (10, 500, 90, 530)), e(2, "button", "Save As...", (100, 500, 200, 530)),
            e(3, "button", "Cancel", (700, 500, 790, 530)), e(4, "listitem", "Row A", (10, 50, 400, 70)),
            e(5, "listitem", "Row B", (10, 72, 400, 92)), e(6, "listitem", "Row C", (10, 94, 400, 114))])

    def test_weak_ordinal_is_not_local(self):
        for q in ("open the third one", "click the second zebra"):
            self.assertNotEqual(self.scorer.score(q, self.o).decision, "local", q)

    def test_clear_ordinal_still_local(self):
        r = self.scorer.score("open the third row", self.o)
        self.assertEqual((r.decision, r.best.name), ("local", "Row C"))


# --- 12. save races -----------------------------------------------------------------------------------------------
class TestSaveRaces(unittest.TestCase):
    def test_concurrent_head_and_world_saves(self):
        d = _tmp()
        heads = []
        for i in range(4):
            h = H.DecisionHead()
            h.w[i] = 1.0
            heads.append(h)
        m = _tiny_model(0)
        errs = []

        def save_h(h):
            try:
                for _ in range(5):
                    h.save(d / "h.npz")
            except Exception as e:  # noqa: BLE001
                errs.append(e)

        def save_m():
            try:
                for _ in range(5):
                    m.save(d / "w.npz")
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=save_h, args=(h,)) for h in heads] + [threading.Thread(target=save_m)
                                                                             for _ in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errs, [])
        H.DecisionHead.load(d / "h.npz")
        self.assertEqual(WorldModel.load(d / "w.npz").digest(), m.digest())
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["h.npz", "w.npz"])      # no temp files left

    def test_per_app_train_lock(self):
        self.assertIs(H.train_lock("a"), H.train_lock("a"))
        self.assertIsNot(H.train_lock("a"), H.train_lock("b"))


# --- 13. head cache and forget ------------------------------------------------------------------------------------
class TestHeadCacheAndForget(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"MICKEY_HOME": self.home})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_corrupt_file_not_reloaded_and_missing_file_drops_head(self):
        p = H.head_path("x.exe")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"garbage")
        hd = H.HeadDecider()
        with mock.patch.object(H.DecisionHead, "load", wraps=H.DecisionHead.load) as ld:
            self.assertIsNone(hd.head("x.exe"))
            self.assertIsNone(hd.head("x.exe"))
            self.assertEqual(ld.call_count, 1)
        h = H.DecisionHead()
        h.w[1] = 1.0
        h.save(p)
        os.utime(p, (time.time() + 5, time.time() + 5))
        self.assertIsNotNone(hd.head("x.exe"))
        p.unlink()
        self.assertIsNone(hd.head("x.exe"))                 # the file is gone: the cached head goes too

    def test_forget_drops_heads_calibration_and_outcomes(self):
        d = _tmp()
        cs = CalibrationStore(d / "c.json")
        cs.put("head", "shop.exe", calibrate([], 0.85))
        cs.put("logits", "shop.exe", calibrate([], 0.85))
        cs.put("head", "other.exe", calibrate([], 0.85))
        ol = OutcomeLog(d / "o.jsonl")
        ol.add("head", "shop.exe", 1, 0.9, True, False)
        ol.add("head", "other.exe", 1, 0.9, True, False)
        st = _Stub()
        layer = DecideLayer([st], 0.85, cs, ol)
        layer.forget("shop.exe")
        self.assertEqual(st.forgot, ["shop.exe"])
        self.assertEqual(sorted(CalibrationStore(d / "c.json").all()), ["head|other.exe"])
        self.assertEqual(ol.pairs("head", "shop.exe"), [])
        self.assertEqual(len(ol.pairs("head", "other.exe")), 1)
        cs.put("head", "shop.exe", calibrate([], 0.85))
        self.assertEqual(C.forget_app("shop.exe", d / "c.json", d / "o.jsonl"), 1)

    def test_head_decider_forget(self):
        hd = H.HeadDecider()
        hd.set_head("a", H.DecisionHead())
        hd.forget("a")
        self.assertIsNone(hd.head("a"))


# --- 14. calibration file parsing ---------------------------------------------------------------------------------
class TestCalibrationFileTolerant(unittest.TestCase):
    def test_bad_entry_and_unknown_keys_dont_wipe_the_rest(self):
        p = _tmp() / "c.json"
        p.write_text(json.dumps({
            "head|a": {"a": 1.0, "b": 0.0, "n": 30, "trusted": True, "future_field": 7},
            "head|b": {"a": "not a number", "n": [1, 2]},
            "head|c": "garbage",
        }), encoding="utf-8")
        cs = CalibrationStore(p)
        self.assertTrue(cs.get("head", "a").trusted)
        self.assertIn("head|a", cs.all())
        self.assertNotIn("head|c", cs.all())
        cs.put("logits", "a", calibrate([], 0.85))
        self.assertTrue(CalibrationStore(p).get("head", "a").trusted)


if __name__ == "__main__":
    unittest.main()
