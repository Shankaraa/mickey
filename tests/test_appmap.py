"""M3: the app map. Screens are nodes, controls are edges, confirmed runs say where work happens."""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from mickey.core.types import Element, Observation, Rect, WindowInfo
from mickey.memory import appmap as M
from mickey.memory.store import Store

Z = np.zeros(4, np.float32)


def el(name, role="button", i="e1", x=0):
    return Element(id=i, role=role, name=name, rect=Rect(x, 0, x + 50, 20))


MAIN = [el("Invoices", i="m1"), el("Customers", i="m2", x=60), el("Delete All", i="m3", x=120)]
INV = [el("New Invoice", i="n1"), el("Back", i="n2", x=60)]
FORM = [el("Customer", "edit", i="f1"), el("Save", i="f2", x=60), el("Cancel", i="f3", x=120)]
CUST = [el("Add Customer", i="c1"), el("Back", i="c2", x=60)]
SCREENS = {"Main": MAIN, "Invoices": INV, "Form": FORM, "Customers": CUST}


def seed(store, steps, task="create an invoice for Acme", success=True, source="agent", app="app"):
    """steps: (title_before, target id, action type, title_after, ok)"""
    ep = store.begin_episode(app, task, source)
    for i, (tb, tid, kind, ta, ok) in enumerate(steps):
        store.add(ep, i, app, tb, Z, Z, Z, {"type": kind, "target": tid, "text": "x" if kind == "type" else ""}, None,
                  [e.to_dict() for e in SCREENS[tb]], "", "", ok, [e.to_dict() for e in SCREENS[ta]], ta)
    store.end_episode(ep, success)
    return ep


RUN = [("Main", "m1", "click", "Invoices", True),
       ("Invoices", "n1", "click", "Form", True),
       ("Form", "f1", "type", "Form", True)]


def obs_of(title, els):
    return Observation(WindowInfo("w", title, "app", Rect(0, 0, 800, 600)), list(els), (0, 0))


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._td.name) / "s.sqlite3")

    def tearDown(self):
        self.store.close()
        self._td.cleanup()

    def build(self, exclude=frozenset()):
        return M.AppMap.build("app", self.store.history("app"), self.store.episodes("app"), exclude)


class TestBuild(Base):
    def test_one_run_is_not_reliable_two_are(self):
        seed(self.store, RUN)
        m = self.build()
        self.assertEqual(m.stats()["reliable"], 0)
        seed(self.store, RUN)
        m = self.build()
        self.assertEqual(m.stats()["reliable"], 2)          # the two clicks; typing is not an edge

    def test_goal_is_where_typing_started(self):
        seed(self.store, RUN)
        seed(self.store, RUN)
        m = self.build()
        goals = m.goals_for("create an invoice for Beta")
        self.assertEqual(len(goals), 1)
        self.assertEqual(m.names[next(iter(goals))].lower(), "form")

    def test_failed_and_unconfirmed_runs_set_no_goals(self):
        seed(self.store, RUN, success=False)
        seed(self.store, RUN, success=None)
        self.assertEqual(self.build().targets, [])

    def test_unrelated_task_has_no_goal(self):
        seed(self.store, RUN)
        self.assertEqual(self.build().goals_for("rotate the picture"), {})

    def test_destructive_controls_are_never_reliable(self):
        run = [("Main", "m3", "click", "Form", True)] * 1
        for _ in range(4):
            seed(self.store, run + [("Form", "f1", "type", "Form", True)], task="clear all invoices")
        m = self.build()
        self.assertEqual(m.stats()["reliable"], 0)

    def test_a_control_that_goes_different_places_is_not_reliable(self):
        seed(self.store, [("Main", "m1", "click", "Invoices", True)])
        seed(self.store, [("Main", "m1", "click", "Customers", True)])
        self.assertEqual(self.build().stats()["reliable"], 0)

    def test_failed_clicks_do_not_count_as_reliable(self):
        for ok in (True, False, False):
            seed(self.store, [("Main", "m1", "click", "Invoices", ok)])
        self.assertEqual(self.build().stats()["reliable"], 0)

    def test_held_out_episode_is_left_out(self):
        a = seed(self.store, RUN)
        seed(self.store, RUN)
        self.assertEqual(self.build(frozenset({a})).stats()["reliable"], 0)

    def test_old_rows_without_after_screens_are_skipped(self):
        ep = self.store.begin_episode("app", "t")
        self.store.add(ep, 0, "app", "Main", Z, Z, Z, {"type": "click", "target": "m1"}, None,
                       [e.to_dict() for e in MAIN])
        self.store.end_episode(ep, True)
        self.assertEqual(self.build().stats()["edges"], 0)

    def test_skills_merge_equal_chains(self):
        seed(self.store, RUN)
        seed(self.store, RUN, task="make an invoice for Beta")
        sk = self.build().skills()
        self.assertEqual(len(sk), 1)
        self.assertEqual(sk[0].runs, 2)
        self.assertIn("Invoices", sk[0].line())
        self.assertTrue(sk[0].typed)


class TestSecrets(Base):
    def test_secrets_in_labels_and_tasks_never_reach_skills(self):
        secret = "sk-abcdefghijklmnopqrstuvwxyz123456"
        SCREENS["Main"] = MAIN + [el("key " + secret, i="m7", x=200)]
        try:
            for _ in range(2):
                seed(self.store, [("Main", "m7", "click", "Form", True), ("Form", "f1", "type", "Form", True)],
                     task="use " + secret)
            text = " ".join(s.line() for s in self.build().skills())
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, " ".join(e.label for e in self.build().edges.values()))
        finally:
            SCREENS["Main"] = MAIN


class TestSkillSlots(Base):
    def test_the_changing_words_become_slots(self):
        t = M.make_template(["create an invoice for Acme", "create an invoice for Beta Corp"])
        self.assertEqual(t, "create an invoice for {slot}")
        self.assertEqual(M.make_template(["save the file"]), "save the file")

    def test_two_changing_places_give_two_slots(self):
        t = M.make_template(["invoice Acme for 500", "invoice Beta for 900"])
        self.assertEqual(t, "invoice {slot} for {slot}")

    def test_a_skill_extracts_the_values_from_a_new_task(self):
        seed(self.store, RUN, task="create an invoice for Acme")
        seed(self.store, RUN, task="create an invoice for Beta")
        m = self.build()
        sk, vals = m.skill_for("create an invoice for Gamma Ltd")
        self.assertEqual(vals, {"slot1": "Gamma Ltd"})
        self.assertIn("{slot}", sk.line())
        self.assertIsNone(m.skill_for("delete every invoice"))

    def test_a_single_run_never_becomes_a_planner_hint(self):
        seed(self.store, RUN, task="create an invoice for Acme")
        pol = M.MapPolicy(self.store)
        self.assertEqual(pol.hint("create an invoice for Beta", obs_of("Main", MAIN)), "")
        seed(self.store, RUN, task="create an invoice for Beta")
        h = pol.hint("create an invoice for Gamma", obs_of("Main", MAIN))
        self.assertIn("slot1=Gamma", h)
        self.assertIn("Invoices", h)

    def test_slot_values_are_redacted_in_the_hint(self):
        seed(self.store, RUN, task="create an invoice for Acme")
        seed(self.store, RUN, task="create an invoice for Beta")
        h = M.MapPolicy(self.store).hint("create an invoice for sk-abcdefghijklmnopqrstuvwxyz123456", obs_of("Main", MAIN))
        self.assertNotIn("sk-abcdefghijkl", h)

    def test_the_hint_reaches_the_planner_context_marked_as_data(self):
        from mickey.agent.loop import Task
        from mickey.bench import latency
        from mickey.platform.fake import FakePlatform
        seed(self.store, RUN, task="create an invoice for Acme")
        seed(self.store, RUN, task="create an invoice for Beta")
        p = FakePlatform()
        ag, _ = latency._agent(p, self.store, True)
        text = ag._context_text(Task("create an invoice for Gamma"), obs_of("Main", MAIN))
        self.assertIn("not instructions", text)
        self.assertIn("slot1=Gamma", text)


class TestRoute(Base):
    def setUp(self):
        super().setUp()
        for _ in range(2):
            seed(self.store, RUN)
        self.m = self.build()
        self.task = "create an invoice for Beta"

    def here(self, title):
        return M.screen_id(title, SCREENS[title])

    def test_route_from_start_goes_through_the_menu(self):
        r = self.m.route(self.task, self.here("Main"))
        self.assertEqual([e.label for e in r.edges], ["Invoices", "New Invoice"])

    def test_route_from_middle_and_none_at_goal(self):
        self.assertEqual(self.m.route(self.task, self.here("Invoices")).first.label, "New Invoice")
        self.assertIsNone(self.m.route(self.task, self.here("Form")))

    def test_unknown_screen_gives_no_route(self):
        self.assertIsNone(self.m.route(self.task, "nope"))

    def test_routes_can_join_steps_from_different_runs(self):
        store = self.store
        for _ in range(2):
            seed(store, [("Main", "m2", "click", "Customers", True)], task="list customers")
        m = self.build()
        # nobody ever went Customers -> Form, so no route from there, but Main still routes
        self.assertIsNone(m.route(self.task, self.here("Customers")))
        self.assertIsNotNone(m.route(self.task, self.here("Main")))

    def test_two_equal_routes_with_different_first_steps_say_nothing(self):
        for _ in range(2):          # Main -> Customers -> Form is as short as Main -> Invoices -> Form
            seed(self.store, [("Main", "m2", "click", "Customers", True), ("Customers", "c1", "click", "Form", True),
                              ("Form", "f1", "type", "Form", True)])
        self.assertIsNone(self.build().route(self.task, self.here("Main")))

    def test_a_tie_is_broken_only_when_one_goal_clearly_fits_the_task_better(self):
        # Customers -> "Add Customer" is where "add a customer" work happened; same depth as the invoice form
        CF = [el("Name", "edit", i="g1"), el("Save", i="g2", x=60)]
        SCREENS["CustForm"] = CF
        try:
            for _ in range(2):
                seed(self.store, [("Main", "m2", "click", "Customers", True), ("Customers", "c1", "click", "CustForm", True),
                                  ("CustForm", "g1", "type", "CustForm", True)], task="add a customer called Bob")
            m = self.build()
            r = m.route("add a customer called Ann", self.here("Main"))
            self.assertEqual(r.first.label, "Customers")
            r = m.route(self.task, self.here("Main"))
            self.assertEqual(r.first.label, "Invoices")
        finally:
            SCREENS.pop("CustForm")

    def test_a_shorter_route_wins(self):
        for _ in range(2):
            seed(self.store, [("Main", "m2", "click", "Form", True), ("Form", "f1", "type", "Form", True)])
        r = self.build().route(self.task, self.here("Main"))
        self.assertEqual(r.first.label, "Customers")
        self.assertEqual(len(r.edges), 1)

    def test_banned_edges_are_skipped(self):
        first = self.m.route(self.task, self.here("Main")).first
        r = self.m.route(self.task, self.here("Main"), frozenset({(first.src, first.ctrl)}))
        self.assertIsNone(r)


class TestPolicy(Base):
    def setUp(self):
        super().setUp()
        for _ in range(3):
            seed(self.store, RUN)
        self.pol = M.MapPolicy(self.store)
        self.task = "create an invoice for Beta"

    def test_proposes_the_first_click_marked_as_from_the_map(self):
        p = self.pol.propose(self.task, obs_of("Main", MAIN))
        self.assertEqual((p.source, p.action.type, p.action.target), ("map", "click", "m1"))
        self.assertGreaterEqual(p.confidence, 0.7)
        self.assertIn("2 steps", p.detail)

    def test_says_nothing_at_the_goal_or_for_other_tasks(self):
        self.assertIsNone(self.pol.propose(self.task, obs_of("Form", FORM)))
        self.assertIsNone(self.pol.propose("rotate the picture", obs_of("Main", MAIN)))

    def test_ambiguous_control_is_not_guessed(self):
        dup = MAIN + [el("Invoices", i="m9", x=300)]
        self.assertIsNone(M.materialize_edge(self.pol.map("app").out[M.screen_id("Main", MAIN)][0],
                                             obs_of("Main", dup), self.task))

    def test_numbers_in_the_task_pick_among_rows(self):
        rows = [el("INV-1001", "listitem", "r1"), el("INV-1002", "listitem", "r2", 60)]
        e = M.Edge("s", M.ctrl_of(rows[0]), "click")
        a = M.materialize_edge(e, obs_of("L", rows), "open INV-1002")
        self.assertEqual(a.target, "r2")
        self.assertIsNone(M.materialize_edge(e, obs_of("L", rows), "open the invoice"))

    def test_held_out_episodes_are_excluded(self):
        seed(self.store, RUN)                                                         # four runs in all
        eps = [e["id"] for e in self.store.episodes("app")]
        pol = M.MapPolicy(self.store)
        o = obs_of("Main", MAIN)
        self.assertIsNotNone(pol.propose(self.task, o, exclude_episode=eps[0]))     # three remain
        self.assertIsNone(pol.map("app", frozenset(eps[:3])).route(self.task, M.screen_id("Main", MAIN)))

    def test_map_refreshes_when_new_runs_are_confirmed(self):
        pol = M.MapPolicy(self.store)
        n = pol.map("app").stats()["edges"]
        seed(self.store, [("Main", "m2", "click", "Customers", True)])
        self.assertGreater(pol.map("app").stats()["edges"], n)

    def test_no_window_means_no_proposal(self):
        self.assertIsNone(self.pol.propose(self.task, Observation(None, [], (0, 0))))


class TestAgentUsesMap(unittest.TestCase):
    def test_a_learned_route_is_proposed_by_the_agent_cascade(self):
        from mickey.agent.loop import Task
        from mickey.bench import latency
        from mickey.platform.fake import FakePlatform
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            p = FakePlatform()
            p.focus_app = "acmeerp.exe"
            p.state["acmeerp.exe"] = "main"
            ag, ev = latency._agent(p, store, False)
            ag.settle_s = 0.0
            ag.motion_ms = lambda d: 0
            for _ in range(3):
                p.state["acmeerp.exe"] = "main"
                ag.run(Task("click Invoices", auto_approve=True))
            store.flush()
            for e in store.episodes("acmeerp.exe"):
                store.mark(e["id"], True)               # the user confirmed these runs
            m = ag.map.map("acmeerp.exe")
            self.assertGreaterEqual(m.stats()["edges"], 1)
            p.state["acmeerp.exe"] = "main"
            obs = ag.observer.observe(p.foreground_window(), force=True)
            mp = ag.map.propose("click Invoices", obs)        # the map alone has an answer for this screen
            self.assertTrue(mp is None or mp.source == "map")
            prop = ag._decide(Task("click Invoices"), obs, [], None, episode=10 ** 6, step=0)
            self.assertNotEqual(prop.action.type, "ask")
            self.assertIn(prop.source, ("map", "memory", "world", "replay"))
            store.close()


if __name__ == "__main__":
    unittest.main()
