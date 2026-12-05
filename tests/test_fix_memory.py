"""Review fixes in mickey/memory: locking, replay refusal, recordings, risky keys, caches, import/export hygiene."""

import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from mickey.core.types import Action, Element, Observation, Rect, WindowInfo
from mickey.memory import appmap as M
from mickey.memory import cards as C
from mickey.memory.baseline import MemoryPolicy
from mickey.memory.replay import Recorder, ReplayPolicy
from mickey.memory.store import Store
from mickey.world.features import action_vector, state_vector


def el(name, role="button", i="e1", x=0, y=0, **kw):
    return Element(id=i, role=role, name=name, rect=Rect(x, y, x + 50, y + 20), **kw)


MAIN = [el("Invoices", i="m1"), el("Customers", i="m2", x=60), el("Exit", i="m3", x=120)]
INV = [el("New Invoice", i="n1"), el("Back", i="n2", x=60), el("INV-1001", "listitem", i="n3", x=120)]
OTHER = [el("Settings", i="s1"), el("Printer", "edit", i="s2", x=60), el("Fonts", i="s3", x=120),
         el("Colours", "checkbox", i="s4", x=180)]


def obs_of(title, els, app="app", fp=""):
    return Observation(WindowInfo("w", title, app, Rect(0, 0, 800, 600)), list(els), (0, 0), fingerprint=fp)


class StoreCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._td.name) / "s.sqlite3")

    def tearDown(self):
        try:
            self.store.close()
        finally:
            self._td.cleanup()

    def add_step(self, ep, step, obs, action, locator=None, after=None, app="app"):
        after = after or obs
        self.store.add(ep, step, app, obs.window.title, state_vector(obs), state_vector(after),
                       action_vector(Action.from_dict(action), obs), action, locator,
                       [e.to_dict() for e in obs.elements], obs.fingerprint, after.fingerprint, True,
                       [e.to_dict() for e in after.elements], after.window.title)


# 1 ------------------------------------------------------------------------------------------------------------
class TestNoDeadlock(StoreCase):
    def test_loading_an_app_while_a_queued_learn_step_waits_does_not_deadlock(self):
        book = C.CardBook(self.store)
        gate = threading.Event()
        self.store.defer(lambda: gate.wait(5))
        self.store.defer(lambda: book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, INV, "Invoices", True, 1))
        done = threading.Event()

        def reader():
            book.cards("other-app")          # flushes; before the fix it did so holding CardBook._lock
            done.set()
        t = threading.Thread(target=reader, daemon=True)
        t.start()
        time.sleep(0.2)
        gate.set()
        t.join(5)
        self.assertFalse(t.is_alive(), "CardBook._app deadlocked with the store writer")
        self.assertTrue(done.is_set())
        self.store.flush()
        self.assertIsNotNone(book.lookup("app", MAIN[0], "Main"))

    def test_import_does_not_deadlock_either(self):
        src = C.CardBook()
        for _ in range(4):
            src.learn_step("app2", "click", MAIN[0], "", "Main", MAIN, INV, "Invoices", True, 1)
        data = src.export("app2")
        book = C.CardBook(self.store)
        gate = threading.Event()
        self.store.defer(lambda: gate.wait(5))
        self.store.defer(lambda: book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, INV, "Invoices", True, 1))
        res = []
        t = threading.Thread(target=lambda: res.append(book.import_(data)), daemon=True)
        t.start()
        time.sleep(0.2)
        gate.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(res, [2])


# 2 ------------------------------------------------------------------------------------------------------------
class TestReplayRefuses(StoreCase):
    def record(self, steps, app="app"):
        ep = self.store.begin_episode(app, "open invoices", "demo", name="inv")
        for i, (obs, action, loc) in enumerate(steps):
            self.add_step(ep, i, obs, action, loc, app=app)
        self.store.end_episode(ep, True)
        return ep

    def test_a_different_screen_gets_no_proposal(self):
        from mickey.perception.ids import make_locator
        o = obs_of("Main Menu", MAIN)
        loc = make_locator(MAIN[0], MAIN, o.window.rect).to_dict()
        ep = self.record([(o, {"type": "click", "target": "m1"}, loc)])
        r = ReplayPolicy(self.store, ep)
        self.assertIsNotNone(r.propose(o))
        # the Invoices button is also on a very different screen: never replay there
        other = obs_of("Printer settings", OTHER + [el("Invoices", i="zz", x=300, y=300)])
        self.assertIsNone(ReplayPolicy(self.store, ep).propose(other))

    def test_another_app_gets_no_proposal(self):
        from mickey.perception.ids import make_locator
        o = obs_of("Main Menu", MAIN)
        loc = make_locator(MAIN[0], MAIN, o.window.rect).to_dict()
        ep = self.record([(o, {"type": "click", "target": "m1"}, loc)])
        self.assertIsNone(ReplayPolicy(self.store, ep).propose(obs_of("Main Menu", MAIN, app="otherapp")))

    def test_point_clicks_need_the_same_screen_fingerprint(self):
        o = obs_of("Main Menu", MAIN, fp="aaaa")
        ep = self.record([(o, {"type": "click", "point": [10, 10]}, None)])
        self.assertIsNotNone(ReplayPolicy(self.store, ep).propose(o))
        self.assertIsNone(ReplayPolicy(self.store, ep).propose(obs_of("Main Menu", MAIN, fp="bbbb")))

    def test_untargeted_keys_without_fingerprints_need_a_near_identical_screen(self):
        o = obs_of("Main Menu", MAIN)
        ep = self.record([(o, {"type": "key", "text": "ctrl+s"}, None)])
        self.assertIsNotNone(ReplayPolicy(self.store, ep).propose(o))
        similar = obs_of("Main Menu", MAIN[:2] + [el("Quit", i="m9", x=120)])
        r = ReplayPolicy(self.store, ep)
        s = state_vector(similar)
        sim = float(np.dot(r.steps[0].state, s) / (np.linalg.norm(r.steps[0].state) * np.linalg.norm(s)))
        if sim < ReplayPolicy.BLIND_SIM:
            self.assertIsNone(r.propose(similar))


# 3 ------------------------------------------------------------------------------------------------------------
class FakeP:
    def __init__(self, win):
        self.win = win

    def foreground_window(self):
        return self.win

    def start_input_monitor(self, cb):
        return True

    def stop_input_monitor(self, cb):
        pass


class FakeObs:
    def __init__(self, screens):
        self.screens = list(screens)

    def observe(self, win, force=False):
        return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]


class TestRecordings(StoreCase):
    def recorder(self, screens):
        win = screens[0].window
        r = Recorder(FakeP(win), FakeObs(screens), self.store)
        r._settle_s = 0
        return r

    def test_discarded_and_empty_recordings_are_never_replayed(self):
        r = self.recorder([obs_of("Main Menu", MAIN), obs_of("Invoices", INV)])
        r.start("inv", "open invoices")
        r.record_action(Action(type="click", target="m1"), obs_of("Main Menu", MAIN))
        good = r.stop(keep=True)
        self.assertEqual(self.store.recording("inv"), good)
        r2 = self.recorder([obs_of("Main Menu", MAIN), obs_of("Invoices", INV)])
        r2.start("inv", "open invoices")
        r2.record_action(Action(type="click", target="m1"), obs_of("Main Menu", MAIN))
        r2.stop(keep=False)
        r3 = self.recorder([obs_of("Main Menu", MAIN)])
        r3.start("inv", "open invoices")
        r3.stop(keep=True)                      # no steps
        self.assertEqual(self.store.recording("inv"), good)
        self.assertEqual([e["id"] for e in self.store.episodes(name="inv")], [good])

    def test_recording_filters_by_app_and_failure(self):
        a = self.store.begin_episode("app", "t", "demo", name="x")
        self.add_step(a, 0, obs_of("Main", MAIN), {"type": "click", "target": "m1"})
        self.store.end_episode(a, True)
        b = self.store.begin_episode("other", "t", "demo", name="x")
        self.add_step(b, 0, obs_of("Main", MAIN, app="other"), {"type": "click", "target": "m1"}, app="other")
        self.store.end_episode(b, True)
        self.assertEqual(self.store.recording("x"), b)
        self.assertEqual(self.store.recording("x", app="app"), a)
        self.store.mark(b, False)
        self.assertEqual(self.store.recording("x"), a)
        self.assertIsNone(self.store.recording("nope"))

    # 5
    def test_demonstrations_store_the_after_screen(self):
        r = self.recorder([obs_of("Main Menu", MAIN), obs_of("Invoices", INV)])
        r.start("inv", "open invoices")
        r.record_action(Action(type="click", target="m1"), obs_of("Main Menu", MAIN))
        ep = r.stop(keep=True)
        t = self.store.episode(ep)[0]
        self.assertIsNotNone(t.next_elements)
        self.assertEqual(t.next_title, "Invoices")
        self.assertIn("New Invoice", [d["name"] for d in t.next_elements])


# 4 ------------------------------------------------------------------------------------------------------------
class TestRiskyKeys(unittest.TestCase):
    def test_key_risk(self):
        for k in ("delete", "ctrl+d", "alt+f4", "shift+delete", "ctrl+w"):
            self.assertEqual(C.key_risk(k), "destructive", k)
        self.assertEqual(C.key_risk("enter", MAIN), "safe")
        self.assertEqual(C.key_risk("enter", MAIN + [el("Delete", i="d")]), "destructive")
        self.assertEqual(C.key_risk("enter", [el("Are you sure", "dialog", i="d").to_dict()]), "destructive")
        self.assertEqual(C.key_risk("ctrl+s", MAIN), "safe")

    def test_risky_key_edges_are_never_reliable(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            risky = MAIN + [el("Delete", i="d1", x=300)]
            for _ in range(3):
                ep = store.begin_episode("app", "open invoices")
                for i, (scr, k) in enumerate(((risky, "enter"), (MAIN, "ctrl+w"), (MAIN, "ctrl+o"))):
                    z = np.zeros(4, np.float32)
                    store.add(ep, i, "app", "Main", z, z, z, {"type": "key", "text": k}, None,
                              [e.to_dict() for e in scr], "", "", True, [e.to_dict() for e in INV], "Invoices")
                store.end_episode(ep, True)
            m = M.AppMap.build("app", store.history("app"), store.episodes("app"))
            by = {e.ctrl: e for e in m.edges.values()}
            self.assertEqual(by["key|enter|"].risk, "destructive")
            self.assertFalse(by["key|enter|"].reliable)
            self.assertFalse(by["key|ctrl+w|"].reliable)
            self.assertTrue(by["key|ctrl+o|"].reliable)
            self.assertIsNone(M.materialize_edge(by["key|enter|"], obs_of("Main", risky), "x"))
            store.close()

    def test_risky_key_cards_are_destructive(self):
        book = C.CardBook()
        book.learn_step("app", "key", None, "alt+f4", "Main", MAIN, INV, "x", True, 1)
        self.assertEqual(book.lookup_key("app", "key|alt+f4|", "Main").risk, "destructive")


# 6 ------------------------------------------------------------------------------------------------------------
class TestMemoryCache(StoreCase):
    def test_marking_a_run_refreshes_the_index(self):
        o = obs_of("Main Menu", MAIN)
        from mickey.perception.ids import make_locator
        loc = make_locator(MAIN[0], MAIN, o.window.rect).to_dict()
        ep = self.store.begin_episode("app", "open invoices", "agent")
        self.add_step(ep, 0, o, {"type": "click", "target": "m1"}, loc, after=obs_of("Invoices", INV))
        self.store.end_episode(ep, None)
        mem = MemoryPolicy(self.store)
        self.assertIsNone(mem.propose("open invoices", o))
        self.store.mark(ep, True)                   # same transition count, different training set
        p = mem.propose("open invoices", o)
        self.assertIsNotNone(p)
        self.store.mark(ep, False)
        self.assertIsNone(mem.propose("open invoices", o))
        mem.drop("app")
        self.assertEqual(mem._cache, {})


# 7 ------------------------------------------------------------------------------------------------------------
class TestBaselineConfidence(StoreCase):
    def test_confidence_uses_the_voters_similarity_not_a_rejected_neighbour(self):
        from mickey.perception.ids import make_locator
        o = obs_of("Main Menu", MAIN)
        loc = make_locator(MAIN[0], MAIN, o.window.rect).to_dict()
        # an exact-screen run of an unrelated task (rejected by task similarity) and a less similar matching one
        bad = self.store.begin_episode("app", "print settings report", "demo")
        self.add_step(bad, 0, o, {"type": "click", "target": "m2"}, make_locator(MAIN[1], MAIN, o.window.rect).to_dict())
        self.store.end_episode(bad, True)
        near = obs_of("Main Menu", MAIN + [el("Help", i="m4", x=180)])
        good = self.store.begin_episode("app", "open invoices", "demo")
        self.add_step(good, 0, near, {"type": "click", "target": "m1"}, loc)
        self.store.end_episode(good, True)
        mem = MemoryPolicy(self.store)
        p = mem.propose("open invoices", o)
        self.assertIsNotNone(p)
        s = state_vector(o)
        sv = state_vector(near)
        sim = float(np.dot(s, sv) / (np.linalg.norm(s) * np.linalg.norm(sv)))
        self.assertLess(sim, 0.999)
        self.assertLessEqual(p.confidence, round(sim, 3) + 1e-3)


# 8 ------------------------------------------------------------------------------------------------------------
class TestNumberedEdge(unittest.TestCase):
    def test_single_numbered_candidate_must_match_the_task_numbers(self):
        row = el("INV-1001", "listitem", i="r1")
        e = M.Edge("s", M.ctrl_of(row), "click")
        o = obs_of("Invoices", [row, el("Back", i="b", x=60)])
        self.assertIsNone(M.materialize_edge(e, o, "export invoice 2002"))
        self.assertIsNone(M.materialize_edge(e, o, "export the invoice"))
        self.assertIsNotNone(M.materialize_edge(e, o, "export invoice 1001"))


# 9 ------------------------------------------------------------------------------------------------------------
class TestImportedTrust(unittest.TestCase):
    def data(self, label="Invoices", ctrl=None, risk="safe"):
        b = C.CardBook()
        for _ in range(6):
            b.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 1)
        d = b.export("app")
        for c in d["cards"]:
            c["label"], c["risk"] = label, risk
            if ctrl:
                c["ctrl"] = ctrl
        return d

    def test_needs_trust_n_local_uses(self):
        book = C.CardBook()
        book.import_(self.data())
        for i in range(C.TRUST_N):
            self.assertFalse(book.lookup("app", MAIN[0], "Main Menu").trusted(), i)
            book.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 2)
        c = book.lookup("app", MAIN[0], "Main Menu")
        self.assertEqual(c.local_n, C.TRUST_N)
        self.assertTrue(c.trusted())

    def test_risk_comes_from_the_control_name_too(self):
        book = C.CardBook()
        book.import_(self.data(label="Harmless", ctrl="button|delete all|"))
        self.assertTrue(all(c.risk == "destructive" for c in book.cards("app")))

    def test_old_cards_default_local_n_to_n(self):
        c = C.Card.from_dict({"app": "a", "ctrl": "button|x|", "ctx": "*", "n": 5})
        self.assertEqual(c.local_n, 5)
        self.assertEqual(C.Card.from_dict(c.to_dict()).local_n, 5)


# 10 -----------------------------------------------------------------------------------------------------------
class TestDrop(StoreCase):
    def test_drop_clears_memory_and_skips_queued_writes(self):
        book = C.CardBook(self.store)
        for _ in range(3):
            book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, INV, "Invoices", True, 1)
        self.store.flush()
        gate = threading.Event()
        self.store.defer(lambda: gate.wait(5))
        book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, INV, "Invoices", True, 1)   # queued persist
        book.drop("app")
        gate.set()
        self.store.flush()
        self.store.forget("app")
        self.store.flush()
        self.assertEqual(book.cards("app"), [])
        self.assertEqual(C.CardBook(self.store).cards("app"), [])

    def test_stale_persist_after_forget_is_skipped(self):
        book = C.CardBook(self.store)
        gate = threading.Event()
        self.store.defer(lambda: gate.wait(5))
        book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, INV, "Invoices", True, 1)
        book.drop("app")
        gate.set()
        self.store.flush()
        with self.store._lock:
            n = self.store.db.execute("SELECT COUNT(*) FROM cards WHERE app='app'").fetchone()[0]
        self.assertEqual(n, 0)

    def test_map_policy_drop(self):
        mp = M.MapPolicy(self.store)
        mp.map("app")
        self.assertIn("app", mp._maps)
        mp.drop("app")
        self.assertNotIn("app", mp._maps)


# 11 -----------------------------------------------------------------------------------------------------------
class TestRebuild(StoreCase):
    def test_rebuild_deletes_old_rows(self):
        book = C.CardBook(self.store)
        book.learn_step("app", "click", MAIN[1], "", "Gone", MAIN, INV, "x", True, 1)
        self.store.flush()
        ep = self.store.begin_episode("app", "open invoices")
        self.add_step(ep, 0, obs_of("Main Menu", MAIN), {"type": "click", "target": "m1"},
                      after=obs_of("Invoices", INV))
        book.rebuild("app")
        self.store.flush()
        with self.store._lock:
            rows = self.store.db.execute("SELECT ctrl, ctx FROM cards WHERE app='app'").fetchall()
        self.assertNotIn(("button|customers|", "gone"), rows)
        self.assertIn((C.ctrl_of(MAIN[0]), "main menu"), rows)


# 12 -----------------------------------------------------------------------------------------------------------
class TestDroppedVariants(unittest.TestCase):
    def test_dropped_weight_still_counts_against_confidence(self):
        book = C.CardBook()
        for i in range(10):
            after = [el(f"Screen{chr(65 + i)} Thing{chr(65 + i)}", i=f"x{i}")]
            book.learn_step("app", "click", MAIN[0], "", "Main", MAIN, after, f"T{chr(65 + i)}", True, 1)
        c = book.lookup("app", MAIN[0], "Main")
        self.assertLessEqual(len(c.variants), C.MAX_VARIANTS)
        self.assertGreater(c.other, 0)
        self.assertLess(c.confidence(), 0.35)


# 13 / 14 ------------------------------------------------------------------------------------------------------
class TestWriter(unittest.TestCase):
    def test_one_writer_thread_under_concurrent_defer(self):
        with tempfile.TemporaryDirectory() as td:
            s = Store(Path(td) / "s.sqlite3")
            started = []
            real = threading.Thread.start

            def counting_start(th):
                if th.name == "store-writer":
                    started.append(th)
                    time.sleep(0.01)          # widen the race window the lock must close
                return real(th)
            out = []
            barrier = threading.Barrier(20)

            def go(i):
                barrier.wait()
                s.defer(lambda: out.append(i))
            ths = [threading.Thread(target=go, args=(i,)) for i in range(20)]
            threading.Thread.start = counting_start
            try:
                for t in ths:
                    real(t)
                for t in ths:
                    t.join()
            finally:
                threading.Thread.start = real
            s.flush()
            self.assertEqual(sorted(out), list(range(20)))
            self.assertEqual(len(started), 1)
            s.close()

    def test_close_runs_pending_writes_and_refuses_later_ones(self):
        with tempfile.TemporaryDirectory() as td:
            s = Store(Path(td) / "s.sqlite3")
            out = []
            s.defer(lambda: (time.sleep(0.1), out.append(1)))
            s.close()
            self.assertEqual(out, [1])
            self.assertFalse(s._worker.is_alive())
            with self.assertLogs("mickey.store", level="WARNING"):
                s.defer(lambda: out.append(2))
            time.sleep(0.05)
            self.assertEqual(out, [1])
            s.close()                                   # idempotent


# 15 -----------------------------------------------------------------------------------------------------------
class TestTemplates(unittest.TestCase):
    def test_templates_with_punctuation_match(self):
        sk = M.Skill("export invoice INV-1001 for Globex, Inc.", ["Invoices"], 2, False,
                     ["export invoice INV-1001 for Globex, Inc.", "export invoice INV-2002 for Initech, Inc."])
        self.assertIn("{slot}", sk.template)
        v = sk.slots("export invoice INV-3003 for Acme, Inc.")
        self.assertIsNotNone(v)
        self.assertIn("3003", " ".join(v.values()))
        self.assertIsNone(sk.slots("delete everything"))


# 16 -----------------------------------------------------------------------------------------------------------
class TestUnnamedFields(unittest.TestCase):
    def test_unnamed_fields_get_distinct_keys_without_values(self):
        a = Element(id="f1", role="edit", name="", rect=Rect(100, 10, 300, 30), value="hunter2")
        b = Element(id="f2", role="edit", name="", rect=Rect(100, 50, 300, 70), value="s3cret")
        screen = [el("Username", "text", i="l1", x=10, y=10), el("Password", "text", i="l2", x=10, y=50), a, b]
        ka, kb = C.ctrl_of(a, screen), C.ctrl_of(b, screen)
        self.assertNotEqual(ka, kb)
        self.assertIn("username", ka)
        for k in (ka, kb):
            self.assertNotIn("hunter2", k)
            self.assertNotIn("s3cret", k)
        # no labels around: position among the unnamed fields still tells them apart
        self.assertNotEqual(C.ctrl_of(a, [a, b]), C.ctrl_of(b, [a, b]))
        # the key is stable when the value changes
        a2 = Element(id="f1", role="edit", name="", rect=Rect(100, 10, 300, 30), value="other")
        self.assertEqual(C.ctrl_of(a2, [screen[0], screen[1], a2, b]), ka)


# 17 -----------------------------------------------------------------------------------------------------------
class TestExportSecrets(unittest.TestCase):
    def test_nexts_and_value_keys_with_secrets_are_dropped(self):
        b = C.CardBook()
        for _ in range(4):
            b.learn_step("app", "click", MAIN[0], "", "Main Menu", MAIN, INV, "Invoices", True, 1)
        secret = "sk-abcdefghijklmnopqrstuvwxyz1234567890"
        for c in b.cards("app"):
            c.nexts["button|" + secret + "|"] = 1.0
            c.nexts["edit|acct #### ####|"] = 1.0
        cs = b._app("app")
        cs[("edit|acct #### #### ####|", "*")] = C.Card("app", "edit|acct #### #### ####|", "*", "x", "edit",
                                                          variants=list(b.cards("app")[0].variants), n=5)
        import json
        data = b.export("app")
        txt = json.dumps(data)
        self.assertNotIn("abcdefghij", txt)
        self.assertNotIn("acct", txt)
        self.assertEqual(len(data["cards"]), 2)


if __name__ == "__main__":
    unittest.main()
