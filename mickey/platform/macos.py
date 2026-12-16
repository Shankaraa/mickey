"""macOS adapter: screen capture, mouse, keyboard and windows, via ctypes only.

This is phase 1 of issue #15. It does not need PyObjC.

What works here:
  * screenshots of the screen or a region (Screen Recording permission)
  * mouse move/click/drag/scroll and keyboard text/combos (Accessibility permission)
  * window list, foreground window, point-to-window and focus
  * native overlay window handling (borderless/key windows, fullscreen Spaces, focus restore)
  * `mickey doctor` permission checks and guidance

What deliberately does not work yet:
  * the Accessibility tree and AX actions (phase 2)
  * the event tap, recording, global hotkey and mouse lock (phase 3)
  * the cursor shape (Tier 0; not needed)
  * Retina 2x capture (nominal 1x is used so points and pixels line up)

Coordinates are Quartz global points, origin at the top-left of the main display. Captures use nominal
1x resolution, so one point is one image pixel and element rectangles line up with screenshots. Retina
capture is a later refinement; the capture is resized to the requested rect if macOS still returns 2x.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import subprocess
import sys
import tempfile
import time
from typing import Callable, Optional

from PIL import Image, ImageDraw

from ..core.log import get_logger
from ..core.types import Element, Rect, WindowInfo
from .base import Capabilities, Platform, PlatformError, parse_combo

log = get_logger("platform.macos")

# Tk's deiconify calls [NSApplication activateIgnoringOtherApps:YES], which steals keyboard focus and pulls the
# whole app onto the desktop Space when launched from a fullscreen terminal. We replace that method with a
# guarded version; passive overlays (toast, pill, frame) then stay non-activating, while focus_overlay turns the
# flag on for the command bar and answer cards.
_TK_ACTIVATION: dict = {"installed": False, "cb": None, "orig_fn": None, "allow": False}

# CoreFoundation / CoreGraphics constants (the headers are not importable from ctypes).
CF_STRING_ENCODING_UTF8 = 0x08000100
CF_NUMBER_SINT64 = 4
CF_NUMBER_FLOAT64 = 6
CF_BYTE_ORDER_MASK = 0x7000
CF_BYTE_ORDER_32_LITTLE = 0x2000

CG_WINDOW_LIST_ON_SCREEN_ONLY = 1
CG_WINDOW_LIST_EXCLUDE_DESKTOP = 1 << 4
CG_WINDOW_IMAGE_BOUNDS_IGNORE_FRAMING = 1
CG_WINDOW_IMAGE_NOMINAL_RESOLUTION = 1 << 4

CG_EVENT_LEFT_MOUSE_DOWN = 1
CG_EVENT_LEFT_MOUSE_UP = 2
CG_EVENT_RIGHT_MOUSE_DOWN = 3
CG_EVENT_RIGHT_MOUSE_UP = 4
CG_EVENT_MOUSE_MOVED = 5
CG_EVENT_LEFT_MOUSE_DRAGGED = 6
CG_EVENT_RIGHT_MOUSE_DRAGGED = 7
CG_EVENT_SCROLL_WHEEL = 22
CG_MOUSE_EVENT_CLICK_STATE = 1
CG_KEYBOARD_EVENT_AUTOREPEAT = 8
CG_KEYBOARD_EVENT_KEYCODE = 9
CG_MOUSE_BUTTON_LEFT = 0
CG_MOUSE_BUTTON_RIGHT = 1
CG_SCROLL_UNIT_LINE = 1
CG_SESSION_EVENT_TAP = 1
CG_EVENT_FLAG_SHIFT = 0x00020000
CG_EVENT_FLAG_CONTROL = 0x00040000
CG_EVENT_FLAG_ALT = 0x00080000
CG_EVENT_FLAG_COMMAND = 0x00100000

CGFLOAT = ctypes.c_double


class CGPoint(ctypes.Structure):
    _fields_ = [("x", CGFLOAT), ("y", CGFLOAT)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", CGFLOAT), ("height", CGFLOAT)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


class ProcessSerialNumber(ctypes.Structure):
    _fields_ = [("highLongOfPSN", ctypes.c_uint32), ("lowLongOfPSN", ctypes.c_uint32)]


# ANSI virtual keycodes. parse_combo() canonicalises names (cmd -> super, return -> enter, ...).
_KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "equal": 24, "9": 25, "7": 26, "minus": 27,
    "8": 28, "0": 29, "rightbracket": 30, "o": 31, "u": 32, "leftbracket": 33, "i": 34, "p": 35,
    "enter": 36, "return": 36, "l": 37, "j": 38, "quote": 39, "k": 40, "semicolon": 41, "backslash": 42,
    "comma": 43, "slash": 44, "n": 45, "m": 46, "period": 47, "tab": 48, "space": 49, "grave": 50,
    "backspace": 51, "esc": 53, "escape": 53,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "delete": 117, "forwarddelete": 117,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
    "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}
_SYSTEM_OWNERS = {"window server", "dock", "notification centre", "notification center", "control center",
                  "spotlight", "systemuiserver", "loginwindow", "screenshot"}

def _load(name: str):
    path = ctypes.util.find_library(name)
    if not path:
        raise PlatformError(f"macOS framework {name} isn't available")
    return ctypes.CDLL(path)


def _fn(lib, name: str, restype, argtypes):
    fn = getattr(lib, name)
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


def union_rects(rects: list[Rect]) -> Rect:
    """The smallest rectangle containing every display. Used for a multi-monitor screen_rect()."""
    if not rects:
        return Rect(0, 0, 1920, 1080)
    return Rect(min(r.left for r in rects), min(r.top for r in rects),
                max(r.right for r in rects), max(r.bottom for r in rects))


def fit_to_rect(img: Image.Image, rect: Rect) -> Image.Image:
    """A capture should be exactly the requested rect in points. macOS can hand back 2x on Retina."""
    size = (max(1, rect.width), max(1, rect.height))
    return img if img.size == size else img.resize(size, Image.LANCZOS)


def _raw_mode(alpha: int, bitmap: int, bpp: int = 32) -> tuple[str, str, int]:
    """(PIL mode, PIL raw mode, byte offset) for a CGImage's pixel layout.

    The common screen-capture layout on macOS is premultipliedFirst + 32Little, i.e. BGRA. For 32-bit
    images we always read four bytes per pixel and let capture() convert to RGB, which avoids PIL's
    stride quirk with three-byte BGR. 24-bit images use BGR/RGB directly.
    """
    little = (bitmap & CF_BYTE_ORDER_MASK) == CF_BYTE_ORDER_32_LITTLE
    if bpp == 24:
        return ("RGB", "BGR" if little else "RGB", 0)
    if alpha == 2:          # premultiplied first
        return ("RGBA", "BGRA" if little else "ARGB", 0)
    if alpha == 1:          # premultiplied last
        return ("RGBA", "ABGR" if little else "RGBA", 0)
    if alpha == 4:          # none skip first
        return ("RGBA", "BGRA" if little else "ARGB", 0)
    if alpha == 3:          # none skip last
        return ("RGBA", "ABGR" if little else "RGBA", 0)
    if alpha in (0, 6):     # no alpha at all
        return ("RGBA", "BGRA" if little else "RGBA", 0)
    raise PlatformError(f"unsupported macOS capture layout (alpha {alpha})")


class MacOSPlatform(Platform):
    name = "macos"

    def __init__(self) -> None:
        super().__init__()
        if sys.platform != "darwin":
            raise PlatformError("the macOS adapter only runs on macOS")
        self._cg = _load("CoreGraphics")
        self._cf = _load("CoreFoundation")
        self._ax = _load("ApplicationServices")
        self._carbon = _load("Carbon")
        self._bind()
        self._own_rects: list[Rect] = []
        self._cursor: Optional[tuple[int, int]] = None
        self._buttons_down: set[str] = set()
        self._keys_down: set[int] = set()
        self._last_click: tuple[float, Optional[tuple[int, int]]] = (0.0, None)
        self._click_state = 1
        self._previous_app_pid: Optional[int] = None
        self._objc = None
        self._appkit = None
        self._objc_msg = None

    # --- ctypes bindings -----------------------------------------------------------------------------------
    def _bind(self) -> None:
        cg, cf = self._cg, self._cf
        _fn(cf, "CFArrayGetCount", ctypes.c_long, [ctypes.c_void_p])
        _fn(cf, "CFArrayGetValueAtIndex", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_long])
        _fn(cf, "CFDictionaryGetValue", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p])
        _fn(cf, "CFStringGetCString", ctypes.c_bool, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long,
                                                      ctypes.c_uint32])
        _fn(cf, "CFStringCreateWithCString", ctypes.c_void_p,
            [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32])
        _fn(cf, "CFNumberGetValue", ctypes.c_bool, [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p])
        _fn(cf, "CFBooleanGetValue", ctypes.c_bool, [ctypes.c_void_p])
        _fn(cf, "CFGetTypeID", ctypes.c_long, [ctypes.c_void_p])
        _fn(cf, "CFStringGetTypeID", ctypes.c_long, [])
        _fn(cf, "CFArrayGetTypeID", ctypes.c_long, [])
        _fn(cf, "CFNumberGetTypeID", ctypes.c_long, [])
        _fn(cf, "CFBooleanGetTypeID", ctypes.c_long, [])
        _fn(cf, "CFRetain", ctypes.c_void_p, [ctypes.c_void_p])
        _fn(cf, "CFRelease", None, [ctypes.c_void_p])
        _fn(cf, "CFDataGetBytePtr", ctypes.POINTER(ctypes.c_ubyte), [ctypes.c_void_p])
        _fn(cf, "CFDataGetLength", ctypes.c_long, [ctypes.c_void_p])
        self._cf_true = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")

        _fn(cg, "CGWindowListCopyWindowInfo", ctypes.c_void_p, [ctypes.c_uint32, ctypes.c_uint32])
        _fn(cg, "CGWindowListCreateImage", ctypes.c_void_p,
            [CGRect, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32])
        _fn(cg, "CGRectMakeWithDictionaryRepresentation", ctypes.c_bool,
            [ctypes.c_void_p, ctypes.POINTER(CGRect)])
        _fn(cg, "CGImageGetWidth", ctypes.c_size_t, [ctypes.c_void_p])
        _fn(cg, "CGImageGetHeight", ctypes.c_size_t, [ctypes.c_void_p])
        _fn(cg, "CGImageGetBytesPerRow", ctypes.c_size_t, [ctypes.c_void_p])
        _fn(cg, "CGImageGetBitsPerPixel", ctypes.c_size_t, [ctypes.c_void_p])
        _fn(cg, "CGImageGetBitmapInfo", ctypes.c_uint32, [ctypes.c_void_p])
        _fn(cg, "CGImageGetAlphaInfo", ctypes.c_uint32, [ctypes.c_void_p])
        _fn(cg, "CGImageGetDataProvider", ctypes.c_void_p, [ctypes.c_void_p])
        _fn(cg, "CGDataProviderCopyData", ctypes.c_void_p, [ctypes.c_void_p])
        _fn(cg, "CGGetActiveDisplayList", ctypes.c_int,
            [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)])
        _fn(cg, "CGDisplayBounds", CGRect, [ctypes.c_uint32])
        _fn(cg, "CGEventCreate", ctypes.c_void_p, [ctypes.c_void_p])
        _fn(cg, "CGEventGetLocation", CGPoint, [ctypes.c_void_p])
        _fn(cg, "CGEventCreateMouseEvent", ctypes.c_void_p,
            [ctypes.c_void_p, ctypes.c_uint32, CGPoint, ctypes.c_uint32])
        _fn(cg, "CGEventCreateKeyboardEvent", ctypes.c_void_p,
            [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool])
        _fn(cg, "CGEventCreateScrollWheelEvent", ctypes.c_void_p,
            [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32])
        _fn(cg, "CGEventSetIntegerValueField", None, [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64])
        _fn(cg, "CGEventGetIntegerValueField", ctypes.c_int64, [ctypes.c_void_p, ctypes.c_uint32])
        _fn(cg, "CGEventSetFlags", None, [ctypes.c_void_p, ctypes.c_uint64])
        _fn(cg, "CGEventKeyboardSetUnicodeString", None,
            [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_uint16)])
        _fn(cg, "CGEventPost", None, [ctypes.c_uint32, ctypes.c_void_p])
        _fn(cg, "CGPreflightScreenCaptureAccess", ctypes.c_bool, [])
        _fn(cg, "CGRequestScreenCaptureAccess", ctypes.c_bool, [])
        _fn(cg, "CGPreflightPostEventAccess", ctypes.c_bool, [])
        _fn(cg, "CGRequestPostEventAccess", ctypes.c_bool, [])

        _fn(self._ax, "AXIsProcessTrusted", ctypes.c_bool, [])
        _fn(self._carbon, "GetProcessForPID", ctypes.c_int32,
            [ctypes.c_int32, ctypes.POINTER(ProcessSerialNumber)])
        _fn(self._carbon, "SetFrontProcessWithOptions", ctypes.c_int32,
            [ctypes.POINTER(ProcessSerialNumber), ctypes.c_uint32])

        self._win_keys = {}
        for key in ("kCGWindowNumber", "kCGWindowName", "kCGWindowBounds", "kCGWindowLayer",
                    "kCGWindowOwnerName", "kCGWindowOwnerPID", "kCGWindowAlpha"):
            self._win_keys[key] = ctypes.c_void_p.in_dll(cg, key)

    # --- permissions ---------------------------------------------------------------------------------------
    def _screen_access(self) -> bool:
        return bool(self._cg.CGPreflightScreenCaptureAccess())

    def _post_access(self) -> bool:
        return bool(self._cg.CGPreflightPostEventAccess())

    def _need_input(self) -> None:
        if not self._post_access():
            raise PlatformError("macOS needs Accessibility permission for mouse and keyboard control. "
                                "Grant it to the app you launch Mickey from, then restart that app.")

    def request_permissions(self) -> dict:
        """Ask macOS for each permission. The first call may show a system prompt; the user may still have
        to flip a switch in System Settings (the doctor command opens the right panes)."""
        out = {}
        for name, fn in (("screen", self._cg.CGRequestScreenCaptureAccess),
                         ("post", self._cg.CGRequestPostEventAccess)):
            try:
                out[name] = bool(fn())
            except Exception as e:  # noqa: BLE001 -- a missing OS API is reported, not fatal
                log.debug("macOS permission request %s failed: %s", name, e)
                out[name] = False
        out["accessibility"] = bool(self._ax.AXIsProcessTrusted())
        return out

    # --- accessibility (Tier 1) -----------------------------------------------------------------------------
    def _ax_trusted(self) -> bool:
        try:
            return bool(self._ax.AXIsProcessTrusted())
        except Exception:  # noqa: BLE001 -- no AX is the cautious answer
            return False

    def _ax_str(self, value) -> str:
        if not value:
            return ""
        try:
            if self._cf.CFGetTypeID(value) != self._cf.CFStringGetTypeID():
                return ""
            buf = ctypes.create_string_buffer(8192)
            if self._cf.CFStringGetCString(value, buf, len(buf), CF_STRING_ENCODING_UTF8):
                return buf.value.decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            log.debug("AX string conversion failed: %s", e)
        return ""

    def capabilities(self) -> Capabilities:
        screen = self._screen_access()
        post = self._post_access()
        ax = self._ax_trusted()
        host = os.environ.get("TERM_PROGRAM") or "the app you launch Mickey from"
        notes = [f"macOS · launch app: {host}"]
        if not screen:
            notes.append("Screen Recording is off: grant it to the launch app, then quit and reopen it")
        if not post:
            notes.append("Accessibility is off: mouse/keyboard control needs it")
        if not ax:
            notes.append("Accessibility is off: grant it to the launch app, then quit and reopen it")
        notes.append("Retina captures use nominal 1x resolution")
        return Capabilities(cursor_shape=False, a11y=ax, screenshot=screen, input=post,
                            a11y_actions=False, global_hotkey=False, input_monitor=False, notes=notes)

    def shutdown(self) -> None:
        self.release_all()
        super().shutdown()

    # --- windows --------------------------------------------------------------------------------------------
    def _cfstr(self, d, key) -> str:
        v = self._cf.CFDictionaryGetValue(d, self._win_keys[key])
        if not v:
            return ""
        buf = ctypes.create_string_buffer(1024)
        if not self._cf.CFStringGetCString(v, buf, len(buf), CF_STRING_ENCODING_UTF8):
            return ""
        return buf.value.decode("utf-8", "replace")

    def _cfnum(self, d, key, number_type=CF_NUMBER_SINT64, default=None):
        v = self._cf.CFDictionaryGetValue(d, self._win_keys[key])
        if not v:
            return default
        out = ctypes.c_double() if number_type == CF_NUMBER_FLOAT64 else ctypes.c_longlong()
        if self._cf.CFNumberGetValue(v, number_type, ctypes.byref(out)):
            return out.value
        return default

    def _cfrect(self, d, key) -> Optional[Rect]:
        v = self._cf.CFDictionaryGetValue(d, self._win_keys[key])
        if not v:
            return None
        r = CGRect()
        if not self._cg.CGRectMakeWithDictionaryRepresentation(v, ctypes.byref(r)):
            return None
        return Rect(int(round(r.origin.x)), int(round(r.origin.y)),
                    int(round(r.origin.x + r.size.width)), int(round(r.origin.y + r.size.height)))

    def _window_info(self, d) -> Optional[WindowInfo]:
        num = self._cfnum(d, "kCGWindowNumber")
        if num is None:
            return None
        layer = self._cfnum(d, "kCGWindowLayer", default=0)
        # Normal app windows are layer 0; Tk uses 19 and floating panels sit in between. The menu bar
        # (24) and Dock (20) are system chrome, filtered by owner below; higher layers are system UI.
        if layer is None or layer < 0 or layer > 24:
            return None
        alpha = self._cfnum(d, "kCGWindowAlpha", CF_NUMBER_FLOAT64, 1.0)
        if alpha is None or alpha <= 0:
            return None
        pid = self._cfnum(d, "kCGWindowOwnerPID", default=0) or 0
        if pid == os.getpid():
            return None
        owner = self._cfstr(d, "kCGWindowOwnerName")
        if not owner or owner.lower() in _SYSTEM_OWNERS:
            return None
        rect = self._cfrect(d, "kCGWindowBounds")
        if rect is None or rect.width <= 0 or rect.height <= 0:
            return None
        if num in self.excluded_windows:
            return None
        title = self._cfstr(d, "kCGWindowName") or owner
        return WindowInfo(handle=int(num), title=title, app=owner.lower(), rect=rect, pid=int(pid),
                          wclass=owner)

    def _windows(self) -> list[WindowInfo]:
        arr = self._cg.CGWindowListCopyWindowInfo(CG_WINDOW_LIST_ON_SCREEN_ONLY | CG_WINDOW_LIST_EXCLUDE_DESKTOP, 0)
        if not arr:
            return []
        try:
            n = int(self._cf.CFArrayGetCount(arr))
            out = []
            for i in range(n):
                d = self._cf.CFArrayGetValueAtIndex(arr, i)
                try:
                    w = self._window_info(d)
                except Exception as e:  # noqa: BLE001 -- one odd window must not hide the rest
                    log.debug("couldn't read a macOS window record: %s", e)
                    continue
                if w is not None:
                    out.append(w)
            return out
        finally:
            self._cf.CFRelease(arr)

    def foreground_window(self) -> Optional[WindowInfo]:
        wins = self._windows()
        return wins[0] if wins else None

    def list_windows(self) -> list[WindowInfo]:
        return self._windows()

    def window_at(self, x: int, y: int) -> Optional[WindowInfo]:
        for w in self._windows():
            if w.rect.contains(x, y):
                return w
        return None

    def focus_window(self, window: WindowInfo) -> bool:
        if window is None:
            return False
        psn = ProcessSerialNumber()
        status = self._carbon.GetProcessForPID(int(window.pid), ctypes.byref(psn))
        if status != 0:
            log.debug("GetProcessForPID(%s) failed: %s", window.pid, status)
            return False
        status = self._carbon.SetFrontProcessWithOptions(ctypes.byref(psn), 1)  # front window only
        return status == 0

    def activate(self) -> bool:
        """Bring Mickey's own process to the front. Tk's focus_force only moves focus inside the app;
        the overlay calls this before focusing the command bar."""
        psn = ProcessSerialNumber()
        status = self._carbon.GetProcessForPID(os.getpid(), ctypes.byref(psn))
        if status != 0:
            return False
        return self._carbon.SetFrontProcessWithOptions(ctypes.byref(psn), 0) == 0

    def _init_objc(self) -> None:
        """AppKit/ObjC runtime, lazy: Tk already owns the app by the time the overlay asks for focus."""
        if self._objc is not None:
            return
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        appkit = ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        self._objc, self._appkit, self._objc_msg = objc, appkit, objc.objc_msgSend

    def _sel(self, name: str) -> int:
        return self._objc.sel_registerName(name.encode())

    def _send0(self, obj, sel: str):
        return ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p,
                                                            ctypes.c_void_p))(obj, self._sel(sel))

    def _send_id(self, obj, sel: str, arg):
        return ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                            ctypes.c_ulong))(obj, self._sel(sel), arg)

    def _send_bool(self, obj, sel: str) -> bool:
        return bool(ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                                                 ctypes.c_void_p))(obj, self._sel(sel)))

    def _send_void_bool(self, obj, sel: str, arg: bool) -> None:
        ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                                                     ctypes.c_bool))(obj, self._sel(sel), arg)

    def _send_void_id(self, obj, sel: str, arg) -> None:
        ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                                                     ctypes.c_void_p))(obj, self._sel(sel), arg)

    def _send_void(self, obj, sel: str) -> None:
        ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(None, ctypes.c_void_p,
                                                     ctypes.c_void_p))(obj, self._sel(sel))

    def _send_void_ulong(self, obj, sel: str, arg: int) -> None:
        ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                                                     ctypes.c_ulong))(obj, self._sel(sel), arg)

    def guard_tk_activation(self) -> bool:
        """Suppress Tk's automatic [NSApp activateIgnoringOtherApps:YES] on map. Must run after Tk creates its
        root (AppKit is initialised by Tk). focus_overlay raises the flag when a surface needs the keyboard."""
        if _TK_ACTIVATION["installed"]:
            return True
        try:
            self._init_objc()
            objc = self._objc
            objc.class_getInstanceMethod.restype = ctypes.c_void_p
            objc.class_getInstanceMethod.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            objc.method_setImplementation.restype = ctypes.c_void_p
            objc.method_setImplementation.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            cls = objc.objc_getClass(b"NSApplication")
            # Accessory policy (1): a background utility with no Dock icon. Alongside the guarded activation it
            # lets overlay windows join the active fullscreen Space instead of being confined to the desktop.
            nsapp = self._send0(cls, "sharedApplication")
            ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p,
                                                         ctypes.c_long))(nsapp, self._sel("setActivationPolicy:"), 1)
            method = objc.class_getInstanceMethod(cls, objc.sel_registerName(b"activateIgnoringOtherApps:"))
            if not method:
                return False
            sig = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)

            def guarded(obj, cmd, flag):
                fn = _TK_ACTIVATION["orig_fn"]
                if _TK_ACTIVATION["allow"] and fn is not None:
                    fn(obj, cmd, flag)

            cb = sig(guarded)
            old = objc.method_setImplementation(method, ctypes.cast(cb, ctypes.c_void_p))
            _TK_ACTIVATION.update(installed=True, cb=cb, orig_fn=sig(old), allow=False)
            return True
        except Exception as e:  # noqa: BLE001
            log.debug("macOS activation guard failed: %s", e)
            return False

    def _find_own_window(self, title: str):
        self._init_objc()
        nsapp = self._send0(self._objc.objc_getClass(b"NSApplication"), "sharedApplication")
        windows = self._send0(nsapp, "windows")
        count = int(ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p,
                                                                ctypes.c_void_p))(windows, self._sel("count")))
        for i in range(count):
            window = self._send_id(windows, "objectAtIndex:", i)
            if window and self._ax_str(self._send0(window, "title")) == title:
                return window
        return None

    def borderless(self, win) -> bool:
        """Remove the title bar from a managed Tk window without making it non-key. `overrideredirect` on
        macOS creates a window that cannot become key; a managed window changed to styleMask 0 can."""
        try:
            title = win.title()
        except Exception:  # noqa: BLE001
            return False
        if not title:
            return False
        try:
            window = self._find_own_window(title)
            if window:
                self._send_void_ulong(window, "setStyleMask:", 0)
                return True
        except Exception as e:  # noqa: BLE001
            log.debug("macOS borderless failed: %s", e)
        return False

    def overlay_shown(self, win) -> bool:
        """Tk resets collectionBehavior when it maps a borderless window. Re-assert CanJoinAllSpaces +
        FullScreenAuxiliary after mapping so the overlay shows on the current Space (including a fullscreen
        terminal) instead of the desktop Space."""
        try:
            title = win.title()
        except Exception:  # noqa: BLE001
            return False
        if not title:
            return False
        try:
            window = self._find_own_window(title)
            if window:
                # StatusWindowLevel (25) puts the overlay above fullscreen content. The collection behaviors:
                # CanJoinAllSpaces | Transient | IgnoresCycle | FullScreenAuxiliary | CanJoinAllApplications
                # (the last is macOS 13+), so the overlay belongs to no Space and can join another app's
                # fullscreen Space instead of staying on the desktop.
                self._send_void_ulong(window, "setLevel:", 25)
                behavior = (1 << 0) | (1 << 3) | (1 << 6) | (1 << 8) | (1 << 18)
                self._send_void_ulong(window, "setCollectionBehavior:", behavior)
                self._send_void_ulong(window, "setHidesOnDeactivate:", 0)
                self._remember_previous_app()
                self._send_void(window, "orderFrontRegardless")
                return True
        except Exception as e:  # noqa: BLE001
            log.debug("macOS overlay space behavior failed: %s", e)
        return False

    def _remember_previous_app(self) -> None:
        try:
            self._init_objc()
            ws = self._send0(self._objc.objc_getClass(b"NSWorkspace"), "sharedWorkspace")
            fr = self._send0(ws, "frontmostApplication")
            if fr:
                pid = int(ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p,
                                                                       ctypes.c_void_p))(fr,
                                                                                         self._sel("processIdentifier")))
                if pid and pid != os.getpid():
                    self._previous_app_pid = pid
        except Exception as e:  # noqa: BLE001
            log.debug("macOS previous-app lookup failed: %s", e)

    def restore_focus(self) -> bool:
        """Give keyboard focus back to the app that was frontmost before an overlay took it. Only if we still
        own focus: if the user already clicked elsewhere, leave their choice alone."""
        pid = self._previous_app_pid
        self._previous_app_pid = None
        if not pid:
            return False
        try:
            self._init_objc()
            nsapp = self._send0(self._objc.objc_getClass(b"NSApplication"), "sharedApplication")
            if not self._send_bool(nsapp, "isActive"):
                return False
            cls = self._objc.objc_getClass(b"NSRunningApplication")
            app = ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                               ctypes.c_int32))(
                cls, self._sel("runningApplicationWithProcessIdentifier:"), pid)
            if app:
                return bool(ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                                                         ctypes.c_void_p, ctypes.c_ulong))(
                    app, self._sel("activateWithOptions:"), 2))
        except Exception as e:  # noqa: BLE001
            log.debug("macOS restore focus failed: %s", e)
        return False

    def focus_overlay(self, win) -> bool:
        """Make the Tk overlay's own NSWindow key. `overrideredirect` top-levels otherwise stay behind the
        terminal: Tk focus moves inside the app, but macOS never sends them the physical keystrokes."""
        try:
            title = win.title()
        except Exception:  # noqa: BLE001
            return False
        if not title:
            return False
        self._remember_previous_app()
        self.activate()
        prev = _TK_ACTIVATION["allow"]
        _TK_ACTIVATION["allow"] = True
        try:
            self._init_objc()
            nsapp = self._send0(self._objc.objc_getClass(b"NSApplication"), "sharedApplication")
            try:
                self._send_void_bool(nsapp, "activateIgnoringOtherApps:", True)
            except Exception as e:  # noqa: BLE001
                log.debug("macOS app activation failed: %s", e)
            windows = self._send0(nsapp, "windows")
            count = int(ctypes.cast(self._objc_msg, ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p,
                                                                    ctypes.c_void_p))(windows, self._sel("count")))
            for i in range(count):
                window = self._send_id(windows, "objectAtIndex:", i)
                if not window or not self._send_bool(window, "isVisible"):
                    continue
                if self._ax_str(self._send0(window, "title")) == title:
                    self._send_void_id(window, "makeKeyAndOrderFront:", None)
                    try:
                        self._send_void_bool(nsapp, "activateIgnoringOtherApps:", True)
                    except Exception:  # noqa: BLE001
                        pass
                    return True
        except Exception as e:  # noqa: BLE001 -- focus is best-effort; never break the bar
            log.debug("macOS overlay key-window failed: %s", e)
        finally:
            _TK_ACTIVATION["allow"] = prev
        return False

    def screen_rect(self) -> Rect:
        count = ctypes.c_uint32(0)
        self._cg.CGGetActiveDisplayList(0, None, ctypes.byref(count))
        if not count.value:
            return Rect(0, 0, 1920, 1080)
        ids = (ctypes.c_uint32 * count.value)()
        self._cg.CGGetActiveDisplayList(count.value, ids, ctypes.byref(count))
        return union_rects([Rect(int(round(b.origin.x)), int(round(b.origin.y)),
                                 int(round(b.origin.x + b.size.width)), int(round(b.origin.y + b.size.height)))
                            for b in (self._cg.CGDisplayBounds(ids[i]) for i in range(count.value))])

    def scale_factor(self) -> float:
        return 1.0

    def own_window_rects(self) -> list[Rect]:
        return list(self._own_rects)

    def set_own_rects(self, rects: list[Rect]) -> None:
        self._own_rects = [r if isinstance(r, Rect) else Rect(*r) for r in rects]

    def exclude_window(self, handle) -> None:
        try:
            self.excluded_windows.add(int(handle))
        except (TypeError, ValueError):
            pass

    # --- capture --------------------------------------------------------------------------------------------
    def capture(self, rect: Optional[Rect] = None):
        if not self._screen_access():
            log.debug("macOS Screen Recording permission is off")
            return None
        r = rect or self.screen_rect()
        if r.width <= 0 or r.height <= 0:
            return None
        try:
            img = self._capture_image(r)
        except Exception as e:  # noqa: BLE001 -- the screencapture fallback may still work
            log.debug("fast macOS capture failed: %s", e)
            img = None
        if img is None:
            img = self._screencapture(r)
        if img is None:
            return None
        img = fit_to_rect(img.convert("RGB"), r)
        self._mask_own(img, r)
        return img

    def _capture_image(self, rect: Rect):
        cgrect = CGRect(CGPoint(rect.left, rect.top), CGSize(rect.width, rect.height))
        ref = self._cg.CGWindowListCreateImage(
            cgrect, CG_WINDOW_LIST_ON_SCREEN_ONLY, 0,
            CG_WINDOW_IMAGE_BOUNDS_IGNORE_FRAMING | CG_WINDOW_IMAGE_NOMINAL_RESOLUTION)
        if not ref:
            return None
        try:
            return self._image_from_ref(ref)
        finally:
            self._cf.CFRelease(ref)

    def _image_from_ref(self, ref) -> Optional[Image.Image]:
        w = int(self._cg.CGImageGetWidth(ref))
        h = int(self._cg.CGImageGetHeight(ref))
        if w <= 0 or h <= 0:
            return None
        bpr = int(self._cg.CGImageGetBytesPerRow(ref))
        bpp = int(self._cg.CGImageGetBitsPerPixel(ref))
        alpha = int(self._cg.CGImageGetAlphaInfo(ref))
        bitmap = int(self._cg.CGImageGetBitmapInfo(ref))
        provider = self._cg.CGImageGetDataProvider(ref)
        if not provider:
            return None
        data = self._cg.CGDataProviderCopyData(provider)
        if not data:
            return None
        try:
            ptr = self._cf.CFDataGetBytePtr(data)
            length = int(self._cf.CFDataGetLength(data))
            need = bpr * h
            if not ptr or length < need:
                return None
            raw = ctypes.string_at(ptr, need)
            mode, rawmode, offset = _raw_mode(alpha, bitmap, bpp)
            if offset:
                raw = raw[offset:]
            return Image.frombuffer(mode, (w, h), raw, "raw", rawmode, bpr, 1).copy()
        except PlatformError as e:
            log.debug("capture layout not supported: %s", e)
            return None
        finally:
            self._cf.CFRelease(data)

    def _screencapture(self, rect: Rect) -> Optional[Image.Image]:
        """Fallback when CGWindowListCreateImage refuses: the built-in screencapture tool. It is slower,
        so it is only used when the fast path returns nothing."""
        exe = "/usr/sbin/screencapture"
        if not os.path.exists(exe):
            return None
        fd, path = tempfile.mkstemp(prefix="mickey-", suffix=".png")
        os.close(fd)
        try:
            subprocess.run([exe, "-x", "-R", f"{rect.left},{rect.top},{rect.width},{rect.height}", path],
                           check=False, timeout=10, capture_output=True)
            if os.path.getsize(path) == 0:
                return None
            with Image.open(path) as im:
                return im.copy()
        except (OSError, subprocess.SubprocessError) as e:  # noqa: BLE001
            log.debug("screencapture fallback failed: %s", e)
            return None
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _mask_own(self, img: Image.Image, rect: Rect) -> None:
        if not self._own_rects:
            return
        draw = ImageDraw.Draw(img)
        for own in self._own_rects:
            i = own.intersect(rect)
            if i.area > 0:
                draw.rectangle((i.left - rect.left, i.top - rect.top,
                                i.right - rect.left - 1, i.bottom - rect.top - 1), fill=(127, 127, 127))

    # --- input ----------------------------------------------------------------------------------------------
    def cursor_pos(self) -> tuple[int, int]:
        event = self._cg.CGEventCreate(None)
        if not event:
            return self._cursor or (0, 0)
        try:
            p = self._cg.CGEventGetLocation(event)
            self._cursor = (int(round(p.x)), int(round(p.y)))
            return self._cursor
        finally:
            self._cf.CFRelease(event)

    def _post(self, event) -> None:
        try:
            self._cg.CGEventPost(CG_SESSION_EVENT_TAP, event)
        finally:
            self._cf.CFRelease(event)

    def _move(self, x: int, y: int) -> None:
        self._need_input()
        kind = CG_EVENT_MOUSE_MOVED
        if "left" in self._buttons_down:
            kind = CG_EVENT_LEFT_MOUSE_DRAGGED
        elif "right" in self._buttons_down:
            kind = CG_EVENT_RIGHT_MOUSE_DRAGGED
        event = self._cg.CGEventCreateMouseEvent(
            None, kind, CGPoint(x, y),
            CG_MOUSE_BUTTON_RIGHT if "right" in self._buttons_down else CG_MOUSE_BUTTON_LEFT)
        if not event:
            raise PlatformError("couldn't create a macOS mouse event")
        self._post(event)
        self._cursor = (int(x), int(y))

    def _button(self, button: str, down: bool) -> None:
        self._need_input()
        if button not in ("left", "right"):
            raise PlatformError(f"unsupported mouse button {button!r}")
        x, y = self._cursor or self.cursor_pos()
        now = time.monotonic()
        if down:
            kind = CG_EVENT_LEFT_MOUSE_DOWN if button == "left" else CG_EVENT_RIGHT_MOUSE_DOWN
            same_place = self._last_click[1] == (x, y)
            self._click_state = 2 if same_place and now - self._last_click[0] < 0.35 else 1
            click_state = self._click_state
            self._last_click = (now, (x, y))
            self._buttons_down.add(button)
        else:
            kind = CG_EVENT_LEFT_MOUSE_UP if button == "left" else CG_EVENT_RIGHT_MOUSE_UP
            click_state = self._click_state
            self._buttons_down.discard(button)
        event = self._cg.CGEventCreateMouseEvent(
            None, kind, CGPoint(x, y), CG_MOUSE_BUTTON_LEFT if button == "left" else CG_MOUSE_BUTTON_RIGHT)
        if not event:
            raise PlatformError("couldn't create a macOS mouse event")
        self._cg.CGEventSetIntegerValueField(event, CG_MOUSE_EVENT_CLICK_STATE, click_state)
        self._post(event)

    def _wheel(self, dx: int, dy: int) -> None:
        self._need_input()
        event = self._cg.CGEventCreateScrollWheelEvent(None, CG_SCROLL_UNIT_LINE, 2, int(dy), int(dx))
        if not event:
            raise PlatformError("couldn't create a macOS scroll event")
        self._post(event)

    def _type_text(self, text: str, secret: bool = False) -> None:
        # No clipboard path: passwords and tokens must never land somewhere another app can read. The
        # `secret` flag is accepted for the base class's signature and changes nothing here.
        self._need_input()
        text = str(text).replace("\r\n", "\n").replace("\r", "\n")
        for i, part in enumerate(text.split("\n")):
            if i:
                self._key_combo(["enter"])
            for j, piece in enumerate(part.split("\t")):
                if j:
                    self._key_combo(["tab"])
                self._type_chunk(piece)

    def _type_chunk(self, text: str) -> None:
        if not text:
            return
        encoded = text.encode("utf-16-le")
        units = (ctypes.c_uint16 * (len(encoded) // 2)).from_buffer_copy(encoded)
        down = self._cg.CGEventCreateKeyboardEvent(None, 0, True)
        if not down:
            raise PlatformError("couldn't create a macOS keyboard event")
        try:
            self._cg.CGEventKeyboardSetUnicodeString(down, len(units), units)
            event, down = down, None
            self._post(event)
            up = self._cg.CGEventCreateKeyboardEvent(None, 0, False)
            if up:
                self._post(up)
        finally:
            if down:
                self._cf.CFRelease(down)

    def _keycode(self, key: str) -> int:
        key = key.strip().lower()
        if key in _KEYCODES:
            return _KEYCODES[key]
        raise PlatformError(f"macOS doesn't know the key {key!r}")

    def _key_combo(self, keys) -> None:
        self._need_input()
        if isinstance(keys, str):
            keys = parse_combo(keys)
        mods = [k for k in keys if k in ("ctrl", "alt", "shift", "super")]
        key = keys[-1] if keys else ""
        flags = 0
        if "ctrl" in mods:
            flags |= CG_EVENT_FLAG_CONTROL
        if "alt" in mods:
            flags |= CG_EVENT_FLAG_ALT
        if "shift" in mods:
            flags |= CG_EVENT_FLAG_SHIFT
        if "super" in mods:
            flags |= CG_EVENT_FLAG_COMMAND
        code = self._keycode(key)
        self._keys_down.add(code)
        try:
            down = self._cg.CGEventCreateKeyboardEvent(None, code, True)
            if not down:
                raise PlatformError("couldn't create a macOS keyboard event")
            self._cg.CGEventSetFlags(down, flags)
            self._post(down)
            up = self._cg.CGEventCreateKeyboardEvent(None, code, False)
            if up:
                self._cg.CGEventSetFlags(up, flags)
                self._post(up)
        finally:
            self._keys_down.discard(code)

    def release_all(self) -> None:
        for button in list(self._buttons_down):
            try:
                self._button(button, False)
            except Exception as e:  # noqa: BLE001 -- best effort on an abort path
                log.warning("could not release %s mouse button: %s", button, e)
        for code in list(self._keys_down):
            try:
                event = self._cg.CGEventCreateKeyboardEvent(None, code, False)
                if event:
                    self._post(event)
            except Exception as e:  # noqa: BLE001
                log.warning("could not release key %s: %s", code, e)
        self._buttons_down.clear()
        self._keys_down.clear()

    def read_tree(self, window: WindowInfo, max_elements: int = 300, max_visits: int = 1500,
                  timeout_ms: int = 1500) -> list[Element]:
        return []

    def register_hotkey(self, combo: str, callback: Callable[[], None]) -> bool:
        return False


def permission_panes() -> list[str]:
    """The System Settings panes `mickey doctor` opens on macOS."""
    return ["x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"]
