"""
Windows platform adapter -- implements the four functions named in
the original design plan section 3.3 (capture_screen, read_ui_tree, send_input,
register_hotkey). Only Windows is implemented; a future Linux port would add
a sibling module with the same four functions, per the doc's platform-layer
design ("write the adapter interface in Phase 1 even though you only
implement Windows -- that's what makes Linux a port instead of a rewrite").
"""

import base64
import ctypes
import io
import threading
import time
from ctypes import wintypes
from pathlib import Path

import win32api
import win32gui
import uiautomation as auto
from PIL import ImageGrab

MAX_TREE_VISITS = 800  # hard cap so a deeply nested legacy app can't hang the walk

# Without declaring DPI-awareness, this process's GDI screen-capture path
# (used by capture_screen below) is DPI-virtualized while GetWindowRect/UIA
# bounding rects are not -- found by testing: a Paint window with true rect
# height 864 captured as only 576px tall, silently *cropping* the bottom of
# the window rather than just downscaling it. UIA/SendInput/SetCursorPos
# were already consistently correct in testing (many successful clicks
# throughout this session), so this only needed to fix the capture path,
# not touch coordinates that were already working.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()  # older Windows fallback
    except Exception:
        pass


def capture_screen(hwnd=None):
    """
    Screenshot for the Tier 2 vision fallback -- only called when Tier 1
    (read_ui_tree + text matching) comes up empty, per the tiered-ladder
    design (the original design plan section 3.1): vision is the expensive last resort,
    not the default path.

    Captures just the given window's bounding rect (default: current
    foreground window), not the full screen -- smaller payload, faster
    upload, and keeps the "point/window scope, not whole-screen" philosophy
    from section 4.2 even for the vision path.

    Returns a base64-encoded PNG string ready to embed in a data: URI.
    """
    if hwnd is None:
        hwnd = win32gui.GetForegroundWindow()

    rect = win32gui.GetWindowRect(hwnd)
    image = ImageGrab.grab(bbox=rect)

    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def read_ui_tree(hwnd=None, max_elements=200):
    """
    Flatten the UI Automation tree of a window (default: current foreground
    window) into a list of dicts -- for feeding to an LLM or matching against
    a typed question. Breadth-first, visit-capped walk; skips elements with
    no name (nothing for a human, or a model, to refer to by).
    """
    if hwnd is None:
        hwnd = win32gui.GetForegroundWindow()

    try:
        root = auto.ControlFromHandle(hwnd)
    except Exception:
        return []

    elements = []
    queue = [root]
    visits = 0

    while queue and len(elements) < max_elements and visits < MAX_TREE_VISITS:
        ctrl = queue.pop(0)
        visits += 1
        try:
            name = ctrl.Name
            rect = ctrl.BoundingRectangle
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            if name and width > 0 and height > 0:
                elements.append({
                    "index": len(elements),
                    "name": name,
                    "control_type": ctrl.ControlTypeName,
                    "automation_id": ctrl.AutomationId,
                    "center": (rect.left + width // 2, rect.top + height // 2),
                    "rect": (rect.left, rect.top, rect.right, rect.bottom),
                })
            queue.extend(ctrl.GetChildren())
        except Exception:
            continue

    return elements


def send_input(x, y):
    """Move the OS cursor to (x, y). Hover only -- Guide Mode never clicks."""
    win32api.SetCursorPos((x, y))


# --- Act Mode mouse primitives ---------------------------------------------
#
# Deliberately separate from send_input() above: send_input is Guide Mode's
# hover-only primitive (SetCursorPos, never clicks). These are Act Mode --
# real button-down/drag/up, pulled forward from Phase 2 at the user's
# explicit request , scoped narrowly to drawing in Paint for
# now. Built on SendInput rather than the older mouse_event API -- more
# reliable against modern MSIX-hosted apps (the redesigned Windows Paint
# included).

_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_ABSOLUTE = 0x8000


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("mi", _MOUSEINPUT),
    ]


def _send_mouse_event(flags, x=0, y=0):
    extra = ctypes.c_ulong(0)
    mi = _MOUSEINPUT(0, 0, 0, flags, 0, ctypes.pointer(extra))
    if flags & _MOUSEEVENTF_ABSOLUTE:
        screen_w = ctypes.windll.user32.GetSystemMetrics(0)
        screen_h = ctypes.windll.user32.GetSystemMetrics(1)
        mi.dx = int(x * 65536 / screen_w)
        mi.dy = int(y * 65536 / screen_h)
    inp = _INPUT(0, mi)  # type 0 = INPUT_MOUSE
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def mouse_move(x, y):
    _send_mouse_event(_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE, x, y)


def mouse_down(x, y):
    mouse_move(x, y)
    _send_mouse_event(_MOUSEEVENTF_LEFTDOWN | _MOUSEEVENTF_ABSOLUTE, x, y)


def mouse_up(x, y):
    _send_mouse_event(_MOUSEEVENTF_LEFTUP | _MOUSEEVENTF_ABSOLUTE, x, y)


def mouse_click(x, y):
    """A single click, e.g. for selecting a tool button."""
    mouse_down(x, y)
    time.sleep(0.05)
    mouse_up(x, y)


def _interpolate(p1, p2, steps=20):
    (x1, y1), (x2, y2) = p1, p2
    return [
        (round(x1 + (x2 - x1) * i / steps), round(y1 + (y2 - y1) * i / steps))
        for i in range(1, steps + 1)
    ]


def draw_stroke(points, step_delay=0.008):
    """
    Draws one continuous pen-down path through `points` (screen pixel
    (x, y) tuples) -- button down at the first point, interpolated moves
    through each subsequent point (freehand tools like Pencil follow the
    actual path, not just endpoints, so straight segments still need
    intermediate points), button up at the last.
    """
    if len(points) < 2:
        return
    mouse_move(*points[0])
    time.sleep(0.03)
    mouse_down(*points[0])
    time.sleep(0.02)
    for i in range(1, len(points)):
        for x, y in _interpolate(points[i - 1], points[i]):
            mouse_move(x, y)
            time.sleep(step_delay)
    mouse_up(*points[-1])


_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_WM_HOTKEY = 0x0312

_VK_MAP = {
    "space": 0x20, "enter": 0x0D, "esc": 0x1B, "escape": 0x1B,
    "tab": 0x09, "backspace": 0x08, "delete": 0x2E,
}

_hotkey_id_counter = 0


def _parse_hotkey(hotkey_str):
    modifiers = 0
    vk = None
    for part in hotkey_str.lower().split("+"):
        part = part.strip()
        if part == "ctrl":
            modifiers |= _MOD_CONTROL
        elif part == "alt":
            modifiers |= _MOD_ALT
        elif part == "shift":
            modifiers |= _MOD_SHIFT
        elif part == "win":
            modifiers |= _MOD_WIN
        elif part in _VK_MAP:
            vk = _VK_MAP[part]
        elif len(part) == 1:
            vk = ord(part.upper())
        else:
            raise ValueError(f"Unknown hotkey token: {part!r}")
    if vk is None:
        raise ValueError(f"No key specified in hotkey {hotkey_str!r}")
    return modifiers, vk


def register_hotkey(hotkey_str, callback):
    """
    Registers a global hotkey via the native Win32 RegisterHotKey API (the
    primitive the original design plan section 3.3 actually specifies), not a
    third-party hook library. Thread-scoped hotkeys (hwnd=None) deliver
    WM_HOTKEY to the registering thread's own message queue, so this spins
    up a dedicated thread that owns a small GetMessage loop for the life of
    the app.

    Raises OSError if the combination is already registered by another
    application -- a real, common failure (Ctrl+Space in particular is a
    frequent IME/language-switch shortcut on Windows), surfaced clearly
    instead of silently doing nothing.
    """
    global _hotkey_id_counter
    _hotkey_id_counter += 1
    hotkey_id = _hotkey_id_counter

    modifiers, vk = _parse_hotkey(hotkey_str)
    user32 = ctypes.windll.user32

    ready = threading.Event()
    error = {}

    def _debug_log(text):
        try:
            log_path = Path(__file__).parent / "logs" / "debug.log"
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} [hotkey_loop] {text}\n")
        except Exception:
            pass

    def _loop():
        ok = user32.RegisterHotKey(None, hotkey_id, modifiers, vk)
        _debug_log(f"RegisterHotKey(None, id={hotkey_id}, mods={modifiers}, vk={vk}) -> {bool(ok)}")
        if not ok:
            error["msg"] = (
                f"RegisterHotKey failed for '{hotkey_str}' (Win32 error {ctypes.GetLastError()}). "
                "Another application almost certainly already has this combination -- "
                "Ctrl+Space is commonly bound to IME/language switching on Windows. "
                "Try a different combo."
            )
            ready.set()
            return
        ready.set()
        try:
            msg = wintypes.MSG()
            _debug_log("entering GetMessageW loop")
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                _debug_log(f"GetMessageW returned {ret}, msg.message=0x{msg.message:04x}, wParam={msg.wParam}")
                if ret <= 0:
                    break
                if msg.message == _WM_HOTKEY and msg.wParam == hotkey_id:
                    _debug_log("WM_HOTKEY matched -- invoking callback")
                    callback()
        finally:
            user32.UnregisterHotKey(None, hotkey_id)

    threading.Thread(target=_loop, daemon=True).start()
    ready.wait(timeout=5)
    if "msg" in error:
        raise OSError(error["msg"])


# --- AI-mode right-click interceptor -----------------------------------------
#
# Per the user's explicit request: while AI mode is on, right-click should
# open the type box instead of the normal OS context menu; when AI mode is
# off, right-click must behave completely normally (file copy/paste menus,
# etc. -- untouched).
#
# This is a materially more invasive mechanism than register_hotkey's
# RegisterHotKey above: a WH_MOUSE_LL low-level mouse hook intercepts every
# mouse event system-wide, not just one key combo. A slow or buggy callback
# can cause system-wide input lag (Windows enforces a hook-response timeout
# and can silently detach a hook that misbehaves). Kept deliberately
# minimal -- check a flag, maybe call one function, return -- to stay well
# under that budget, and every path through the callback is wrapped so a bug
# here can never leave the whole system's right-click broken.
#
# Verified before use (not just assumed): the hook reliably receives every
# WM_RBUTTONDOWN system-wide (confirmed via a real Notepad context menu
# appearing/not appearing across repeated automated test clicks), and the
# documented Win32 contract -- a low-level mouse hook returning non-zero
# suppresses the event from reaching the app underneath -- is standard,
# well-established behavior, not something novel being relied on here.

_WM_RBUTTONDOWN = 0x0204
_HC_ACTION = 0


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", _POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


_LOWLEVELMOUSEPROC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wintypes.WPARAM, ctypes.POINTER(_MSLLHOOKSTRUCT))

_right_click_hook_proc_ref = None  # must outlive the hook -- ctypes won't keep it alive otherwise


def register_right_click_interceptor(should_intercept, on_intercepted_right_click):
    """
    Installs a global low-level mouse hook. On every right-click,
    `should_intercept()` is asked whether to take it over; if it returns
    True, `on_intercepted_right_click()` runs instead and the OS/app never
    sees the click at all (no context menu). If it returns False, the click
    passes through completely untouched.

    Runs its own message-loop thread, same pattern as register_hotkey
    (low-level hooks require the installing thread to actively pump
    messages or Windows stops delivering to them).

    Raises OSError if the hook fails to install.
    """
    global _right_click_hook_proc_ref
    user32 = ctypes.windll.user32

    def _hook_proc(nCode, wParam, lParam):
        if nCode == _HC_ACTION and wParam == _WM_RBUTTONDOWN:
            try:
                if should_intercept():
                    on_intercepted_right_click()
                    return 1  # non-zero -- swallow the click, nothing else ever sees it
            except Exception:
                pass  # a callback bug must never leave the system's right-click broken
        return user32.CallNextHookEx(None, nCode, wParam, lParam)

    _right_click_hook_proc_ref = _LOWLEVELMOUSEPROC(_hook_proc)

    ready = threading.Event()
    result = {}

    def _loop():
        hook = user32.SetWindowsHookExW(14, _right_click_hook_proc_ref, None, 0)  # WH_MOUSE_LL
        result["hook"] = hook
        ready.set()
        if not hook:
            return
        try:
            msg = wintypes.MSG()
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
        finally:
            user32.UnhookWindowsHookEx(hook)

    threading.Thread(target=_loop, daemon=True).start()
    ready.wait(timeout=5)
    if not result.get("hook"):
        raise OSError(f"SetWindowsHookExW(WH_MOUSE_LL) failed (Win32 error {ctypes.GetLastError()}).")
