"""macOS adapter tests. The framework-dependent tests run only on macOS; the rest run everywhere.

Nothing here asks for TCC permissions, captures the screen, or moves the mouse. Those are in the manual
checklist in docs/MACOS.md, because a CI runner cannot grant Screen Recording/Accessibility.
"""

import ctypes
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp(prefix="mickey-test-"))

from mickey.agent.killswitch import KillSwitch  # noqa: E402
from mickey.core.types import Rect, WindowInfo  # noqa: E402
from mickey.platform.base import Capabilities, PlatformError, parse_combo  # noqa: E402
from mickey.platform.macos import MacOSPlatform, _raw_mode, fit_to_rect, union_rects  # noqa: E402

DARWIN = sys.platform == "darwin"


class TestPureHelpers(unittest.TestCase):
    def test_module_imports_without_loading_frameworks(self):
        from mickey.platform import macos
        self.assertEqual(macos.MacOSPlatform.name, "macos")

    def test_union_rects(self):
        self.assertEqual(union_rects([Rect(0, 0, 100, 100), Rect(-50, 20, 20, 200)]),
                         Rect(-50, 0, 100, 200))
        self.assertEqual(union_rects([]), Rect(0, 0, 1920, 1080))

    def test_fit_to_rect(self):
        from PIL import Image
        img = Image.new("RGB", (200, 100), (1, 2, 3))
        self.assertEqual(fit_to_rect(img, Rect(0, 0, 100, 50)).size, (100, 50))
        self.assertIs(fit_to_rect(img, Rect(0, 0, 200, 100)), img)

    def test_raw_mode_common_layouts(self):
        self.assertEqual(_raw_mode(2, 0x2002), ("RGBA", "BGRA", 0))
        self.assertEqual(_raw_mode(2, 0x4002), ("RGBA", "ARGB", 0))
        self.assertEqual(_raw_mode(1, 0x2001), ("RGBA", "ABGR", 0))
        self.assertEqual(_raw_mode(4, 0x2004), ("RGBA", "BGRA", 0))
        self.assertEqual(_raw_mode(3, 0x2003), ("RGBA", "ABGR", 0))
        self.assertEqual(_raw_mode(2, 0x0002, bpp=24), ("RGB", "RGB", 0))
        with self.assertRaises(PlatformError):
            _raw_mode(5, 0x2005)

    def test_macos_key_aliases(self):
        self.assertEqual(parse_combo("cmd+shift+s"), ["shift", "super", "s"])
        self.assertEqual(parse_combo("command+option+return"), ["alt", "super", "enter"])
        self.assertEqual(parse_combo("opt+space"), ["alt", "space"])

    def test_killswitch_uses_cursor_drift_on_macos(self):
        class P:
            name = "macos"

            def capabilities(self):
                return Capabilities(cursor_shape=False, screenshot=True, input=True)

        k = KillSwitch(P())
        self.assertTrue(k.cursor_reliable)



@unittest.skipUnless(DARWIN, "macOS framework tests")
class TestMacOSPlatform(unittest.TestCase):
    def platform(self):
        p = MacOSPlatform()
        self.addCleanup(p.shutdown)
        return p

    def test_get_platform_dispatch(self):
        from unittest import mock
        from mickey.platform import get_platform
        with mock.patch.dict(os.environ, {"MICKEY_PLATFORM": "macos"}):
            p = get_platform("macos")
        try:
            self.assertEqual(p.name, "macos")
        finally:
            p.shutdown()

    def test_capabilities_from_permission_flags(self):
        p = self.platform()
        p._screen_access = lambda: True
        p._post_access = lambda: False
        p._ax_trusted = lambda: False
        c = p.capabilities()
        self.assertTrue(c.screenshot)
        self.assertFalse(c.input)
        self.assertFalse(c.a11y)
        self.assertFalse(c.a11y_actions)
        self.assertFalse(c.input_monitor)
        self.assertFalse(c.global_hotkey)
        self.assertTrue(any("Accessibility is off" in n for n in c.notes))

    def test_window_at_picks_the_topmost_window(self):
        p = self.platform()
        top = WindowInfo("top", "Top", "top", Rect(0, 0, 100, 100), pid=1)
        under = WindowInfo("under", "Under", "under", Rect(50, 50, 200, 200), pid=2)
        p._windows = lambda: [top, under]
        self.assertIs(p.window_at(10, 10), top)
        self.assertIs(p.window_at(150, 150), under)
        self.assertIsNone(p.window_at(500, 500))

    def test_foreground_is_the_first_window(self):
        p = self.platform()
        a = WindowInfo("a", "A", "a", Rect(0, 0, 100, 100), pid=1)
        b = WindowInfo("b", "B", "b", Rect(0, 0, 100, 100), pid=2)
        p._windows = lambda: [a, b]
        self.assertIs(p.foreground_window(), a)
        p._windows = lambda: []
        self.assertIsNone(p.foreground_window())

    def test_capture_masks_mickeys_own_windows(self):
        from PIL import Image
        p = self.platform()
        p._screen_access = lambda: True
        p._capture_image = lambda rect: Image.new("RGB", (rect.width, rect.height), (0, 0, 0))
        p.set_own_rects([Rect(10, 10, 20, 20)])
        img = p.capture(Rect(0, 0, 100, 100))
        self.assertEqual(img.size, (100, 100))
        self.assertEqual(img.getpixel((0, 0)), (0, 0, 0))
        self.assertEqual(img.getpixel((15, 15)), (127, 127, 127))

    def test_keycodes(self):
        p = self.platform()
        self.assertEqual(p._keycode("s"), 1)
        self.assertEqual(p._keycode("space"), 49)
        self.assertEqual(p._keycode("enter"), 36)
        self.assertEqual(p._keycode("F12"), 111)
        with self.assertRaises(PlatformError):
            p._keycode("not-a-key")

    def test_excluded_windows_are_not_targets(self):
        p = self.platform()
        p.exclude_window(42)
        self.assertIn(42, p.excluded_windows)

    def test_macos_native_config_path(self):
        from unittest import mock
        from mickey.core.config import config_path
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MICKEY_CONFIG", None)
            self.assertEqual(config_path(),
                             Path.home() / "Library" / "Application Support" / "mickey" / "config.json")

    def test_grab_focus_uses_native_overlay_focus(self):
        from types import SimpleNamespace
        from mickey.ui.overlay import Overlay
        calls = []

        class P:
            def focus_overlay(self, win):
                calls.append(win)
                return True

            def activate(self):
                raise AssertionError("activate should not be used when focus_overlay exists")

        win = SimpleNamespace(focus_force=lambda: None, title=lambda: "mickey-overlay-1")
        entry = SimpleNamespace(focus_set=lambda: None)
        shim = SimpleNamespace(p=P(), bar=win, entry=entry)
        Overlay._grab_focus(shim)
        self.assertEqual(calls, [win])

    def test_passive_overlay_click_restores_focus_unless_a_prompt_is_visible(self):
        from types import SimpleNamespace
        from mickey.ui.overlay import Overlay
        calls = []
        p = SimpleNamespace(restore_focus=lambda: calls.append(1) or True)

        def win(visible):
            return SimpleNamespace(winfo_viewable=lambda: visible)

        shim = SimpleNamespace(p=p, bar=win(False), card=win(False), plan=win(False))
        Overlay._restore_passive_focus(shim)
        self.assertEqual(calls, [1])
        shim.card = win(True)
        Overlay._restore_passive_focus(shim)
        self.assertEqual(calls, [1])

    def test_macos_overlay_windows_are_managed(self):
        try:
            import tkinter as tk
            from mickey.ui.overlay import _make_overlay
            root = tk.Tk()
        except Exception as e:  # noqa: BLE001 -- Tk/display unavailable on this runner
            self.skipTest(f"Tk unavailable: {e}")
        root.withdraw()
        w = _make_overlay(root)
        try:
            self.assertFalse(w.overrideredirect())
            self.assertTrue(w.title().startswith("mickey-overlay-"))
        finally:
            w.destroy()
            root.destroy()

    def test_borderless_window_joins_fullscreen_spaces(self):
        try:
            import tkinter as tk
            from mickey.ui.overlay import _make_overlay
            root = tk.Tk()
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"Tk unavailable: {e}")
        root.withdraw()
        w = _make_overlay(root)
        tk.Label(w, text="toast").pack()
        w.update_idletasks()
        try:
            p = self.platform()
            self.assertTrue(p.borderless(w))
            w.deiconify()
            root.update()
            self.assertTrue(p.overlay_shown(w))
            p._init_objc()
            found = p._find_own_window(w.title())
            self.assertIsNotNone(found)
            behavior = int(ctypes.cast(p._objc_msg, ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p,
                                                                     ctypes.c_void_p))(found,
                                                                                       p._sel("collectionBehavior")))
            expected = (1 << 0) | (1 << 3) | (1 << 8) | (1 << 18)
            self.assertEqual(behavior & expected, expected)
            level = int(ctypes.cast(p._objc_msg, ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                                                  ctypes.c_void_p))(found, p._sel("level")))
            self.assertGreaterEqual(level, 25)
        finally:
            w.destroy()
            root.destroy()

    def test_activation_guard_uses_accessory_policy(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"Tk unavailable: {e}")
        try:
            p = self.platform()
            self.assertTrue(p.guard_tk_activation())
            p._init_objc()
            nsapp = p._send0(p._objc.objc_getClass(b"NSApplication"), "sharedApplication")
            policy = int(ctypes.cast(p._objc_msg, ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                                                   ctypes.c_void_p))(nsapp,
                                                                                     p._sel("activationPolicy")))
            self.assertEqual(policy, 1)
        finally:
            root.destroy()

    def test_input_raises_without_accessibility(self):
        p = self.platform()
        p._post_access = lambda: False
        with self.assertRaises(PlatformError):
            p._move(10, 10)


if __name__ == "__main__":
    unittest.main()
