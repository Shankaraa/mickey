"""Tap Ctrl twice to call Mickey.

`DoubleTap` is the rule, with no keyboard in it (so it is tested): two quick taps of Ctrl on its own, nothing else pressed in
between, call `on_fire`. A Ctrl that is held (Ctrl+C, Ctrl+drag) or followed by another key is not a tap, so normal
shortcuts never call Mickey.

`listen(on_fire)` feeds it from the real keyboard: a low-level keyboard hook on Windows. Elsewhere it returns False and the
app relies on its chord hotkeys (Alt+M, Ctrl+Shift+Space) and, on Wayland, a desktop shortcut that runs `mickey toggle`.
Mickey's own typing never counts: its injected keys are marked and skipped.
"""
from __future__ import annotations

import sys
import threading
import time
from typing import Callable, Optional

from ..core.log import get_logger

log = get_logger("ui.doubletap")

GAP_S = 0.40       # the second tap must start within this long after the first one ends
HOLD_S = 0.30      # a press longer than this is a hold, not a tap


class DoubleTap:
    def __init__(self, on_fire: Callable[[], None], gap_s: float = GAP_S, hold_s: float = HOLD_S):
        self.on_fire = on_fire
        self.gap_s, self.hold_s = gap_s, hold_s
        self._down_at: Optional[float] = None     # when Ctrl went down (None: Ctrl is up)
        self._spoiled = False                     # another key was pressed while Ctrl was down
        self._last_tap: Optional[float] = None    # when the last clean tap ended

    def ctrl(self, down: bool, t: Optional[float] = None) -> bool:
        """Ctrl went down or up. Returns True when this completes a double tap."""
        t = time.monotonic() if t is None else t
        if down:
            if self._down_at is None:             # key repeat sends more downs while held: only the first counts
                self._down_at = t
                self._spoiled = False
                if self._last_tap is not None and t - self._last_tap > self.gap_s:
                    self._last_tap = None
            return False
        if self._down_at is None:
            return False
        held = t - self._down_at
        self._down_at = None
        if self._spoiled or held > self.hold_s:
            self._last_tap = None
            return False
        if self._last_tap is not None and t - self._last_tap <= self.gap_s + self.hold_s:
            self._last_tap = None
            try:
                self.on_fire()
            except Exception as e:  # noqa: BLE001
                log.warning("double tap callback failed: %s", e)
            return True
        self._last_tap = t
        return False

    def other(self) -> None:
        """Any other key went down: Ctrl was part of a shortcut, or the user is typing. Start over."""
        if self._down_at is not None:
            self._spoiled = True
        self._last_tap = None


_running: dict = {}


def listen(on_fire: Callable[[], None]) -> bool:
    """Starts listening for the double tap. False where it can't (not Windows, or the hook was refused)."""
    if sys.platform != "win32":
        return False
    if _running.get("thread") is not None:
        _running["tap"].on_fire = on_fire
        return True
    return _listen_windows(DoubleTap(on_fire))


def _listen_windows(tap: DoubleTap) -> bool:
    import ctypes
    from ctypes import wintypes

    from ..platform.windows import MICKEY_MAGIC

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    WH_KEYBOARD_LL, WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 13, 0x100, 0x101, 0x104, 0x105
    CTRL = {0x11, 0xA2, 0xA3}                     # VK_CONTROL, VK_LCONTROL, VK_RCONTROL

    class KBD(ctypes.Structure):
        _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    LRESULT = ctypes.c_ssize_t
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK

    def proc(n, w, l):
        if n == 0:
            try:
                k = ctypes.cast(l, ctypes.POINTER(KBD)).contents
                if k.dwExtraInfo != MICKEY_MAGIC:            # Mickey's own keys never call Mickey
                    if k.vkCode in CTRL:
                        if w in (WM_KEYDOWN, WM_SYSKEYDOWN):
                            tap.ctrl(True)
                        elif w in (WM_KEYUP, WM_SYSKEYUP):
                            # the callback must not block the hook: hand it to a thread
                            tap.ctrl(False)
                    elif w in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        tap.other()
            except Exception:  # noqa: BLE001 -- a hook must never throw
                pass
        return user32.CallNextHookEx(None, n, w, l)

    fire = tap.on_fire
    tap.on_fire = lambda: threading.Thread(target=fire, daemon=True).start()
    cb = HOOKPROC(proc)
    ready = threading.Event()
    result: dict = {}

    def loop():
        h = user32.SetWindowsHookExW(WH_KEYBOARD_LL, cb, None, 0)
        result["ok"] = bool(h)
        ready.set()
        if not h:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(h)

    th = threading.Thread(target=loop, daemon=True, name="double-tap")
    th.start()
    ready.wait(3)
    if not result.get("ok"):
        log.warning("the double-tap keyboard hook was refused")
        return False
    _running.update(thread=th, tap=tap, cb=cb)
    return True
