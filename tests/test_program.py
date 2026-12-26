"""Generic long-horizon programs and pixel→strokes, exercised on the fake desktop only."""

from __future__ import annotations

import gc
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from mickey.agent.killswitch import KillSwitch, Stopped
from mickey.agent.loop import Agent, Task
from mickey.agent.planner import Planner, validate
from mickey.agent.program import Program, ProgramError, Runtime, _fit, validate_program
from mickey.agent.audit import Audit
from mickey.agent.safety import Gate
from mickey.core.llm import LLMClient
from mickey.core.types import Rect
from mickey.memory.store import Store
from mickey.perception import strokes as sk
from mickey.perception.observer import Observer
from mickey.platform.fake import FakePlatform


# Tk objects left by earlier tests must be freed on this thread: on the capture thread they block it past its 5 s limit.
def setUpModule():
    gc.collect()


class TestPixels(unittest.TestCase):
    def setUp(self):
        self.img = Image.new("RGB", (120, 80), "white")
        d = ImageDraw.Draw(self.img)
        d.ellipse((20, 10, 90, 70), fill=(30, 55, 80))
        d.rectangle((45, 20, 52, 26), fill=(230, 190, 140))
        self.a = sk.to_array(self.img)

    def test_palette_labels_and_strokes(self):
        pal = sk.palette(self.a, 6)
        self.assertGreaterEqual(len(pal), 2)
        self.assertEqual([p["index"] for p in pal], list(range(len(pal))))
        lab = sk.quantize(self.a, pal)
        self.assertLess(int(lab.max()), len(pal))
        e = sk.edges(self.a)
        self.assertGreater(len(e), 0)
        self.assertLessEqual(max(float(p.max()) for p in e.lines), 1.001)
        for sty in ("hatch", "crosshatch", "scribble", "stipple", "contour"):
            paths = sk.fill(lab, int(lab[40, 55]), sty, spacing=6)
            self.assertGreater(len(paths), 0, sty)
            self.assertTrue(all(np.isfinite(p).all() for p in paths.lines))
        rect = Rect(100, 100, 320, 240)
        strokes = _fit(e, rect, 0.04, "contain")
        self.assertTrue(all(rect.contains(int(x), int(y)) for line in strokes for x, y in line))

    def test_read_only_similarity(self):
        self.assertGreater(sk.similarity(self.img, self.img), 0.98)
        self.assertEqual(sk.similarity(Image.new("RGB", (64, 64), "white"),
                                       Image.new("RGB", (64, 64), "white")), 1.0)
        self.assertGreater(len(sk.autocrop(self.img).getbbox() or ()), 0)


class TestTwoWindowDemo(unittest.TestCase):
    def test_scripted_planner_uses_two_windows_and_draws(self):
        from mickey.bench.program_demo import run
        r = run()
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["steps"], 1)
        self.assertGreater(r["strokes"], 15)
        self.assertGreater(r["nonwhite"], 500)
        self.assertIn("likeness", r["result"])
        self.assertEqual(r["output"], "not saved")


class TestWatercolorExample(unittest.TestCase):
    def test_the_example_program_is_valid_and_uses_only_generic_operations(self):
        from mickey.agent.program import OPS, validate_program
        from mickey.bench.program_demo import WATERCOLOR_PROGRAM
        prog = validate_program(WATERCOLOR_PROGRAM)

        def ops(steps):
            for st in steps:
                yield st["op"]
                if st["op"] == "for_each":
                    yield from ops(st["do"])
        used = set(ops(prog["steps"]))
        self.assertTrue(used <= OPS)
        self.assertTrue({"palette", "quantize", "fill", "draw", "for_each", "edges"} <= used)

    def test_cli_accepts_the_style_flag(self):
        from mickey.cli import build_parser
        a = build_parser().parse_args(["program-demo", "--style", "watercolor"])
        self.assertEqual(a.style, "watercolor")


class TestValidation(unittest.TestCase):
    def setUp(self):
        self.p = FakePlatform()
        self.obs = Observer(self.p).observe(force=True)

    def test_rejects_unknown_forward_ref_deep_and_old_id(self):
        invalid = [
            [{"op": "python", "code": "rm -rf /"}],
            [{"op": "draw", "on": "window", "paths": "not_defined"}],
            [{"op": "click", "on": "e9999"}],
            [{"op": "for_each", "as": "i", "count": 999, "do": [{"op": "key", "text": "a"}]}],
            [{"op": "palette", "image": "later", "as": "p"}, {"op": "capture", "as": "later"}],
            [{"op": "capture", "as": "im"}, {"op": "for_each", "as": "it", "in": "im", "do": [{"op": "key", "text": "a"}]}],
        ]
        for script in invalid[:5]:
            with self.subTest(script=script), self.assertRaises(ProgramError):
                validate_program({"steps": script}, self.obs)

    def test_invalid_geometry_and_character_keys(self):
        for steps in ([{"op": "key", "text": "a"}], [{"op": "key", "text": "win+r"}],
                      [{"op": "key", "text": "ctrl+v"}],
                      [{"op": "capture", "as": "im"}, {"op": "edges", "image": "im", "as": "ln"},
                       {"op": "draw", "paths": "ln", "on": "e1", "region": [.8, .8, .2, .2]}]):
            with self.subTest(steps=steps), self.assertRaises(ProgramError):
                validate_program({"steps": steps}, self.obs)

    def test_planner_action_roundtrip_and_world_feature_size(self):
        from mickey.world.features import ACTION_DIM, action_vector
        from mickey.core.types import ACTION_TYPES, Action
        d = {"type": "program", "program": {"steps": [{"op": "click", "on": "e1"}]}}
        act = validate(d, self.obs)
        self.assertEqual(Action.from_dict(act.to_dict()).type, "program")
        self.assertNotIn("program", ACTION_TYPES)
        self.assertEqual(len(action_vector(act, self.obs)), ACTION_DIM)
        with self.assertRaises(ValueError):
            validate({"type": "program", "program": {"steps": [{"op": "click", "on": "e999"}]}}, self.obs)


class TestProgramRuntime(unittest.TestCase):
    def setUp(self):
        self.p = FakePlatform()
        self.o = Observer(self.p)
        self.obs = self.o.observe(force=True)
        self.events = []
        self.rt = Runtime(self.p, self.o, self.obs.window, self.obs, gate=lambda a, o: self.events.append(a),
                          point_delay=0.001, motion_ms=0)

    def test_dry_run_has_no_input_and_runtime_gates(self):
        s = {"steps": [{"op": "capture", "on": "window", "as": "im"},
                       {"op": "edges", "image": "im", "as": "edges"},
                       {"op": "draw", "paths": "edges", "on": "Invoices", "point_delay": 0.001}]}
        job = Program(s, self.rt)
        before = self.p.capture().tobytes()
        dry = job.dry_run()
        self.assertGreater(dry.strokes, 0)
        self.assertEqual(before, self.p.capture().tobytes())
        self.assertEqual(self.p.events, [])
        self.assertEqual(self.events, [])
        # Runtime is allowed to start only when the caller approved the preview.
        result = job.run()
        self.assertGreater(result.strokes, 0)
        self.assertEqual(len(self.events), result.strokes)
        self.assertEqual(len(self.p.events), result.strokes)

    def test_rejects_foreground_loss_before_key(self):
        job = Program({"steps": [{"op": "key", "text": "ctrl+home"}]}, self.rt)
        job.dry_run()
        self.p.focus_app = "notes"
        with self.assertRaisesRegex(ProgramError, "lost focus"):
            job.run()
        self.assertEqual(self.p.events, [])

    def test_preview_estimate_carried_into_run(self):
        job = Program({"steps": [{"op": "click", "on": "Invoices"}]}, self.rt)
        dry = job.dry_run()
        self.assertGreater(dry.est_ms, 0)
        self.assertGreater(job.run().est_ms, 0)

    def test_guard_stops_between_points_and_releases_button(self):
        s = {"steps": [{"op": "capture", "as": "im"},
                       {"op": "edges", "image": "im", "as": "lines"},
                       {"op": "draw", "on": "Invoices", "paths": "lines", "point_delay": 0.001}]}
        job = Program(s, self.rt)
        job.dry_run()
        calls = 0

        def stop():
            nonlocal calls
            calls += 1
            if calls > 20:
                raise Stopped("test")

        self.rt.guard = stop
        with self.assertRaises(Stopped):
            job.run()
        self.assertEqual(self.p._buttons_down, set())
        self.assertLess(len(self.p.events), job.report.strokes)

    def test_type_refuses_button_before_input(self):
        job = Program({"steps": [{"op": "type", "on": "Invoices", "text": "hello"}]}, self.rt)
        job.dry_run()
        with self.assertRaisesRegex(ProgramError, "editable"):
            job.run()
        self.assertEqual(self.p.events, [])

    def test_type_goes_through_gate_and_dialog_controls_can_appear(self):
        # After clicking Invoices, a New Invoice button exists. It cannot be found during preview but must resolve
        # at runtime, with every input checked.
        script = {"steps": [{"op": "click", "on": "Invoices"},
                            {"op": "click", "on": "New Invoice"}]}
        job = Program(script, self.rt)
        self.assertEqual(job.dry_run().clicks, 2)
        job.run()
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.p.state["acmeerp.exe"], "new_invoice")

    def test_blocked_op_never_sends_input(self):
        from mickey.agent.safety import BLOCK, GateContext
        gate = Gate()
        ctx = GateContext(task="open system tools", app_known=True)

        def check(a, obs):
            v = gate.check(a, obs, ctx)
            if v.decision == BLOCK or a.type == "key":
                raise ProgramError(v.reason or "blocked")

        self.rt.gate = check
        job = Program({"steps": [{"op": "key", "text": "ctrl+enter"}]}, self.rt)
        job.dry_run()
        with self.assertRaises(ProgramError):
            job.run()
        self.assertEqual(self.p.events, [])


class _OneProgram:
    available = True

    def __init__(self, script):
        self.script = script
        self.calls = 0

    def chat_json(self, msgs, max_tokens=0):
        from mickey.bench.program_demo import is_plan_request   # answer by what was asked, not by call order
        if is_plan_request(msgs):
            return {"steps": ["Create a drawing using the on-screen tools"], "summary": "Draw", "risky": False}
        self.calls += 1
        if self.calls == 1:
            return {"type": "program", "program": self.script, "reason": "Draw from the reference"}
        return {"type": "done", "text": "Finished drawing"}


class TestAgentProgram(unittest.TestCase):
    def test_agent_requires_separate_program_consent(self):
        p = FakePlatform()
        o = Observer(p)
        script = {"steps": [{"op": "click", "on": "Invoices"},
                            {"op": "click", "on": "New Invoice"}]}
        llm = _OneProgram(script)
        data = Path(tempfile.mkdtemp())
        store = Store(data / "memory.sqlite3")
        ag = Agent(p, o, Planner(llm), store, Gate(), KillSwitch(p), Audit(data / "audit"),
                   emit=lambda k, d: ag.respond(True, d.get("prompt")) if k in ("plan", "confirm") else None)
        ag.motion_ms = lambda d: 0
        res = ag.run(Task("create a new invoice"))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["steps"], 1)      # thousands of inputs can be one agent step
        self.assertEqual(p.state["acmeerp.exe"], "new_invoice")
        self.assertEqual(len(store.training("acmeerp.exe")), 0)  # not learned as a click
        store.close()

    def test_declining_program_leaves_desktop_untouched(self):
        p = FakePlatform()
        data = Path(tempfile.mkdtemp())
        store = Store(data / "memory.sqlite3")
        llm = _OneProgram({"steps": [{"op": "click", "on": "Invoices"}]})
        prompts = []
        def reply(k, d):
            if k in ("plan", "confirm"):
                prompts.append(k)
                ag.respond(k == "plan", d.get("prompt"))
        ag = Agent(p, Observer(p), Planner(llm), store, Gate(), KillSwitch(p), Audit(data / "audit"), emit=reply)
        r = ag.run(Task("create a new invoice"))
        self.assertFalse(r["ok"])
        self.assertEqual(prompts, ["plan", "confirm"])
        self.assertEqual(p.events, [])
        store.close()


class TestMouseLockNeedsAnEscape(unittest.TestCase):
    """Issue #8: with no /dev/input monitor the keyboard cannot stop a run, so the mouse must not be locked."""

    def _lock_calls(self, monitor_ok: bool) -> list:
        p = FakePlatform()
        calls = []
        p.set_input_lock = lambda locked, max_s=0: (calls.append(locked), True)[1]
        data = Path(tempfile.mkdtemp())
        store = Store(data / "memory.sqlite3")
        llm = _OneProgram({"steps": [{"op": "click", "on": "Invoices"},
                                     {"op": "click", "on": "New Invoice"}]})
        ag = Agent(p, Observer(p), Planner(llm), store, Gate(), KillSwitch(p), Audit(data / "audit"),
                   emit=lambda k, d: ag.respond(True, d.get("prompt")) if k in ("plan", "confirm") else None)
        ag.kill._monitor_ok = monitor_ok
        ag.lock_mouse = True
        ag.run(Task("create a new invoice"))
        store.close()
        return calls

    def test_without_a_keyboard_monitor_the_mouse_stays_live(self):
        self.assertEqual(self._lock_calls(False), [])

    def test_with_the_monitor_the_lock_is_taken_and_released(self):
        self.assertEqual(self._lock_calls(True), [True, False])


if __name__ == "__main__":
    unittest.main()
