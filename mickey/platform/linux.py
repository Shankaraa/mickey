"""Linux adapter: X11 (full control) and Wayland (accessibility-first), stdlib + ctypes only.

What works where (decided in the adversarial review, items #1, #12, #13, #14):

                      X11 session                 Wayland session (GNOME/KDE)
  window list/focus   EWMH via libX11             AT-SPI frames (active state); focus via a11y grab_focus
  Tier 0 cursor shape XFixes cursor name          unavailable (compositor-private)
  Tier 1 a11y         AT-SPI                      AT-SPI (extents are often window-relative on GNOME)
  screenshot          PIL ImageGrab (XCB)         xdg-desktop-portal Screenshot via gdbus (may prompt once)
  input               XTest (libXtst)             AT-SPI actions first; /dev/uinput if writable (opt-in)
  kill switch         evdev if readable, else     evdev if readable; else Act Mode is limited to a11y actions
                      cursor drift (XQueryPointer)
  global hotkey       XGrabKey                    a desktop keybinding that runs `mickey toggle` (doctor sets it up)

AT-SPI comes from distro packages (python3-gi). If mickey's Python can't import `gi`, atspi_bridge.py is started
under the system Python and spoken to over JSON lines. Nothing is installed either way.

Honest limits: on Wayland without uinput access, mickey can only act on elements that expose AT-SPI actions
(buttons, menu items, links, text fields in GTK/Qt/Firefox/LibreOffice). Legacy apps under Wine/XWayland are X11
clients: their windows are reachable through XWayland with XTest, which is what Act Mode uses for them.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import re
import select
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Element, Rect, WindowInfo
from .base import Capabilities, Platform, PlatformError, parse_combo
from .xinput_lock import XInputLock

log = get_logger("linux")

if not sys.platform.startswith("linux"):  # pragma: no cover
    raise ImportError("linux adapter requires Linux")


def session_type() -> str:
    t = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if t in ("x11", "wayland"):
        return t
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "tty"


# =====================================================================================================================
# AT-SPI access: in-process or through the bridge subprocess
# =====================================================================================================================
REF_EPOCH_SCALE = 1 << 32   # must match atspi_bridge.REF_EPOCH_SCALE: ref = epoch * scale + counter


class _Atspi:
    def __init__(self):
        self._tree = None
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._py: Optional[str] = None
        self.how = "none"
        self.generation = 0          # bumped on every bridge restart; refs from older generations are dead
        self.epoch: Optional[int] = None   # the live bridge's ref epoch (from its hello); None = unknown/old bridge
        self._on_restart: list[Callable[[], None]] = []
        try:
            from . import atspi_bridge
            if atspi_bridge.AVAILABLE:
                self._tree = atspi_bridge.AtspiTree()
                self.epoch = self._tree.epoch
                self.how = "in-process"
                return
        except Exception as e:  # noqa: BLE001
            log.debug("in-process AT-SPI unavailable: %s", e)
        self._py = os.environ.get("MICKEY_ATSPI_PYTHON") or next(
            (p for p in ("/usr/bin/python3", "/usr/local/bin/python3") if os.path.exists(p) and p != sys.executable), None)
        if self._py:
            self._spawn()

    def on_restart(self, fn: Callable[[], None]) -> None:
        """fn() runs after the bridge is restarted. Callers drop any refs they cached: the new process starts over."""
        self._on_restart.append(fn)

    def _spawn(self) -> bool:
        """Starts the bridge process and waits for its hello. Callers that restart hold self._lock already."""
        py = self._py
        if not py:
            return False
        try:
            self._proc = subprocess.Popen([py, "-W", "ignore", str(Path(__file__).with_name("atspi_bridge.py"))],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          text=True, bufsize=1)
            hello = self._readline(5.0)
            info = json.loads(hello) if hello else {}
            if info.get("ok"):
                ep = info.get("epoch")
                self.epoch = int(ep) if isinstance(ep, int) else None
                self.how = f"bridge ({py})"
                return True
        except Exception as e:  # noqa: BLE001
            log.debug("AT-SPI bridge failed: %s", e)
        self._kill()
        self.epoch = None
        self.how = "none"
        return False

    def _restart(self, respawn: bool = True) -> None:
        """Kills a hung (or dead) bridge and, if respawn, starts a fresh one. Must be called with self._lock held.
        Either way every ref handed out so far is dead, so listeners drop their caches."""
        self._kill()
        self.generation += 1
        self.epoch = None
        if respawn:
            self._spawn()
        for fn in list(self._on_restart):
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                log.warning("AT-SPI restart listener failed: %s", e)

    @property
    def available(self) -> bool:
        return self._tree is not None or self._proc is not None

    def _readline(self, timeout: float) -> Optional[str]:
        assert self._proc is not None and self._proc.stdout is not None
        r, _, _ = select.select([self._proc.stdout], [], [], timeout)
        if not r:
            return None
        return self._proc.stdout.readline()

    def _kill(self):
        """Kills the bridge, reaps it (no zombie) and closes its pipes (no leaked fds)."""
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            p.kill()
        except Exception:  # noqa: BLE001
            pass
        try:
            p.wait(1)
        except Exception:  # noqa: BLE001
            pass
        for f in (p.stdin, p.stdout, p.stderr):
            if f is not None:
                try:
                    f.close()
                except Exception:  # noqa: BLE001
                    pass

    def ref_ok(self, ref) -> bool:
        """False for a ref minted by an earlier bridge process (its epoch differs from the current one)."""
        if self.epoch is None or ref is None:
            return ref is not None
        try:
            return int(ref) // REF_EPOCH_SCALE == self.epoch
        except (TypeError, ValueError):
            return False

    def call(self, req: dict, timeout: float = 3.0) -> dict:
        if self._tree is not None:
            return self._tree.handle(req)
        if self._proc is None:
            return {"ok": False, "error": "no AT-SPI"}
        with self._lock:
            try:
                self._proc.stdin.write(json.dumps(req) + "\n")
                self._proc.stdin.flush()
                line = self._readline(timeout)
            except (BrokenPipeError, OSError) as e:
                self._restart(respawn=False)
                return {"ok": False, "error": f"bridge died: {e}"}
            if line is None:
                # a hung app can block AT-SPI; restart the bridge rather than wedge mickey (review #26)
                log.warning("AT-SPI bridge timed out on %s; restarting it", req.get("op"))
                self._restart()
                return {"ok": False, "error": "timeout"}
            try:
                return json.loads(line)
            except ValueError:
                return {"ok": False, "error": "bad reply"}

    def close(self):
        self._kill()


# =====================================================================================================================
# X11 through ctypes (libX11, libXtst, libXfixes)
# =====================================================================================================================
class _XFixesCursorImage(ctypes.Structure):
    _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short), ("width", ctypes.c_ushort), ("height", ctypes.c_ushort),
                ("xhot", ctypes.c_ushort), ("yhot", ctypes.c_ushort), ("cursor_serial", ctypes.c_ulong),
                ("pixels", ctypes.POINTER(ctypes.c_ulong)), ("atom", ctypes.c_ulong), ("name", ctypes.c_char_p)]


class _XKeyEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
                ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("x_root", ctypes.c_int), ("y_root", ctypes.c_int), ("state", ctypes.c_uint),
                ("keycode", ctypes.c_uint), ("same_screen", ctypes.c_int)]


class _XEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("xkey", _XKeyEvent), ("pad", ctypes.c_long * 24)]


class _XClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]


class _XErrorEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("display", ctypes.c_void_p), ("resourceid", ctypes.c_ulong),
                ("serial", ctypes.c_ulong), ("error_code", ctypes.c_ubyte), ("request_code", ctypes.c_ubyte),
                ("minor_code", ctypes.c_ubyte)]


_XErrorHandler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(_XErrorEvent))
_XERR_LOCK = threading.Lock()   # the Xlib error handler is process-wide: one temporary handler at a time

_X_KEYSYM = {
    "enter": "Return", "esc": "Escape", "tab": "Tab", "backspace": "BackSpace", "delete": "Delete", "insert": "Insert",
    "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next", "up": "Up", "down": "Down", "left": "Left",
    "right": "Right", "space": "space", "ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "super": "Super_L",
    "menu": "Menu", "printscreen": "Print", "capslock": "Caps_Lock", "+": "plus", "-": "minus", "=": "equal",
    ",": "comma", ".": "period", "/": "slash", ";": "semicolon", "'": "apostrophe", "[": "bracketleft",
    "]": "bracketright", "\\": "backslash", "`": "grave",
}
_X_MODMASK = {"shift": 1, "ctrl": 4, "alt": 8, "super": 64}


class _X11:
    def __init__(self):
        name = ctypes.util.find_library("X11") or "libX11.so.6"
        self.x = ctypes.CDLL(name)
        self.tst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        try:
            self.fix = ctypes.CDLL(ctypes.util.find_library("Xfixes") or "libXfixes.so.3")
            self.fix.XFixesGetCursorImage.restype = ctypes.POINTER(_XFixesCursorImage)
            self.fix.XFixesGetCursorImage.argtypes = [ctypes.c_void_p]
        except OSError:
            self.fix = None
        x = self.x
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XKeysymToKeycode.restype = ctypes.c_ubyte
        x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XStringToKeysym.restype = ctypes.c_ulong
        x.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
                                         ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                         ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
                                         ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
        x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
        x.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                            ctypes.POINTER(ctypes.c_ulong)]
        x.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)] + \
                                  [ctypes.POINTER(ctypes.c_int)] * 2 + [ctypes.POINTER(ctypes.c_uint)] * 4
        x.XFree.argtypes = [ctypes.c_void_p]
        x.XFlush.argtypes = [ctypes.c_void_p]
        x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        x.XGetKeyboardMapping.restype = ctypes.POINTER(ctypes.c_ulong)
        x.XGetKeyboardMapping.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
        x.XChangeKeyboardMapping.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                             ctypes.POINTER(ctypes.c_ulong), ctypes.c_int]
        x.XDisplayKeycodes.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        x.XGrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int]
        x.XUngrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
        x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        x.XPending.argtypes = [ctypes.c_void_p]
        x.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        # Every Display* is a 64-bit pointer: without argtypes ctypes would pass it as a 32-bit int and corrupt it.
        t = self.tst
        t.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        t.XTestFakeKeyEvent.restype = ctypes.c_int
        t.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        t.XTestFakeButtonEvent.restype = ctypes.c_int
        t.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        t.XTestFakeMotionEvent.restype = ctypes.c_int
        x.XInitThreads.restype = ctypes.c_int
        x.XInitThreads()   # must be the first Xlib call when several threads use the display
        x.XSetErrorHandler.restype = ctypes.c_void_p
        # X errors (BadWindow from a window that closed mid-query) must not abort the process
        self._err_cb = _XErrorHandler(lambda d, e: 0)
        x.XSetErrorHandler.argtypes = [ctypes.c_void_p]
        x.XSetErrorHandler(ctypes.cast(self._err_cb, ctypes.c_void_p))
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise PlatformError("cannot open the X display")
        self.root = x.XDefaultRootWindow(self.d)
        self._atoms: dict[str, int] = {}
        self._lock = threading.RLock()
        self._scratch: Optional[int] = None
        self.down: set[int] = set()
        self.buttons_down: set[int] = set()

    def atom(self, name: str) -> int:
        if name not in self._atoms:
            self._atoms[name] = self.x.XInternAtom(self.d, name.encode(), 0)
        return self._atoms[name]

    def prop(self, win: int, name: str, kind: str = "any") -> Optional[bytes | list[int]]:
        actual, fmt = ctypes.c_ulong(), ctypes.c_int()
        nitems, after = ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.c_void_p()
        with self._lock:
            rc = self.x.XGetWindowProperty(self.d, win, self.atom(name), 0, 1 << 16, 0, 0,  # AnyPropertyType
                                           ctypes.byref(actual), ctypes.byref(fmt), ctypes.byref(nitems),
                                           ctypes.byref(after), ctypes.byref(data))
        if rc != 0 or not data.value:
            return None
        try:
            n = nitems.value
            if fmt.value == 8:
                return ctypes.string_at(data.value, n)
            if fmt.value == 32:   # format-32 items are C longs
                arr = (ctypes.c_ulong * n).from_address(data.value)
                return list(arr)
            if fmt.value == 16:
                arr = (ctypes.c_ushort * n).from_address(data.value)
                return list(arr)
            return None
        finally:
            self.x.XFree(data)

    def text_prop(self, win: int, *names: str) -> str:
        for n in names:
            v = self.prop(win, n)
            if isinstance(v, bytes) and v:
                return v.decode("utf-8", "replace")
        return ""

    def geometry(self, win: int) -> Optional[Rect]:
        root = ctypes.c_ulong()
        x, y = ctypes.c_int(), ctypes.c_int()
        w, h, bw, depth = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
        with self._lock:
            if not self.x.XGetGeometry(self.d, win, ctypes.byref(root), ctypes.byref(x), ctypes.byref(y),
                                       ctypes.byref(w), ctypes.byref(h), ctypes.byref(bw), ctypes.byref(depth)):
                return None
            ax, ay, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
            self.x.XTranslateCoordinates(self.d, win, self.root, 0, 0, ctypes.byref(ax), ctypes.byref(ay),
                                         ctypes.byref(child))
        return Rect(ax.value, ay.value, ax.value + w.value, ay.value + h.value)

    def pointer(self) -> tuple[int, int, int]:
        r, c = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        mask = ctypes.c_uint()
        with self._lock:
            self.x.XQueryPointer(self.d, self.root, ctypes.byref(r), ctypes.byref(c), ctypes.byref(rx),
                                 ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask))
        return rx.value, ry.value, c.value

    def cursor_name(self) -> str:
        if self.fix is None:
            return ""
        with self._lock:
            img = self.fix.XFixesGetCursorImage(self.d)
            if not img:
                return ""
            try:
                name = img.contents.name
                return name.decode("ascii", "replace") if name else ""
            finally:
                self.x.XFree(img)

    def keycode(self, key: str) -> tuple[int, bool]:
        """Keycode for a key name, and whether shift is needed to produce it."""
        ks_name = _X_KEYSYM.get(key)
        if ks_name is None and len(key) > 1 and re.fullmatch(r"f\d{1,2}", key):
            ks_name = key.upper()
        if ks_name is None:
            ks_name = key
        ks = self.x.XStringToKeysym(ks_name.encode())
        if not ks and len(key) == 1:
            ks = self._char_keysym(key)
        kc = self.x.XKeysymToKeycode(self.d, ks) if ks else 0
        return kc, False

    @staticmethod
    def _char_keysym(ch: str) -> int:
        o = ord(ch)
        if 0x20 <= o <= 0x7E or 0xA0 <= o <= 0xFF:
            return o
        if ch == "\n":
            return 0xFF0D
        if ch == "\t":
            return 0xFF09
        return 0x01000000 | o

    def _scratch_keycode(self) -> int:
        """A keycode with no keysyms, remapped per character so that any Unicode text can be typed (like xdotool)."""
        if self._scratch is not None:
            return self._scratch
        lo, hi = ctypes.c_int(), ctypes.c_int()
        self.x.XDisplayKeycodes(self.d, ctypes.byref(lo), ctypes.byref(hi))
        per = ctypes.c_int()
        n = hi.value - lo.value + 1
        m = self.x.XGetKeyboardMapping(self.d, lo.value, n, ctypes.byref(per))
        try:
            for i in range(n - 1, -1, -1):
                if all(m[i * per.value + j] == 0 for j in range(per.value)):
                    self._scratch = lo.value + i
                    break
        finally:
            self.x.XFree(m)
        if self._scratch is None:
            self._scratch = hi.value - 1   # last resort; restored to nothing after use
        return self._scratch

    def key_event(self, kc: int, down: bool) -> None:
        with self._lock:
            self.tst.XTestFakeKeyEvent(self.d, kc, 1 if down else 0, 0)
            self.x.XFlush(self.d)
        (self.down.add if down else self.down.discard)(kc)

    def type_char(self, ch: str) -> None:
        ks = self._char_keysym(ch)
        with self._lock:
            kc = self.x.XKeysymToKeycode(self.d, ks)
            shift = False
            if kc:
                per = ctypes.c_int()
                m = self.x.XGetKeyboardMapping(self.d, kc, 1, ctypes.byref(per))
                try:
                    syms = [m[j] for j in range(per.value)]
                finally:
                    self.x.XFree(m)
                if syms and syms[0] != ks and len(syms) > 1 and syms[1] == ks:
                    shift = True
                elif ks not in syms[:2]:
                    kc = 0
            if not kc:
                kc = self._scratch_keycode()
                arr = (ctypes.c_ulong * 2)(ks, ks)
                self.x.XChangeKeyboardMapping(self.d, kc, 2, arr, 1)
                self.x.XSync(self.d, 0)
                time.sleep(0.01)
            sh = self.x.XKeysymToKeycode(self.d, 0xFFE1)
            if shift:
                self.tst.XTestFakeKeyEvent(self.d, sh, 1, 0)
            self.tst.XTestFakeKeyEvent(self.d, kc, 1, 0)
            self.tst.XTestFakeKeyEvent(self.d, kc, 0, 0)
            if shift:
                self.tst.XTestFakeKeyEvent(self.d, sh, 0, 0)
            self.x.XSync(self.d, 0)
            if self._scratch is not None and kc == self._scratch:
                arr = (ctypes.c_ulong * 2)(0, 0)
                self.x.XChangeKeyboardMapping(self.d, kc, 2, arr, 1)
                self.x.XSync(self.d, 0)

    def motion(self, x: int, y: int) -> None:
        with self._lock:
            self.tst.XTestFakeMotionEvent(self.d, -1, int(x), int(y), 0)
            self.x.XFlush(self.d)

    def button(self, b: int, down: bool) -> None:
        with self._lock:
            self.tst.XTestFakeButtonEvent(self.d, b, 1 if down else 0, 0)
            self.x.XFlush(self.d)
        (self.buttons_down.add if down else self.buttons_down.discard)(b)

    def activate(self, win: int) -> None:
        ev = _XClientMessage()
        ev.type = 33  # ClientMessage
        ev.window = win
        ev.message_type = self.atom("_NET_ACTIVE_WINDOW")
        ev.format = 32
        ev.data[0] = 2      # source: pager (tells the WM that a user-ish tool asked)
        ev.data[1] = 0
        with self._lock:
            self.x.XSendEvent(self.d, self.root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
            self.x.XFlush(self.d)

    def screen_size(self) -> tuple[int, int]:
        return self.x.XDisplayWidth(self.d, 0), self.x.XDisplayHeight(self.d, 0)

    def grab_key(self, kc: int, mods: int, extras=(0, 2, 16, 18)) -> bool:
        """XGrabKey for each lock-modifier variant. X reports failure (BadAccess: another client holds the combo)
        asynchronously through the error handler, so a temporary handler records errors on this display while we
        XSync. On any error the partial grabs are undone and False is returned."""
        errors: list[tuple[int, int]] = []
        me = self.d

        def on_error(d, e):
            try:
                if d == me or not d:
                    errors.append((int(e.contents.error_code), int(e.contents.request_code)))
            except Exception:  # noqa: BLE001 -- never raise into Xlib
                errors.append((-1, -1))
            return 0

        cb = _XErrorHandler(on_error)
        with _XERR_LOCK:
            prev = self.x.XSetErrorHandler(ctypes.cast(cb, ctypes.c_void_p))
            try:
                with self._lock:
                    for extra in extras:
                        self.x.XGrabKey(self.d, kc, mods | extra, self.root, 0, 1, 1)
                    self.x.XSync(self.d, 0)
            finally:
                # never restore NULL: that's Xlib's default handler, which exits the process on any error
                self.x.XSetErrorHandler(prev if prev else ctypes.cast(self._err_cb, ctypes.c_void_p))
        if errors:
            log.warning("XGrabKey failed (errors %s): another app owns this hotkey", errors)
            self.ungrab_key(kc, mods, extras)
            return False
        return True

    def ungrab_key(self, kc: int, mods: int, extras=(0, 2, 16, 18)) -> None:
        with self._lock:
            for extra in extras:
                self.x.XUngrabKey(self.d, kc, mods | extra, self.root)
            self.x.XSync(self.d, 0)


_CURSOR_MAP = [
    (("left_ptr", "default", "arrow", "top_left_arrow"), "arrow"),
    (("xterm", "text", "ibeam", "vertical-text"), "ibeam"),
    (("hand", "hand1", "hand2", "pointer", "pointing_hand"), "hand"),
    (("watch", "wait", "progress", "left_ptr_watch", "half-busy"), "wait"),
    (("crosshair", "cross", "tcross", "cell"), "crosshair"),
    (("not-allowed", "no-drop", "circle", "forbidden", "crossed_circle"), "no"),
    (("question_arrow", "help", "whats_this"), "help"),
]


def map_cursor_name(n: str) -> str:
    n = (n or "").lower()
    if not n:
        return "unknown"
    for names, shape in _CURSOR_MAP:
        if n in names:
            return shape
    if "resize" in n or n.startswith(("sb_", "size_")) or n in ("fleur", "move", "all-scroll"):
        return "resize"
    return "custom"


# =====================================================================================================================
# evdev (physical input monitor) and uinput (synthetic input on Wayland), via raw structs and ioctls
# =====================================================================================================================
_EV_FMT = "llHHi"
_EV_SIZE = struct.calcsize(_EV_FMT)
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
REL_X, REL_Y, REL_WHEEL, REL_HWHEEL = 0, 1, 8, 6
ABS_X, ABS_Y = 0, 1
UINPUT_NAME = b"mickey-virtual-input"


def _ioc(d, t, nr, size):
    return (d << 30) | (size << 16) | (ord(t) << 8) | nr


def _eviocgname(n=256):
    return _ioc(2, "E", 0x06, n)


# Linux KEY_* codes for a US layout. Enough for combos and ASCII typing.
_LKEY = {"esc": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11, "-": 12, "=": 13,
         "backspace": 14, "tab": 15, "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22, "i": 23, "o": 24,
         "p": 25, "[": 26, "]": 27, "enter": 28, "ctrl": 29, "a": 30, "s": 31, "d": 32, "f": 33, "g": 34, "h": 35,
         "j": 36, "k": 37, "l": 38, ";": 39, "'": 40, "`": 41, "shift": 42, "\\": 43, "z": 44, "x": 45, "c": 46,
         "v": 47, "b": 48, "n": 49, "m": 50, ",": 51, ".": 52, "/": 53, "alt": 56, "space": 57, "capslock": 58,
         "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68,
         "f11": 87, "f12": 88, "home": 102, "up": 103, "pageup": 104, "left": 105, "right": 106, "end": 107,
         "down": 108, "pagedown": 109, "insert": 110, "delete": 111, "super": 125, "menu": 139, "printscreen": 99}
_SHIFTED = {'!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7', '*': '8', '(': '9', ')': '0',
            '_': '-', '+': '=', '{': '[', '}': ']', '|': '\\', ':': ';', '"': "'", '~': '`', '<': ',', '>': '.', '?': '/'}
_EVKEY_NAMES = {v: k for k, v in _LKEY.items()}


def char_to_lkey(ch: str) -> Optional[tuple[int, bool]]:
    if ch == " ":
        return _LKEY["space"], False
    if ch == "\n":
        return _LKEY["enter"], False
    if ch == "\t":
        return _LKEY["tab"], False
    if ch.isascii() and ch.isalpha():
        return _LKEY[ch.lower()], ch.isupper()
    if ch in _LKEY:
        return _LKEY[ch], False
    if ch in _SHIFTED:
        return _LKEY[_SHIFTED[ch]], True
    return None


class _Uinput:
    """An absolute pointer + keyboard. Needs write access to /dev/uinput (opt-in: MICKEY_UINPUT=1)."""

    def __init__(self, width: int, height: int):
        import fcntl
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        self.w, self.h = width, height
        ui_set_evbit, ui_set_keybit = _ioc(1, "U", 100, 4), _ioc(1, "U", 101, 4)
        ui_set_relbit, ui_set_absbit = _ioc(1, "U", 102, 4), _ioc(1, "U", 103, 4)
        for ev in (EV_KEY, EV_REL, EV_ABS, EV_SYN):
            fcntl.ioctl(self.fd, ui_set_evbit, ev)
        for code in list(_LKEY.values()) + [BTN_LEFT, BTN_RIGHT, BTN_MIDDLE]:
            fcntl.ioctl(self.fd, ui_set_keybit, code)
        for code in (REL_WHEEL, REL_HWHEEL):
            fcntl.ioctl(self.fd, ui_set_relbit, code)
        for code in (ABS_X, ABS_Y):
            fcntl.ioctl(self.fd, ui_set_absbit, code)
        absmax = [0] * 64
        absmax[ABS_X], absmax[ABS_Y] = width - 1, height - 1
        dev = struct.pack("80sHHHHi" + "64i" * 4, UINPUT_NAME, 0x06, 0x4D49, 0x434B, 1, 0,
                          *absmax, *([0] * 64), *([0] * 64), *([0] * 64))
        os.write(self.fd, dev)
        fcntl.ioctl(self.fd, _ioc(0, "U", 1, 0))   # UI_DEV_CREATE
        time.sleep(0.2)   # the compositor needs a moment to pick the device up
        self.down: set[int] = set()

    def _emit(self, t, c, v):
        os.write(self.fd, struct.pack(_EV_FMT, 0, 0, t, c, v))

    def _syn(self):
        self._emit(EV_SYN, 0, 0)

    def move(self, x, y):
        self._emit(EV_ABS, ABS_X, max(0, min(self.w - 1, int(x))))
        self._emit(EV_ABS, ABS_Y, max(0, min(self.h - 1, int(y))))
        self._syn()

    def key(self, code, down):
        self._emit(EV_KEY, code, 1 if down else 0)
        self._syn()
        (self.down.add if down else self.down.discard)(code)

    def wheel(self, dx, dy):
        if dy:
            self._emit(EV_REL, REL_WHEEL, int(dy))
        if dx:
            self._emit(EV_REL, REL_HWHEEL, int(dx))
        self._syn()

    def release_all(self):
        for c in list(self.down):
            try:
                self.key(c, False)
            except OSError:
                pass

    def close(self):
        import fcntl
        try:
            self.release_all()
            fcntl.ioctl(self.fd, _ioc(0, "U", 2, 0))   # UI_DEV_DESTROY
            os.close(self.fd)
        except OSError:
            pass


class _EvdevMonitor:
    """Reads physical keyboards and pointers. Our own uinput device is skipped by name, so its events never count."""

    def __init__(self, on_event: Callable[[dict], None]):
        import fcntl
        self.on_event = on_event
        self.fds: list[int] = []
        for p in sorted(Path("/dev/input").glob("event*")):
            try:
                fd = os.open(str(p), os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            try:
                buf = bytearray(256)
                fcntl.ioctl(fd, _eviocgname(256), buf)
                name = bytes(buf).split(b"\0", 1)[0]
            except OSError:
                name = b""
            if name == UINPUT_NAME:
                os.close(fd)
                continue
            self.fds.append(fd)
        self._stop = threading.Event()
        self._th: Optional[threading.Thread] = None

    @property
    def ok(self) -> bool:
        return bool(self.fds)

    def start(self):
        self._th = threading.Thread(target=self._run, daemon=True, name="evdev")
        self._th.start()

    def _run(self):
        acc = 0.0
        last_emit = 0.0
        while not self._stop.is_set():
            r, _, _ = select.select(self.fds, [], [], 0.2)
            for fd in r:
                try:
                    data = os.read(fd, _EV_SIZE * 64)
                except OSError:
                    continue
                for i in range(0, len(data) - _EV_SIZE + 1, _EV_SIZE):
                    _s, _us, t, code, val = struct.unpack_from(_EV_FMT, data, i)
                    if t == EV_KEY and val == 1:
                        if code in (BTN_LEFT, BTN_RIGHT, BTN_MIDDLE):
                            self.on_event({"kind": "click", "button": {BTN_LEFT: "left", BTN_RIGHT: "right"}.get(code, "middle"),
                                           "synthetic": False})
                        elif code < 0x100:
                            self.on_event({"kind": "key", "key": _EVKEY_NAMES.get(code, str(code)), "synthetic": False})
                    elif t == EV_REL and code in (REL_X, REL_Y):
                        acc += abs(val)
                    elif t == EV_REL and code in (REL_WHEEL, REL_HWHEEL):
                        self.on_event({"kind": "scroll", "synthetic": False})
                    elif t == EV_ABS and code in (ABS_X, ABS_Y):
                        acc += 1   # touchpads report absolute; count samples, not distance
            now = time.monotonic()
            if acc >= 3 and now - last_emit > 0.03:
                self.on_event({"kind": "move", "distance": acc, "synthetic": False})
                acc, last_emit = 0.0, now

    def stop(self):
        self._stop.set()
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass
        self.fds = []


# =====================================================================================================================
# Wayland screenshot via xdg-desktop-portal (gdbus, no Python D-Bus library needed)
# =====================================================================================================================
def parse_portal_response(text: str) -> Optional[str]:
    """Pulls the file URI out of a `gdbus monitor` Response line: (uint32 0, {'uri': <'file:///...png'>})."""
    m = re.search(r"Response\s*\(uint32\s+(\d+),\s*\{[^}]*'uri':\s*<'([^']+)'>", text)
    if not m:
        return None
    if m.group(1) != "0":
        return ""
    from urllib.parse import unquote, urlparse
    return unquote(urlparse(m.group(2)).path)


def portal_screenshot(timeout: float = 8.0):
    """Returns a PIL image of the whole screen, or None. GNOME may ask the user once for permission."""
    gdbus = shutil.which("gdbus")
    if not gdbus:
        return None
    mon = subprocess.Popen([gdbus, "monitor", "--session", "--dest", "org.freedesktop.portal.Desktop"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        time.sleep(0.15)
        token = f"mickey{int(time.time() * 1000) % 10_000_000}"
        subprocess.run([gdbus, "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
                        "--object-path", "/org/freedesktop/portal/desktop",
                        "--method", "org.freedesktop.portal.Screenshot.Screenshot", "",
                        f"{{'interactive': <false>, 'handle_token': <'{token}'>}}"],
                       capture_output=True, timeout=timeout)
        end = time.monotonic() + timeout
        buf = ""
        while time.monotonic() < end:
            r, _, _ = select.select([mon.stdout], [], [], 0.2)
            if not r:
                continue
            line = mon.stdout.readline()
            buf += line
            if token in buf or "Response" in line:
                path = parse_portal_response(buf)
                if path is None:
                    continue
                if not path:
                    return None
                from PIL import Image
                img = Image.open(path)
                img.load()
                try:
                    os.remove(path)   # the portal writes into ~/Pictures; don't litter the user's folder
                except OSError:
                    pass
                return img.convert("RGB")
        return None
    finally:
        mon.kill()


def window_relative_offset(els: list[dict], wrect: Rect, slack: int = 2) -> tuple[int, int]:
    """GNOME Wayland reports window-relative extents. Decides per axis whether the elements need shifting by the
    window origin. An axis whose origin is ~0 can't tell (and needs no shift); an axis whose origin is away from 0
    is relative if some element sits left of / above the window. When both axes can tell they must agree, so one
    popup outside the window isn't mistaken for relative coordinates."""
    if not els:
        return 0, 0
    mx = min(e["rect"][0] for e in els)
    my = min(e["rect"][1] for e in els)
    can_x, can_y = wrect.left > slack, wrect.top > slack
    # Window-relative extents fit inside (0, 0, width, height). An element reaching past the window's own size on
    # an axis proves that axis is in screen coordinates, whatever one stray element above or left of it says.
    fits_x = max(e["rect"][2] for e in els) <= wrect.width + slack
    fits_y = max(e["rect"][3] for e in els) <= wrect.height + slack
    rel_x = can_x and fits_x and mx < wrect.left - slack
    rel_y = can_y and fits_y and my < wrect.top - slack
    if can_x and can_y:
        rel = rel_x and rel_y
        return (wrect.left, wrect.top) if rel else (0, 0)
    return (wrect.left if rel_x else 0), (wrect.top if rel_y else 0)


# =====================================================================================================================
# The adapter
# =====================================================================================================================
_BTN = {"left": 1, "middle": 2, "right": 3}


class LinuxPlatform(Platform):
    name = "linux"

    def __init__(self, use_uinput: Optional[bool] = None):
        super().__init__()
        self.session = session_type()
        self.a11y = _Atspi()
        self.x11: Optional[_X11] = None
        if self.session == "x11" or (self.session == "wayland" and os.environ.get("MICKEY_XWAYLAND") == "1"):
            try:
                self.x11 = _X11()
            except Exception as e:  # noqa: BLE001
                log.warning("X11 unavailable: %s", e)
        # mouse lock: X11 only (Wayland has no way to switch off a physical pointer). Repairs a crashed run first.
        self._xlock: Optional[XInputLock] = XInputLock() if (self.session == "x11" and self.x11) else None
        if self._xlock is not None:
            self._xlock.recover()
        self.name = "x11" if self.session == "x11" and self.x11 else ("wayland" if self.session == "wayland" else "linux")
        self.uinput: Optional[_Uinput] = None
        want_ui = use_uinput if use_uinput is not None else os.environ.get("MICKEY_UINPUT") == "1"
        # uinput's absolute axes are scaled to the screen size given at creation. With a guessed size every click
        # would land in the wrong place, so absolute pointing is only allowed when the real size was known.
        self._uinput_abs_ok = False
        if self.x11 is None and want_ui and os.access("/dev/uinput", os.W_OK):
            try:
                w, h, known = self._screen_size()
                self.uinput = _Uinput(w, h)
                self._uinput_abs_ok = known
                if not known:
                    log.warning("screen size unknown, so uinput is used for keys and wheel only (no pointing)")
            except Exception as e:  # noqa: BLE001
                log.warning("uinput unavailable: %s", e)
        self._monitor: Optional[_EvdevMonitor] = None
        self._hotkeys: list[tuple[int, int]] = []
        self._hotkey_threads: list[tuple[threading.Thread, threading.Event]] = []
        self._hotkey_thread: Optional[threading.Thread] = None
        self._hk_stop = threading.Event()        # the current registration batch's stop flag (replaced on unregister)
        self._hk_failed = False                  # an XGrabKey was refused (another client owns the combo)
        self._win_refs: dict[str, int] = {}     # window handle -> bridge ref
        self._el_refs: dict[tuple, int] = {}    # (window handle, rect, role, name) -> bridge ref
        self._own_rects: list[Rect] = []
        self._cursor_guess = (0, 0)
        on_restart = getattr(self.a11y, "on_restart", None)
        if callable(on_restart):
            on_restart(self._forget_a11y_refs)

    def _forget_a11y_refs(self) -> None:
        """The AT-SPI bridge restarted: every cached ref names something in the dead process (or, worse, whatever
        the new process numbered the same). Drop them all; read_tree re-resolves windows."""
        self._win_refs = {}
        self._el_refs = {}

    # --- discovery --------------------------------------------------------------------
    def capabilities(self) -> Capabilities:
        notes = [f"session: {self.session}", f"AT-SPI: {self.a11y.how}"]
        input_ok = bool(self.x11 or self.uinput)          # real mouse/keyboard injection only
        a11y_actions = bool(self.a11y.available)          # clicking/typing through AT-SPI actions
        if self.session == "wayland":
            notes.append("cursor shape is not available on Wayland")
            if not self.uinput:
                notes.append("acting is limited to accessibility actions (enable uinput for full control)")
            elif not self._uinput_abs_ok:
                notes.append("screen size unknown, so uinput can't point; clicks go through accessibility actions")
        if self._hk_failed:
            notes.append("the global hotkey is taken by another app")
        mon = any(os.access(str(p), os.R_OK) for p in Path("/dev/input").glob("event*"))
        if not mon:
            notes.append("no access to /dev/input, so the kill switch uses cursor drift"
                         + (" (unreliable on Wayland)" if self.session == "wayland" else ""))
        return Capabilities(cursor_shape=bool(self.x11 and self.x11.fix), a11y=self.a11y.available,
                            screenshot=bool(self.x11) or shutil.which("gdbus") is not None, input=input_ok,
                            a11y_actions=a11y_actions, global_hotkey=bool(self.x11) and not self._hk_failed,
                            input_monitor=mon, notes=notes)

    def _screen_size(self) -> tuple[int, int, bool]:
        """(width, height, known). known=False means the 1920x1080 fallback: nobody reported the real size."""
        if self.x11:
            w, h = self.x11.screen_size()
            return w, h, True
        r = self.a11y.call({"op": "windows"})
        for w in r.get("windows", []) if r.get("ok") else []:
            if w.get("app") == "gnome-shell" and w.get("rect"):
                ww, hh = w["rect"][2] - w["rect"][0], w["rect"][3] - w["rect"][1]
                if ww > 0 and hh > 0:
                    return ww, hh, True
        return 1920, 1080, False

    def _screen_size_guess(self) -> tuple[int, int]:
        w, h, _known = self._screen_size()
        return w, h

    def screen_rect(self) -> Rect:
        w, h = self._screen_size_guess()
        return Rect(0, 0, w, h)

    def _x_window(self, wid: int) -> Optional[WindowInfo]:
        x = self.x11
        title = x.text_prop(wid, "_NET_WM_NAME", "WM_NAME")
        cls = x.prop(wid, "WM_CLASS")
        parts = cls.split(b"\0") if isinstance(cls, bytes) else []
        app = parts[1].decode("utf-8", "replace") if len(parts) > 1 else (parts[0].decode() if parts else "")
        pid_l = x.prop(wid, "_NET_WM_PID")
        pid = pid_l[0] if isinstance(pid_l, list) and pid_l else 0
        if pid:
            try:
                app = Path(os.readlink(f"/proc/{pid}/exe")).name or app
            except OSError:
                pass
        r = x.geometry(wid)
        if r is None:
            return None
        return WindowInfo(handle=wid, title=title, app=app, rect=r, pid=pid,
                          wclass=parts[0].decode("utf-8", "replace") if parts else "")

    def _a11y_window(self, w: dict) -> WindowInfo:
        r = w.get("rect") or [0, 0, 0, 0]
        handle = f"atspi:{w['pid']}:{w['title']}"
        self._win_refs[handle] = w["ref"]
        app = w["app"]
        try:
            app = Path(os.readlink(f"/proc/{w['pid']}/exe")).name or app
        except OSError:
            pass
        return WindowInfo(handle=handle, title=w["title"], app=app, rect=Rect(*r), pid=w["pid"], wclass=w["app"])

    def foreground_window(self) -> Optional[WindowInfo]:
        if self.x11:
            act = self.x11.prop(self.x11.root, "_NET_ACTIVE_WINDOW")
            if isinstance(act, list) and act and act[0]:
                w = self._x_window(act[0])
                if w is not None and not self._is_own(w):
                    return w
        r = self.a11y.call({"op": "active"})
        if r.get("ok") and r.get("window"):
            w = self._a11y_window(r["window"])
            return None if self._is_own(w) else w
        return None

    def _is_own(self, w: WindowInfo) -> bool:
        """mickey's own overlay windows are never a target: registered handles, or anything in our process."""
        return w.handle in self.excluded_windows or (bool(w.pid) and w.pid == os.getpid())

    def exclude_window(self, handle) -> None:
        self.excluded_windows.add(handle)

    def list_windows(self) -> list[WindowInfo]:
        if self.x11:
            ids = self.x11.prop(self.x11.root, "_NET_CLIENT_LIST_STACKING") or self.x11.prop(self.x11.root, "_NET_CLIENT_LIST")
            out = []
            for wid in reversed(ids if isinstance(ids, list) else []):   # topmost first
                w = self._x_window(wid)
                if w is not None and not self._is_own(w):
                    out.append(w)
            return out
        r = self.a11y.call({"op": "windows"})
        return [self._a11y_window(w) for w in r.get("windows", []) if w["app"] != "gnome-shell"] if r.get("ok") else []

    def window_at(self, x, y):
        for w in self.list_windows():
            if w.rect.contains(x, y):
                return w
        return None

    def focus_window(self, window) -> bool:
        if self.x11 and isinstance(window.handle, int):
            self.x11.activate(window.handle)
            time.sleep(0.1)
            return True
        ref = self._win_refs.get(window.handle)
        if ref is not None and self._ref_ok(ref):
            r = self.a11y.call({"op": "act", "ref": ref, "kind": "focus"})
            return bool(r.get("done"))
        return False

    # --- perception -------------------------------------------------------------------------
    def cursor_pos(self):
        if self.x11:
            x, y, _ = self.x11.pointer()
            return x, y
        # Wayland: the compositor won't tell us. Report where mickey last put it (or a neutral guess).
        return self._last_synthetic_pos or self._cursor_guess

    def cursor_shape(self) -> str:
        if self.x11:
            return map_cursor_name(self.x11.cursor_name())
        return "unknown"

    def capture(self, rect: Optional[Rect] = None):
        from PIL import ImageGrab
        if self.x11:
            bbox = (rect.left, rect.top, rect.right, rect.bottom) if rect else None
            return ImageGrab.grab(bbox=bbox, xdisplay=os.environ.get("DISPLAY") or None)
        if self.session == "wayland":
            img = portal_screenshot()
            if img is None:
                raise PlatformError("screenshot permission was refused or the portal is unavailable")
            if rect:
                img = img.crop((max(0, rect.left), max(0, rect.top), rect.right, rect.bottom))
            return img
        raise PlatformError("no display")

    def read_tree(self, window, max_elements=300, max_visits=1500, timeout_ms=1500):
        if not self.a11y.available:
            return []
        r: dict = {}
        for attempt in (0, 1):
            ref = self._win_refs.get(window.handle) if attempt == 0 else None
            if ref is not None and not self._ref_ok(ref):
                ref = None
            if ref is None:
                ref = self._resolve_window_ref(window)
                if ref is None:
                    return []
                self._win_refs[window.handle] = ref
            r = self.a11y.call({"op": "tree", "window": ref, "max": max_elements, "visits": max_visits,
                                "timeout_ms": timeout_ms}, timeout=timeout_ms / 1000.0 + 2.0)
            if r.get("ok"):
                break
            self._win_refs.pop(window.handle, None)   # refs go stale whenever the bridge re-lists windows
        if not r.get("ok"):
            return []
        els = r["elements"]
        # GNOME Wayland reports window-relative extents. If every element sits inside (0,0,w,h) of a window that
        # isn't at the origin, shift them to screen coordinates.
        offset = window_relative_offset(els, window.rect)
        out = []
        self._el_refs = {}
        for e in els:
            rr = Rect(e["rect"][0] + offset[0], e["rect"][1] + offset[1], e["rect"][2] + offset[0], e["rect"][3] + offset[1])
            el = Element(id="", role=e["role"], name=e["name"], value="" if e.get("password") else e["value"], rect=rr,
                         source="a11y", enabled=e["enabled"], focused=e["focused"], automation_id=e.get("automation_id", ""),
                         native_role=e.get("native_role", ""), extra={"password": True} if e.get("password") else {})
            out.append(el)
            self._el_refs[(window.handle, tuple(rr.to_list()), el.role, el.name)] = e["ref"]
        self._last_tree_window = window.handle
        return out

    def _resolve_window_ref(self, window) -> Optional[int]:
        """Finds the AT-SPI frame for a window: by pid, preferring an exact title match."""
        r = self.a11y.call({"op": "windows"})
        best = None
        for w in r.get("windows", []) if r.get("ok") else []:
            if w["pid"] != window.pid:
                continue
            if w["title"] == window.title:
                return w["ref"]
            if best is None:
                best = w["ref"]
        return best

    def element_at(self, x, y):
        r = self.a11y.call({"op": "at", "x": x, "y": y}, timeout=1.5)
        e = r.get("element") if r.get("ok") else None
        if not e:
            return None
        return Element(id="", role=e["role"], name=e["name"], rect=Rect(*e["rect"]), source="a11y",
                       automation_id=e.get("automation_id", ""))

    def selected_text(self) -> str:
        r = self.a11y.call({"op": "selection"}, timeout=1.5)
        return r.get("text", "") if r.get("ok") else ""

    def own_window_rects(self) -> list[Rect]:
        return list(self._own_rects)

    def set_own_rects(self, rects: list[Rect]) -> None:
        self._own_rects = list(rects)

    def _ref_ok(self, ref) -> bool:
        fn = getattr(self.a11y, "ref_ok", None)
        return bool(fn(ref)) if callable(fn) else ref is not None

    # --- acting through accessibility (Wayland's main path, review #1) -------------------------
    def act_on_element(self, el: Element, action, guard) -> bool:
        """Clicks or types into an element through AT-SPI. Returns False if the caller should use real input instead."""
        if self.x11 is not None and self.uinput is None and self.session == "x11":
            return False   # on X11, real input is more faithful (hover effects, focus); a11y is the fallback
        ref = None
        for (wh, rect, role, name), r in self._el_refs.items():
            if rect == tuple(el.rect.to_list()) and role == el.role and name == el.name:
                ref = r
                break
        if ref is None or not self._ref_ok(ref):
            return False
        guard()
        if action.type == "click":
            r = self.a11y.call({"op": "act", "ref": ref, "kind": "click"})
            return bool(r.get("done"))
        if action.type == "type":
            r = self.a11y.call({"op": "act", "ref": ref, "kind": "insert_text", "text": action.text})
            return bool(r.get("done"))
        return False

    # --- low-level input ------------------------------------------------------------------------
    def _need_input(self):
        if not (self.x11 or self.uinput):
            raise PlatformError("This session can't send mouse or keyboard input. On Wayland, mickey acts through "
                                "accessibility, and this control doesn't support that. Run `mickey doctor` for options.")

    def _move(self, x, y):
        self._need_input()
        if self.x11:
            self.x11.motion(x, y)
        else:
            if not self._uinput_abs_ok:
                raise PlatformError("mickey doesn't know this screen's size, so it can't point with the virtual "
                                    "mouse. It acts through accessibility instead; this control doesn't support that.")
            self.uinput.move(x, y)

    def _button(self, button, down):
        self._need_input()
        if self.x11:
            self.x11.button(_BTN.get(button, 1), down)
        else:
            if down and not self._uinput_abs_ok:
                raise PlatformError("mickey doesn't know where the virtual mouse is, so it won't click blind.")
            self.uinput.key({"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE}.get(button, BTN_LEFT), down)

    def _wheel(self, dx, dy):
        self._need_input()
        if self.x11:
            # X wheel = buttons 4/5 (vertical), 6/7 (horizontal). dy > 0 means scroll up, as on Windows.
            for _ in range(abs(int(dy))):
                b = 4 if dy > 0 else 5
                self.x11.button(b, True)
                self.x11.button(b, False)
            for _ in range(abs(int(dx))):
                b = 7 if dx > 0 else 6
                self.x11.button(b, True)
                self.x11.button(b, False)
        else:
            self.uinput.wheel(dx, dy)

    def _type_text(self, text):
        self._need_input()
        if self.x11:
            for ch in text:
                self.x11.type_char(ch)
                time.sleep(0.004)
            return
        for ch in text:
            k = char_to_lkey(ch)
            if k is None:
                raise PlatformError(f"can't type {ch!r} without a keyboard layout map on Wayland")
            code, shift = k
            if shift:
                self.uinput.key(_LKEY["shift"], True)
            self.uinput.key(code, True)
            self.uinput.key(code, False)
            if shift:
                self.uinput.key(_LKEY["shift"], False)
            time.sleep(0.004)

    def _key_combo(self, keys):
        self._need_input()
        if self.x11:
            codes = [self.x11.keycode(k)[0] for k in keys]
            if not all(codes):
                raise PlatformError(f"unknown key in {'+'.join(keys)}")
            try:
                for c in codes:
                    self.x11.key_event(c, True)
                    time.sleep(0.01)
            finally:
                for c in reversed(codes):
                    self.x11.key_event(c, False)
            return
        codes = [_LKEY.get(k) for k in keys]
        if not all(codes):
            raise PlatformError(f"unknown key in {'+'.join(keys)}")
        try:
            for c in codes:
                self.uinput.key(c, True)
                time.sleep(0.01)
        finally:
            for c in reversed(codes):
                self.uinput.key(c, False)

    def set_input_lock(self, locked: bool, max_s: float = 1800.0) -> bool:
        if self._xlock is None or os.environ.get("MICKEY_NO_INPUT_LOCK") == "1":
            return False
        if locked:
            return self._xlock.lock(max_s)
        self._xlock.unlock()
        return False

    @property
    def input_locked(self) -> bool:
        return bool(self._xlock and self._xlock.locked)

    def release_all(self) -> None:
        if self._xlock is not None:
            self._xlock.unlock()
            self._xlock.recover()
        if self.x11:
            for c in list(self.x11.down):
                try:
                    self.x11.key_event(c, False)
                except Exception:  # noqa: BLE001
                    pass
            for b in list(self.x11.buttons_down):
                try:
                    self.x11.button(b, False)
                except Exception:  # noqa: BLE001
                    pass
        if self.uinput:
            self.uinput.release_all()

    # --- hotkeys / monitor --------------------------------------------------------------------------
    def register_hotkey(self, combo, callback) -> bool:
        """X11: XGrabKey on a dedicated display connection. Wayland: returns False (the app installs a desktop
        keybinding that runs `mickey toggle` instead, which reaches the running app over its local socket)."""
        if not self.x11:
            return False
        parts = parse_combo(combo)
        mods = 0
        for p in parts[:-1]:
            mods |= _X_MODMASK.get(p, 0)
        x = self._new_x11()
        kc, _ = x.keycode(parts[-1])
        if not kc:
            x.x.XCloseDisplay(x.d)
            return False
        # also grab with CapsLock (2) and NumLock (16) variants, or the hotkey dies when they're on
        if not x.grab_key(kc, mods):
            self._hk_failed = True
            x.x.XCloseDisplay(x.d)
            return False
        self._hk_failed = False
        self._hotkeys.append((kc, mods))
        stop = self._hk_stop   # this registration's flag: unregister sets it and hands later ones a fresh one

        def loop():
            ev = _XEvent()
            try:
                while not stop.is_set():
                    while x.x.XPending(x.d):
                        x.x.XNextEvent(x.d, ctypes.byref(ev))
                        if ev.type == 2 and ev.xkey.keycode == kc:   # KeyPress
                            try:
                                callback()
                            except Exception as e:  # noqa: BLE001
                                log.warning("hotkey callback failed: %s", e)
                    time.sleep(0.03)
            finally:
                try:
                    x.ungrab_key(kc, mods)
                finally:
                    x.x.XCloseDisplay(x.d)

        th = threading.Thread(target=loop, daemon=True, name="hotkey")
        self._hotkey_thread = th
        self._hotkey_threads.append((th, stop))
        th.start()
        return True

    def _new_x11(self) -> "_X11":
        """A dedicated display connection for one hotkey's event loop (tests replace this)."""
        return _X11()

    def unregister_hotkeys(self) -> None:
        """Stops every hotkey loop registered so far. A fresh stop flag is created at once, so hotkeys registered
        afterwards work (the old code set one shared flag forever and later registrations exited immediately)."""
        old, self._hk_stop = self._hk_stop, threading.Event()
        old.set()
        for _th, ev in self._hotkey_threads:
            ev.set()
        self._hotkey_threads = []
        self._hotkeys = []

    def _start_monitor(self, on_event) -> bool:
        try:
            m = _EvdevMonitor(on_event)
        except Exception as e:  # noqa: BLE001
            log.debug("evdev unavailable: %s", e)
            return False
        if not m.ok:
            return False
        self._monitor = m
        m.start()
        return True

    def _stop_monitor(self) -> None:
        if self._monitor:
            self._monitor.stop()
            self._monitor = None

    def shutdown(self) -> None:
        super().shutdown()
        self.release_all()
        if self.uinput:
            self.uinput.close()
        self.a11y.close()


def gnome_keybinding_commands(command: str, binding: str = "<Control><Shift>space") -> list[list[str]]:
    """The gsettings commands that bind a GNOME custom shortcut to `command`. `mickey doctor --setup-hotkey` runs
    these after asking. They're returned rather than run so the caller can show them first."""
    base = "org.gnome.settings-daemon.plugins.media-keys"
    path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/mickey/"
    schema = f"{base}.custom-keybinding:{path}"
    return [
        ["gsettings", "set", schema, "name", "mickey"],
        ["gsettings", "set", schema, "command", command],
        ["gsettings", "set", schema, "binding", binding],
        # the list itself is merged by the caller with the existing entries (see cli.doctor)
    ]
