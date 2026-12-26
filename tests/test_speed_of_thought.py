"""Speed of thought: the first step is worked out while the plan is on screen, and every profile watches the window
instead of sleeping after an action. Fake desktop only."""

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp(prefix="mickey-test-"))

from mickey.agent.audit import Audit  # noqa: E402
from mickey.agent.killswitch import KillSwitch  # noqa: E402
from mickey.agent.loop import Agent, Task  # noqa: E402
from mickey.agent.planner import Planner  # noqa: E402
from mickey.agent.safety import Gate  # noqa: E402
from mickey.core.config import SpeedConfig  # noqa: E402
from mickey.core.scripted_llm import ScriptedLLM  # noqa: E402
from mickey.memory.store import Store  # noqa: E402
from mickey.perception.observer import Observer  # noqa: E402
from mickey.platform.fake import FakePlatform  # noqa: E402

MODEL_S = 0.4          # how long each pretend model call takes
READ_S = 0.6           # how long the pretend user reads the plan


class SlowLLM(ScriptedLLM):
    """The scripted model, but every call takes MODEL_S, like a real one (only slower calls show the head start)."""

    def __init__(self, rules):
        super().__init__(rules)
        self.step_calls = 0

    def chat(self, messages, **kw):
        time.sleep(MODEL_S)
        sys_msg = messages[0]["content"] if isinstance(messages[0]["content"], str) else ""
        if "break a user's computer task" not in sys_msg:
            self.step_calls += 1
        return super().chat(messages, **kw)


RULES = [(r"invoice", r"Main Menu", {"type": "click", "name": "Invoices", "reason": "Open the invoices"}),
         (r"invoice", r"- Invoices$", {"type": "click", "name": "INV-1001.*", "reason": "Open the first one"}),
         (r"invoice", r"INV-1001", {"type": "done", "text": "The first invoice is open."})]
TASK = "show me the first invoice please"


def make(emit_extra=None, llm=None):
    p = FakePlatform()
    p.focus_app = "acmeerp.exe"
    data = Path(tempfile.mkdtemp())
    store = Store(data / "memory.sqlite3")
    llm = llm or SlowLLM(RULES)
    log: list = []
    holder: dict = {}

    def emit(k, d):
        log.append((time.monotonic(), k, d))
        if emit_extra is not None:
            emit_extra(holder["ag"], k, d)
    ag = Agent(p, Observer(p), Planner(llm), store, Gate(), KillSwitch(p), Audit(data / "audit"), emit=emit)
    holder["ag"] = ag
    ag.motion_ms = lambda d: 0
    ag.settle_s = 0.0
    ag.habit_enabled = ag.reflex_enabled = False
    return ag, p, store, llm, log


def approve_after_reading(ag, k, d):
    if k == "plan":
        time.sleep(READ_S)
        ag._approved_at = time.monotonic()
        ag.respond(True, d["prompt"])
    elif k == "confirm":                     # step 2 wasn't named in the plan: the user says yes
        ag.respond(True, d["prompt"])


class FirstStepDuringPreview(unittest.TestCase):
    def test_first_step_is_ready_when_the_plan_is_approved(self):
        ag, p, store, llm, log = make(approve_after_reading)
        r = ag.run(Task(TASK))
        store.close()
        self.assertTrue(r["ok"], r)
        self.assertEqual(ag.spec_stats["started"], 1)
        self.assertEqual(ag.spec_stats["used"], 1)
        first_step = next(t for t, k, d in log if k == "step")
        # the model call for step 1 ran while the user read the plan: no model wait after the approval
        self.assertLess(first_step - ag._approved_at, MODEL_S * 0.5)
        self.assertEqual(llm.step_calls, 3)     # step 1 (worked out early), step 2 and the "done": none made twice

    def test_without_it_the_user_waits_for_the_model(self):
        ag, p, store, llm, log = make(approve_after_reading)
        ag.speculate = False
        r = ag.run(Task(TASK))
        store.close()
        self.assertTrue(r["ok"], r)
        self.assertEqual(ag.spec_stats["started"], 0)
        first_step = next(t for t, k, d in log if k == "step")
        self.assertGreaterEqual(first_step - ag._approved_at, MODEL_S * 0.9)

    def test_nothing_is_done_when_the_plan_is_declined(self):
        def decline(ag, k, d):
            if k in ("plan", "confirm"):
                ag.respond(None, d["prompt"])
        ag, p, store, llm, log = make(decline)
        r = ag.run(Task(TASK))
        store.close()
        self.assertFalse(r["ok"])
        self.assertIsNone(ag._spec)
        self.assertEqual(p.events, [])            # the step worked out early never ran
        self.assertFalse(any(k == "step" for _, k, _ in log))

    def test_not_started_where_memory_usually_answers(self):
        ag, p, store, llm, log = make(approve_after_reading)
        ag._any_learned = lambda app: True
        ag.run(Task(TASK))
        store.close()
        self.assertEqual(ag.spec_stats["started"], 0)


class FirstStepIsOnlyUsedForWhatItWasMadeFor(unittest.TestCase):
    def setUp(self):
        self.ag, self.p, self.store, _, _ = make()
        self.obs = object()

    def tearDown(self):
        self.store.close()

    def spec(self, **kw):
        ev = threading.Event()
        ev.set()
        s = {"obs": self.obs, "task": TASK, "notes": 0, "box": {"v": ("action", [])}, "done": ev}
        s.update(kw)
        self.ag._spec = s
        return s

    def take(self, obs=None, history=(), text=TASK):
        return self.ag._take_first_step(Task(text), obs or self.obs, list(history))

    def test_used_once_for_the_same_screen_and_request(self):
        self.spec()
        self.assertEqual(self.take(), ("action", []))
        self.assertIsNone(self.take())                         # gone after one use

    def test_dropped_for_another_screen_read(self):
        self.spec()
        self.assertIsNone(self.take(obs=object()))
        self.assertEqual(self.ag.spec_stats["dropped"], 1)

    def test_dropped_once_anything_was_done(self):
        self.spec()
        self.assertIsNone(self.take(history=[{"desc": "x", "ok": True}]))

    def test_dropped_when_the_request_changed(self):
        self.spec()
        self.assertIsNone(self.take(text=TASK + "\n(User clarified: the second one)"))

    def test_dropped_when_the_user_spoke_meanwhile(self):
        self.spec()
        self.ag._notes.append("not that one")
        self.assertIsNone(self.take())

    def test_a_failed_call_falls_back_to_a_fresh_one(self):
        self.spec(box={"e": RuntimeError("network")})
        self.assertIsNone(self.take())
        self.assertEqual(self.ag.spec_stats["failed"], 1)


class WatchTheWindowInEveryProfile(unittest.TestCase):
    def test_default_profile_watches_but_keeps_the_pointer_motion(self):
        ag, p, store, _, _ = make()
        ag.apply_speed(SpeedConfig())
        store.close()
        self.assertTrue(ag.adaptive_settle)
        self.assertEqual(ag.reuse_after_s, 0.5)
        self.assertEqual(ag.settle_s, 0.25)                    # nothing changed: the same wait as before
        self.assertGreaterEqual(ag.motion_ms(500), 120)        # the pointer still glides (lean turns that off)

    def test_it_can_still_be_turned_off(self):
        ag, p, store, _, _ = make()
        ag.apply_speed(SpeedConfig(adaptive=False))
        store.close()
        self.assertFalse(ag.adaptive_settle)
        self.assertEqual(ag.reuse_after_s, 0.0)

    def test_a_window_that_never_holds_still_gets_a_short_wait(self):
        from PIL import Image
        ag, p, store, _, log = make(approve_after_reading, llm=ScriptedLLM(RULES))
        ag.apply_speed(SpeedConfig())
        ag.settle_max_s, ag.restless_max_s = 0.4, 0.05
        n = {"i": 0}

        def flicker(win):                                      # like a playing video: every frame differs
            n["i"] += 1
            return Image.new("RGB", (40, 30), (n["i"] % 256, 0, 0))
        ag.observer.grab = flicker
        r = ag.run(Task(TASK))
        store.close()
        self.assertTrue(r["ok"], r)
        self.assertTrue(ag._restless)                          # the first step found the window restless
        settles = [s["ms"].get("settle", 0) for s in ag.step_log]
        self.assertGreaterEqual(settles[0], 350)               # it waited the full allowance once ...
        self.assertTrue(all(ms < 300 for ms in settles[1:]))   # ... and only briefly after that


if __name__ == "__main__":
    unittest.main()
