"""More than one action per model call: extra actions are only used while they still fit the screen, and each
goes through the normal gate and check."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp(prefix="mickey-test-"))

from mickey.agent.audit import Audit  # noqa: E402
from mickey.agent.killswitch import KillSwitch  # noqa: E402
from mickey.agent.loop import Agent, Task  # noqa: E402
from mickey.agent.planner import Planner, act_tool, parse_followups  # noqa: E402
from mickey.core.llm import LLMClient, ToolsUnsupported  # noqa: E402
from mickey.core.types import Element, Observation, Rect, WindowInfo  # noqa: E402
from mickey.memory.store import Store  # noqa: E402
from mickey.perception.observer import Observer  # noqa: E402
from mickey.platform.fake import FakeApp, FakePlatform, Screen, Widget  # noqa: E402


class Canned(LLMClient):
    """Answers with a fixed list of replies, looking elements up by name in the screen it is shown."""

    def __init__(self, replies):
        super().__init__("scripted://", "m", "x")
        self.replies, self.calls = list(replies), 0

    @property
    def available(self):
        return True

    def chat_tools(self, *a, **kw):
        raise ToolsUnsupported("json only")

    def chat(self, messages, **kw):
        self.calls += 1
        rows = {n: i for i, _r, n in __import__("re").findall(r'^(e\d+) (\w+) "([^"]*)"', messages[-1]["content"], flags=__import__("re").M)}
        r = json.loads(json.dumps(self.replies.pop(0)))

        def fix(d):
            if "name" in d:
                d["target"] = rows[d.pop("name")]
            return d
        fix(r)
        r["then"] = [fix(x) for x in r.get("then", [])]
        if not r["then"]:
            r.pop("then")
        return json.dumps(r)


def boxes():
    W = Widget
    return FakeApp("forms.exe", {"main": Screen("main", "Forms - Options", [
        W("checkbox", "Alpha", (10, 40, 110, 60), toggles=True),
        W("checkbox", "Bravo", (10, 80, 110, 100), toggles=True),
        W("checkbox", "Charlie", (10, 120, 110, 140), toggles=True),
    ])}, "main", rect=(0, 0, 400, 300))


def run(replies, multi):
    p = FakePlatform(apps=[boxes()])
    llm = Canned(replies)
    pl = Planner(llm)
    pl.multi = multi
    d = Path(tempfile.mkdtemp())
    ag = Agent(p, Observer(p), pl, Store(d / "m.sqlite3"), __import__("mickey.agent.safety", fromlist=["Gate"]).Gate(),
               KillSwitch(p), Audit(d / "audit"), emit=lambda k, v: None)
    ag.motion_ms = lambda dd: 0
    ag.settle_s = 0.0
    res = ag.run(Task(text="tick alpha, bravo and charlie", auto_approve=True))
    return ag, llm, p, res


THREE = [{"type": "click", "name": "Alpha", "then": [{"type": "click", "name": "Bravo"},
                                                     {"type": "click", "name": "Charlie"}]},
         {"type": "done", "text": "ticked"}]
ONE_BY_ONE = [{"type": "click", "name": "Alpha"}, {"type": "click", "name": "Bravo"},
              {"type": "click", "name": "Charlie"}, {"type": "done", "text": "ticked"}]


class TestMultiAction(unittest.TestCase):
    def test_off_by_default_the_extra_actions_are_ignored(self):
        ag, llm, p, _ = run([THREE[0], {"type": "click", "name": "Bravo"},
                             {"type": "click", "name": "Charlie"}, {"type": "done"}], multi=False)
        self.assertEqual(ag.queue_stats["used"], 0)
        self.assertGreaterEqual(llm.calls, 4)

    def test_three_actions_from_one_call(self):
        ag, llm, p, res = run(THREE, multi=True)
        self.assertEqual(ag.queue_stats["used"], 2)
        self.assertEqual(llm.calls, 2)                    # one for the three clicks, one to say done
        self.assertTrue(res["ok"])

    def test_same_result_as_one_at_a_time(self):
        _, llm1, _, r1 = run(ONE_BY_ONE, multi=False)
        _, llm2, _, r2 = run(THREE, multi=True)
        self.assertEqual(r1["ok"], r2["ok"])
        self.assertLess(llm2.calls, llm1.calls)

    def test_schema_only_carries_then_when_on(self):
        self.assertNotIn("then", act_tool(False)["function"]["parameters"]["properties"])
        self.assertIn("then", act_tool(True)["function"]["parameters"]["properties"])

    def _obs(self):
        els = [Element(id=f"e{i}", role="button", name=n, rect=Rect(0, 20 * i, 50, 20 * i + 15))
               for i, n in enumerate(["Alpha", "Bravo", "Charlie"])]
        return Observation(window=WindowInfo(handle=1, title="t", app="a.exe", rect=Rect(0, 0, 400, 300)),
                           elements=els, cursor=(0, 0))

    def test_parse_keeps_valid_and_stops_at_the_first_bad_one(self):
        o = self._obs()
        out = parse_followups({"then": [{"type": "click", "target": "e1"}, {"type": "click", "target": "e99"},
                                        {"type": "click", "target": "e2"}]}, o)
        self.assertEqual([a.target for a, _ in out], ["e1"])
        self.assertEqual(out[0][1], ("button", "Bravo"))

    def test_kinds_that_must_be_decided_fresh_are_refused(self):
        o = self._obs()
        for bad in ({"type": "done"}, {"type": "ask", "text": "?"}, {"type": "drag", "target": "e0", "to_target": "e1"},
                    {"type": "program", "program": {"steps": []}}, {"type": "type", "text": "x"}):
            self.assertEqual(parse_followups({"then": [bad]}, o), [], bad)

    def test_at_most_three(self):
        o = self._obs()
        out = parse_followups({"then": [{"type": "click", "target": "e0"}] * 6}, o)
        self.assertEqual(len(out), 3)

    def test_queue_dropped_when_the_screen_no_longer_matches(self):
        p = FakePlatform(apps=[boxes()])
        d = Path(tempfile.mkdtemp())
        ag = Agent(p, Observer(p), Planner(Canned([])), Store(d / "m.sqlite3"),
                   __import__("mickey.agent.safety", fromlist=["Gate"]).Gate(), KillSwitch(p), Audit(d / "a"),
                   emit=lambda k, v: None)
        o = self._obs()
        a, sig = parse_followups({"then": [{"type": "click", "target": "e1"}]}, o)[0]
        ok_hist = [{"desc": "x", "ok": True}]
        ag._queued = [(a, sig)]
        self.assertIsNotNone(ag._queued_proposal(o, ok_hist))
        renamed = self._obs()
        renamed.elements[1].name = "Delete everything"
        ag._queued = [(a, sig)]
        self.assertIsNone(ag._queued_proposal(renamed, ok_hist))
        self.assertEqual(ag._queued, [])
        ag._queued = [(a, sig)]
        self.assertIsNone(ag._queued_proposal(o, [{"desc": "x", "ok": False}]))     # a failed step drops the rest


if __name__ == "__main__":
    unittest.main()
