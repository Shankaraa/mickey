"""Cross-platform audit (issue #26): Windows defaults must not leak into Linux/macOS runtime."""

import os
import sys
from unittest import TestCase, mock, skipUnless

from mickey.agent import planner
from mickey.core.types import Observation, WindowInfo, Rect


class _CaptureLLM:
    def __init__(self, reply: dict):
        self.reply = reply
        self.seen: list[list[dict]] = []

    @property
    def available(self) -> bool:
        return True

    def chat_json(self, msgs, max_tokens=0):
        self.seen.append(msgs)
        return dict(self.reply)


def _obs() -> Observation:
    win = WindowInfo(handle=1, title="App", app="app", rect=Rect(0, 0, 800, 600))
    return Observation(window=win, elements=[], cursor=(0, 0))


class TestPlannerPlatformContext(TestCase):
    def test_platform_name_and_context_per_os(self):
        with mock.patch.object(planner.sys, "platform", "win32"):
            self.assertEqual(planner.platform_name(), "Windows")
            self.assertIn("Windows", planner.platform_context())

        with mock.patch.object(planner.sys, "platform", "darwin"):
            self.assertEqual(planner.platform_name(), "macOS")
            self.assertIn("macOS", planner.platform_context())

        env = {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}
        with mock.patch.object(planner.sys, "platform", "linux"), mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(planner.platform_name(), "Linux (x11)")
            ctx = planner.platform_context()
            self.assertIn("Linux", ctx)
            self.assertIn("not Windows ones", ctx)
            self.assertIn("Alt+PrtSc", ctx)      # named as something NOT to suggest

        env = {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"}
        with mock.patch.object(planner.sys, "platform", "linux"), mock.patch.dict(os.environ, env, clear=True):
            self.assertIn("Wayland", planner.platform_context())

    def test_system_prompts_tell_model_to_follow_platform(self):
        self.assertIn("PLATFORM", planner.SYSTEM)
        self.assertIn("PLATFORM", planner.PLAN_SYSTEM)
        self.assertIn("OS's shortcuts", planner.SYSTEM)

    def test_preview_prompt_includes_platform(self):
        llm = _CaptureLLM({"steps": ["Take a screenshot"], "summary": "Take a screenshot", "risky": False})
        planner.Planner(llm).preview("take a screenshot", _obs())
        user = llm.seen[-1][-1]["content"]
        self.assertIn("PLATFORM:", user)
        self.assertIn(planner.platform_name(), user)

    def test_next_action_prompt_includes_platform(self):
        llm = _CaptureLLM({"type": "done", "text": "Done."})
        planner.Planner(llm).next_action("take a screenshot", _obs(), [])
        user = llm.seen[-1][-1]["content"]
        self.assertIn("PLATFORM:", user)
        self.assertIn(planner.platform_name(), user)


class TestFontLookup(TestCase):
    def test_font_dirs_are_platform_native(self):
        from mickey.ui import fonts
        with mock.patch.object(fonts.sys, "platform", "linux"):
            dirs = fonts.font_dirs()
            self.assertIn("/usr/share/fonts", dirs)
            self.assertIn("/usr/local/share/fonts", dirs)
            self.assertNotIn(r"C:\Windows\Fonts", dirs)

        with mock.patch.object(fonts.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"WINDIR": r"D:\Win"}, clear=False):
            self.assertEqual(fonts.font_dirs()[0], os.path.join(r"D:\Win", "Fonts"))

        with mock.patch.object(fonts.sys, "platform", "darwin"):
            self.assertIn("/System/Library/Fonts", fonts.font_dirs())

    def test_font_lists_include_linux_families(self):
        from mickey.ui import glass
        for name in ("DejaVuSans.ttf", "LiberationSans-Regular.ttf", "FreeSans.ttf", "Cantarell-Regular.ttf"):
            self.assertIn(name, glass._FONT_TITLE)
            self.assertIn(name, glass._FONT_SUB)

    @skipUnless(sys.platform.startswith("linux"), "linux font directories")
    def test_index_finds_fonts_in_subdirectories(self):
        from mickey.ui import fonts
        fonts._index.cache_clear()
        if os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
            self.assertTrue(fonts.find("DejaVuSans.ttf", "").endswith("DejaVuSans.ttf"))

    def test_lockbox_still_renders_with_the_font_fallback(self):
        from mickey.ui.glass import render_lockbox, W, H, MARGIN
        im = render_lockbox(True)
        self.assertEqual(im.size, (W + 2 * MARGIN, H + 2 * MARGIN))

    @skipUnless(sys.platform.startswith("linux"), "linux font directories")
    def test_glassui_uses_a_real_linux_font_not_the_bitmap_default(self):
        from PIL import ImageFont
        from mickey.ui import glassui
        if not os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
            self.skipTest("DejaVu not installed")
        f = glassui._font(22, bold=False)
        self.assertIsInstance(f, ImageFont.FreeTypeFont)
        self.assertTrue(f.path.endswith("DejaVuSans.ttf"))


class TestOverlayAndOtherWindows(TestCase):
    def test_common_linux_families_are_in_the_fallback_stack(self):
        from mickey.ui.overlay import FONT_FALLBACKS
        for family in ("Ubuntu", "Noto Sans", "DejaVu Sans", "Liberation Sans"):
            self.assertIn(family, FONT_FALLBACKS)

    def test_welcome_font_stack_and_file_are_cross_platform(self):
        from mickey.ui import welcome
        for family in ("Ubuntu", "Noto Sans", "DejaVu Sans", "Liberation Sans"):
            self.assertIn(family, welcome.FONT)
        with mock.patch.object(welcome.sys, "platform", "linux"):
            self.assertNotIn("C:\\Windows", str(welcome.FONT))
        if sys.platform.startswith("linux") and os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
            self.assertTrue((welcome._font_file() or "").endswith(".ttf"))

    def test_brandtype_family_is_not_windows_only_on_linux(self):
        from mickey.ui import brandtype
        with mock.patch.object(brandtype.sys, "platform", "linux"):
            self.assertNotEqual(brandtype.family(), "Segoe UI")


class TestVoiceExample(TestCase):
    def test_voice_example_matches_the_os(self):
        from mickey import cli
        with mock.patch.object(cli.sys, "platform", "win32"):
            self.assertIn("Notepad", cli.voice_example())
        with mock.patch.object(cli.sys, "platform", "darwin"):
            self.assertIn("TextEdit", cli.voice_example())
        with mock.patch.object(cli.sys, "platform", "linux"):
            text = cli.voice_example()
            self.assertTrue(text)
            self.assertNotIn("Notepad", text)
