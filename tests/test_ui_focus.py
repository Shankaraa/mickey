"""The X11 keyboard-focus helper in the overlay (ui/overlay.py).

No display needed: `ctypes` is replaced by a fake libX11 that records calls, so these tests run in CI.
What they pin down is the bug behind "the bar opens but I can't type in it": Tk's focus_force() never moves the
X input focus to an override-redirect window, so mickey has to set it and hand it back afterwards.
"""

import ctypes
import os
import unittest
from unittest import mock

from mickey.ui import overlay


class _FakeLib:
    """Just the three Xlib calls the helper makes, with XGetInputFocus/XSetInputFocus behaving like the server."""

    def __init__(self, focused: int):
        self.focused = focused
        self.set_calls: list[int] = []

    def XGetInputFocus(self, dpy, win_ref, revert_ref):  # noqa: N802 -- mirrors the C name
        ctypes.cast(win_ref, ctypes.POINTER(ctypes.c_ulong))[0] = self.focused

    def XSetInputFocus(self, dpy, wid, revert_to, t):  # noqa: N802
        self.set_calls.append(wid)
        self.focused = wid

    def XSync(self, dpy, discard):  # noqa: N802
        pass


class _Win:
    def __init__(self, wid: int, override: int = 1):
        self._wid, self._override = wid, override

    def overrideredirect(self):
        return self._override

    def winfo_id(self):
        return self._wid

    def withdraw(self):
        self.withdrawn = True


class _FocusCase(unittest.TestCase):
    USER = 0x900       # the window the user was typing in when they pressed the hotkey

    def setUp(self):
        self._saved = dict(overlay._X11, ours=set(overlay._X11["ours"]))
        overlay._X11.update(lib=None, dpy=None, tried=False, ours=set(), prev=0)
        self.addCleanup(self._restore)

    def _restore(self):
        overlay._X11.clear()
        overlay._X11.update(self._saved)

    def _wire(self, focused: int = USER):
        lib = _FakeLib(focused)
        overlay._X11.update(lib=lib, dpy=0xD00D, tried=True)
        return lib


class TestNoHelpNeeded(_FocusCase):
    def test_managed_window_gets_its_focus_from_the_window_manager(self):
        lib = self._wire()
        self.assertFalse(overlay._x11_focus(_Win(0x100, override=0)))
        self.assertEqual(lib.set_calls, [])

    def test_a_window_that_raises_is_not_helped(self):
        self._wire()
        self.assertFalse(overlay._x11_focus(object()))

    def test_no_x11_session_means_no_attempt(self):
        with mock.patch.dict(os.environ, {"DISPLAY": "", "XDG_SESSION_TYPE": "wayland"}):
            overlay._X11.update(tried=False)
            self.assertIsNone(overlay._x11_conn())
            self.assertFalse(overlay._x11_focus(_Win(0x100)))
        self.assertFalse(overlay._X11["tried"] and overlay._X11["lib"])   # nothing was opened


class TestBarBecomesTypable(_FocusCase):
    def test_override_redirect_window_gets_the_x_focus(self):
        lib = self._wire()
        bar = _Win(0x100)
        self.assertTrue(overlay._x11_focus(bar))
        self.assertEqual(lib.focused, 0x100)          # the keystrokes now land in the bar
        self.assertEqual(overlay._X11["prev"], self.USER)   # and we know where to go back to

    def test_focus_goes_back_to_the_user_when_the_bar_closes(self):
        lib = self._wire()
        bar = _Win(0x100)
        overlay._x11_focus(bar)
        self.assertTrue(overlay._x11_blur(bar))
        self.assertEqual(lib.focused, self.USER)
        self.assertEqual(overlay._X11["prev"], 0)

    def test_a_click_elsewhere_is_respected(self):
        lib = self._wire()
        bar = _Win(0x100)
        overlay._x11_focus(bar)
        lib.focused = 0x777          # the user clicked in some other window while the bar was up
        self.assertFalse(overlay._x11_blur(bar))
        self.assertEqual(lib.focused, 0x777)
        self.assertEqual(overlay._X11["prev"], 0)

    def test_bar_to_card_handover_restores_only_when_both_are_gone(self):
        lib = self._wire()
        bar, card = _Win(0x100), _Win(0x200)
        overlay._x11_focus(bar)
        overlay._x11_focus(card)                  # the plan card takes over from the bar
        self.assertEqual(overlay._X11["prev"], self.USER)   # not "the bar": the user's window is still the target
        self.assertFalse(overlay._x11_blur(bar))            # the card still holds the keyboard
        self.assertEqual(lib.focused, 0x200)
        self.assertTrue(overlay._x11_blur(card))
        self.assertEqual(lib.focused, self.USER)

    def test_blurring_a_window_we_never_focused_does_nothing(self):
        lib = self._wire()
        self.assertFalse(overlay._x11_blur(_Win(0x300)))
        self.assertEqual(lib.set_calls, [])


class TestBlurIsWiredIntoHiding(_FocusCase):
    def test_hide_gives_the_keyboard_back(self):
        lib = self._wire()
        bar = _Win(0x100)

        class _Shim:
            """Just enough of Overlay._hide to check the hand-back, without Tk."""

            def __init__(self, win):
                self.win = win
                self.root = mock.Mock()
                self._gen, self.reduce_motion = {}, True

            _hide = overlay.Overlay._hide

            def _register_own(self):
                pass

        overlay._x11_focus(bar)
        _Shim(bar)._hide(bar)
        self.assertEqual(lib.focused, self.USER)


class _Bar:
    """The three things `_maybe_hide_on_blur` touches, without Tk."""

    def __init__(self, focused, mode="bar"):
        self._mode = mode
        self.root = mock.Mock()
        self.root.focus_get.return_value = focused
        self.hide_bar = mock.Mock()


class TestBlurOnlyClosesWhenTheKeyboardReallyLeft(_FocusCase):
    """Clicking away must close the bar; Tk saying "no focus" while X still has our window must not."""

    def _blur(self, focused=None, x_focus=None, mode="bar", wired=True) -> bool:
        bar = _Bar(focused, mode)
        if wired:
            self._wire(self.USER if x_focus is None else x_focus)
        else:
            overlay._X11.update(tried=True)          # no X11: the plain Tk answer is all there is
        overlay.Overlay._maybe_hide_on_blur(bar)
        return bar.hide_bar.called

    def test_tk_still_has_the_focus(self):
        self.assertFalse(self._blur(focused=".!toplevel.!frame.!entry"))

    def test_x_still_has_our_window_so_tk_was_just_unsure(self):
        overlay._X11["ours"].add(0x100)
        self.assertFalse(self._blur(focused=None, x_focus=0x100))

    def test_the_keyboard_really_went_elsewhere(self):
        overlay._X11["ours"].add(0x100)
        self.assertTrue(self._blur(focused=None, x_focus=self.USER))

    def test_other_modes_are_left_alone(self):
        self.assertFalse(self._blur(focused=None, mode="idle"))

    def test_without_x11_the_tk_answer_is_used(self):
        self.assertTrue(self._blur(focused=None, wired=False))


if __name__ == "__main__":
    unittest.main()
