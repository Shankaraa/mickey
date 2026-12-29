"""Windows adapter, written in pure ctypes. `uiautomation` is optional, for Tier 1. pywin32 isn't used (adversarial review #59).

What this file handles, from the review:
* DPI: per-monitor v2 awareness is set before any GUI import (#23). Every coordinate here is in physical pixels.
* Multi-monitor SendInput: MOUSEEVENTF_VIRTUALDESK with the virtual-screen origin and size (#22).
* Window rects: DWMWA_EXTENDED_FRAME_BOUNDS, without the invisible resize border (#24).
* Kill switch: WH_MOUSE_LL and WH_KEYBOARD_LL hooks on their own thread. Physical events are the ones with the injected
  flag clear, and mickey stamps its own injections with a magic dwExtraInfo (#3). The hook callback only puts the
  event on a queue and returns at once, so it never waits on the GIL for long (#4).
* Stuck keys: every key and button that's down is tracked, and released by release_all() on every abort path (#5).
* Elevation: refuses to drive windows with a higher integrity level, with a clear message (#25).
* Hung windows: IsHungAppWindow is checked before the UIA walk (#26).
* Typing: Unicode SendInput for text, VK and scancode for combos, and the clipboard for long text (#27).
* Overlay exclusion: windows registered in `excluded_windows` get WDA_EXCLUDEFROMCAPTURE (#6).
"""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
from ctypes import wintypes
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Element, Rect, WindowInfo
from . import uia_batch
from .base import Capabilities, Platform, PlatformError, parse_combo

log = get_logger("windows")

if sys.platform != "win32":  # pragma: no cover - imported only on Windows
    raise ImportError("windows adapter requires Windows")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:  # pragma: no cover
    dwmapi = None
try:
    shcore = ctypes.WinDLL("shcore")
except OSError:  # pragma: no cover
    shcore = None


def set_dpi_awareness() -> str:
    """Must run before any window or GUI toolkit is created. Returns the mode that was achieved."""
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return "pmv2"
    except AttributeError:
        pass
    try:
        if shcore and shcore.SetProcessDpiAwareness(2) == 0:
            return "pmv1"
    except OSError:
        pass
    if user32.SetProcessDPIAware():
        return "system"
    return "unaware"


DPI_MODE = set_dpi_awareness()

ULONG_PTR = ctypes.c_size_t
MICKEY_MAGIC = 0x4D49434B  # "MICK", stamped into dwExtraInfo of our own injected input

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
LLMHF_INJECTED, LLKHF_INJECTED = 0x1, 0x10
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN = 0x200, 0x201, 0x204, 0x207
WM_MOUSEWHEEL, WM_KEYDOWN, WM_SYSKEYDOWN, WM_HOTKEY = 0x20A, 0x100, 0x104, 0x312
WDA_EXCLUDEFROMCAPTURE = 0x11
DWMWA_EXTENDED_FRAME_BOUNDS = 9


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", ctypes.c_void_p),
                ("ptScreenPos", wintypes.POINT)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.restype = wintypes.HWND
user32.GetForegroundWindow.restype = wintypes.HWND
user32.LoadCursorW.restype = ctypes.c_void_p          # handles are pointer-sized; the default int would truncate them
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]

VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11, "alt": 0x12, "pause": 0x13,
    "capslock": 0x14, "esc": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E,
    "super": 0x5B, "menu": 0x5D, "numlock": 0x90, "scrolllock": 0x91,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "medianext": 0xB0, "mediaprev": 0xB1, "mediaplay": 0xB3,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    "plus": 0xBB, "+": 0xBB, "comma": 0xBC, ",": 0xBC, "minus": 0xBD, "-": 0xBD, "period": 0xBE, ".": 0xBE,
    "/": 0xBF, ";": 0xBA, "'": 0xDE, "[": 0xDB, "]": 0xDD, "\\": 0xDC, "`": 0xC0, "=": 0xBB,
}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D}
VK_NAMES = {v: k for k, v in VK.items() if len(k) > 1}

_SHAPES = {32512: "arrow", 32513: "ibeam", 32514: "wait", 32515: "crosshair", 32516: "uparrow", 32642: "resize",
           32643: "resize", 32644: "resize", 32645: "resize", 32646: "resize", 32648: "no", 32649: "hand",
           32650: "wait", 32651: "help"}


def _vk_for(key: str) -> int:
    if key in VK:
        return VK[key]
    if len(key) == 1:
        r = user32.VkKeyScanW(key)
        if r != -1:
            return r & 0xFF
    raise PlatformError(f"unknown key {key!r}")


class WindowsPlatform(Platform):
    name = "windows"

    def __init__(self) -> None:
        super().__init__()
        self._down_keys: set[int] = set()
        self._down_buttons: set[str] = set()
        self._hotkeys: dict[int, Callable] = {}
        self._hotkey_threads: dict[int, threading.Thread] = {}
        self._hotkey_tids: dict[int, int] = {}      # hotkey id -> message-loop thread id (each gets WM_QUIT)
        self._hk_lock = threading.Lock()
        self._hk_next = 0
        self._hook_thread: Optional[threading.Thread] = None
        self._lock_until = 0.0          # monotonic deadline of the mouse lock; 0 = not locked
        self._delegate_until = 0.0      # while in the future, injected input is NOCA acting for mickey
        self._hook_tid = 0
        self._hook_refs: list = []
        self._events: "queue.Queue[dict]" = queue.Queue(maxsize=1000)
        self._on_event: Optional[Callable[[dict], None]] = None
        self._dispatch_thread: Optional[threading.Thread] = None
        self._last_phys_move: Optional[tuple[int, int]] = None
        self._auto = None
        self.batched_reads = os.environ.get("MICKEY_UIA_BATCH", "1") != "0"
        self.fast_capture = os.environ.get("MICKEY_FAST_CAPTURE", "1") != "0"   # 0: always PIL's whole-desktop grab   # read a window in one call (uia_batch.py)
        self._walk_only: set[str] = set()   # apps whose batched read failed or timed out: walked instead
        self._own_rects: list[Rect] = []
        self._cursor_handles = {}
        for idc, label in _SHAPES.items():
            h = user32.LoadCursorW(None, ctypes.c_void_p(idc))
            if h:
                self._cursor_handles[h] = label
        try:
            import uiautomation as auto  # type: ignore
            auto.SetGlobalSearchTimeout(1.0)
            self._auto = auto
        except Exception as e:  # noqa: BLE001
            log.warning("uiautomation is not available (pip install uiautomation), so Tier 1 is disabled: %s", e)

    # --- discovery ---------------------------------------------------------------
    def capabilities(self) -> Capabilities:
        return Capabilities(cursor_shape=True, a11y=self._auto is not None, screenshot=True, input=True,
                            global_hotkey=True, input_monitor=True, notes=[f"dpi={DPI_MODE}"])

    def _rect(self, hwnd) -> Rect:
        r = wintypes.RECT()
        if dwmapi is not None and dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                                               ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return Rect(r.left, r.top, r.right, r.bottom)
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        return Rect(r.left, r.top, r.right, r.bottom)

    def _info(self, hwnd) -> Optional[WindowInfo]:
        if not hwnd:
            return None
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return WindowInfo(handle=int(hwnd), title=buf.value, app=_proc_name(pid.value), rect=self._rect(hwnd),
                          pid=pid.value, wclass=cls.value)

    def foreground_window(self):
        hwnd = user32.GetForegroundWindow()
        if hwnd and int(hwnd) in self.excluded_windows:
            return None
        return self._info(hwnd)

    def window_at(self, x, y):
        hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
        root = user32.GetAncestor(hwnd, 2) if hwnd else None
        return self._info(root)

    def list_windows(self):
        out = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cb(hwnd, _l):
            if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0 and int(hwnd) not in self.excluded_windows:
                info = self._info(hwnd)
                if info and info.rect.area > 0:
                    out.append(info)
            return True

        user32.EnumWindows(cb, 0)
        return out

    def minimize_window(self, window) -> None:
        user32.ShowWindowAsync(wintypes.HWND(window.handle), 6)          # SW_MINIMIZE: also from full size, and the next window comes up

    def focus_window(self, window) -> bool:
        hwnd = wintypes.HWND(window.handle)
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None)
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
        time.sleep(0.05)

        def there() -> bool:
            return int(user32.GetForegroundWindow() or 0) == int(window.handle)
        if there():
            return True
        # Windows can refuse a background program (which is what Mickey is) the right to bring a window forward. It allows
        # the program that sent the last input, so send a key that does nothing; then ask through accessibility.
        try:
            self._send(self._key(vk=0xFC), self._key(vk=0xFC, flags=0x0002))
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.05)
            if not there() and self._auto is not None:
                with self._auto.UIAutomationInitializerInThread(debug=False):
                    self._auto.ControlFromHandle(window.handle).SetFocus()
                time.sleep(0.08)
            if not there():
                user32.ShowWindow(hwnd, 6)           # minimise and restore: restoring always activates
                user32.ShowWindow(hwnd, 9)
                time.sleep(0.15)
        except Exception as e:  # noqa: BLE001
            log.debug("could not bring the window forward: %s", e)
        return there()

    def screen_rect(self) -> Rect:
        x, y = user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        return Rect(x, y, x + user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), y + user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))

    # --- perception -------------------------------------------------------------
    def cursor_pos(self):
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        return (p.x, p.y)

    def cursor_shape(self) -> str:
        ci = CURSORINFO()
        ci.cbSize = ctypes.sizeof(CURSORINFO)
        if not user32.GetCursorInfo(ctypes.byref(ci)) or not ci.hCursor:
            return "unknown"
        return self._cursor_handles.get(ci.hCursor, "custom")

    def capture(self, rect=None):
        r = rect or self.screen_rect()
        if self.fast_capture:
            try:
                from .win_capture import grab_rect
                return grab_rect(r.left, r.top, r.right, r.bottom)   # copies only this rectangle (about 3x faster)
            except Exception as e:  # noqa: BLE001 -- PIL below is the proven path
                log.info("fast capture failed (%s); using PIL from now on", e)
                self.fast_capture = False
        from PIL import ImageGrab
        return ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)

    def own_window_rects(self) -> list[Rect]:
        rects = [self._rect(h) for h in list(self.excluded_windows) if user32.IsWindowVisible(wintypes.HWND(h))]
        return rects + list(getattr(self, "_own_rects", []))

    def set_own_rects(self, rects: list[Rect]) -> None:
        """Overlay geometry reported by the UI (belt and braces next to WDA_EXCLUDEFROMCAPTURE)."""
        self._own_rects = list(rects)

    def exclude_window(self, hwnd: int) -> None:
        """Registers one of mickey's own windows: it's never a target, it's hidden from screen capture, and it doesn't take focus."""
        self.excluded_windows.add(int(hwnd))
        try:
            user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), WDA_EXCLUDEFROMCAPTURE)
        except Exception as e:  # noqa: BLE001
            log.info("SetWindowDisplayAffinity unavailable: %s", e)

    def _integrity_too_high(self, pid: int) -> bool:
        return _integrity(pid) > _integrity(kernel32.GetCurrentProcessId())

    def read_tree(self, window, max_elements=300, max_visits=1500, timeout_ms=1500):
        if self._auto is None:
            return []
        hwnd = wintypes.HWND(window.handle)
        if user32.IsHungAppWindow(hwnd):
            raise PlatformError(f"{window.app} is not responding")
        if self._integrity_too_high(window.pid):
            raise PlatformError(f"{window.app} runs as administrator. Run mickey as administrator to control it.")
        auto = self._auto
        out: list[Element] = []
        deadline = time.monotonic() + timeout_ms / 1000.0
        result: dict = {}

        app_key = (window.app or "").lower()
        batched = self.batched_reads and app_key not in self._walk_only

        def walk():
            try:
                with auto.UIAutomationInitializerInThread(debug=False):
                    if batched:
                        # one cross-process call for the whole window (platform/uia_batch.py); the walk is the fallback
                        try:
                            uia_batch.read_batched(auto, window.handle, _UIA_ROLE, max_elements, sink=out.append)
                            result["batched"] = True
                            return
                        except Exception as e:  # noqa: BLE001
                            log.info("batched UIA read of %s failed (%s), walking instead", window.app, e)
                            self._walk_only.add(app_key)
                            out.clear()
                    root = auto.ControlFromHandle(window.handle)
                    if root is None:
                        return
                    visits = 0
                    for ctrl, _depth in auto.WalkControl(root, includeTop=False, maxDepth=25):
                        visits += 1
                        if visits > max_visits or len(out) >= max_elements or time.monotonic() > deadline:
                            break
                        try:
                            r = ctrl.BoundingRectangle
                            if r.width() <= 0 or r.height() <= 0 or ctrl.IsOffscreen:
                                continue
                            ct = ctrl.ControlTypeName.replace("Control", "").lower()
                            role = _UIA_ROLE.get(ct, "other")
                            name = ctrl.Name or ""
                            value = ""
                            is_pw = False
                            try:
                                is_pw = bool(ctrl.IsPassword)
                            except Exception:  # noqa: BLE001
                                pass
                            if role in ("edit", "combobox", "document") and not is_pw:
                                try:
                                    value = ctrl.GetValuePattern().Value or ""
                                except Exception:  # noqa: BLE001
                                    value = ""
                            if role == "checkbox":
                                try:
                                    value = "on" if ctrl.GetTogglePattern().ToggleState == 1 else ""
                                except Exception:  # noqa: BLE001
                                    pass
                            if not name and role in ("pane", "other", "group") and not value:
                                continue
                            out.append(Element(id="", role=role, name=name, value=value[:2000 if role in ("edit", "document") else 200],
                                               rect=Rect(r.left, r.top, r.right, r.bottom), source="a11y",
                                               enabled=bool(ctrl.IsEnabled), focused=bool(ctrl.HasKeyboardFocus),
                                               automation_id=ctrl.AutomationId or "", native_role=ct,
                                               extra={"password": True} if is_pw else {}))
                        except Exception:  # noqa: BLE001 -- one bad node mustn't stop the walk
                            continue
            except Exception as e:  # noqa: BLE001
                result["error"] = e

        th = threading.Thread(target=walk, daemon=True)
        th.start()
        th.join(timeout_ms / 1000.0 + 0.5)
        if th.is_alive():
            log.warning("UIA walk of %s timed out, so a partial tree is used", window.app)
            if batched and not out:
                # the one big call didn't come back in time and left nothing: walk this app from now on, which at
                # least returns a partial tree when time runs out
                self._walk_only.add(app_key)
        if "error" in result:
            log.warning("UIA walk error: %s", result["error"])
        return list(out)

    def element_at(self, x, y):
        if self._auto is None:
            return None
        try:
            with self._auto.UIAutomationInitializerInThread(debug=False):   # COM must be set up in every calling thread
                c = self._auto.ControlFromPoint(x, y)
                if c is None:
                    return None
                r = c.BoundingRectangle
                ct = c.ControlTypeName.replace("Control", "").lower()
                return Element(id="", role=_UIA_ROLE.get(ct, "other"), name=c.Name or "",
                               rect=Rect(r.left, r.top, r.right, r.bottom), automation_id=c.AutomationId or "")
        except Exception as e:  # noqa: BLE001
            log.debug("element_at failed: %s", e)
            return None

    def item_at(self, x, y) -> Optional[Element]:
        """The file, folder or list row under a point: from the text or icon that is really there up to its row."""
        if self._auto is None:
            return None
        try:
            with self._auto.UIAutomationInitializerInThread(debug=False):
                c = self._auto.ControlFromPoint(x, y)
                for _ in range(6):
                    if c is None:
                        return None
                    role = _UIA_ROLE.get(c.ControlTypeName.replace("Control", "").lower(), "other")
                    if role in ("listitem", "treeitem", "row"):
                        r = c.BoundingRectangle
                        return Element(id="", role=role, name=c.Name or "", rect=Rect(r.left, r.top, r.right, r.bottom), automation_id=c.AutomationId or "")
                    c = c.GetParentControl()
        except Exception as e:  # noqa: BLE001
            log.debug("item_at failed: %s", e)
        return None

    def copied_text(self, guard=None) -> Optional[str]:
        """What Ctrl+C gives for the selection, with the clipboard put back afterwards. None when nothing was copied, or
        when the clipboard holds something that couldn't be put back (a picture, files)."""
        prev = _clipboard_save()
        if prev is None:
            return None
        seq = user32.GetClipboardSequenceNumber()
        self.key("ctrl+c", guard=guard)
        text, end, copied = None, time.monotonic() + 2.0, 0.0
        while time.monotonic() < end:
            time.sleep(0.05)
            if user32.GetClipboardSequenceNumber() != seq:
                copied = copied or time.monotonic()
                time.sleep(0.08)
                text = _clipboard_get()
                if text is not None:
                    break
                if time.monotonic() - copied > 0.6:        # something was copied, but there are no words in it: empty cells
                    text = ""
                    break
        if user32.GetClipboardSequenceNumber() != seq and not _clipboard_restore(prev):
            log.warning("the clipboard could not be put back")
        return text

    def focused_element(self) -> Optional[Element]:
        """The control that has the keyboard, or None."""
        if self._auto is None:
            return None
        try:
            with self._auto.UIAutomationInitializerInThread(debug=False):
                c = self._auto.GetFocusedControl()
                if c is None:
                    return None
                r = c.BoundingRectangle
                ct = c.ControlTypeName.replace("Control", "").lower()
                return Element(id="", role=_UIA_ROLE.get(ct, "other"), name=c.Name or "", focused=True, extra={"password": bool(c.IsPassword)},
                               rect=Rect(r.left, r.top, r.right, r.bottom), automation_id=c.AutomationId or "")
        except Exception as e:  # noqa: BLE001
            log.debug("focused_element failed: %s", e)
            return None

    def selected_text(self) -> str:
        if self._auto is None:
            return ""
        try:
            with self._auto.UIAutomationInitializerInThread(debug=False):
                f = self._auto.GetFocusedControl()
                tp = f.GetTextPattern() if f else None
                if tp:
                    sel = tp.GetSelection()
                    if sel:
                        return sel[0].GetText(2000) or ""
        except Exception:  # noqa: BLE001
            return ""
        return ""

    # --- input -----------------------------------------------------------------
    def _send(self, *inputs: INPUT) -> None:
        arr = (INPUT * len(inputs))(*inputs)
        n = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
        if n != len(inputs):
            raise PlatformError(f"SendInput was blocked (error {ctypes.get_last_error()}). The target may be elevated.")

    def _mouse(self, flags, dx=0, dy=0, data=0) -> INPUT:
        return INPUT(type=INPUT_MOUSE, u=_INPUTUNION(mi=MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, MICKEY_MAGIC)))

    def _key(self, vk=0, scan=0, flags=0) -> INPUT:
        return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(vk, scan, flags, 0, MICKEY_MAGIC)))

    def _move(self, x, y):
        vs = self.screen_rect()
        nx = int(round((x - vs.left) * 65535 / max(1, vs.width - 1)))
        ny = int(round((y - vs.top) * 65535 / max(1, vs.height - 1)))
        self._send(self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny))

    def _button(self, button, down):
        flags = {("left", True): MOUSEEVENTF_LEFTDOWN, ("left", False): MOUSEEVENTF_LEFTUP,
                 ("right", True): MOUSEEVENTF_RIGHTDOWN, ("right", False): MOUSEEVENTF_RIGHTUP,
                 ("middle", True): MOUSEEVENTF_MIDDLEDOWN, ("middle", False): MOUSEEVENTF_MIDDLEUP}[(button, down)]
        self._send(self._mouse(flags))
        (self._down_buttons.add if down else self._down_buttons.discard)(button)

    def _wheel(self, dx, dy):
        # WHEEL_DELTA (120) per notch; positive mouseData scrolls up/away from the user. dy > 0 = up, as on Linux.
        if dy:
            self._send(self._mouse(MOUSEEVENTF_WHEEL, data=120 * dy))
        if dx:
            self._send(self._mouse(MOUSEEVENTF_HWHEEL, data=120 * dx))

    def _type_text(self, text, secret: bool = False):
        # Long text goes through the clipboard, except secret text: other apps and clipboard history can read it.
        if len(text) > 200 and not secret and self._paste(text):
            return
        # Each character is one SendInput call (shift down, key, shift up stay together), paced a little so apps
        # that read keyboard state when they process the message see the right shift state.
        shift_sc = user32.MapVirtualKeyW(0x10, 0)
        for ch in text:
            if ch == "\n":
                self._send(self._key(VK["enter"]), self._key(VK["enter"], flags=KEYEVENTF_KEYUP))
                time.sleep(0.004)
                continue
            code = ord(ch)
            # Real key events first: Windows 11 Notepad (and other XAML/RichEdit apps) garble fast VK_PACKET Unicode
            # input (the last characters repeat). Unicode packets stay as the fallback for characters with no plain key.
            scan = user32.VkKeyScanW(ch) if code <= 0xFFFF else -1
            vk, mods = scan & 0xFF, (scan >> 8) & 0xFF
            if scan != -1 and vk != 0xFF and mods in (0, 1):
                sc = user32.MapVirtualKeyW(vk, 0)
                if mods:
                    self._send(self._key(0x10, shift_sc))
                    time.sleep(0.006)                       # let the app see Shift as held before the key arrives
                self._send(self._key(vk, sc), self._key(vk, sc, KEYEVENTF_KEYUP))
                if mods:
                    time.sleep(0.003)
                    self._send(self._key(0x10, shift_sc, KEYEVENTF_KEYUP))
                time.sleep(0.004)
                continue
            units = [code] if code <= 0xFFFF else [0xD800 + ((code - 0x10000) >> 10), 0xDC00 + ((code - 0x10000) & 0x3FF)]
            for u in units:
                self._send(self._key(0, u, KEYEVENTF_UNICODE), self._key(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
                time.sleep(0.004)

    def _paste(self, text: str) -> bool:
        """Pastes long text through the clipboard, then restores what the user had on it before."""
        try:
            prev = _clipboard_get()
            if not _clipboard_set(text):
                return False
            self._key_combo(["ctrl", "v"])
            # Slow apps read the clipboard late. Restoring too early would paste the user's old clipboard instead.
            time.sleep(min(1.0, 0.25 + len(text) / 4000))
            if prev is not None:
                _clipboard_set(prev)
            else:
                _clipboard_clear()   # nothing (or no text) was there before: don't leave our text behind
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("clipboard paste failed, so the text is typed instead: %s", e)
            return False

    def _key_combo(self, keys):
        vks = [_vk_for(k) for k in keys]
        try:
            for vk in vks:
                flags = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0
                self._send(self._key(vk, user32.MapVirtualKeyW(vk, 0), flags))
                self._down_keys.add(vk)
        finally:
            for vk in reversed(vks):
                flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
                self._send(self._key(vk, user32.MapVirtualKeyW(vk, 0), flags))
                self._down_keys.discard(vk)

    def release_all(self) -> None:
        for b in list(self._down_buttons):
            try:
                self._button(b, False)
            except PlatformError:
                pass
        for vk in list(self._down_keys):
            try:
                self._send(self._key(vk, 0, KEYEVENTF_KEYUP))
            except PlatformError:
                pass
            self._down_keys.discard(vk)

    # --- hotkeys --------------------------------------------------------------
    def register_hotkey(self, combo, callback) -> bool:
        keys = parse_combo(combo)
        mods = 0x4000  # MOD_NOREPEAT
        for k in keys[:-1]:
            mods |= {"alt": 1, "ctrl": 2, "shift": 4, "super": 8}[k]
        vk = _vk_for(keys[-1])
        with self._hk_lock:
            self._hk_next += 1
            hid = self._hk_next          # never reused, even after unregister (len()+1 could collide)
        ready = threading.Event()
        abandon = threading.Event()      # set if the caller gave up waiting: the thread must undo and exit
        result = {}

        def loop():
            tid = kernel32.GetCurrentThreadId()
            with self._hk_lock:
                self._hotkey_tids[hid] = tid
            ok = user32.RegisterHotKey(None, hid, mods, vk)
            result["ok"] = bool(ok)
            if not ok:
                result["err"] = ctypes.get_last_error()
            ready.set()
            try:
                if not ok or abandon.is_set():
                    return
                msg = wintypes.MSG()
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == WM_HOTKEY and msg.wParam in self._hotkeys:
                        try:
                            self._hotkeys[msg.wParam]()
                        except Exception as e:  # noqa: BLE001
                            log.error("hotkey callback failed: %s", e)
            finally:
                if ok:
                    user32.UnregisterHotKey(None, hid)
                with self._hk_lock:
                    self._hotkey_tids.pop(hid, None)
                    self._hotkey_threads.pop(hid, None)

        self._hotkeys[hid] = callback
        th = threading.Thread(target=loop, daemon=True, name=f"hotkey-{combo}")
        with self._hk_lock:
            self._hotkey_threads[hid] = th
        th.start()
        if not ready.wait(3):
            # The thread is stuck before reporting. Tell it to unregister and leave as soon as it gets going.
            abandon.set()
            self._quit_hotkey_thread(hid)
            log.error("RegisterHotKey(%s) timed out.", combo)
            self._hotkeys.pop(hid, None)
            return False
        if not result.get("ok"):
            log.error("RegisterHotKey(%s) failed (error %s). Another app probably owns this combination.", combo,
                      result.get("err"))
            self._hotkeys.pop(hid, None)
            return False
        return True

    def _quit_hotkey_thread(self, hid: int) -> None:
        with self._hk_lock:
            tid = self._hotkey_tids.get(hid)
        if tid:
            user32.PostThreadMessageW(tid, 0x0012, 0, 0)  # WM_QUIT

    def unregister_hotkeys(self) -> None:
        """Ends every hotkey thread (each has its own message loop and registration) and forgets the callbacks."""
        with self._hk_lock:
            tids = list(self._hotkey_tids.values())
        for tid in tids:
            user32.PostThreadMessageW(tid, 0x0012, 0, 0)  # WM_QUIT
        self._hotkeys.clear()

    # --- physical input monitor (kill switch, record mode) ---------------------------
    def _start_monitor(self, on_event) -> bool:
        self._on_event = on_event
        if self._hook_thread is not None:
            return True
        ready = threading.Event()
        result = {}

        def mouse_proc(n, w, l):
            if n == 0:
                s = ctypes.cast(l, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                # Mouse lock: swallow everything that is not mickey's own input. It expires by itself (deadline), so a
                # crash or a hung run can never leave the pointer dead. Keyboard events are never swallowed.
                delegated = bool(s.flags & LLMHF_INJECTED) and time.monotonic() < self._delegate_until
                if self._lock_until and s.dwExtraInfo != MICKEY_MAGIC and not delegated \
                        and time.monotonic() < self._lock_until:
                    return 1
                kind = {WM_MOUSEMOVE: "move", WM_LBUTTONDOWN: "click", WM_RBUTTONDOWN: "click",
                        WM_MBUTTONDOWN: "click", WM_MOUSEWHEEL: "scroll"}.get(w)
                ev = _hook_event(kind, s.flags & LLMHF_INJECTED, s.dwExtraInfo, delegated) if kind else None
                if ev is not None:
                    ev.update(x=s.pt.x, y=s.pt.y,
                              button={WM_RBUTTONDOWN: "right", WM_MBUTTONDOWN: "middle"}.get(w, "left"))
                    try:
                        self._events.put_nowait(ev)
                    except queue.Full:
                        pass
            return user32.CallNextHookEx(None, n, w, l)

        def kb_proc(n, w, l):
            if n == 0 and w in (WM_KEYDOWN, WM_SYSKEYDOWN):
                s = ctypes.cast(l, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                ev = _hook_event("key", s.flags & LLKHF_INJECTED, s.dwExtraInfo,
                                 bool(s.flags & LLKHF_INJECTED) and time.monotonic() < self._delegate_until)
                if ev is not None:
                    ev["vk"] = s.vkCode
                    try:
                        self._events.put_nowait(ev)
                    except queue.Full:
                        pass
            return user32.CallNextHookEx(None, n, w, l)

        mp, kp = HOOKPROC(mouse_proc), HOOKPROC(kb_proc)
        self._hook_refs = [mp, kp]

        def loop():
            self._hook_tid = kernel32.GetCurrentThreadId()
            hm = user32.SetWindowsHookExW(WH_MOUSE_LL, mp, None, 0)
            hk = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kp, None, 0)
            result["ok"] = bool(hm and hk)
            ready.set()
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
            if hm:
                user32.UnhookWindowsHookEx(hm)
            if hk:
                user32.UnhookWindowsHookEx(hk)

        self._hook_thread = threading.Thread(target=loop, daemon=True, name="input-hooks")
        self._hook_thread.start()
        self._dispatch_thread = threading.Thread(target=self._dispatch, daemon=True, name="input-dispatch")
        self._dispatch_thread.start()
        ready.wait(3)
        return bool(result.get("ok"))

    def set_delegated_input(self, on: bool, max_s: float = 60.0) -> None:
        """While on, injected (never physical) input is treated as mickey's own: the NOCA backend turns this on for
        the length of one controller request. It expires by itself, so a hung request can't leave it on."""
        self._delegate_until = time.monotonic() + max_s if on else 0.0

    def set_input_lock(self, locked: bool, max_s: float = 1800.0) -> bool:
        if not locked:
            self._lock_until = 0.0
            return False
        if self._hook_thread is None:
            return False                 # no hook, nothing can be blocked: don't claim a lock
        self._lock_until = time.monotonic() + max(5.0, float(max_s))
        return True

    @property
    def input_locked(self) -> bool:
        return bool(self._lock_until) and time.monotonic() < self._lock_until

    def _dispatch(self) -> None:
        held: set[str] = set()
        while self._hook_thread is not None:
            try:
                ev = self._events.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev["kind"] == "move":
                last = self._last_phys_move
                self._last_phys_move = (ev["x"], ev["y"])
                ev["distance"] = abs(ev["x"] - last[0]) + abs(ev["y"] - last[1]) if last else 0
            if ev["kind"] == "key":
                name = VK_NAMES.get(ev["vk"]) or (chr(ev["vk"]).lower() if 0x30 <= ev["vk"] <= 0x5A else str(ev["vk"]))
                ev["key"] = name
                mods = [m for m, vk in (("ctrl", 0x11), ("alt", 0x12), ("shift", 0x10)) if user32.GetAsyncKeyState(vk) & 0x8000]
                ev["mods"] = [m for m in mods if m != name]
            cb = self._on_event
            if cb:
                try:
                    cb(ev)
                except Exception as e:  # noqa: BLE001
                    log.warning("input monitor callback failed: %s", e)
        del held

    def _stop_monitor(self) -> None:
        self._on_event = None


_UIA_ROLE = {
    "button": "button", "splitbutton": "button", "edit": "edit", "text": "text", "menuitem": "menuitem",
    "menu": "menu", "menubar": "menu", "checkbox": "checkbox", "radiobutton": "radio", "combobox": "combobox",
    "list": "list", "listitem": "listitem", "tabitem": "tab", "tab": "toolbar", "hyperlink": "link", "tree": "tree",
    "treeitem": "treeitem", "table": "table", "dataitem": "cell", "slider": "slider",
    "scrollbar": "scrollbar", "image": "image", "toolbar": "toolbar", "window": "window", "pane": "pane",
    "header": "header", "headeritem": "header", "statusbar": "statusbar", "progressbar": "progress",
    "spinner": "spin", "document": "document", "group": "pane", "custom": "other", "titlebar": "header",
    "thumb": "other", "separator": "other", "tooltip": "text", "calendar": "table", "appbar": "toolbar",
}


def _hook_event(kind: str, injected, extra_info, delegated: bool = False) -> Optional[dict]:
    """Classifies one low-level hook event. Only mickey's own injections (stamped with MICKEY_MAGIC) are ignored.
    Input injected by someone else -- remote desktop, an on-screen keyboard, a person using assistive software -- is
    a human taking control and must reach the kill switch, so it is *not* marked synthetic.

    `delegated`: injected input that arrived while mickey had handed an action to its NOCA controller (see
    set_delegated_input). NOCA's input can't carry mickey's stamp, so for that short window injected input counts as
    mickey's own. Physical input (injected flag clear) is never delegated and always stops the run."""
    if extra_info == MICKEY_MAGIC or (delegated and injected):
        return None
    return {"kind": kind, "synthetic": False, "injected": bool(injected)}


def _proc_name(pid: int) -> str:
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


user32.VkKeyScanW.argtypes = [ctypes.c_wchar]
user32.VkKeyScanW.restype = ctypes.c_short
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]

_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
# Pointer-returning calls MUST declare restype: ctypes defaults to a 32-bit int and truncates 64-bit addresses (segfault).
_advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
_advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.DWORD)]
_advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
_advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
_advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
_advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]


def _integrity(pid: int) -> int:
    advapi32 = _advapi32
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return 0
    tok = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
            return 0
        size = wintypes.DWORD()
        advapi32.GetTokenInformation(tok, 25, None, 0, ctypes.byref(size))  # TokenIntegrityLevel
        buf = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(tok, 25, buf, size, ctypes.byref(size)):
            return 0
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        count = advapi32.GetSidSubAuthorityCount(ctypes.c_void_p(sid))[0]
        return int(advapi32.GetSidSubAuthority(ctypes.c_void_p(sid), count - 1)[0])
    except Exception:  # noqa: BLE001
        return 0
    finally:
        if tok:
            kernel32.CloseHandle(tok)
        kernel32.CloseHandle(h)


CF_UNICODETEXT = 13
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
user32.EnumClipboardFormats.restype = wintypes.UINT
kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]


def _clipboard_get() -> Optional[str]:
    if not user32.OpenClipboard(None):
        return None
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


_GDI_FORMATS = (2, 3, 9, 14)             # handles, not memory; Windows makes these again from the bitmap data (8, 17)


def _clipboard_save() -> Optional[list]:
    """Everything on the clipboard (text, pictures, files) as [(format, bytes)], or None when it can't all be kept."""
    if not user32.OpenClipboard(None):
        return None
    try:
        out, fmt, total, seen = [], 0, 0, set()
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            seen.add(fmt)
            if fmt in _GDI_FORMATS:
                continue
            h = user32.GetClipboardData(fmt)
            size = kernel32.GlobalSize(h) if h else 0
            total += size
            if total > 200_000_000:
                return None
            p = kernel32.GlobalLock(h) if size else None
            if p:
                try:
                    out.append((fmt, ctypes.string_at(p, size)))
                finally:
                    kernel32.GlobalUnlock(h)
        have = {f for f, _ in out}
        if (seen & {2, 8, 17} and not have & {8, 17}) or (seen & {1, 13} and not have & {1, 13}) or (seen and not out):
            return None                                    # a picture or text is there but can't be read: don't lose it
        return out
    finally:
        user32.CloseClipboard()


def _clipboard_restore(kept: list) -> bool:
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        ok = True
        for fmt, data in kept:
            h = kernel32.GlobalAlloc(0x0002, len(data))
            p = kernel32.GlobalLock(h) if h else None
            if not p:
                ok = False
                continue
            ctypes.memmove(p, data, len(data))
            kernel32.GlobalUnlock(h)
            ok = bool(user32.SetClipboardData(fmt, h)) and ok
        return ok
    finally:
        user32.CloseClipboard()


def _clipboard_clear() -> bool:
    if not user32.OpenClipboard(None):
        return False
    try:
        return bool(user32.EmptyClipboard())
    finally:
        user32.CloseClipboard()


def _clipboard_set(text: str) -> bool:
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(0x0002, size)  # GMEM_MOVEABLE
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, size)
        kernel32.GlobalUnlock(h)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, h))
    finally:
        user32.CloseClipboard()
