"""macOS adapter: screen capture, mouse, keyboard, windows, the Accessibility tree and an event tap, via ctypes only.

This covers issue #15's phases 1-3. It does not need PyObjC. Phase 1 (screen, mouse, keyboard, windows) works
without Accessibility; phase 2 reads the AX tree and presses controls through it; phase 3 adds a CGEventTap for
instant stop, recording, the global hotkey and the mouse lock.

What works here:
  * screenshots of the screen or a region (Screen Recording permission)
  * mouse move/click/drag/scroll and keyboard text/combos (Accessibility permission)
  * window list, foreground window, point-to-window and focus
  * the Accessibility tree (Tier 1) and AX press/focus actions
  * a CGEventTap: any physical key/click stops, recording, `ctrl+shift+space`, and mouse lock

What deliberately does not work yet:
  * the cursor shape (Tier 0; not needed)
  * Retina 2x capture (nominal 1x is used so points and pixels line up)

Coordinates are Quartz global points, origin at the top-left of the main display. Captures use nominal
1x resolution, so one point is one image pixel and element rectangles line up with screenshots. Retina
capture is a later refinement; the capture is resized to the requested rect if macOS still returns 2x.
"""

from __future__ import annotations

import atexit
import ctypes
import ctypes.util
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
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
CG_EVENT_KEY_DOWN = 10
CG_EVENT_KEY_UP = 11
CG_EVENT_FLAGS_CHANGED = 12
CG_EVENT_SCROLL_WHEEL = 22
CG_EVENT_SOURCE_USER_DATA = 42  # kCGEventSourceUserData (41 is kCGEventSourceUnixProcessID)
CG_MOUSE_EVENT_CLICK_STATE = 1
CG_KEYBOARD_EVENT_AUTOREPEAT = 8
CG_KEYBOARD_EVENT_KEYCODE = 9
CG_MOUSE_BUTTON_LEFT = 0
CG_MOUSE_BUTTON_RIGHT = 1
CG_SCROLL_UNIT_LINE = 1
CG_SESSION_EVENT_TAP = 1
CG_EVENT_TAP_HEAD_INSERT = 0
CG_EVENT_TAP_DEFAULT = 0
CG_EVENT_TAP_LISTEN_ONLY = 1
CG_EVENT_TAP_DISABLED_BY_TIMEOUT = 0xFFFFFFFE
CG_EVENT_TAP_DISABLED_BY_USER_INPUT = 0xFFFFFFFF
_TAP_EVENTS = (1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 22)
_TAP_MOUSE_EVENTS = {1, 2, 3, 4, 5, 6, 7, 22}
# Stamped into every event we post, so a future event tap can ignore Mickey's own input. The value is
# arbitrary; Windows uses the same idea with dwExtraInfo.
MICKEY_EVENT_MAGIC = 0x4D49434B  # "MICK"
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


_TAP_CALLBACK = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                ctypes.c_void_p)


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
_KEY_NAMES: dict[int, str] = {}
for _name, _code in _KEYCODES.items():
    _KEY_NAMES.setdefault(_code, _name)
_KEY_NAMES.update({55: "super", 56: "shift", 57: "capslock", 58: "alt", 59: "ctrl",
                   60: "shift", 61: "alt", 62: "ctrl", 63: "fn"})

_SYSTEM_OWNERS = {"window server", "dock", "notification centre", "notification center", "control center",
                  "spotlight", "systemuiserver", "loginwindow", "screenshot"}

# AXValue types (AXValueGetType).
AX_VALUE_POINT = 1
AX_VALUE_SIZE = 2
AX_VALUE_RECT = 3

# AX roles → the vocabulary in core/types.py.
_AX_ROLES = {
    "AXButton": "button", "AXMenuButton": "button", "AXDisclosureTriangle": "button",
    "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem",
    "AXMenu": "menu", "AXMenuBar": "menu",
    "AXTextField": "edit", "AXTextArea": "edit", "AXSearchField": "edit", "AXSecureTextField": "edit",
    "AXComboBox": "combobox", "AXPopUpButton": "combobox",
    "AXCheckBox": "checkbox", "AXRadioButton": "radio",
    "AXTab": "tab", "AXTabGroup": "tab",
    "AXLink": "link",
    "AXRow": "listitem", "AXCell": "cell",
    "AXList": "list", "AXOutline": "list", "AXTable": "table",
    "AXColumn": "cell",
    "AXStaticText": "text", "AXHeading": "header",
    "AXImage": "image", "AXToolbar": "toolbar",
    "AXWindow": "window", "AXSheet": "dialog", "AXDialog": "dialog",
    "AXScrollArea": "pane", "AXScrollBar": "scrollbar",
    "AXSlider": "slider", "AXProgressIndicator": "progress",
    "AXSpinButton": "spin", "AXIncrementor": "spin",
    "AXGroup": "pane", "AXSplitGroup": "pane", "AXLayoutArea": "pane",
    "AXWebArea": "document", "AXDocument": "document",
    "AXStatusBar": "statusbar",
}

_AX_PRESS_ROLES = {"button", "menuitem", "checkbox", "radio", "tab", "link", "listitem", "cell", "icon",
                   "treeitem", "combobox"}
_AX_CONTAINER_ROLES = {"window", "pane", "toolbar", "list", "table", "scrollbar", "progress", "other"}

_AX_ATTRIBUTES = {
    "role": "AXRole", "title": "AXTitle", "description": "AXDescription", "role_description": "AXRoleDescription",
    "value": "AXValue", "placeholder": "AXPlaceholderValue", "identifier": "AXIdentifier",
    "enabled": "AXEnabled", "focused": "AXFocused", "position": "AXPosition", "size": "AXSize", "frame": "AXFrame",
    "title_ui": "AXTitleUIElement",
    "children": "AXChildren", "contents": "AXContents", "rows": "AXRows", "columns": "AXColumns",
    "visible_children": "AXVisibleChildren", "children_in_nav": "AXChildrenInNavigationOrder",
    "disclosed_rows": "AXDisclosedRows",
    "focused_window": "AXFocusedWindow", "main_window": "AXMainWindow", "windows": "AXWindows",
    "frontmost": "AXFrontmost", "focused_ui": "AXFocusedUIElement", "selected_text": "AXSelectedText",
}
_AX_ACTIONS = {"press": "AXPress", "raise": "AXRaise", "confirm": "AXConfirm", "cancel": "AXCancel",
               "show_menu": "AXShowMenu"}
_AX_SKIP_RAW = {"AXApplication", "AXWindow", "AXGroup", "AXSplitGroup", "AXScrollArea", "AXToolbar",
                "AXList", "AXOutline", "AXTable", "AXMenu", "AXMenuBar", "AXTabGroup", "AXSplitter",
                "AXProgressIndicator", "AXScrollBar", "AXLayoutArea", "AXRadioGroup", "AXUnknown"}
_AX_UNNAMED_OK = {"button", "checkbox", "radio", "tab", "link", "icon", "menuitem", "combobox", "edit"}
_AX_GENERIC_NAMES = {"button", "menu item", "checkbox", "radio button", "tab", "link", "combo box", "text",
                     "image", "dialog", "group", "outline row", "column", "row", "scroll area", "toolbar",
                     "window", "menu"}


def ax_role(raw: str) -> str:
    return _AX_ROLES.get(raw or "", "other")


def ax_should_include(fields: dict) -> bool:
    """Whether an AX node is worth putting in the merged element list.

    Containers are skipped (their children are walked), but unnamed buttons, icons and fields stay because
    OCR may name them later or the user may point at them.
    """
    raw = fields.get("role") or ""
    role = ax_role(raw)
    if raw in _AX_SKIP_RAW or role in _AX_CONTAINER_ROLES:
        return False
    if not fields.get("rect"):
        return False
    rect = fields["rect"]
    if rect.width <= 0 or rect.height <= 0:
        return False
    if not (fields.get("name") or fields.get("value")):
        return role in _AX_UNNAMED_OK
    return True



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
        self._ax_refs: dict[tuple, int] = {}
        self._ax_strings: dict[str, int] = {}
        self._tap = None
        self._tap_source = None
        self._tap_runloop = None
        self._tap_ready = threading.Event()
        self._tap_cb = None
        self._tap_can_modify = False
        self._tap_error = ""
        self._monitor_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._events: queue.Queue = queue.Queue(maxsize=4096)
        self._hotkey_key = ""
        self._hotkey_mods: set[str] = set()
        self._hotkey_cb: Optional[Callable[[], None]] = None
        self._mouse_lock = False
        self._mouse_associated = True
        self._lock_timer: Optional[threading.Timer] = None
        self._last_physical_pos: Optional[tuple[int, int]] = None
        self._monitor_running = False
        self._previous_app_pid: Optional[int] = None
        self._objc = None
        self._appkit = None
        self._objc_msg = None
        atexit.register(self._restore_association)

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
        _fn(cg, "CGEventTapCreate", ctypes.c_void_p,
            [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64, ctypes.c_void_p,
             ctypes.c_void_p])
        _fn(cg, "CGEventTapEnable", None, [ctypes.c_void_p, ctypes.c_bool])
        _fn(cg, "CGAssociateMouseAndMouseCursorPosition", ctypes.c_int32, [ctypes.c_bool])
        _fn(cg, "CGEventGetType", ctypes.c_uint32, [ctypes.c_void_p])
        _fn(cg, "CGEventGetFlags", ctypes.c_uint64, [ctypes.c_void_p])
        _fn(cf, "CFMachPortCreateRunLoopSource", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p,
                                                                   ctypes.c_long])
        _fn(cf, "CFRunLoopGetCurrent", ctypes.c_void_p, [])
        _fn(cf, "CFRunLoopAddSource", None, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p])
        _fn(cf, "CFRunLoopRun", None, [])
        _fn(cf, "CFRunLoopStop", None, [ctypes.c_void_p])
        _fn(cf, "CFRunLoopWakeUp", None, [ctypes.c_void_p])
        self._common_modes = ctypes.c_void_p.in_dll(cf, "kCFRunLoopCommonModes")
        _fn(cg, "CGPreflightScreenCaptureAccess", ctypes.c_bool, [])
        _fn(cg, "CGRequestScreenCaptureAccess", ctypes.c_bool, [])
        _fn(cg, "CGPreflightPostEventAccess", ctypes.c_bool, [])
        _fn(cg, "CGRequestPostEventAccess", ctypes.c_bool, [])
        _fn(cg, "CGPreflightListenEventAccess", ctypes.c_bool, [])
        _fn(cg, "CGRequestListenEventAccess", ctypes.c_bool, [])

        _fn(self._ax, "AXIsProcessTrusted", ctypes.c_bool, [])
        _fn(self._ax, "AXIsProcessTrustedWithOptions", ctypes.c_bool, [ctypes.c_void_p])
        _fn(self._ax, "AXUIElementCreateApplication", ctypes.c_void_p, [ctypes.c_int32])
        _fn(self._ax, "AXUIElementCreateSystemWide", ctypes.c_void_p, [])
        _fn(self._ax, "AXUIElementCopyAttributeValue", ctypes.c_int32,
            [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)])
        _fn(self._ax, "AXUIElementCopyActionNames", ctypes.c_int32,
            [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)])
        _fn(self._ax, "AXUIElementPerformAction", ctypes.c_int32, [ctypes.c_void_p, ctypes.c_void_p])
        _fn(self._ax, "AXUIElementSetAttributeValue", ctypes.c_int32,
            [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p])
        _fn(self._ax, "AXUIElementCopyElementAtPosition", ctypes.c_int32,
            [ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.POINTER(ctypes.c_void_p)])
        _fn(self._ax, "AXUIElementSetMessagingTimeout", ctypes.c_int32, [ctypes.c_void_p, ctypes.c_float])
        _fn(self._ax, "AXUIElementGetTypeID", ctypes.c_long, [])
        _fn(self._ax, "AXValueGetTypeID", ctypes.c_long, [])
        _fn(self._ax, "AXValueGetType", ctypes.c_int32, [ctypes.c_void_p])
        _fn(self._ax, "AXValueGetValue", ctypes.c_bool, [ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p])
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
                         ("post", self._cg.CGRequestPostEventAccess),
                         ("listen", self._cg.CGRequestListenEventAccess)):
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

    def _ax_name(self, name: str):
        """A cached CFString for an attribute/action name. Released in shutdown()."""
        ref = self._ax_strings.get(name)
        if ref:
            return ref
        ref = self._cf.CFStringCreateWithCString(None, name.encode("utf-8"), CF_STRING_ENCODING_UTF8)
        if ref:
            self._ax_strings[name] = ref
        return ref

    def _ax_release(self, ref) -> None:
        if ref:
            self._cf.CFRelease(ref)

    def _ax_clear_refs(self) -> None:
        for ref in self._ax_refs.values():
            self._ax_release(ref)
        self._ax_refs.clear()

    def _ax_get(self, ref, key: str):
        """A retained attribute value, or None. The caller owns and releases it."""
        name = _AX_ATTRIBUTES.get(key)
        if not name or not ref:
            return None
        cfname = self._ax_name(name)
        if not cfname:
            return None
        value = ctypes.c_void_p()
        try:
            err = self._ax.AXUIElementCopyAttributeValue(ref, cfname, ctypes.byref(value))
        except Exception as e:  # noqa: BLE001
            log.debug("AX attribute %s failed: %s", key, e)
            return None
        return value.value if err == 0 and value.value else None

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

    def _ax_get_str(self, ref, key: str) -> str:
        value = self._ax_get(ref, key)
        try:
            return self._ax_str(value)
        finally:
            self._ax_release(value)

    def _ax_get_bool(self, ref, key: str) -> Optional[bool]:
        value = self._ax_get(ref, key)
        if not value:
            return None
        try:
            tid = self._cf.CFGetTypeID(value)
            if tid == self._cf.CFBooleanGetTypeID():
                return bool(self._cf.CFBooleanGetValue(value))
            if tid == self._cf.CFNumberGetTypeID():
                n = ctypes.c_double()
                if self._cf.CFNumberGetValue(value, CF_NUMBER_FLOAT64, ctypes.byref(n)):
                    return bool(n.value)
        except Exception as e:  # noqa: BLE001
            log.debug("AX bool conversion failed: %s", e)
        finally:
            self._ax_release(value)
        return None

    def _ax_value_text(self, value, role: str) -> str:
        if not value:
            return ""
        try:
            tid = self._cf.CFGetTypeID(value)
            if tid == self._cf.CFStringGetTypeID():
                return self._ax_str(value)[:2000]
            if tid == self._cf.CFNumberGetTypeID():
                n = ctypes.c_double()
                if self._cf.CFNumberGetValue(value, CF_NUMBER_FLOAT64, ctypes.byref(n)):
                    return str(int(n.value)) if float(n.value).is_integer() else f"{n.value:g}"
            if tid == self._cf.CFBooleanGetTypeID():
                on = bool(self._cf.CFBooleanGetValue(value))
                return ("on" if on else "off") if role in ("checkbox", "radio") else ("1" if on else "0")
        except Exception as e:  # noqa: BLE001
            log.debug("AX value conversion failed: %s", e)
        return ""

    def _ax_actions(self, ref) -> list[str]:
        arr = ctypes.c_void_p()
        try:
            if self._ax.AXUIElementCopyActionNames(ref, ctypes.byref(arr)) != 0 or not arr.value:
                return []
            out = []
            for i in range(int(self._cf.CFArrayGetCount(arr.value))):
                name = self._ax_str(self._cf.CFArrayGetValueAtIndex(arr.value, i))
                if name.startswith("AX") and "\n" not in name and len(name) <= 40:
                    out.append(name)
                if len(out) >= 16:
                    break
            return out
        except Exception as e:  # noqa: BLE001
            log.debug("AX actions failed: %s", e)
            return []
        finally:
            self._ax_release(arr.value)

    def _ax_point(self, value):
        if not value or self._cf.CFGetTypeID(value) != self._ax.AXValueGetTypeID():
            return None
        if self._ax.AXValueGetType(value) != AX_VALUE_POINT:
            return None
        p = CGPoint()
        return (p.x, p.y) if self._ax.AXValueGetValue(value, AX_VALUE_POINT, ctypes.byref(p)) else None

    def _ax_size(self, value):
        if not value or self._cf.CFGetTypeID(value) != self._ax.AXValueGetTypeID():
            return None
        if self._ax.AXValueGetType(value) != AX_VALUE_SIZE:
            return None
        s = CGSize()
        return (s.width, s.height) if self._ax.AXValueGetValue(value, AX_VALUE_SIZE, ctypes.byref(s)) else None

    def _ax_rect_value(self, value) -> Optional[Rect]:
        if not value or self._cf.CFGetTypeID(value) != self._ax.AXValueGetTypeID():
            return None
        if self._ax.AXValueGetType(value) != AX_VALUE_RECT:
            return None
        r = CGRect()
        if not self._ax.AXValueGetValue(value, AX_VALUE_RECT, ctypes.byref(r)):
            return None
        return Rect(int(round(r.origin.x)), int(round(r.origin.y)),
                    int(round(r.origin.x + r.size.width)), int(round(r.origin.y + r.size.height)))

    def _ax_rect(self, ref) -> Optional[Rect]:
        pos = self._ax_get(ref, "position")
        size = self._ax_get(ref, "size")
        try:
            p, s = self._ax_point(pos), self._ax_size(size)
            if p and s:
                return Rect(int(round(p[0])), int(round(p[1])),
                            int(round(p[0] + s[0])), int(round(p[1] + s[1])))
        finally:
            self._ax_release(pos)
            self._ax_release(size)
        frame = self._ax_get(ref, "frame")
        try:
            return self._ax_rect_value(frame)
        finally:
            self._ax_release(frame)

    def _ax_fields(self, ref) -> Optional[dict]:
        raw = self._ax_get_str(ref, "role")
        if not raw:
            return None
        role = ax_role(raw)
        title = self._ax_get_str(ref, "title")
        desc = self._ax_get_str(ref, "description")
        role_desc = self._ax_get_str(ref, "role_description")
        placeholder = self._ax_get_str(ref, "placeholder")
        value_ref = self._ax_get(ref, "value")
        try:
            value = self._ax_value_text(value_ref, role)
        finally:
            self._ax_release(value_ref)
        identifier = self._ax_get_str(ref, "identifier")
        name = title or desc
        if not name and role == "text":
            name = value
        if not name and role == "edit":
            name = placeholder
        if not name and role in ("button", "checkbox", "radio", "tab", "link", "menuitem", "combobox",
                                 "image", "dialog") and role_desc.lower() not in _AX_GENERIC_NAMES:
            name = role_desc
        if not name and not value:
            title_ui = self._ax_get(ref, "title_ui")
            if title_ui:
                try:
                    if self._cf.CFGetTypeID(title_ui) == self._ax.AXUIElementGetTypeID():
                        name = self._ax_get_str(title_ui, "title") or self._ax_get_str(title_ui, "description")
                        if not name:
                            tv = self._ax_get(title_ui, "value")
                            try:
                                name = self._ax_value_text(tv, role)
                            finally:
                                self._ax_release(tv)
                finally:
                    self._ax_release(title_ui)
        enabled = self._ax_get_bool(ref, "enabled")
        focused = self._ax_get_bool(ref, "focused")
        return {"role": raw, "title": title, "description": desc, "role_description": role_desc,
                "placeholder": placeholder, "name": name[:300], "value": value, "identifier": identifier,
                "enabled": True if enabled is None else enabled, "focused": bool(focused),
                "rect": self._ax_rect(ref), "actions": self._ax_actions(ref) if role in _AX_PRESS_ROLES else []}

    def _ax_element(self, fields: dict) -> Element:
        role = ax_role(fields["role"])
        rect = fields["rect"]
        extra = {"actions": fields.get("actions", []), "ax_role": fields["role"],
                 "ax_key": (role, fields.get("name", ""), tuple(rect.to_list()), fields.get("identifier", ""))}
        if fields["role"] == "AXSecureTextField":
            extra["password"] = True
        return Element(id="", role=role, name=fields.get("name", ""), rect=rect,
                       source="a11y", value=fields.get("value", ""),
                       enabled=bool(fields.get("enabled", True)), focused=bool(fields.get("focused", False)),
                       automation_id=fields.get("identifier", ""), native_role=fields["role"], extra=extra)

    def _ax_children(self, ref) -> list[int]:
        """Retained AX children. Children arrays are borrowed, so each one is retained before the array goes."""
        for key in ("children", "contents", "rows", "columns", "visible_children", "children_in_nav",
                    "disclosed_rows"):
            arr = self._ax_get(ref, key)
            if not arr:
                continue
            out, seen = [], set()
            try:
                n = int(self._cf.CFArrayGetCount(arr))
                for i in range(min(n, 1000)):
                    child = self._cf.CFArrayGetValueAtIndex(arr, i)
                    if not child or self._cf.CFGetTypeID(child) != self._ax.AXUIElementGetTypeID():
                        continue
                    ident = int(child)
                    if ident in seen:
                        continue
                    seen.add(ident)
                    self._cf.CFRetain(child)
                    out.append(child)
            finally:
                self._ax_release(arr)
            if out:
                return out
        return []

    @staticmethod
    def _ax_key(el: Element) -> tuple:
        cached = (el.extra or {}).get("ax_key")
        if cached:
            return (cached[0], cached[1], tuple(cached[2]), cached[3])
        return (el.role, el.name, tuple(el.rect.to_list()), el.automation_id)

    def _ax_store(self, el: Element, ref) -> None:
        """Take ownership of an AX ref for a later click. Replaces any old ref with the same key."""
        key = self._ax_key(el)
        old = self._ax_refs.get(key)
        if old is not None and old != ref:
            self._ax_release(old)
        self._ax_refs[key] = ref

    def _ax_matches_window(self, ref, window: WindowInfo) -> bool:
        if window is None:
            return True
        title = self._ax_get_str(ref, "title")
        if title and window.title and title.casefold() == window.title.casefold():
            return True
        r = self._ax_rect(ref)
        return bool(r and r.iou(window.rect) >= 0.85)

    def _ax_window(self, app, window: WindowInfo):
        """The retained AXWindowRef for `window`, preferring the focused window, then a matching one."""
        cands = []
        focused = self._ax_get(app, "focused_window")
        if focused:
            cands.append(focused)
        main = self._ax_get(app, "main_window")
        if main and all(int(main) != int(c) for c in cands):
            cands.append(main)
        else:
            self._ax_release(main)
        arr = self._ax_get(app, "windows")
        if arr:
            try:
                for i in range(int(self._cf.CFArrayGetCount(arr))):
                    child = self._cf.CFArrayGetValueAtIndex(arr, i)
                    if child and self._cf.CFGetTypeID(child) == self._ax.AXUIElementGetTypeID() \
                            and all(int(child) != int(c) for c in cands):
                        self._cf.CFRetain(child)
                        cands.append(child)
            finally:
                self._ax_release(arr)
        if not cands:
            return None
        for c in cands:
            if self._ax_matches_window(c, window):
                for other in cands:
                    if other != c:
                        self._ax_release(other)
                return c
        chosen = cands[0]
        for other in cands[1:]:
            self._ax_release(other)
        return chosen

    def _ax_app(self, window: WindowInfo):
        if window is None or not window.pid:
            return None
        try:
            return self._ax.AXUIElementCreateApplication(int(window.pid)) or None
        except Exception as e:  # noqa: BLE001
            log.debug("AX application for pid %s failed: %s", window.pid, e)
            return None

    def _ax_action(self, key: str):
        return self._ax_name(_AX_ACTIONS.get(key, key))

    def _ax_perform(self, ref, key: str) -> int:
        action = self._ax_action(key)
        if not action:
            return -1
        try:
            return int(self._ax.AXUIElementPerformAction(ref, action))
        except Exception as e:  # noqa: BLE001
            log.debug("AX action %s failed: %s", key, e)
            return -1

    def _ax_set(self, ref, key: str, value) -> bool:
        name = _AX_ATTRIBUTES.get(key) or key
        cfname = self._ax_name(name)
        if not cfname:
            return False
        try:
            return int(self._ax.AXUIElementSetAttributeValue(ref, cfname, value)) == 0
        except Exception as e:  # noqa: BLE001
            log.debug("AX set %s failed: %s", key, e)
            return False

    def read_tree(self, window: WindowInfo, max_elements: int = 300, max_visits: int = 1500,
                  timeout_ms: int = 1500) -> list[Element]:
        """The AX tree for `window`, capped by element count, visits and time. Empty when AX isn't trusted."""
        if window is None or not self._ax_trusted():
            return []
        app = self._ax_app(window)
        if not app:
            return []
        queue = deque()
        try:
            self._ax.AXUIElementSetMessagingTimeout(app, max(0.5, timeout_ms / 1000.0))
            root = self._ax_window(app, window)
            if not root:
                return []
            self._ax_clear_refs()
            out: list[Element] = []
            queue.append((root, 0))
            seen: set[int] = set()
            deadline = time.monotonic() + max(0.3, timeout_ms / 1000.0)
            visits = 0
            while queue and len(out) < max_elements and visits < max_visits and time.monotonic() < deadline:
                ref, depth = queue.popleft()
                visits += 1
                ident = int(ref)
                if ident in seen:
                    self._ax_release(ref)
                    continue
                seen.add(ident)
                fields = self._ax_fields(ref)
                children = self._ax_children(ref) if depth < 40 else []
                if fields and ax_should_include(fields):
                    el = self._ax_element(fields)
                    out.append(el)
                    self._ax_store(el, ref)       # cache takes ownership
                else:
                    self._ax_release(ref)
                if depth < 40 and len(out) < max_elements and visits < max_visits and time.monotonic() < deadline:
                    queue.extend((child, depth + 1) for child in children)
                else:
                    for child in children:
                        self._ax_release(child)
            while queue:
                self._ax_release(queue.popleft()[0])
            return out
        except Exception as e:  # noqa: BLE001 -- AX is an aid; OCR is the fallback
            while queue:
                self._ax_release(queue.popleft()[0])
            log.debug("AX tree read failed: %s", e)
            return []
        finally:
            self._ax_release(app)

    def element_at(self, x: int, y: int) -> Optional[Element]:
        """The actionable AX element under a screen point, or None when it is only a container."""
        if not self._ax_trusted():
            return None
        system = self._ax.AXUIElementCreateSystemWide()
        if not system:
            return None
        try:
            self._ax.AXUIElementSetMessagingTimeout(system, 0.6)
            ref = ctypes.c_void_p()
            if self._ax.AXUIElementCopyElementAtPosition(system, float(x), float(y), ctypes.byref(ref)) != 0 \
                    or not ref.value:
                return None
            try:
                fields = self._ax_fields(ref.value)
                return self._ax_element(fields) if fields and ax_should_include(fields) else None
            finally:
                self._ax_release(ref.value)
        except Exception as e:  # noqa: BLE001
            log.debug("AX element_at failed: %s", e)
            return None
        finally:
            self._ax_release(system)

    def selected_text(self) -> str:
        """The focused app's selected text, used as context when the command bar opens."""
        if not self._ax_trusted():
            return ""
        system = self._ax.AXUIElementCreateSystemWide()
        if not system:
            return ""
        try:
            self._ax.AXUIElementSetMessagingTimeout(system, 0.6)
            focused = self._ax_get(system, "focused_ui")
            if not focused:
                return ""
            try:
                return self._ax_get_str(focused, "selected_text")
            finally:
                self._ax_release(focused)
        except Exception as e:  # noqa: BLE001
            log.debug("AX selected_text failed: %s", e)
            return ""
        finally:
            self._ax_release(system)

    def wait_for_typing_focus(self, el: Optional[Element], timeout: float = 0.5) -> None:
        """Wait after a click before typing. Custom search bars and Catalyst/Electron fields animate focus and
        silently drop keys sent in the first 100-300 ms; poll AX focused (when available) with a safe minimum."""
        start = time.monotonic()
        deadline = start + max(0.25, timeout)
        ref = None
        if el is not None:
            try:
                ref = self._ax_refs.get(self._ax_key(el))
            except Exception:  # noqa: BLE001
                ref = None
        while time.monotonic() < deadline:
            if ref is not None and self._ax_get_bool(ref, "focused"):
                break
            time.sleep(0.04)
        settle = 0.25 - (time.monotonic() - start)
        if settle > 0:
            time.sleep(settle)

    def act_on_element(self, el: Element, action, guard) -> bool:
        """Press a control through AX when that is more faithful than a synthetic click. Typing stays with
        CGEvent (AXValue replaces a field's whole contents). Returning False means "use the normal path"."""
        if not self._ax_trusted() or el is None:
            return False
        ref = self._ax_refs.get(self._ax_key(el))
        if not ref:
            return False
        if action.type == "type":
            if el.role in ("edit", "document", "combobox"):
                guard()
                self._ax_set(ref, "focused", self._cf_true)
            return False
        if action.type != "click" or el.role not in _AX_PRESS_ROLES:
            return False
        actions = el.extra.get("actions") or self._ax_actions(ref)
        if actions and "AXPress" not in actions:
            return False
        guard()
        return self._ax_perform(ref, "press") == 0

    def capabilities(self) -> Capabilities:
        screen = self._screen_access()
        post = self._post_access()
        listen = bool(self._cg.CGPreflightListenEventAccess())
        ax = self._ax_trusted()
        tap_ok = bool(listen)
        host = os.environ.get("TERM_PROGRAM") or "the app you launch Mickey from"
        notes = [f"macOS · launch app: {host}"]
        if not screen:
            notes.append("Screen Recording is off: grant it to the launch app, then quit and reopen it")
        if not post:
            notes.append("Accessibility is off: mouse/keyboard control needs it")
        if not ax:
            notes.append("Accessibility is off: the AX tree and AX actions are unavailable")
        if not tap_ok:
            notes.append("Input Monitoring is off: the event tap (instant stop, recording, hotkey, mouse lock) "
                         "is unavailable")
        notes.append("Retina captures use nominal 1x resolution")
        return Capabilities(cursor_shape=False, a11y=ax, screenshot=screen, input=post,
                            a11y_actions=ax, global_hotkey=tap_ok, input_monitor=tap_ok, notes=notes)

    def shutdown(self) -> None:
        self.set_input_lock(False)
        self._stop_monitor()
        self._ax_clear_refs()
        for ref in self._ax_strings.values():
            self._ax_release(ref)
        self._ax_strings.clear()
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
        if self._ax_trusted():
            app = self._ax_app(window)
            if app:
                root = self._ax_window(app, window)
                try:
                    if root and self._ax_perform(root, "raise") == 0:
                        self._ax_set(app, "frontmost", self._cf_true)
                        return True
                finally:
                    self._ax_release(root)
                    self._ax_release(app)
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

    def _stamp(self, event) -> None:
        self._cg.CGEventSetIntegerValueField(event, CG_EVENT_SOURCE_USER_DATA, MICKEY_EVENT_MAGIC)

    def _post(self, event) -> None:
        try:
            self._stamp(event)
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
        if self._mouse_lock:
            self.set_input_lock(False)
        else:
            self._force_association()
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

    # --- input monitoring, hotkey and mouse lock (phase 3) ---------------------------------------------------
    def _ensure_monitor(self) -> bool:
        if self._tap is not None and self._monitor_running:
            return True
        if self._tap is not None:
            self._stop_monitor()
        ok = self._start_monitor(self._dispatch_input)
        if ok:
            self._monitor_running = True
        return ok

    def _start_monitor(self, dispatch) -> bool:
        if self._tap is not None:
            return True
        self._tap_ready.clear()
        self._tap_error = ""
        mask = sum(1 << t for t in _TAP_EVENTS)
        self._tap_cb = _TAP_CALLBACK(self._on_tap_event)
        tap = None
        for option in (CG_EVENT_TAP_DEFAULT, CG_EVENT_TAP_LISTEN_ONLY):
            try:
                tap = self._cg.CGEventTapCreate(CG_SESSION_EVENT_TAP, CG_EVENT_TAP_HEAD_INSERT, option, mask,
                                                self._tap_cb, None)
            except Exception as e:  # noqa: BLE001
                log.warning("macOS event tap (%s) failed: %s", option, e)
                tap = None
            if tap:
                self._tap = tap
                self._tap_can_modify = option == CG_EVENT_TAP_DEFAULT
                break
        if not tap:
            self._tap_cb = None
            log.warning("macOS input monitoring needs Accessibility/Input Monitoring permission")
            return False
        self._events = queue.Queue(maxsize=4096)
        self._last_physical_pos = None
        self._worker_thread = threading.Thread(target=self._drain_events, name="macos-input", daemon=True)
        self._worker_thread.start()
        self._monitor_thread = threading.Thread(target=self._run_tap, name="macos-tap", daemon=True)
        self._monitor_thread.start()
        if not self._tap_ready.wait(2.0) or self._tap_error:
            log.warning("macOS event tap didn't start: %s", self._tap_error or "timeout")
            self._stop_monitor()
            return False
        return True

    def _run_tap(self) -> None:
        rl = None
        try:
            rl = self._cf.CFRunLoopGetCurrent()
            self._tap_runloop = rl
            source = self._cf.CFMachPortCreateRunLoopSource(None, self._tap, 0)
            self._tap_source = source
            if not source:
                raise RuntimeError("couldn't create the macOS run-loop source")
            self._cf.CFRunLoopAddSource(rl, source, self._common_modes)
            self._cg.CGEventTapEnable(self._tap, True)
        except Exception as e:  # noqa: BLE001
            self._tap_error = str(e)
            log.warning("macOS event tap thread failed: %s", e)
        finally:
            self._tap_ready.set()
            if rl is not None and not self._tap_error:
                self._cf.CFRunLoopRun()

    def _stop_monitor(self) -> None:
        rl = self._tap_runloop
        if rl is not None:
            try:
                self._cf.CFRunLoopStop(rl)
                self._cf.CFRunLoopWakeUp(rl)
            except Exception as e:  # noqa: BLE001
                log.debug("could not stop macOS run loop: %s", e)
        th = self._monitor_thread
        if th is not None and th.is_alive():
            th.join(timeout=2)
        if self._worker_thread is not None:
            try:
                self._events.put_nowait(None)
            except queue.Full:
                pass
            if self._worker_thread.is_alive():
                self._worker_thread.join(timeout=2)
        if self._tap is not None:
            try:
                self._cg.CGEventTapEnable(self._tap, False)
            except Exception as e:  # noqa: BLE001
                log.debug("could not disable macOS event tap: %s", e)
            self._cf.CFRelease(self._tap)
            self._tap = None
        if self._tap_source is not None:
            self._cf.CFRelease(self._tap_source)
            self._tap_source = None
        self._tap_runloop = None
        self._tap_cb = None
        self._tap_can_modify = False
        self._monitor_thread = None
        self._worker_thread = None
        self._monitor_running = False

    def stop_input_monitor(self, on_event: Optional[Callable[[dict], None]] = None) -> None:
        """Base-class listener removal, but keep the tap alive while a hotkey or mouse lock needs it."""
        listeners = self.__dict__.setdefault("_listeners", [])
        if on_event is None:
            listeners.clear()
        elif on_event in listeners:
            listeners.remove(on_event)
        if not listeners and not self._hotkey_key and not self._mouse_lock:
            self._monitor_running = False
            self._stop_monitor()

    def _is_synthetic(self, event) -> bool:
        try:
            return int(self._cg.CGEventGetIntegerValueField(event, CG_EVENT_SOURCE_USER_DATA)) == MICKEY_EVENT_MAGIC
        except Exception:  # noqa: BLE001
            return False

    def _mods(self, event) -> list[str]:
        try:
            flags = int(self._cg.CGEventGetFlags(event))
        except Exception:  # noqa: BLE001
            return []
        out = []
        if flags & CG_EVENT_FLAG_CONTROL:
            out.append("ctrl")
        if flags & CG_EVENT_FLAG_ALT:
            out.append("alt")
        if flags & CG_EVENT_FLAG_SHIFT:
            out.append("shift")
        if flags & CG_EVENT_FLAG_COMMAND:
            out.append("super")
        return out

    def _key_name(self, code: int) -> str:
        return _KEY_NAMES.get(int(code), f"key{int(code)}")

    def _maybe_hotkey(self, event) -> bool:
        if not self._hotkey_key or self._hotkey_cb is None:
            return False
        try:
            code = int(self._cg.CGEventGetIntegerValueField(event, CG_KEYBOARD_EVENT_KEYCODE))
            key = self._key_name(code)
            mods = set(self._mods(event))
        except Exception as e:  # noqa: BLE001
            log.debug("hotkey event failed: %s", e)
            return False
        if key == self._hotkey_key and mods == self._hotkey_mods:
            self._enqueue(("hotkey", self._hotkey_cb))
            return True
        return False

    def _event_data(self, etype: int, event) -> Optional[dict]:
        if etype in (CG_EVENT_LEFT_MOUSE_DOWN, CG_EVENT_RIGHT_MOUSE_DOWN):
            p = self._cg.CGEventGetLocation(event)
            count = int(self._cg.CGEventGetIntegerValueField(event, CG_MOUSE_EVENT_CLICK_STATE)) or 1
            return {"kind": "click", "x": int(round(p.x)), "y": int(round(p.y)),
                    "button": "left" if etype == CG_EVENT_LEFT_MOUSE_DOWN else "right",
                    "count": max(1, count), "synthetic": False}
        if etype in (CG_EVENT_MOUSE_MOVED, CG_EVENT_LEFT_MOUSE_DRAGGED, CG_EVENT_RIGHT_MOUSE_DRAGGED):
            p = self._cg.CGEventGetLocation(event)
            x, y = int(round(p.x)), int(round(p.y))
            last = self._last_physical_pos
            dist = ((x - last[0]) ** 2 + (y - last[1]) ** 2) ** 0.5 if last else 0.0
            self._last_physical_pos = (x, y)
            return {"kind": "move", "x": x, "y": y, "distance": dist, "synthetic": False}
        if etype == CG_EVENT_SCROLL_WHEEL:
            p = self._cg.CGEventGetLocation(event)
            return {"kind": "scroll", "x": int(round(p.x)), "y": int(round(p.y)), "synthetic": False}
        if etype == CG_EVENT_KEY_DOWN:
            code = int(self._cg.CGEventGetIntegerValueField(event, CG_KEYBOARD_EVENT_KEYCODE))
            return {"kind": "key", "key": self._key_name(code), "mods": self._mods(event), "synthetic": False}
        if etype == CG_EVENT_FLAGS_CHANGED:
            code = int(self._cg.CGEventGetIntegerValueField(event, CG_KEYBOARD_EVENT_KEYCODE))
            return {"kind": "key", "key": self._key_name(code), "mods": self._mods(event), "synthetic": False}
        return None

    def _on_tap_event(self, tap, etype, event, ref):
        try:
            if etype in (CG_EVENT_TAP_DISABLED_BY_TIMEOUT, CG_EVENT_TAP_DISABLED_BY_USER_INPUT):
                if self._tap is not None:
                    self._cg.CGEventTapEnable(self._tap, True)
                return event
            if not event:
                return event
            if self._is_synthetic(event):
                return event
            if self._mouse_lock and etype in _TAP_MOUSE_EVENTS:
                return None
            if etype in (CG_EVENT_LEFT_MOUSE_DOWN, CG_EVENT_RIGHT_MOUSE_DOWN):
                # A click on one of our passive overlays activates the accessory app; remember the app that was
                # frontmost before that activation so the overlay can hand focus back after the click.
                w = self.foreground_window()
                if w is not None and w.pid:
                    self._previous_app_pid = int(w.pid)
            if etype == CG_EVENT_KEY_DOWN:
                if int(self._cg.CGEventGetIntegerValueField(event, CG_KEYBOARD_EVENT_AUTOREPEAT)):
                    return event
                hotkey = self._maybe_hotkey(event)
            else:
                hotkey = False
            data = self._event_data(etype, event)
            if data is not None:
                if data["kind"] == "move":
                    self._dispatch_input(data)      # cheap; don't queue a flood of moves
                else:
                    self._enqueue(("input", data))
            return None if hotkey else event
        except Exception as e:  # noqa: BLE001 -- never let the tap die from a Python error
            log.debug("macOS event tap callback failed: %s", e)
            return event

    def _enqueue(self, item) -> None:
        try:
            self._events.put_nowait(item)
        except queue.Full:
            if item[0] != "input" or item[1].get("kind") != "move":
                log.warning("macOS input queue is full; dropped %s", item[0])

    def _drain_events(self) -> None:
        while True:
            item = self._events.get()
            if item is None:
                return
            try:
                kind, data = item
                if kind == "hotkey":
                    data()
                else:
                    self._dispatch_input(data)
            except Exception as e:  # noqa: BLE001 -- one listener mustn't kill the worker
                log.warning("macOS input listener failed: %s", e)

    def register_hotkey(self, combo: str, callback: Callable[[], None]) -> bool:
        try:
            keys = parse_combo(combo)
        except ValueError as e:
            log.warning("bad macOS hotkey %r: %s", combo, e)
            return False
        if not keys or not self._ensure_monitor():
            return False
        self._hotkey_mods = set(keys[:-1])
        self._hotkey_key = keys[-1]
        self._hotkey_cb = callback
        return True

    def unregister_hotkeys(self) -> None:
        self._hotkey_key = ""
        self._hotkey_mods = set()
        self._hotkey_cb = None
        if not self.__dict__.get("_listeners") and not self._mouse_lock:
            self._monitor_running = False
            self._stop_monitor()

    def _set_association(self, connected: bool) -> bool:
        if self._mouse_associated == connected:
            return True
        try:
            err = int(self._cg.CGAssociateMouseAndMouseCursorPosition(bool(connected)))
        except Exception as e:  # noqa: BLE001
            log.warning("macOS mouse association %s failed: %s", connected, e)
            return False
        if err == 0:
            self._mouse_associated = bool(connected)
            return True
        log.warning("CGAssociateMouseAndMouseCursorPosition(%s) returned %s", connected, err)
        return False

    def _restore_association(self) -> None:
        try:
            self._force_association()
        except Exception as e:  # noqa: BLE001 -- best effort at exit
            log.debug("could not restore the macOS mouse association: %s", e)

    def _force_association(self) -> bool:
        """Re-associate the mouse even if this process thinks it already is: a previous Mickey that crashed
        while locked (or `mickey release` after a crash) must still be able to repair it."""
        try:
            err = int(self._cg.CGAssociateMouseAndMouseCursorPosition(True))
        except Exception as e:  # noqa: BLE001
            log.debug("could not restore the macOS mouse association: %s", e)
            return False
        if err == 0:
            self._mouse_associated = True
            return True
        return False

    def set_input_lock(self, locked: bool, max_s: float = 1800.0) -> bool:
        if not locked:
            self._mouse_lock = False
            self._force_association()
            if self._lock_timer is not None:
                self._lock_timer.cancel()
                self._lock_timer = None
            if not self.__dict__.get("_listeners") and not self._hotkey_key:
                self._monitor_running = False
                self._stop_monitor()
            return False
        if not self._ensure_monitor() or not self._tap_can_modify:
            return False
        if not self._set_association(False):
            return False
        self._mouse_lock = True
        if self._lock_timer is not None:
            self._lock_timer.cancel()
        self._lock_timer = threading.Timer(max_s, self._unlock_mouse)
        self._lock_timer.daemon = True
        self._lock_timer.start()
        return True

    def _unlock_mouse(self) -> None:
        self._mouse_lock = False
        self._force_association()
        self._lock_timer = None

    @property
    def input_locked(self) -> bool:
        return self._mouse_lock


def permission_panes() -> list[str]:
    """The System Settings panes `mickey doctor` opens on macOS."""
    return ["x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
            "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent"]
