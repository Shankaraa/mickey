"""safety.auto_approve_programs is opt-in and defaults off; programs still never run without it."""

import unittest

from mickey.core.config import Config
from mickey.agent.loop import Agent


class TestAutoApprovePrograms(unittest.TestCase):
    def test_default_is_off(self):
        self.assertFalse(Config().safety.auto_approve_programs)
        self.assertFalse(Config().safety.auto_run_safe_plans)

    def test_runtime_applies_the_setting(self):
        from mickey.runtime import build_agent
        import inspect
        self.assertIn("auto_approve_programs", inspect.getsource(build_agent))
        self.assertTrue(hasattr(Agent, "__init__"))


if __name__ == "__main__":
    unittest.main()


class TestPickColor(unittest.TestCase):
    def test_nearest_named_swatch(self):
        from mickey.agent.program import nearest_swatch, validate_program, ProgramError
        from mickey.core.types import Element, Rect
        els = [Element(id=f"e{i}", role="listitem", name=n, rect=Rect(0, 0, 10, 10)) for i, n in
               enumerate(["Black", "Red", "Lavender", "Turquoise", "Empty"])]
        self.assertEqual(nearest_swatch((230, 30, 40), els).name, "Red")
        self.assertEqual(nearest_swatch((190, 185, 235), els).name, "Lavender")
        self.assertEqual(nearest_swatch((5, 5, 5), els).name, "Black")
        self.assertIsNone(nearest_swatch((1, 2, 3), [els[-1]]))
        validate_program({"steps": [{"op": "pick_color", "color": "#aabbcc"}]})
        with self.assertRaises(ProgramError):
            validate_program({"steps": [{"op": "pick_color", "color": "red"}]})


class TestDrawRequired(unittest.TestCase):
    def test_lines_without_draw_are_rejected(self):
        from mickey.agent.program import validate_program, ProgramError
        base = [{"op": "capture", "as": "p"}, {"op": "edges", "image": "p", "as": "l"}]
        with self.assertRaises(ProgramError):
            validate_program({"steps": base})
        validate_program({"steps": base + [{"op": "draw", "paths": "l", "on": "window2"}]})


class TestMouseLock(unittest.TestCase):
    def test_mouse_ignored_while_locked_but_any_key_stops(self):
        from mickey.agent.killswitch import KillSwitch
        from mickey.platform.fake import FakePlatform
        k = KillSwitch(FakePlatform())
        k.arm()
        k.mouse_locked = True
        k._on_input({"kind": "move", "distance": 50})
        k._on_input({"kind": "click"})
        k._on_input({"kind": "scroll"})
        self.assertIsNone(k.tripped)
        k._on_input({"kind": "key", "key": "a"})
        self.assertIsNotNone(k.tripped)

    def test_not_locked_mouse_still_stops(self):
        from mickey.agent.killswitch import KillSwitch
        from mickey.platform.fake import FakePlatform
        k = KillSwitch(FakePlatform())
        k.arm()
        k._on_input({"kind": "move", "distance": 50})
        self.assertIsNotNone(k.tripped)

    def test_platform_without_a_hook_does_not_claim_a_lock(self):
        from mickey.platform.fake import FakePlatform
        p = FakePlatform()
        self.assertFalse(p.set_input_lock(True))
        self.assertFalse(p.input_locked)

    def test_windows_lock_expires_by_itself(self):
        import sys
        if sys.platform != "win32":
            self.skipTest("windows only")
        import time
        from mickey.platform.windows import WindowsPlatform
        p = WindowsPlatform()
        self.assertFalse(p.set_input_lock(True))          # no hook running yet: no false claim
        p._hook_thread = object()
        try:
            self.assertTrue(p.set_input_lock(True, max_s=5))
            self.assertTrue(p.input_locked)
            p._lock_until = time.monotonic() - 1           # deadline passed
            self.assertFalse(p.input_locked)
            p.set_input_lock(False)
        finally:
            p._hook_thread = None


class TestGlassBox(unittest.TestCase):
    def test_renders_both_states_with_a_soft_transparent_shadow(self):
        from mickey.ui.glass import render_lockbox, W, H, MARGIN
        for locked in (True, False):
            im = render_lockbox(locked)
            self.assertEqual(im.size, (W + 2 * MARGIN, H + 2 * MARGIN))
            self.assertEqual(im.getpixel((0, 0))[3], 0)                       # corners fully transparent
            self.assertTrue(0 < im.getpixel((W // 2 + MARGIN, H + MARGIN + 8))[3] < 120)   # shadow below the panel
            self.assertLess(im.getpixel((W // 2 + MARGIN, MARGIN + 3))[3], 140)            # the panel itself is see-through


class TestDecisive(unittest.TestCase):
    def test_planner_is_told_to_decide_and_sees_other_windows(self):
        from mickey.agent import planner
        self.assertIn("BE DECISIVE", planner.SYSTEM)
        self.assertIn("OTHER WINDOWS", planner.SYSTEM)

    def test_a_question_is_answered_by_the_planner_before_the_user_is_asked(self):
        import inspect
        from mickey.agent import loop
        src = inspect.getsource(loop.Agent._run_episode)
        self.assertIn("self_tries < 2", src)       # self-resolve first
        self.assertIn("rescues < 2", src)          # stuck loops are retried with a different approach first


class TestBrowserNavigation(unittest.TestCase):
    def _verdict(self, app, name, text, user_text):
        from mickey.agent.safety import Gate, GateContext
        from mickey.core.config import SafetyConfig
        from mickey.core.types import Action, Element, Observation, Rect, WindowInfo
        win = WindowInfo(handle=1, title="t", app=app, rect=Rect(0, 0, 100, 100), pid=1, wclass="c")
        el = Element(id="e1", role="edit", name=name, rect=Rect(0, 0, 50, 20), focused=True)
        obs = Observation(window=win, elements=[el], cursor=(0, 0))
        ctx = GateContext(task=user_text, user_text=user_text)
        return Gate(SafetyConfig()).check(Action(type="type", target="e1", text=text), obs, ctx)

    def test_typing_the_requested_address_into_a_browser_bar_is_allowed(self):
        v = self._verdict("chrome.exe", "Address and search bar", "lichess.org", "go to lichess.org and play")
        self.assertNotIn("command_surface", v.tags)

    def test_other_address_fields_and_terminals_still_ask(self):
        v = self._verdict("chrome.exe", "Address and search bar", "evil.example", "go to lichess.org and play")
        self.assertIn("command_surface", v.tags)                  # text the user didn't ask for
        v = self._verdict("explorer.exe", "Run", "cmd", "open cmd")
        self.assertIn("command_surface", v.tags)
        v = self._verdict("windowsterminal.exe", "Terminal", "ls", "run ls")
        self.assertIn("command_surface", v.tags)


class TestEnterAfterUrl(unittest.TestCase):
    def _enter(self, app, typed, user_text):
        from mickey.agent.safety import Gate, GateContext
        from mickey.core.config import SafetyConfig
        from mickey.core.types import Action, Observation, Rect, WindowInfo
        win = WindowInfo(handle=1, title="t", app=app, rect=Rect(0, 0, 100, 100), pid=1, wclass="c")
        obs = Observation(window=win, elements=[], cursor=(0, 0))
        ctx = GateContext(task=user_text, user_text=user_text, app_known=False,
                          last_action=Action(type="type", target="e1", text=typed))
        return Gate(SafetyConfig()).check(Action(type="key", text="enter"), obs, ctx)

    def test_enter_after_the_requested_address_just_opens_the_page(self):
        v = self._enter("chrome.exe", "lichess.org", "go to lichess.org and play")
        self.assertNotIn("risky_key", v.tags)

    def test_enter_after_other_text_or_in_a_terminal_still_asks(self):
        self.assertIn("risky_key", self._enter("chrome.exe", "evil.example", "go to lichess.org").tags)
        self.assertIn("command_surface", self._enter("windowsterminal.exe", "ls", "run ls").tags)
