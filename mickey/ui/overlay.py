"""The on-screen experience, built with Tk (stdlib). No browser engine, no extra installs.

Design brief: imagine this shipped by a platform company. It should feel like part of the OS, not an app.

  * One summon gesture (Ctrl+Shift+Space). A small bar appears **at the pointer**, because that's where attention is.
    The context (the window under it, the element pointed at, the selection) was captured before the bar opened.
  * Type and press Enter. There are no modes to learn: "click Save" acts, "where is Save?" points, and a multi-step
    request shows a plan first. Esc closes, and the bar never steals focus for longer than the typing takes.
  * While it works, a thin glowing frame outlines the window being driven ("this is the one being touched"), a pill
    near the pointer says what's happening in a few words, and a soft ring marks each click target just before
    the click. Moving the mouse stops everything at once, and the pill says so.
  * When it needs you, it asks in place: numbered badges over the candidates ("1", "2", "3"), or an OK/Cancel card
    next to the risky control. Enter/Esc or the number keys answer. There are no modal dialogs in the middle of the screen.
  * When it's done, a quiet toast ("Exported INV-1003 · 3 steps · 1.2 s") offers 👍/👎 and "Undo" when it can,
    then fades out. 👍 is what teaches mickey, so it's one click and never nags.

Every overlay window is click-through or tiny, never takes focus except the bar, and is registered with the platform
so it's masked out of screenshots and OCR (review #6).

Threading: Tk must live on one thread. The agent runs elsewhere and posts events into a queue that the Tk loop
drains every 16 ms. Callers never touch widgets directly.
"""

from __future__ import annotations

import os
import queue
import re
import sys
import time
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Rect
from . import companion as companion_mod
from . import iconset
from .curtain import Curtain
from .gear import GearStick
from . import theme as th

log = get_logger("ui.overlay")

try:
    import tkinter as tk
    from tkinter import font as tkfont

    from . import glassui, glasswin
    TK_OK = True
except Exception:  # noqa: BLE001 -- the terminal shell is used instead
    tk = None
    TK_OK = False

# Cross-platform UI font preference: Windows/macOS names first, then common Linux families.
FONT_FALLBACKS = ("SF Pro Text", "Segoe UI Variable", "Segoe UI", "Ubuntu", "Cantarell", "Noto Sans",
                  "DejaVu Sans", "Liberation Sans", "FreeSans", "Arial", "Helvetica Neue")


def _rgba_alpha(win, alpha: float) -> None:
    try:
        win.attributes("-alpha", alpha)
    except Exception:  # noqa: BLE001
        pass


# ======================================================================================= X11 keyboard focus
# Tk's focus_force() never moves the X input focus to an override-redirect window (every surface here is one), so
# the bar opens, the Entry is Tk's focus, and every keystroke still goes to the window the user was in. Measured on
# GNOME/X11 with Tk 9: after focus_force() the X focus is still the window manager's "no focus" window, and the only
# thing that makes the bar typable is an explicit XSetInputFocus on our own window. `_x11_focus` does that, and
# `_x11_blur` hands the keyboard back when a surface goes away, so summoning mickey and pressing Esc leaves the user
# typing where they were.
_X11 = {"lib": None, "dpy": None, "tried": False, "ours": set(), "prev": 0}


def _x11_conn():
    """(libX11, Display) opened once, or None when this isn't an X11 session we can reach."""
    if _X11["lib"] is not None:
        return _X11["lib"], _X11["dpy"]
    if _X11["tried"]:
        return None
    _X11["tried"] = True
    if (not sys.platform.startswith("linux") or not os.environ.get("DISPLAY")
            or (os.environ.get("XDG_SESSION_TYPE") or "").lower() == "wayland"):
        return None   # Windows focus works without help; under Wayland the compositor owns the keyboard
    try:
        import ctypes
        import ctypes.util
        lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        # Every Display* is a 64-bit pointer: without argtypes ctypes passes it as a 32-bit int and corrupts it
        lib.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        lib.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
        lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        dpy = lib.XOpenDisplay(None)
        if not dpy:
            return None
        _X11["lib"], _X11["dpy"] = lib, dpy
    except Exception as e:  # noqa: BLE001 -- no helper is not fatal: the bar then behaves as it did before
        log.debug("no X11 focus helper: %s", e)
        return None
    return _X11["lib"], _X11["dpy"]


def _x11_focus_of(lib, dpy) -> int:
    """Which window the X server says has the keyboard (0 when it can't be asked)."""
    try:
        import ctypes
        w, rev = ctypes.c_ulong(), ctypes.c_int()
        lib.XGetInputFocus(dpy, ctypes.byref(w), ctypes.byref(rev))
        return int(w.value)
    except Exception:  # noqa: BLE001
        return 0


def _x11_focus(win) -> bool:
    """Gives an override-redirect window the real X keyboard focus. False when it isn't needed or isn't possible.
    The window the user was typing into is remembered, so `_x11_blur` can hand it back."""
    try:
        if not win.overrideredirect():
            return False    # a managed window gets the focus from the window manager already
        wid = win.winfo_id()
    except Exception:  # noqa: BLE001
        return False
    conn = _x11_conn()
    if conn is None:
        return False
    lib, dpy = conn
    try:
        current = _x11_focus_of(lib, dpy)
        if current and current not in _X11["ours"]:
            _X11["prev"] = current    # the chain started outside mickey: remember where to go back to
        lib.XSetInputFocus(dpy, wid, 2, 0)    # RevertToParent, CurrentTime
        lib.XSync(dpy, 0)
        _X11["ours"].add(wid)
        return True
    except Exception as e:  # noqa: BLE001
        log.debug("XSetInputFocus(%s) failed: %s", wid, e)
        return False


def _x11_blur(win) -> bool:
    """Hands the keyboard back to the window the user came from, once no mickey surface holds it any more.
    Never takes it from a window the user clicked in the meantime.
    shortcut: if that window was closed while the bar was up, XSetInputFocus raises BadWindow, which the platform's
    X error handler swallows (it installs one process-wide); tighten if the overlay ever runs without the platform."""
    try:
        wid = win.winfo_id()
    except Exception:  # noqa: BLE001
        return False
    if wid not in _X11["ours"]:
        return False
    _X11["ours"].discard(wid)
    if _X11["ours"] or not _X11["prev"]:
        return False    # a card took over from the bar, or there is nowhere to go back to
    conn = _x11_conn()
    if conn is None:
        return False
    lib, dpy = conn
    try:
        if _x11_focus_of(lib, dpy) not in (wid, 0):
            _X11["prev"] = 0
            return False    # the user already clicked elsewhere; their focus is theirs
        prev, _X11["prev"] = _X11["prev"], 0
        lib.XSetInputFocus(dpy, prev, 2, 0)
        lib.XSync(dpy, 0)
        return True
    except Exception as e:  # noqa: BLE001
        log.debug("X11 focus restore failed: %s", e)
        return False


METER_W = 64


def _to_top(win) -> None:
    """Puts a surface above every other window, other always-on-top ones included, without taking the focus. Tk's lift()
    doesn't do that on Windows for a window that never gets focus (the pill, the toast)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = int(win.wm_frame(), 16)
        ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
    except Exception as e:  # noqa: BLE001
        log.debug("could not bring a surface to the top: %s", e)


def _make_overlay(root, *, focus: bool = False):
    w = tk.Toplevel(root)
    w.overrideredirect(True)
    try:
        w.attributes("-topmost", True)
    except Exception:  # noqa: BLE001
        pass
    if sys.platform.startswith("linux"):
        try:
            w.attributes("-type", "dialog" if focus else "tooltip")
        except Exception:  # noqa: BLE001
            pass
    w.protocol("WM_DELETE_WINDOW", lambda: None)     # Alt+F4 would destroy the surface for good while Mickey runs on without it
    w.withdraw()
    return w


class Overlay:
    """All the visual surfaces. Thread-safe entry point: `post(kind, data)`."""

    def __init__(self, cfg_ui, platform=None, on_submit: Optional[Callable[[str], None]] = None,
                 on_answer: Optional[Callable[[object], None]] = None,
                 on_feedback: Optional[Callable[[bool], None]] = None,
                 on_stop: Optional[Callable[[], None]] = None,
                 on_always: Optional[Callable[[bool], None]] = None):
        if not TK_OK:
            raise RuntimeError("tkinter is not available")
        self.cfg = cfg_ui
        self.p = platform
        self.t = th.pick(cfg_ui.theme)
        self.look_name = "light" if self.t is th.LIGHT else "dark"
        self.lk = glassui.look(self.look_name)
        self.reduce_motion = bool(cfg_ui.reduce_motion)
        self.on_submit = on_submit or (lambda s: None)
        self.on_answer = on_answer or (lambda a: None)
        self.on_feedback = on_feedback or (lambda ok: None)
        self.on_stop = on_stop or (lambda: None)
        self.on_always = on_always or (lambda on: None)     # always listen: yes to the offer, or the capsule's close button
        self.q: "queue.Queue[tuple[str, dict]]" = queue.Queue()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("mickey")
        self._set_app_icon()
        fams = set(tkfont.families(self.root))
        self.font_family = next((f for f in (self.t.font, *FONT_FALLBACKS) if f in fams), "TkDefaultFont")
        text_fam = next((f for f in ("Segoe UI Variable Text", "SF Pro Text") if f in fams), self.font_family)
        disp_fam = next((f for f in ("Segoe UI Variable Display", "SF Pro Display") if f in fams), text_fam)
        self.icon_font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)
        self.f_body = (text_fam, 11)
        self.f_bar = (text_fam, 15)
        self.f_small = (text_fam, 10)
        self.f_small_b = (text_fam, 10, "bold")
        self.f_badge = (text_fam, 12, "bold")
        self.f_title = (disp_fam, 15, "bold")
        self.f_tiny = (text_fam, 8, "bold")
        try:                                       # pixels per design pixel: 1.0 at 100 % display scaling, 1.5 at 150 %
            self.u = max(1.0, float(self.root.winfo_fpixels("1i")) / 96.0)
        except Exception:  # noqa: BLE001
            self.u = 1.0
        self._history: list[str] = []
        self._hist_i = 0
        self._toast_after = None
        self._pill_after = None
        self._mode = "idle"
        self._bar_shown_at = 0.0
        self._prompt: Optional[int] = None
        self._gen: dict[int, int] = {}
        self._choices: list[dict] = []
        self._badges: list = []
        self._build_bar()
        self._build_pill()
        self._build_frame()
        self._build_ring()
        self._build_card()
        self._build_toast()
        self._build_lockbox()
        self._build_plan()
        self._build_aura()
        self.companion = None
        if companion_mod.enabled(cfg_ui):
            try:
                self.companion = companion_mod.Companion(self.root, self.t, self.reduce_motion,
                                                         make_window=lambda: _make_overlay(self.root),
                                                         pointer=self._pointer)
            except Exception as e:  # noqa: BLE001 -- the ring still marks each target without it
                log.warning("companion unavailable: %s", e)
        self.root.after(16, self._drain)

    # ===================================================================================================== icons
    def _set_app_icon(self):
        """The window / taskbar icon. Overlays are borderless, so this mostly shows in the taskbar and Alt-Tab."""
        try:
            img = iconset.window_icon()
            if img is not None:
                self.root.iconphoto(True, img)
        except Exception as e:  # noqa: BLE001
            log.debug("no app icon: %s", e)

    def _set_icon(self, label, name: str, px: int, glyph: str, fg: str):
        """Shows icon `name` on `label`, or the plain glyph if the icon can't be loaded."""
        img = iconset.load(name, px)
        if img is not None:
            label.configure(image=img, text="")
            label.image = img
        else:
            label.configure(image="", text=glyph, fg=fg)

    # ===================================================================================================== building
    # Every surface is one frosted glass panel (glasswin.GlassWindow): the screen behind it, blurred and tinted, a light rim,
    # round corners and a soft shadow. What sits on it is drawn on its canvas, laid out when it is shown. The rules, kept on
    # every surface: one thing to read first (the title or what you typed), one filled button (the action, named for what it
    # does), text buttons for the rest, system icons rather than emoji, and key hints only in a quiet footer.
    BAR_W, CARD_W, PLAN_W, SNACK_MAX = 640, 420, 460, 560
    PLACEHOLDER = "Ask Mickey to do something"
    WAKE_HINT = "Say \u201cMickey\u201d, then ask"
    AWAKE_HINT = "Listening \u00b7 just say it"          # called in the last five minutes: no name needed
    LOCK_HINT = "Locked \u00b7 Esc to unlock"

    def _glass(self, win):
        return glasswin.GlassWindow(win, self.look_name, self.icon_font)

    def _build_bar(self):
        lk = self.lk
        self.bar = _make_overlay(self.root, focus=True)
        self.bar.protocol("WM_DELETE_WINDOW", self.dock_close)         # put away, like its ×: Ctrl twice brings it back
        self.bar_g = self._glass(self.bar)
        # the arrow above it, and the curtain that rises from the arrow
        self.curtain = Curtain(self, _make_overlay(self.root))
        self.gaze_win = _make_overlay(self.root)                        # the faint dot of the third eye
        self.entry = tk.Entry(self.bar_g.c, font=self.f_bar, relief="flat", bd=0, highlightthickness=0, fg=lk.text,
                              insertbackground=lk.accent, insertwidth=2, selectbackground=lk.accent, selectforeground="#ffffff")
        self._placeholder = False
        self._reveal_after = None
        self._shine_after = None
        self._send_items: tuple = ()
        self.entry.bind("<Return>", lambda e: self._submit())
        self.entry.bind("<Escape>", lambda e: self._escape())
        # the hint is only a faint background line: a click in the field clears it, and it comes back when the
        # field is left empty
        self.entry.bind("<Button-1>", lambda e: self._clear_placeholder(), add="+")
        self.entry.bind("<FocusOut>", lambda e: (not self.entry.get().strip()) and self._set_placeholder(), add="+")
        self.entry.bind("<Up>", lambda e: self._hist(-1))
        self.entry.bind("<Down>", lambda e: self._hist(1))
        self.entry.bind("<Key>", self._on_key, add="+")
        self.entry.bind("<KeyRelease>", lambda e: (self._live_hint(), self._shine(), self._send_state(), self._maybe_widen()))
        self.bar.bind("<FocusOut>", lambda e: self.root.after(150, self._maybe_hide_on_blur))

    def _build_pill(self):
        self.pill = _make_overlay(self.root)
        self.pill_g = self._glass(self.pill)
        self._level = 0.0
        self._meter_on = False
        self._wave_after = None
        self._wave_items: list = []
        self._busy_after = None
        self._waves: dict = {}
        self._autorun = False

    def _build_card(self):
        self.card = _make_overlay(self.root, focus=True)
        self.card_g = self._glass(self.card)
        self.card_entry = tk.Entry(self.card_g.c, font=self.f_body, relief="flat", bd=0, highlightthickness=0,
                                   fg=self.lk.text, insertbackground=self.lk.accent, insertwidth=2)
        self._card_ask = False
        self._card_has_ok = False
        self.card.bind("<Return>", lambda e: self._card_enter())
        self.card.bind("<Escape>", lambda e: self._answer(None))
        for i in range(1, 10):
            self.card.bind(str(i), lambda e, i=i: self._pick(i))

    def _build_toast(self):
        self.toast = _make_overlay(self.root)
        self.toast_g = self._glass(self.toast)
        self.toast.bind("<Enter>", lambda e: self._hold_toast())
        self.toast.bind("<Leave>", lambda e: self._release_toast())

    def _build_plan(self):
        self.plan = _make_overlay(self.root, focus=True)
        self.plan_g = self._glass(self.plan)
        self.plan.bind("<Return>", lambda e: self._plan_answer(True))
        self.plan.bind("<Escape>", lambda e: self._plan_answer(None))

    def _build_aura(self):
        self.aura = _make_overlay(self.root)
        self.aura_g = self._glass(self.aura)
        self._always_on = False

    def aura_show(self):
        """Always listen: a capsule at the bottom of the screen whose edge glows purple, blue, pink and green, drifting
        slowly, with bars that follow your voice. What you say grows out of it into the text box and runs."""
        lk, g, c = self.lk, self.aura_g, self.aura_g.c
        U, S = self._u, glasswin.S
        h = max(U(54), self._line(self.f_body) + U(26))
        g.clear()
        x = S + U(10)
        g.image(x, S + h / 2, iconset.glass("listening", U(36)), anchor="w")
        x += U(36) + U(12)
        g.text(x, S + h / 2, "Always listening", self.f_body, lk.text, anchor="w")
        x += self._measure(self.f_body, "Always listening") + U(16)
        items = []
        for i in range(5):
            bx = x + i * U(7)
            items.append(c.create_line(bx, S + h / 2 - U(3), bx, S + h / 2 + U(3), fill=lk.accent, width=U(3.5),
                                       capstyle="round", tags=("ui", "aurabar")))
        x += 4 * U(7) + U(16)
        d = h - U(18)
        g.icon_button(x + d / 2, S + h / 2, d, "close", 8, lambda: self.on_always(False))
        x += d
        w = int(x - S + U(9))
        s = self._screen()
        g.paint((s.width - w) // 2, s.bottom - h - U(56), w, h, radius=h // 2)
        self._waves["aura"] = (c, items, h)
        self._always_on = True
        if not self.aura.winfo_viewable():
            self._show(self.aura)
        g.glow_start(self.reduce_motion, palette="aurora", speed=0.006, strength=1.15)
        self._aura_tint()
        self._wave()

    def _aura_tint(self, i: int = 0):
        """The bars drift through the same four colours as the edge."""
        if "aura" not in self._waves or self.reduce_motion:
            return
        cols = ["#a855f7", "#3b82f6", "#ec4899", "#22c55e"]
        c = self.aura_g.c
        for k, it in enumerate(c.find_withtag("aurabar")):
            t = (i / 90 + k / 5) % 1 * len(cols)
            a, b = cols[int(t) % len(cols)], cols[(int(t) + 1) % len(cols)]
            c.itemconfigure(it, fill=glassui.mix(a, b, t - int(t)))
        self.root.after(50, lambda: self._aura_tint(i + 1))

    def aura_hide(self):
        self._waves.pop("aura", None)
        self._always_on = False
        if self.aura.winfo_viewable():
            self._hide(self.aura)

    def offer_always(self):
        """After a mouse lock: "Keep listening?" Say yes, press Enter, or click the card."""
        self._card("Keep listening?", "I'll stay on and do what you say next. Say “yes”, press Enter, or click here.",
                   ok_text="Keep listening", kind="offer", cancel_text="Not now",
                   on_ok=lambda: self.on_always(True), on_cancel=lambda: self.on_always(False))

    def _spot(self, x: int, y: int, w: int, h: int, dx: int = 16, dy: int = 20) -> tuple[int, int]:
        """Where a w x h panel goes near (x, y): below-right like a tooltip, flipped to stay on the screen."""
        s = self._screen()
        m = glasswin.S
        px = x + dx if x + dx + w < s.right - m else x - dx - w
        py = y + dy if y + dy + h < s.bottom - m else y - dy - h
        return int(max(m, px)), int(max(m, py))

    def _u(self, v: float) -> int:
        """Design pixels to screen pixels (fonts scale with the display by themselves; sizes in pixels don't)."""
        return int(round(v * self.u))

    def _line(self, font) -> int:
        try:
            return int(tkfont.Font(root=self.root, font=font).metrics("linespace"))
        except Exception:  # noqa: BLE001
            return self._u(20)

    def _measure(self, font, s: str) -> int:
        try:
            return tkfont.Font(root=self.root, font=font).measure(s)
        except Exception:  # noqa: BLE001
            return 8 * len(s)

    def _build_lockbox(self):
        """A small always-on-top box in the top-right corner: 🔒 while physical mouse input is blocked, 🔓 briefly
        after. It is the visible half of the mouse lock (any key press unlocks)."""
        t = self.t
        self.lockbox = _make_overlay(self.root)
        self.lock_frame = tk.Frame(self.lockbox, bg=t.surface, padx=14, pady=8, highlightthickness=2,
                                   highlightbackground=t.warn)
        self.lock_frame.pack()
        self.lock_icon = tk.Label(self.lock_frame, text="🔒", font=(self.f_body[0], 18), bg=t.surface,
                                  fg=t.warn)
        self._set_icon(self.lock_icon, "locked", 40, "🔒", t.warn)
        self.lock_icon.pack(side="left", padx=(0, 10))
        col = tk.Frame(self.lock_frame, bg=t.surface)
        col.pack(side="left")
        self.lock_title = tk.Label(col, text="Mouse locked", font=self.f_body, fg=t.text, bg=t.surface, anchor="w")
        self.lock_title.pack(anchor="w")
        self.lock_sub = tk.Label(col, text="Press any key to unlock", font=self.f_small, fg=t.subtle, bg=t.surface,
                                 anchor="w")
        self.lock_sub.pack(anchor="w")
        self._lock_after = None
        self._lock_glass = False
        if sys.platform != "win32":
            _rgba_alpha(self.lockbox, 0.97)

    def _lock_show_glass(self, locked: bool) -> bool:
        """Windows: a translucent glass box with a real soft shadow (per-pixel alpha). False if it can't be done."""
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            from . import glass
            img = glass.render_lockbox(locked)
            self.lockbox.deiconify()
            self.lockbox.update_idletasks()
            hwnd = int(self.lockbox.wm_frame(), 16)
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            x, y = max(0, sw - img.width - 6), 4
            return glass.show_layered(hwnd, img, x, y)
        except Exception as e:  # noqa: BLE001 -- the plain box below is the fallback
            log.warning("glass lock box unavailable, using the plain one: %s", e)
            return False

    def lock_show(self, locked: bool):
        t = self.t
        if self._lock_after:
            self.root.after_cancel(self._lock_after)
            self._lock_after = None
        if self._lock_show_glass(locked):
            self._lock_glass = True
            if not locked:
                self._lock_after = self.root.after(1800, self._lock_hide)
            return
        self._lock_glass = False
        if locked:
            self._set_icon(self.lock_icon, "locked", 40, "🔒", t.warn)
            self.lock_title.configure(text="Mouse locked")
            self.lock_sub.configure(text="Press any key to unlock")
            self.lock_frame.configure(highlightbackground=t.warn)
        else:
            self._set_icon(self.lock_icon, "done", 40, "🔓", t.ok)
            self.lock_title.configure(text="Unlocked")
            self.lock_sub.configure(text="You have the mouse")
            self.lock_frame.configure(highlightbackground=t.ok)
        self.lockbox.update_idletasks()
        s = self._screen()
        w = self.lockbox.winfo_reqwidth()
        self.lockbox.geometry(f"+{max(8, s.right - w - 20)}+20")
        if not self.lockbox.winfo_viewable():
            self._show(self.lockbox)
        self.lockbox.lift()
        if not locked:
            self._lock_after = self.root.after(1800, self._lock_hide)

    def _lock_hide(self):
        self._lock_after = None
        if getattr(self, "_lock_glass", False):
            self.lockbox.withdraw()
        else:
            self._hide(self.lockbox)

    def _build_frame(self):
        """A thin accent outline around the window being driven, made from four slim click-through strips."""
        self.edges = [_make_overlay(self.root) for _ in range(4)]
        for e in self.edges:
            e.configure(bg=self.lk.accent)
            _rgba_alpha(e, 0.85)

    def _build_ring(self):
        self.ring = _make_overlay(self.root)
        key = "#010203"
        self.ring.configure(bg=key)
        try:
            self.ring.attributes("-transparentcolor", key)   # Windows
        except Exception:  # noqa: BLE001
            pass
        self.ring_canvas = tk.Canvas(self.ring, width=64, height=64, bg=key, highlightthickness=0)
        self.ring_canvas.pack()
        _rgba_alpha(self.ring, 0.9)

    # ===================================================================================================== geometry
    def _screen(self) -> Rect:
        return Rect(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())

    def _place_near(self, win, x: int, y: int, dx: int = 16, dy: int = 20):
        """Positions a window near (x, y), flipped to stay on screen. Like a tooltip, it prefers below-right."""
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        s = self._screen()
        px = x + dx if x + dx + w < s.right - 8 else x - dx - w
        py = y + dy if y + dy + h < s.bottom - 8 else y - dy - h
        px, py = max(8, px), max(8, py)
        win.geometry(f"+{int(px)}+{int(py)}")
        return Rect(int(px), int(py), int(px + w), int(py + h))

    def _pointer(self) -> tuple[int, int]:
        if self.p is not None:
            try:
                return self.p.cursor_pos()
            except Exception:  # noqa: BLE001
                pass
        return self.root.winfo_pointerxy()

    def _curtain_windows(self) -> list:
        c = getattr(self, "curtain", None)
        return [c.win] if c is not None else []

    def _own_windows(self) -> list:
        own = [self.bar, *self._curtain_windows(), self.gaze_win, self.pill, self.ring, self.card, self.toast, self.plan, self.lockbox] + self.edges + self._badges
        if getattr(self, "companion", None) is not None:
            own.append(self.companion.win)
        return own

    def _register_own(self):
        """Tells the platform where our windows are, so they're masked out of screenshots."""
        if self.p is None:
            return
        rects = []
        for w in self._own_windows():
            try:
                if w.winfo_viewable():
                    rects.append(Rect(w.winfo_rootx(), w.winfo_rooty(), w.winfo_rootx() + w.winfo_width(),
                                      w.winfo_rooty() + w.winfo_height()))
            except Exception:  # noqa: BLE001
                pass
        setter = getattr(self.p, "set_own_rects", None)
        if callable(setter):
            setter(rects)
        excl = getattr(self.p, "exclude_window", None)
        if callable(excl):   # Windows: hide our windows from capture and from targeting, once per window
            for w in self._own_windows():
                try:
                    h = int(w.wm_frame(), 16)
                except Exception:  # noqa: BLE001
                    continue
                if h and h not in self.p.excluded_windows:
                    excl(h)

    def _show(self, win, rise: bool = True):
        self._gen[id(win)] = self._gen.get(id(win), 0) + 1
        win.deiconify()
        win.lift()
        _to_top(win)
        if not self.reduce_motion:
            _rgba_alpha(win, 0.0)
            self._fade(win, 0.0, 0.98, 160)
        g = self._glass_of(win)
        if g is not None and rise:
            g.rise(self.reduce_motion)
        self.root.after(20, self._register_own)

    def _fade(self, win, a: float, b: float, ms: int, then: Optional[Callable] = None):
        steps = max(1, ms // 16)

        def step(i=0):
            _rgba_alpha(win, a + (b - a) * (i / steps))
            if i < steps:
                self.root.after(16, lambda: step(i + 1))
            elif then:
                then()
        step()

    def _glass_of(self, win):
        for name in ("bar", "pill", "card", "plan", "toast", "aura"):
            if getattr(self, name, None) is win:
                return getattr(self, name + "_g", None)
        return None

    def _hide(self, win):
        g = Overlay._glass_of(self, win)
        if g is not None:
            g.glow_stop()
        _x11_blur(win)      # give the keyboard back before the window goes away (no-op for the passive surfaces)
        gen = self._gen.get(id(win), 0) + 1
        self._gen[id(win)] = gen
        if self.reduce_motion:
            win.withdraw()
        else:
            # if the window is shown again before the fade ends, the stale fade must not withdraw it
            self._fade(win, 0.98, 0.0, 120, lambda: self._gen.get(id(win)) == gen and win.withdraw())
        self.root.after(140, self._register_own)

    # ===================================================================================================== the bar
    def show_bar(self, x: int, y: int, context_label: str = "", suggestions: Optional[list[str]] = None,
                 text: str = "", from_aura: bool = False, run: bool = False):
        """The bar at the pointer: a chip saying what Mickey is looking at, one big field with the pick and a send button,
        recent requests as chips, and a quiet footer. What was heard by voice flows into the field word by word while a
        light runs round the edge. When it was listening, the bar grows out of the listening pill (or, in always-listen
        mode, out of the capsule at the bottom of the screen) instead of appearing on its own; `run` sends what was heard
        by itself once it has flowed in, unless you start editing or press Esc."""
        src = None
        if text and from_aura and self.aura.winfo_viewable():
            X, Y, W0, H0 = self.aura_g.geo
            src = (X + glasswin.S, Y + glasswin.S) + self.aura_g.size
        elif text and self.pill.winfo_viewable():
            X, Y, W0, H0 = self.pill_g.geo
            src = (X + glasswin.S, Y + glasswin.S) + self.pill_g.size
            self._waves.pop("pill", None)
            self._meter_on = False
            self._stop_busy()
            self.pill.withdraw()
        else:
            self.pill_hide()
        self._autorun = bool(run and text)
        self._cancel_reveal()
        heard = bool(text)
        self._paint_bar(self.BAR_W_SMALL, heard)
        self.entry.delete(0, "end")
        self._placeholder = False
        self._mode = "bar"
        self._bar_shown_at = time.monotonic()
        self._show(self.bar, rise=src is None)
        self.bar.after(30, self._grab_focus)
        if heard:
            g = self.bar_g
            self.entry.delete(0, "end")

            def begin():
                g.glow_start(self.reduce_motion, palette="aurora" if from_aura else None)
                self._reveal(text)
            if src is not None:
                g.morph(src, self.reduce_motion, then=begin)
            else:
                begin()
        else:
            self._set_placeholder()
        self._live_hint()
        self._send_state()

    # The bar is one small field pinned in the middle, just above the taskbar: [mic] text [lock] [send]. It widens once
    # what you type no longer fits. It never follows the pointer and has no chips or footers.
    BAR_W_SMALL, BAR_W_WIDE = 440, 640

    def _work_bottom(self) -> int:
        """The top of the taskbar (the bottom of the work area), so the bar sits just above it."""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                r = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):   # SPI_GETWORKAREA
                    return int(r.bottom)
            except Exception:  # noqa: BLE001
                pass
        return self._screen().bottom - self._u(56)

    def _paint_bar(self, width: int, heard: bool = False):
        lk, g, c = self.lk, self.bar_g, self.bar_g.c
        U, S = self._u, glasswin.S
        W, pad = U(width), U(6)
        self._bar_w = width
        keep = self.entry.get() if not self._placeholder else None
        g.clear()
        fh = max(U(44), self._line(self.f_bar) + U(18))
        fx0, fx1, fy = S + pad, S + W - pad, S + pad
        field = (fx0, fy, fx1, fy + fh)
        d = fh - U(12)
        cy = fy + fh / 2
        # the microphone, on the left: talking is the main way to use Mickey
        mcx = fx0 + U(6) + d / 2
        state = "listening" if heard else getattr(self, "_bar_icon", "idle")
        mode = self._lock_state()
        if state == "idle" and mode != "off":
            state = "always"                              # the microphone is locked open
        if state == "idle" and getattr(self, "_eye_on", False):
            state = "eye"                                 # the third eye is on: the button is an eye
        glyph, ck = self.DOCK_ICON.get(state, ("mic", "subtle"))
        colour = self.STATE_COLOUR.get(state) or getattr(lk, ck, lk.subtle)
        live = state in ("listening", "always", "eye")
        if state == "eye":                                 # the third eye: an eye turned a quarter turn, black on the blue button
            g.icon_button(mcx, cy, d, "", 11, lambda: None, primary=True, fg="#000000")
            self._draw_eye(f"w{g._n}", mcx, cy, d)
        elif live:                                         # listening: the whole button turns blue, the mic goes black
            g.icon_button(mcx, cy, d, glyph, 11, lambda: None, primary=True, fg="#000000")
        else:
            g.icon_button(mcx, cy, d, glyph, 11, lambda: None, fg=colour)
        self._mic_glow_set(live, mcx, cy, d, "#2dd4bf" if state == "eye" else lk.accent)
        if state in ("idle", "listening", "always", "eye"):
            self._mic_gestures(f"w{g._n}", mcx, cy, d)           # click = talk; pulled = a gear stick, four ways
        else:
            self._gear, self._gear_text, self._gear_drawn = None, None, (0, 0)   # Mickey is working: no stick to hold now
        # send, on the right; the lock just left of it
        scx = fx1 - U(6) - d / 2
        on = g.image(scx - d / 2, cy - d / 2, glassui.pill_button(d, d, self.look_name, True), tags=("send", "send_on"))
        off = g.image(scx - d / 2, cy - d / 2, glassui.pill_button(d, d, self.look_name, False), tags=("send", "send_off"))
        working = bool(getattr(self, "_working", False))
        sg = g.glyph(scx, cy, "stop" if working else "send", 11, "#ffffff", tags=("send",))
        self._send_items = (on, off, sg)
        g._clickable("send", lambda: (self._submit() if self._entry_text() or not working else self.on_stop()))
        lcx = scx - d - U(4)
        locked = mode == "full"
        g.glyph(lcx, cy, "lock" if locked else "unlock", 11, lk.accent if locked else lk.faint, tags=("lockbtn",))
        hit = c.create_rectangle(lcx - d / 2, cy - d / 2, lcx + d / 2, cy + d / 2, outline="", fill="",
                                 tags=("ui", "lockbtn"))
        c.tag_lower(hit)
        g._clickable("lockbtn", self._lock_click)
        acx = lcx - d + U(2)                                  # the curtain's arrow, inside the field
        self.curtain.draw_arrow(acx, cy, d)
        self._spots = {"mic": (mcx, cy, d), "curtain": (acx, cy, d), "lock": (lcx, cy, d), "send": (scx, cy, d)}
        ex = mcx + d / 2 + U(10)
        ew = int(acx - d / 2 - U(4) - ex)
        eh = self._line(self.f_bar) + U(6)
        self._shine_span = (fx0 + fh / 2, fx1 - fh / 2, fy + fh - U(1))
        c.create_line(fx0, fy, fx0, fy, fill=lk.accent, width=U(2), capstyle="round", state="hidden", tags=("ui", "shine"))
        self.bar_hint = c.create_text(-100, -100, text="", tags=("ui",))      # hints are gone; the item stays for old callers
        h = fh + 2 * pad

        line_col = self.STATE_COLOUR.get(state)

        # the close badge sits on the bar's top-right corner, inside the bar's own window (a separate window is what
        # let the screen behind show through before)
        bcx, bcy, br = S + W - U(3), S + U(3), U(9)

        def deco(img):
            glassui.field(img, field, self.look_name, focus=True, line_colour=line_col)
            glassui.solid_badge(img, bcx, bcy, br, self.look_name)
        px = (self._screen().width - W) // 2
        py = self._work_bottom() - h - U(10) - S
        g.paint(px, py, W, h, radius=U(24), decorate=deco, solid=True)
        self._close_widgets(bcx, bcy, br)
        self.curtain.place()
        bg = g.colour_at(ex, cy - U(3), ex + U(30), cy + U(3))
        self.entry.configure(bg=bg, disabledbackground=bg, fg=lk.text)
        c.delete("entry")
        self._entry_xy = (ex, cy - eh / 2)
        c.create_window(ex, cy - eh / 2, window=self.entry, anchor="nw", width=ew, height=eh, tags=("ui", "entry"))
        c.tag_raise("send")
        if keep is not None:
            self.entry.delete(0, "end")
            self.entry.insert(0, keep)
            self.entry.icursor("end")
        self._send_state()
        self._awake_glow()                                    # a repaint while it is listening to you keeps the light on

    def _close_widgets(self, cx: float, cy: float, r: float):
        """The little × on the bar's corner, and pulling the bar down (from any empty part of it) to put it away. Ctrl
        twice, the hotkey or the tray icon bring it back."""
        g, c, U = self.bar_g, self.bar_g.c, self._u
        fill = glassui._hex(glassui.SOLID["light" if self.look_name == "light" else "dark"])
        c.create_oval(cx - r + 1, cy - r + 1, cx + r - 1, cy + r - 1, fill=fill, outline=fill, tags=("ui", "closebtn"))
        item = g.glyph(cx, cy, "close", 7, self.lk.faint, tags=("closebtn",))
        g._clickable("closebtn", self.dock_close, item, self.lk.text, self.lk.faint)
        st = {"y0": None}

        def down(e):
            cur = c.gettags("current")
            st["y0"] = e.y_root if (not cur or "glass" in cur) else None      # only an empty part of the bar

        def move(e):
            if self._gear_move(e):
                return
            if st["y0"] is not None and e.y_root - st["y0"] >= U(30):
                st["y0"] = None
                self.dock_close()
        c.bind("<ButtonPress-1>", down)
        c.bind("<B1-Motion>", move)

    def dock_close(self):
        self.docked = False
        self.curtain.hide_all()
        if self._mode == "bar":
            self._mode = "idle"
        self._hide(self.bar)

    def _want_width(self, icon=None) -> int:
        """Small, unless your words (or a question or an error of Mickey's) don't fit in it."""
        s = self._entry_text() or (getattr(self, "_status", "") if icon in self.WIDE_FOR else "")
        return self.BAR_W_WIDE if self._measure(self.f_bar, s) > self._room(self.BAR_W_SMALL) else self.BAR_W_SMALL

    def _maybe_widen(self, spoken: bool = False):
        """Grow the bar once the text no longer fits; shrink back when it is cleared."""
        if self._mode != "bar" and not spoken:
            return
        t = self._entry_text()
        want = self._want_width()
        if want != getattr(self, "_bar_w", self.BAR_W_SMALL):
            self._paint_bar(want)
            if not spoken:
                self.entry.focus_set()
        if spoken:
            self.root.after(30, lambda: self.entry.xview_moveto(0.0 if self._placeholder else 1.0))     # the newest words stay in sight
        # a sentence too long for the bar rises into the curtain, which keeps showing it as it grows
        cur = self.curtain
        too_long = self._measure(self.f_bar, t) > self._room(self.BAR_W_WIDE)
        if too_long and not cur.is_open:
            cur.open(auto=True)
        if cur.is_open:
            cur.set_draft(t)
            if cur.auto and too_long:
                cur._cancel_close()
            elif cur.auto:
                cur.close_soon(2500)

    # ---- the dock: the bar never goes away. It says what Mickey is doing, in its own text, and its send button turns
    # into Stop while Mickey works. Typing into it while Mickey works corrects the task.
    def dock_show(self):
        first = not getattr(self, "dock_mode", False)
        self.dock_mode = True
        self.docked = True
        if not self.bar.winfo_viewable():
            self.show_bar(0, 0)
        if first:
            self._keep_on_top()
            if not getattr(self, "no_tip", False):         # the introduction says it better
                self.root.after(2500, lambda: self._show_tip(5000))    # once, so the drag-up is discovered

    def bar_places(self) -> tuple:
        """Where the bar and its buttons are on the screen, for its introduction (ui/bartour.py): the box, and name -> (x, y, size)."""
        X, Y = self.bar.winfo_rootx(), self.bar.winfo_rooty()
        x, y = self.bar_g.panel_xy()
        w, h = self.bar_g.size
        return (x, y, w, h), {k: (int(X + cx), int(Y + cy), int(d)) for k, (cx, cy, d) in self._spots.items()}

    def _keep_on_top(self):
        """Other always-on-top windows (a video, a game launcher) can cover it: put it back in front every second.
        The frosted glass is a picture of what is behind the bar, so when that changes it is taken again (at most
        every 2 s, and only when the picture really differs)."""
        try:
            if getattr(self, "docked", False):
                for w in (self.bar,) + ((self.curtain.win,) if self.curtain.is_open else ()):
                    if not w.winfo_viewable():
                        w.deiconify()
                    _to_top(w)
        except Exception:  # noqa: BLE001
            pass
        self.root.after(1000, self._keep_on_top)

    # icon on the bar's left for each state: (glyph, colour key). Idle is the microphone.
    DOCK_ICON = {"eye": ("eye", "accent"), "idle": ("mic", "subtle"), "always": ("mic", "accent"), "listening": ("mic", "accent"), "thinking": ("sparkle", "accent"),
                 "acting": ("sparkle", "accent"), "locked": ("lock", "accent"), "confirm": ("warning", "warn"),
                 "ask": ("help", "accent"), "choices": ("list", "accent"), "plan": ("list", "accent"),
                 "done": ("check", "accent"), "error": ("warning", "warn"), "stopped": ("stop", "subtle"),
                 "info": ("bulb", "accent")}

    # Only the outline and the icon take the state's colour; the bar itself stays as it is. Idle keeps the usual look.
    STATE_COLOUR = {"eye": "#2dd4bf", "always": "#3b82f6", "listening": "#3b82f6", "thinking": "#a78bfa", "acting": "#3b82f6", "locked": "#22d3ee",
                    "confirm": "#f59e0b", "ask": "#f59e0b", "choices": "#f59e0b", "plan": "#f59e0b",
                    "done": "#22c55e", "error": "#ef4444", "stopped": "#94a3b8", "info": "#3b82f6"}

    def bar_status(self, text: str, working: Optional[bool] = None, icon: Optional[str] = None,
                   clear_ms: int = 0):
        """Puts a message in the bar (its faint text) and sets the left icon. Everything Mickey says goes here."""
        self._status = " ".join((text or "").split())[:400]
        repaint = False
        if working is not None and working != getattr(self, "_working", False):
            self._working = working
            repaint = True
        want = self._want_width(icon)
        if want != getattr(self, "_bar_w", self.BAR_W_SMALL):
            self._bar_w, repaint = want, True
        icon = icon or ("acting" if getattr(self, "_working", False) else "idle")
        if getattr(self, "_locked", False) and icon in ("acting", "thinking"):
            icon = "locked"
        if icon != getattr(self, "_bar_icon", "idle"):
            self._bar_icon = icon
            repaint = True
        if repaint:
            if not self._entry_text():
                self._placeholder = True
            self._paint_bar(getattr(self, "_bar_w", self.BAR_W_SMALL))
        if self._placeholder:
            self._set_placeholder()
        if getattr(self, "_status_after", None):
            self.root.after_cancel(self._status_after)
            self._status_after = None
        if clear_ms:
            self._status_after = self.root.after(clear_ms, self._status_reset)

    def say(self, text: str):
        """Records something Mickey said in the chat. It never opens the chat: that is for you to do (the arrow). By
        itself the chat opens for one thing only, your own words when they no longer fit in the bar."""
        self.curtain.add("mickey", text)

    @staticmethod
    def _brief(summary: str) -> str:
        """A result as the bar shows it: "Done: scroll down. (instant, 121.3 ms)" is "Scroll down". The chat keeps it whole."""
        s = re.sub(r"\s*\([^()]*\b\d+(?:\.\d+)?(?:e[+-]?\d+)? ms\)\s*$", "", summary or "")
        s = re.sub(r"^Done: (?=\S)", "", s)
        return s[:1].upper() + s[1:]

    WIDE_FOR = ("confirm", "plan", "ask", "choices", "error", "done")        # worth a wider bar when they don't fit; the rest is cut

    NOT_WORDS = 172                                                  # the bar's buttons and edges, on the way to the words' width

    def _room(self, width: Optional[int] = None) -> int:
        """How many pixels of words the bar holds (at this width, or now)."""
        return self._u((width or getattr(self, "_bar_w", self.BAR_W_SMALL)) - self.NOT_WORDS)

    def _bar_line(self, s: str) -> str:
        """What Mickey says, cut to fit the bar. The keys that answer a question ("Enter = go") are never cut off."""
        m = re.search(r"\s*(Enter = .*|\(type[^()]*\))$", s)
        tail = "  " + m[1] if m else ""
        head = s[:m.start()] if m else s
        return self._fit(head, self.f_bar, max(self._u(60), self._room() - self._measure(self.f_bar, tail))) + tail

    def _status_reset(self):
        self._status_after = None
        if not getattr(self, "_working", False) and getattr(self, "_bar_q", None) is None:
            self.bar_status("", working=False, icon="idle")

    def _bar_question(self, kind: str, text: str, data=None):
        """A question from Mickey, answered in the bar: Enter = yes / send, Esc = no / stop."""
        self._bar_q = (kind, data)
        self.say(text)
        self.bar_status(text, icon=kind)
        self._mode = "bar"
        self.bar.after(30, self._grab_focus)

    def _bar_answer(self, value):
        q, self._bar_q = getattr(self, "_bar_q", None), None
        if q is None:
            return False
        kind, data = q
        self.clear_badges()
        if kind == "plan" or kind == "ask" or kind == "confirm":
            self._reply(value)
        elif kind == "choices":
            if value is None:
                self._reply(None)
            else:
                self._pick(value)
        elif kind == "offer":
            cb = getattr(self, "_card_cb", None)
            self._card_cb = None
            if cb:
                (cb[0] if value else cb[1])()
        self._set_placeholder("")
        self.bar_status("", icon="acting" if getattr(self, "_working", False) else "idle")
        return True

    def _awake_show(self, on: bool, ms: int = 0):
        """Mickey heard its name: the light runs round the bar's edge until the request comes, or `ms` are up."""
        t, self._awake_after = getattr(self, "_awake_after", None), None
        if t is not None:
            self.root.after_cancel(t)
        was, self._awake_on = getattr(self, "_awake_on", False), on
        if on:
            if ms:
                self._awake_after = self.root.after(ms, lambda: self._awake_show(False))
            if not was:
                self._awake_glow()
        elif was:
            self.bar_g.glow_stop()

    def _awake_glow(self):
        if getattr(self, "_awake_on", False):
            self.bar_g.glow_start(self.reduce_motion, palette="aurora", speed=0.012, strength=1.3)

    def _dock_handle(self, kind: str, d: dict) -> bool:
        """With the dock, everything Mickey shows is words and an icon in the bar: no capsules, cards, toasts, rings
        or frames over the screen. True = handled here."""
        if kind == "bar":
            if not getattr(self, "docked", False):
                self.dock_show()                       # closed with ×: Ctrl twice, the hotkey or the tray bring it back
            self.bar.deiconify()
            self.bar.lift()
            _to_top(self.bar)
            self._mode = "bar"
            self._bar_shown_at = time.monotonic()
            self.bar.after(30, self._grab_focus)
            if d.get("text"):
                self._clear_placeholder()
                if getattr(self, "_live_words", False):           # the live words become the final ones, not added to them
                    self._live_words = False
                    self.entry.delete(0, "end")
                self.entry.insert(0, d["text"])
                self._maybe_widen(spoken=True)
            return True
        if kind == "words":                             # what you are saying, written in the bar as you say it
            if self._placeholder or getattr(self, "_live_words", False) or not self._entry_text():
                self._clear_placeholder()
                self.entry.delete(0, "end")
                self.entry.insert(0, d.get("text", ""))
                self.entry.configure(fg=self.lk.text)
                self._live_words = True
                self._maybe_widen(spoken=True)
            return True
        if kind == "heard":
            self._live_words = False
            self._clear_placeholder()
            self.entry.delete(0, "end")
            self.entry.insert(0, d.get("text", ""))
            self.bar_status("", icon="idle")
            self._maybe_widen(spoken=True)
            if d.get("run"):
                self.root.after(1 if d.get("fast") else 300, self._submit)        # a short command runs now; a request is seen first
            return True
        if kind == "session":
            self._session = bool(d.get("on"))
            self._status_reset()
            return True
        if kind == "awake":
            self._awake_show(bool(d.get("on")), int(d.get("ms", 0) or 0))
            return True
        if kind == "hide_bar":
            self.hide_bar()
            return True
        if kind == "state":
            st = d.get("state")
            if st in ("thinking", "acting"):
                self.bar_status(d.get("text", "") or "Working…", working=True, icon=st)
            elif st == "listening":
                self.bar_status(d.get("text", "") or "Listening…", icon="listening")
            elif st == "previewing":
                self.bar_status(d.get("text", ""), icon="plan")
            elif st == "asking":
                if getattr(self, "_bar_q", None) is None:
                    self._bar_question("ask", f"{d.get('text', '')}  (type, Enter · Esc stops)")
            elif st == "stopped":
                self._bar_q = None
                self.clear_badges()
                self.bar_status(d.get("text", "Stopped."), working=False, icon="stopped", clear_ms=4000)
            return True
        if kind == "step":
            self.bar_status(d.get("desc", ""), working=True, icon="acting")
            return True
        if kind == "result":
            if not d.get("ok"):
                self.bar_status(f"{d.get('how', 'That did not work')}. Trying another way.", icon="acting")
            return True
        if kind == "lock":
            self._locked = bool(d.get("locked"))
            self.bar_status("Your mouse is locked while I work · Esc stops me" if self._locked else self._status,
                            icon="locked" if self._locked else None)
            return True
        if kind == "confirm":
            self._bar_question("confirm", f"{d.get('desc', '')}? {d.get('reason', '')}  Enter = do it · Esc = no")
            return True
        if kind == "plan":
            steps = d.get("steps") or []
            self._bar_question("plan", f"{d.get('summary', '')} ({len(steps)} steps)  Enter = go · Esc = cancel")
            return True
        if kind == "choices":
            opts = d.get("options", [])
            self.show_choices_badges(opts)
            lst = "  ".join(f"{o['mark']} {o['label'][:18]}" for o in opts[:5])
            self._bar_question("choices", f"{d.get('question', 'Which one?')}  {lst}  (type a number)", opts)
            return True
        if kind == "guide":
            self.bar_status(d.get("desc", ""), icon="info", clear_ms=5000)
            return True
        if kind == "done":
            self._bar_q = None
            self.clear_badges()
            secs = d.get("ms", 0) / 1000.0
            meta = f"  ·  {secs:.1f} s" if secs >= 1 else ""
            self.say(d.get("summary", "Done."))
            self.bar_status(self._brief(d.get("summary", "Done.")) + meta, working=False, icon="done" if d.get("ok") else "error",
                            clear_ms=6000)
            return True
        if kind == "error":
            self.say(d.get("text", "Something went wrong."))
            self.bar_status(d.get("text", "Something went wrong."), working=False, icon="error", clear_ms=7000)
            return True
        if kind == "toast":
            t = d.get("text", "")
            meta = d.get("meta", "")
            if d.get("ok") is False:
                self.say(f"{t} {meta}".strip())            # the whole message, there to read when you open the chat
            self.bar_status(f"{t} · {meta}" if meta and d.get("meta") not in ("microphone", "voice") else t,
                            icon="error" if d.get("ok") is False else "info", clear_ms=5000)
            return True
        if kind == "idle":
            self._bar_q = None
            if getattr(self, "_live_words", False):                   # words that never became a request: gone with the listening
                self._live_words = False
                self.entry.delete(0, "end")
                self._set_placeholder()
                self._maybe_widen(spoken=True)
            if getattr(self, "_bar_icon", "idle") == "listening" and self._lock_state() == "off":
                self.bar_status("", working=False, icon="idle")      # the listening ended (or was cancelled): blue off
            elif getattr(self, "_working", False):
                self.bar_status(self._status, working=False, icon="idle", clear_ms=6000)
            return True
        if kind == "always":                           # always-listening really is on (or really is off)
            mode = d.get("mode") or ("listen" if d.get("on") else "off")
            if mode != self._lock_state():
                self._apply_mode(mode)
            return True
        if kind in ("frame", "offer_always", "offer_answer", "level"):
            return True                                # nothing floats over the screen any more
        return False

    def show_choices_badges(self, options: list):
        """The numbers on the candidates themselves stay: they point at the things on screen you are choosing from."""
        self.clear_badges()
        self._choices = options
        for o in options[:9]:
            r = Rect.from_list(o["rect"])
            b = _make_overlay(self.root)
            lb = tk.Label(b, text=str(o["mark"]), font=self.f_badge, fg="#ffffff", bg=self.lk.accent, padx=8, pady=1)
            lb.pack()
            lb.bind("<Button-1>", lambda e, m=o["mark"]: self._bar_answer(m))
            b.geometry(f"+{max(0, r.left - 10)}+{max(0, r.top - 10)}")
            b.deiconify()
            b.lift()
            self._badges.append(b)

    def _escape(self):
        if getattr(self, "_bar_q", None) is not None:
            self._bar_answer(None)
        elif getattr(self, "_working", False) and not self._entry_text():
            self.on_stop()
        else:
            self.hide_bar()

    def _mic_click(self):
        if getattr(self, "_eye_on", False):         # the third eye is on: one tap on the mic turns it off
            self._request_eye(False)
            return
        if self._lock_state() != "off":          # listening all the time: one tap on the mic ends it
            self._request_mode("off")
            return
        fn = getattr(self, "on_mic", None)
        if callable(fn):
            if not getattr(self, "docked", False):
                self.hide_bar()
            else:                                # it answers the finger at once; Mickey's own state then confirms or springs it back
                if getattr(self, "_bar_icon", "idle") == "listening":
                    self.bar_status("", icon="idle")
                elif getattr(self, "_bar_icon", "idle") == "idle":
                    self._mic_hide_tip_now()
                    self.bar_status("Listening…", icon="listening")
            fn()
        else:
            self.toast_show("Voice isn't set up yet", "Install the voice add-on to talk to Mickey.", ok=False, feedback=False)

    # ---- the lock. Off; "listen" (the mic dragged up: the microphone stays open); "full" (the lock: the microphone stays
    # open AND your mouse is held until Esc).
    def _lock_state(self) -> str:
        return getattr(self, "_lock_mode", "off")

    def _apply_mode(self, mode: str):
        self._lock_mode = mode
        if mode == "off" and getattr(self, "_bar_icon", "idle") == "listening":
            self._bar_icon = "idle"                    # turning listening off turns the blue off with it, in the same repaint
            self._status = ""
        self._paint_bar(getattr(self, "_bar_w", self.BAR_W_SMALL))
        if self._placeholder:
            self._set_placeholder()
        if mode == "full":
            self._hint_flip = False
            self._rotate_hint()

    def _draw_eye(self, tag: str, cx: float, cy: float, d: float):
        """An eye on its side (the third eye is the vertical one): an almond standing up with its iris, in black."""
        import math
        c, U = self.bar_g.c, self._u
        hh, hw = d * 0.34, d * 0.2                        # half height, half width of the almond
        pts = []
        for i in range(0, 25):
            t = -1 + i / 12
            pts += [cx + hw * (1 - t * t) ** 0.9, cy + t * hh]
        for i in range(0, 25):
            t = 1 - i / 12
            pts += [cx - hw * (1 - t * t) ** 0.9, cy + t * hh]
        c.create_polygon(*pts, fill="", outline="#000000", width=max(2, U(2)), joinstyle="round", tags=("ui", tag))
        r = d * 0.085
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#000000", outline="", tags=("ui", tag))

    def _request_eye(self, on: bool):
        """The mic dragged left: the third eye (where you look) on, or off again. Mickey answers with an "eye" event."""
        fn = getattr(self, "on_eye", None)
        if not callable(fn):
            self.toast_show("The third eye isn't set up", "Install it with: pip install -e \".[eye]\"", ok=False, feedback=False)
            return
        if on:
            self.bar_status("Starting the third eye…", icon="idle")
        self._eye_starting = bool(on)
        fn(on)

    def _eye_event(self, d: dict):
        """What the app says about the third eye: starting, calibrating (the dots), on, off, or a plain-words error."""
        st = d.get("state")
        if st == "dot":
            self._eye_dot(d)
            return
        self._eye_starting = st == "starting"
        if st == "on":
            self._eye_on = True
            self._eye_close_dots()
            self.bar_status(d.get("text") or self.EYE_ON, icon="idle")
            self._gaze_tick()
        elif st in ("off", "error"):
            self._eye_on = False
            self._eye_close_dots()
            self._gaze_hide()
            self.bar_status(d.get("text", "") if st == "error" else "", icon="error" if st == "error" else "idle", clear_ms=6000 if st == "error" else 0)
            if st == "error" and d.get("text"):
                self.say(d["text"])
        elif st == "starting":
            self.bar_status(d.get("text", "Starting the third eye…"), icon="idle")
        self._paint_bar(getattr(self, "_bar_w", self.BAR_W_SMALL))      # the mic button becomes the eye, or the mic again
        if self._placeholder:
            self._set_placeholder()
        self._eye_pick()

    EYE_ON = "Third eye on · tap to stop"

    # -- the dot that shows where Mickey thinks you are looking: faint, click-through, only while the third eye is on
    def _gaze_tick(self):
        j = getattr(self, "_gaze_job", None)
        if j is not None:
            return
        def tick():
            self._gaze_job = None
            if not getattr(self, "_eye_on", False):
                return
            try:
                pt = self.eye_point() if callable(getattr(self, "eye_point", None)) else None
                if pt is None:
                    self._gaze_hide(keep_job=True)
                    self._gaze_xy = None
                else:                                              # the dot glides to the estimate instead of jumping to it
                    cur = getattr(self, "_gaze_xy", None) or pt
                    k = 1.0 if self.reduce_motion else 0.22
                    cur = (cur[0] + (pt[0] - cur[0]) * k, cur[1] + (pt[1] - cur[1]) * k)
                    self._gaze_xy = cur
                    self._gaze_show(int(cur[0]), int(cur[1]))
            except Exception as e:  # noqa: BLE001
                log.debug("gaze dot: %s", e)
            self._gaze_job = self.root.after(33, tick)
        self._gaze_job = self.root.after(0, tick)

    def _gaze_show(self, x: int, y: int):
        from . import companion as comp, glass
        from PIL import Image, ImageDraw, ImageFilter
        w = self.gaze_win
        d = self._u(34)
        if getattr(self, "_gaze_img", None) is None:
            img = Image.new("RGBA", (d, d), (0, 0, 0, 0))
            dr = ImageDraw.Draw(img)
            dr.ellipse((d * 0.12, d * 0.12, d * 0.88, d * 0.88), fill=(45, 212, 191, 70))
            img = img.filter(ImageFilter.GaussianBlur(d * 0.06))
            dr = ImageDraw.Draw(img)
            dr.ellipse((d * 0.30, d * 0.30, d * 0.70, d * 0.70), outline=(45, 212, 191, 190), width=max(1, d // 16))
            self._gaze_img = img
        px, py = int(x - d / 2), int(y - d / 2)
        if sys.platform == "win32":
            if not w.winfo_viewable():
                w.deiconify()
                w.update_idletasks()
                glass.show_layered(int(w.wm_frame(), 16), self._gaze_img, px, py)
                self.root.after(20, self._register_own)
            else:
                comp._win_move(int(w.wm_frame(), 16), px, py)

    def _gaze_hide(self, keep_job: bool = False):
        if not keep_job:
            j = getattr(self, "_gaze_job", None)
            if j is not None:
                try:
                    self.root.after_cancel(j)
                except Exception:  # noqa: BLE001
                    pass
                self._gaze_job = None
        try:
            self.gaze_win.withdraw()
        except Exception:  # noqa: BLE001
            pass

    # -- calibration: a dim screen with one dot at a time (the app moves it and watches your eyes)
    def _eye_dot(self, d: dict):
        win = getattr(self, "_eye_cal", None)
        if d.get("done"):
            self._eye_close_dots()
            return
        if win is None:
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            try:
                win.attributes("-alpha", 0.9)
            except Exception:  # noqa: BLE001
                pass
            s = self._screen()
            win.geometry(f"{s.right}x{s.bottom}+0+0")
            cv = tk.Canvas(win, width=s.right, height=s.bottom, bg="#0b0d12", highlightthickness=0)
            cv.pack()
            win.bind("<Escape>", lambda e: self._request_eye(False))
            win.focus_force()
            self._eye_cal, self._eye_cv = win, cv
            _exclude_hint = getattr(glasswin, "_exclude_from_capture", None)
            if callable(_exclude_hint):
                _exclude_hint(win)
        cv = self._eye_cv
        cv.delete("all")
        x, y, U = d["x"], d["y"], self._u
        cv.create_text(self._screen().right // 2, self._screen().bottom // 2, text=f"Look at the dot  ({d.get('n', 1)} of {d.get('of', 9)})   ·   Esc to cancel",
                       fill="#5b6478", font=self.f_body)
        for r, col in ((U(26), "#16303a"), (U(16), "#1d5a68"), (U(8), "#2dd4bf")):
            cv.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")
        win = self._eye_cal
        win.lift()
        self.root.after(30, self._register_own)

    def _eye_close_dots(self):
        w = getattr(self, "_eye_cal", None)
        if w is not None:
            try:
                w.destroy()
            except Exception:  # noqa: BLE001
                pass
        self._eye_cal = None

    def _eye_pick(self):
        """While the third eye is on the pick's rim is teal (an LED, like the other states)."""
        if not getattr(self, "pick_cursor", 0) or getattr(self, "_pointer_on", False):
            return
        if getattr(self, "_eye_on", False):
            self._pick_face = "eye"                        # the pick shows an eye while the third eye is on
            self._pick_t0 = time.monotonic()
            self._pick_tick()
        else:
            self._pick_reset()

    def _request_mode(self, mode: str):
        """What you did (clicked the lock, dragged the mic up). It shows at once and springs back if Mickey can't do it."""
        fn = getattr(self, "on_lock", None)
        self._apply_mode(mode)
        if callable(fn):
            fn(mode)

    def _rotate_hint(self):
        """With the mouse held, the empty bar alternates how to get out (Esc) with what to say."""
        t, self._hint_timer = getattr(self, "_hint_timer", None), None
        if t is not None:
            try:
                self.root.after_cancel(t)
            except Exception:  # noqa: BLE001
                pass
        if self._lock_state() != "full":
            return
        self._hint_flip = not getattr(self, "_hint_flip", False)
        if self._placeholder and not getattr(self, "_status", "") and getattr(self, "_bar_q", None) is None:
            self._set_placeholder()
        self._hint_timer = self.root.after(3000, self._rotate_hint)
    def _lock_click(self):
        self._request_mode("off" if self._lock_state() == "full" else "full")
        self.entry.focus_set()

    MIC_TIP, MIC_READY = "Pull up: listen · left: third eye", "Release to keep listening"
    EYE_READY = ("Release for the third eye", "Release: third eye off")
    GEAR_MIDDLE = "Up: listen · Left: third eye"

    def _mic_gestures(self, tag: str, cx: float, cy: float, d: float):
        """The mic is a gear stick (gear.py). A click talks (or turns listening off). Held, it moves four ways through the
        middle, as often as you like in one press, and what counts is where you let go: up keeps listening, down stops
        that, left is the third eye, right turns it off, the middle changes nothing. The words are in the bar's own text."""
        c = self.bar_g.c
        self._mic_geo, self._mic_tag = (cx, cy, d), tag
        self._gear_drawn = (0, 0)                        # a fresh button is painted at home; a pull in progress moves it again

        def down(e):
            self._cancel_tip()
            self._gear_drop()
            self._gear = GearStick(e.x_root, e.y_root, self._u(100) / 100)

        def leave(e):
            c.configure(cursor="")
            self._cancel_tip()
            if getattr(self, "_gear", None) is None:
                self._hide_tip()

        c.tag_bind(tag, "<ButtonPress-1>", down)
        def enter(e):                                    # (the button moving under a still hand counts as entering it)
            c.configure(cursor="hand2")
            if getattr(self, "_gear", None) is None:
                self._tip_soon()

        c.tag_bind(tag, "<Enter>", enter)
        c.tag_bind(tag, "<Leave>", leave)
        # moving and letting go belong to the whole bar, so a repaint in the middle of a pull can't lose your hand
        c.bind("<ButtonRelease-1>", self._gear_up)

    def _gear_does(self, slot):
        """(what letting go here does, the words for it). None: nothing to do in this slot."""
        listening, eye = self._lock_state() != "off", getattr(self, "_eye_on", False)
        busy = getattr(self, "_eye_starting", False)
        if slot == "up":
            return (None, "Already listening") if listening else (lambda: self._request_mode("listen"), self.MIC_READY)
        if slot == "down":
            return (lambda: self._request_mode("off"), "Release to stop listening") if listening else (None, "Not listening all the time")
        if slot == "left":
            if busy:
                return None, "The third eye is starting"
            return (lambda: self._request_eye(not eye)), self.EYE_READY[1 if eye else 0]
        if slot == "right":
            return (lambda: self._request_eye(False), self.EYE_READY[1]) if eye or busy else (None, "The third eye is off")
        return None, self.GEAR_MIDDLE

    def _gear_move(self, e) -> bool:
        """The hand moved. True while the mic is being pulled."""
        gear = getattr(self, "_gear", None)
        if gear is None or not gear.held:
            return False
        was, first = gear.slot, not gear.dragged
        slot = gear.move(e.x_root, e.y_root)
        if gear.dragged:
            if first:
                self._mic_ghost_stop()                   # the hint that shows the way has done its job
                self._gear_t = time.monotonic()
                self._gear_tick()
            if first or slot != was:
                self._gear_words(self._gear_does(slot)[1])
        return True

    def _gear_up(self, e):
        gear = getattr(self, "_gear", None)
        if gear is None or not gear.held:
            return
        gear.move(e.x_root, e.y_root)                    # where the hand really is now, even if the last move was skipped
        slot = gear.release()
        if not gear.dragged:
            self._gear = None
            self._hide_tip()
            self._mic_click()
            return
        self._gear_words(None)
        act = self._gear_does(slot)[0] if slot else None
        if getattr(self, "_gear_job", None) is None:
            self._gear_t = time.monotonic()
            self._gear_tick()
        if act is not None:
            act()

    def _gear_words(self, text):
        self._gear_text = text
        self._mic_hint = None
        if self._placeholder and getattr(self, "_bar_q", None) is None:
            self._set_placeholder(text)

    def _gear_tick(self):
        """The button follows the hand on a short spring, and springs home when you let go."""
        self._gear_job = None
        gear = getattr(self, "_gear", None)
        if gear is None:
            return
        now = time.monotonic()
        alive = gear.step(now - self._gear_t, instant=self.reduce_motion)
        self._gear_t = now
        try:
            self._gear_paint(gear)
        except tk.TclError:                              # the bar is going away
            self._gear = None
            return
        if alive:
            self._gear_job = self.root.after(12, self._gear_tick)
        else:
            self._gear_drop()

    def _gear_paint(self, gear):
        g, c = self.bar_g, self.bar_g.c
        cx, cy, d = self._mic_geo
        kx, ky = round(gear.kx), round(gear.ky)
        ox, oy = self._gear_drawn
        if (kx, ky) != (ox, oy):
            for t in (self._mic_tag, "micglow"):
                c.move(t, kx - ox, ky - oy)
            self._gear_drawn = (kx, ky)
        panel = "#%02x%02x%02x" % glassui.SOLID["light" if g.theme == "light" else "dark"]
        ready = gear.slot is not None and self._gear_does(gear.slot)[0] is not None
        r = d / 2
        spots = ((0, 0, 0.22), (kx * 0.5, ky * 0.5, 0.75 if ready else 0.38))      # its socket, and the shadow between
        items = c.find_withtag("gear")
        if len(items) != 2:
            c.delete("gear")
            items = [c.create_oval(0, 0, 1, 1, outline="", tags=("ui", "gear")) for _ in spots]
            c.tag_raise(self._mic_tag)
            c.tag_raise("micglow")
        for it, (dx, dy, a) in zip(items, spots):
            c.coords(it, cx - r + dx, cy - r + dy, cx + r + dx, cy + r + dy)
            c.itemconfigure(it, fill=glassui.mix(panel, self.lk.accent, a))
        self._gear_nudge(max(0, kx))

    def _gear_nudge(self, by: int):
        """Pulled right, the button pushes the words along instead of sliding under them."""
        c = self.bar_g.c
        at = getattr(self, "_entry_xy", None)
        if at is not None and c.find_withtag("entry"):
            c.coords("entry", at[0] + by, at[1])

    def _gear_drop(self):
        """Forget the pull and put the button exactly home."""
        j, self._gear_job = getattr(self, "_gear_job", None), None
        if j is not None:
            self.root.after_cancel(j)
        self._gear = None
        c = self.bar_g.c
        ox, oy = getattr(self, "_gear_drawn", (0, 0))
        if (ox or oy) and getattr(self, "_mic_tag", None):
            for t in (self._mic_tag, "micglow"):
                c.move(t, -ox, -oy)
        self._gear_drawn = (0, 0)
        c.delete("gear")
        self._gear_nudge(0)
        if getattr(self, "_gear_text", None):
            self._gear_words(None)

    def _tip_soon(self, ms: int = 500):
        self._cancel_tip()
        if self._lock_state() == "off":
            self._tip_after = self.root.after(ms, self._show_tip)

    def _cancel_tip(self):
        a = getattr(self, "_tip_after", None)
        if a is not None:
            try:
                self.root.after_cancel(a)
            except Exception:  # noqa: BLE001
                pass
            self._tip_after = None

    def _show_tip(self, ms: int = 0):
        """The words go in the bar's text area; a shadow of the mic button rises from the button itself."""
        self._tip_after = None
        if getattr(self, "_gear", None) is not None:       # it is being pulled: the button is already showing the way
            return
        if self._lock_state() != "off" or not self.bar.winfo_viewable() or getattr(self, "_bar_icon", "idle") != "idle":
            return
        self._mic_tip_text(self.MIC_TIP)
        self._mic_ghost_start()
        if ms:
            self.root.after(ms, self._hide_tip)

    def _mic_hide_tip_now(self):
        self._cancel_tip()
        self._mic_ghost_stop()
        self._mic_hint = None

    def _hide_tip(self):
        self._cancel_tip()
        self._mic_ghost_stop()
        self._mic_tip_text(None)

    def _mic_tip_text(self, text):
        self._mic_hint = text
        if self._placeholder and not getattr(self, "_status", "") and getattr(self, "_bar_q", None) is None:
            self._set_placeholder()

    def _mic_ghost_start(self):
        """A shadow of the mic button lifts off it and fades, again and again: the button is showing which way to drag."""
        self._mic_ghost_stop()
        if getattr(self, "_mic_geo", None) is None:
            return
        self._ghost_t = 0
        self._ghost_tick()

    def _ghost_tick(self):
        g = self.bar_g
        geo = getattr(self, "_mic_geo", None)
        if geo is None:
            return
        c, U = g.c, self._u
        cx, cy, d = geo
        panel = "#%02x%02x%02x" % glassui.SOLID["light" if g.theme == "light" else "dark"]
        c.delete("micghost")
        p = (self._ghost_t % 80) / 80.0
        lift, a = (1 - (1 - p) ** 3) * d * 0.55, 0.6 * min(1.0, p * 5) * min(1.0, (1 - p) * 3)
        self._ghost_t += 1
        r = d / 2
        for dy, al in ((lift, a), (lift * 0.55, a * 0.45)):
            c.create_oval(cx - r, cy - r - dy, cx + r, cy + r - dy, fill=glassui.mix(panel, self.lk.accent, al), outline="", tags=("ui", "micghost"))
        c.tag_raise("micghost")
        c.tag_raise(self._mic_tag)                       # the real button stays on top of its own shadow
        self._ghost_job = self.root.after(16, self._ghost_tick)

    def _mic_ghost_stop(self):
        j = getattr(self, "_ghost_job", None)
        if j is not None:
            try:
                self.root.after_cancel(j)
            except Exception:  # noqa: BLE001
                pass
            self._ghost_job = None
        try:
            self.bar_g.c.delete("micghost")
        except Exception:  # noqa: BLE001
            pass

    def _fit(self, s: str, font, width: int) -> str:
        """`s`, cut with an ellipsis to fit `width` pixels."""
        if self._measure(font, s) <= width:
            return s
        while s and self._measure(font, s + "…") > width:
            s = s[:-1]
        return s.rstrip() + "…"

    def _send_state(self):
        """The send button is filled blue once there is something to send, and quiet before."""
        if not self._send_items:
            return
        on, off, sg = self._send_items
        has = bool(self._entry_text()) or bool(getattr(self, "_working", False))
        c = self.bar_g.c
        c.itemconfigure(on, state="normal" if has else "hidden")
        c.itemconfigure(off, state="hidden" if has else "normal")
        c.itemconfigure(sg, fill="#ffffff" if has else self.lk.faint)

    def _run_suggestion(self, s: str):
        self._clear_placeholder()
        self.entry.delete(0, "end")
        self.entry.insert(0, s)
        self._submit()

    # the placeholder: Tk has none, so the hint is the entry's own text in a faint colour until the first key
    def _hint(self) -> str:
        """The faint line in an empty bar: with the lock on it tells you the word that wakes Mickey."""
        mode = self._lock_state()
        if getattr(self, "_mic_hint", None) and mode == "off":
            return self._mic_hint
        if mode == "full":
            return self.WAKE_HINT if getattr(self, "_hint_flip", False) else self.LOCK_HINT
        if mode == "listen":
            return self.AWAKE_HINT if getattr(self, "_session", False) else self.WAKE_HINT
        return self.PLACEHOLDER

    def _set_placeholder(self, text: Optional[str] = None):
        self.entry.delete(0, "end")
        self.entry.insert(0, self._bar_line(text or getattr(self, "_gear_text", None) or getattr(self, "_status", "") or self._hint()))
        self.entry.configure(fg=self.lk.faint)
        self.entry.icursor(0)
        self._placeholder = True

    def _clear_placeholder(self):
        if self._placeholder:
            self.entry.delete(0, "end")
            self.entry.configure(fg=self.lk.text)
            self._placeholder = False

    def _on_key(self, e):
        if e.keysym not in ("Return", "Shift_L", "Shift_R"):
            self._autorun = False                 # you started fixing what it heard: it waits for Enter
        if self._placeholder and e.keysym not in ("Up", "Down", "Escape", "Return", "Shift_L", "Shift_R", "Control_L",
                                                  "Control_R", "Alt_L", "Alt_R", "Left", "Right", "Home", "End"):
            self._clear_placeholder()

    def _entry_text(self) -> str:
        return "" if self._placeholder else self.entry.get().strip()

    def _reveal(self, text: str, step: int = 0):
        """What was heard flows into the field a word at a time, then the light round the edge settles and the caret waits."""
        self._reveal_after = None
        self.entry.configure(fg=self.lk.text)
        n = len(text.split(" "))
        if self.reduce_motion or step >= n:
            self.entry.delete(0, "end")
            self.entry.insert(0, text)
            self.entry.icursor("end")
            self._swap_bar_icon("idle")
            self._send_state()
            if self._autorun:
                self.root.after(900, self._autorun_go)     # a moment to read it (or press Esc, or start fixing it)
            else:
                self.root.after(500, self.bar_g.glow_stop)
            return
        self.entry.delete(0, "end")
        self.entry.insert(0, glassui.reveal(text, step + 1))
        self.entry.icursor("end")
        self._shine()
        self._send_state()
        self._reveal_after = self.root.after(85, lambda: self._reveal(text, step + 1))

    def _autorun_go(self):
        if self._autorun and self._mode == "bar":
            self._autorun = False
            self._submit()

    def _cancel_reveal(self):
        if getattr(self, "_reveal_after", None):
            self.root.after_cancel(self._reveal_after)
            self._reveal_after = None

    def _swap_bar_icon(self, state: str):
        c = self.bar_g.c
        img = iconset.glass(state, self._u(34))
        if img is not None:
            for it in c.find_withtag("baricon"):
                c.itemconfigure(it, image=img)

    def _shine(self, i: int = 0):
        """A short light that runs along the bottom of the field: it says "got it" for each key without a sound."""
        span = getattr(self, "_shine_span", None)
        if span is None or self.reduce_motion:
            return
        x0, x1, ly = span
        c = self.bar_g.c
        if i == 0 and self._shine_after:
            self.root.after_cancel(self._shine_after)
        steps = 16
        if i > steps:
            c.coords("shine", x0, ly, x0, ly)
            c.itemconfigure("shine", state="hidden")
            self._shine_after = None
            return
        t = i / steps
        e = t * t * (3 - 2 * t)
        head = x0 + (x1 - x0) * e
        tail = x0 + (x1 - x0) * max(0.0, e - 0.3)
        c.itemconfigure("shine", state="normal")
        c.coords("shine", tail, ly, head, ly)
        self._shine_after = self.root.after(16, lambda: self._shine(i + 1))

    def _grab_focus(self, win=None, widget=None):
        """Puts the keyboard in `win` (the bar by default): Tk's focus, plus the real X focus on X11, where neither
        Tk nor the window manager ever hands it to an override-redirect window (see `_x11_focus`)."""
        win = win or self.bar
        try:
            win.focus_force()
            (widget or (self.entry if win is self.bar else win)).focus_set()
        except Exception as e:  # noqa: BLE001 -- never die from a focus call on a window that just closed
            log.debug("tk focus failed: %s", e)
        _x11_focus(win)

    def hide_bar(self):
        self._cancel_reveal()
        self._autorun = False
        if getattr(self, "docked", False):
            # the dock stays: it only empties, and gives the keyboard back to the app you were in
            self._set_placeholder()
            self._send_state()
            if self._paint_w_small():
                self._paint_bar(self.BAR_W_SMALL)
            return
        if self._mode == "bar":
            self._mode = "idle"
        self._hide(self.bar)

    def _paint_w_small(self) -> bool:
        return getattr(self, "_bar_w", self.BAR_W_SMALL) != self.BAR_W_SMALL

    def _maybe_hide_on_blur(self):
        try:
            focused = self.root.focus_get()
        except Exception:  # noqa: BLE001
            focused = None
        if getattr(self, "docked", False):
            return
        if self._mode == "bar" and focused is None and time.monotonic() - self._bar_shown_at > 0.6:
            self.hide_bar()

    def _submit(self):
        self._cancel_reveal()
        text = self._entry_text()
        q = getattr(self, "_bar_q", None)
        if q is not None:                       # Mickey asked something in the bar: this is the answer
            kind = q[0]
            if kind in ("confirm", "plan", "offer"):
                self._bar_answer(True if not text or text.lower() in ("y", "yes", "ok", "go", "do it") else None)
            elif kind == "choices":
                if text.strip().isdigit():
                    self._bar_answer(int(text.strip()))
                return
            elif text:
                self._bar_answer(text)
            return
        if not text:
            return
        if not self._history or self._history[-1] != text:
            self._history.append(text)
        self._hist_i = len(self._history)
        self.curtain.add("you", text)
        self.curtain.set_draft("")
        self.curtain.close_soon(2500)
        self.hide_bar()
        self.on_submit(text)

    def _hist(self, d: int):
        if not self._history:
            return
        self._clear_placeholder()
        self._hist_i = max(0, min(len(self._history), self._hist_i + d))
        self.entry.delete(0, "end")
        if self._hist_i < len(self._history):
            self.entry.insert(0, self._history[self._hist_i])
        else:
            self._set_placeholder()
        self._send_state()

    def _live_hint(self):
        """A hint only when it changes what happens: a question gets pointed at, a recording gets learned."""
        s = self._entry_text().lower()
        if s.startswith(("where", "how do", "show me", "which")):
            hint = "I'll point at it. I won't click."
        elif s.startswith(("record", "teach", "watch me")):
            hint = "I'll watch and learn. Press Ctrl+Shift+Space again to finish."
        elif s:
            hint = "You'll see the plan before anything risky."
        else:
            hint = ""
        try:
            self.bar_g.c.itemconfigure(self.bar_hint, text=hint)
        except Exception:  # noqa: BLE001
            pass

    # ===================================================================================================== status pill
    def pill_show(self, text: str, state: str = "acting", near: Optional[tuple[int, int]] = None):
        """A glass capsule near the pointer: the pick showing the state and a few words. Listening adds voice bars and a
        light round the edge; working adds a thin progress line and a Stop button."""
        lk, g, c = self.lk, self.pill_g, self.pill_g.c
        U, S = self._u, glasswin.S
        h = max(U(48), self._line(self.f_body) + U(22))
        self._pill_h = h
        text = self._fit(text, self.f_body, U(420))
        ico = U(32)
        listening = state == "listening"
        busy = state in ("acting", "thinking")
        self._stop_busy()
        g.clear()
        x = S + U(8)
        g.image(x, S + h / 2, iconset.glass(state, ico), anchor="w")
        x += ico + U(8)
        colour = {"asking": lk.warn, "done": lk.ok, "error": lk.danger}.get(state, lk.text)
        g.text(x, S + h / 2, text, self.f_body, colour, anchor="w")
        x += self._measure(self.f_body, text)
        self._wave_items = []
        if listening:
            x += U(14)
            for i in range(5):
                bx = x + i * U(7)
                self._wave_items.append(c.create_line(bx, S + h / 2 - U(3), bx, S + h / 2 + U(3), fill=lk.accent, width=U(3.5),
                                                      capstyle="round", tags=("ui",)))
            x += 4 * U(7) + U(4)
        if busy:
            x += U(12)
            d = h - U(14)
            g.icon_button(x + d / 2, S + h / 2, d, "stop", 8, self.on_stop)
            x += d
            w = int(x - S + U(7))
        else:
            w = int(x - S + U(20))
        if near is None and self.p is not None:
            try:
                near = self.p.cursor_pos()
            except Exception:  # noqa: BLE001
                near = None
        if near is None:
            s = self._screen()
            near = (s.width // 2 - w // 2, s.bottom - U(120))
        px, py = self._spot(near[0], near[1], w, h, U(22), U(26))
        g.paint(px, py, w, h, radius=h // 2)
        self._meter_on = listening
        if not self.pill.winfo_viewable():
            self._show(self.pill)
        if listening:
            g.glow_start(self.reduce_motion)
            self._waves["pill"] = (c, self._wave_items, h)
            self._wave()
        else:
            self._waves.pop("pill", None)
        if busy and not self.reduce_motion:
            self._busy_span = (S + h / 2, S + w - h / 2, S + h - U(4))
            c.create_line(0, 0, 0, 0, fill=lk.accent, width=U(2), capstyle="round", tags=("ui", "busy"))
            self._busy()

    # ---- the mic glows while it listens (a tap, the drag-up, the lock, or "Mickey"): two soft rings that breathe
    def _mic_glow_set(self, on: bool, cx: float, cy: float, d: float, colour: str):
        t = getattr(self, "_mic_glow_after", None)
        if t is not None:
            try:
                self.root.after_cancel(t)
            except Exception:  # noqa: BLE001
                pass
            self._mic_glow_after = None
        self._mic_rings = []
        if not on:
            return
        c, U = self.bar_g.c, self._u
        for k, grow in enumerate((U(2), U(4.5))):
            r = d / 2 + grow
            self._mic_rings.append(c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=colour, width=U(2 - k * 0.5), tags=("ui", "micglow")))
        self._mic_glow_colour = colour
        self._mic_glow_tick()

    def _mic_glow_tick(self, i: int = 0):
        import math
        rings = getattr(self, "_mic_rings", [])
        if not rings:
            return
        panel = "#%02x%02x%02x" % glassui.SOLID["light" if self.bar_g.theme == "light" else "dark"]
        for k, it in enumerate(rings):
            a = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(i / 7.0 - k * 1.1)) if not self.reduce_motion else 0.8
            try:
                self.bar_g.c.itemconfigure(it, outline=glassui.mix(panel, self._mic_glow_colour, a * (1 - 0.45 * k)))
            except Exception:  # noqa: BLE001
                return
        self._mic_glow_after = self.root.after(40, lambda: self._mic_glow_tick(i + 1))

    # ---- the pointer's own voice. The bar is the remote control ("Ask Mickey anything"); the pointer is Mickey, so what it
    # says comes from it, in the first person, next to your mouse arrow: a glow while it listens, "Yes?", what it heard.
    # The names: the BAR is the remote control, the PICK is the pointer (all the animation lives in it: listening bars, the
    # thinking ring, the tick), the CAPSULE is only words coming out of the pick. It follows the pick and grows as the words stream in.
    _POINTER_FACE = {"listening": "listening", "thinking": "thinking", "acting": "acting", "done": "done", "error": "error",
                     "stopped": "stopped", "asking": "asking"}

    def _pointer_say(self, d: dict):
        t = getattr(self, "_pointer_timer", None)
        if t is not None:
            try:
                self.root.after_cancel(t)
            except Exception:  # noqa: BLE001
                pass
            self._pointer_timer = None
        text, state = d.get("text", ""), d.get("state", "listening")
        if len(text) > 44:                                  # the newest words matter most: keep the end
            text = "…" + text[-43:].lstrip()
        face = self._POINTER_FACE.get(state, "idle")
        if getattr(self, "pick_cursor", 0):                 # ONE pick: the mouse pointer itself changes its face
            if face != getattr(self, "_pick_face", None) or getattr(self, "_pick_job", None) is None:
                self._pick_face = face
                self._pick_t0 = time.monotonic()
                self._pick_tick()
        else:                                               # no pick pointer installed: a small pick beside the arrow
            c = getattr(self, "companion", None)
            if c is not None:
                try:
                    if c.face != face or not c.visible:
                        c.show_face(face)
                        self.root.after(20, self._register_own)
                except Exception as e:  # noqa: BLE001
                    log.warning("pick face failed: %s", e)
        self._capsule_show(text)
        self._pointer_on = True
        self._pointer_follow()
        ms = int(d.get("ms", 0) or 0)
        if ms:
            self._pointer_timer = self.root.after(ms, self._pointer_hide)

    def _pick_tick(self):
        """Draws the pointer's current face, and again a few times a second while the face moves (voice bars, turning ring)."""
        self._pick_job = None
        if not getattr(self, "_pointer_on", False) and getattr(self, "_pick_face", None) is None:
            return
        from . import pointer as pointer_mod
        face = getattr(self, "_pick_face", "idle")
        t = 0.3 if self.reduce_motion else time.monotonic() - getattr(self, "_pick_t0", time.monotonic())
        eye = bool(getattr(self, "_eye_on", False))
        pointer_mod.set_face(face, t, getattr(self, "_pick_level", 0.5), self.pick_cursor, self._lock_state() != "off", eye)
        if (face in ("listening", "thinking", "asking") or face == "eye") and not self.reduce_motion:
            self._pick_job = self.root.after(50, self._pick_tick)

    def _pick_reset(self):
        """The pointer back to the plain pick."""
        j = getattr(self, "_pick_job", None)
        if j is not None:
            try:
                self.root.after_cancel(j)
            except Exception:  # noqa: BLE001
                pass
            self._pick_job = None
        if getattr(self, "_pick_face", None) is not None:
            self._pick_face = None
            from . import pointer as pointer_mod
            pointer_mod.install(self.pick_cursor)
        if getattr(self, "_eye_on", False) and getattr(self, "pick_cursor", 0):
            self._pick_face = "eye"                        # back to the eye pick, with the third eye's teal rim
            self._pick_t0 = time.monotonic()
            self._pick_tick()

    def _capsule_show(self, text: str):
        """Just words on a flat capsule. No icon, no glow, no button: nothing but the text."""
        g, U, S = self.pill_g, self._u, glasswin.S
        h = max(U(30), self._line(self.f_body) + U(10))
        text = self._fit(text, self.f_body, U(420))
        self._stop_busy()
        self._meter_on = False
        self._waves.pop("pill", None)
        g.clear()
        w = int(self._measure(self.f_body, text) + U(26))
        g.text(S + U(13), S + h / 2, text, self.f_body, self.lk.text, anchor="w")
        x, y = self._capsule_xy(w, h)
        g.paint(x, y, w, h, radius=h // 2, solid=True)
        self._capsule_wh = (w, h)
        if not self.pill.winfo_viewable():
            self._show(self.pill)
            self.root.after(20, self._register_own)

    def _capsule_xy(self, w: int, h: int) -> tuple[int, int]:
        """Right of the pick, which sits just below-right of the arrow; flips to the left or up at the screen's edge."""
        try:
            cx, cy = self.p.cursor_pos() if self.p is not None else self.root.winfo_pointerxy()
        except Exception:  # noqa: BLE001
            cx, cy = self.root.winfo_pointerxy()
        U, s, m = self._u, self._screen(), glasswin.S
        x, y = (cx + U(26), cy + U(16)) if getattr(self, "pick_cursor", 0) else (cx + U(52), cy + U(22))
        if x + w > s.right - m:
            x = cx - U(20) - w
        if y + h > s.bottom - m:
            y = cy - U(20) - h
        return int(max(m, x)), int(max(m, y))

    def _pointer_follow(self):
        """Keeps the pick and its capsule on the mouse arrow while they are shown."""
        if getattr(self, "_follow_job", None) is not None or not getattr(self, "_pointer_on", False):
            return

        def tick():
            self._follow_job = None
            if not getattr(self, "_pointer_on", False):
                return
            try:
                c = getattr(self, "companion", None)
                if c is not None and c.visible:
                    cx, cy = self.p.cursor_pos() if self.p is not None else self.root.winfo_pointerxy()
                    c.follow(cx, cy)
                if self.pill.winfo_viewable() and getattr(self, "_capsule_wh", None):
                    x, y = self._capsule_xy(*self._capsule_wh)
                    self.pill.geometry(f"+{x - glasswin.S}+{y - glasswin.S}")
            except Exception as e:  # noqa: BLE001
                log.debug("pointer follow: %s", e)
            self._follow_job = self.root.after(16, tick)
        self._follow_job = self.root.after(0, tick)

    def _pointer_hide(self):
        self._pointer_timer = None
        was = getattr(self, "_pointer_on", False)
        self._pointer_on = False
        j = getattr(self, "_follow_job", None)
        if j is not None:
            try:
                self.root.after_cancel(j)
            except Exception:  # noqa: BLE001
                pass
            self._follow_job = None
        self.pill_hide()
        self._pick_reset()
        c = getattr(self, "companion", None)
        if was and c is not None and not getattr(self, "pick_cursor", 0):
            try:
                c.hide()
            except Exception as e:  # noqa: BLE001
                log.warning("pick hide failed: %s", e)

    def _busy(self, i: int = 0):
        """Google's indeterminate progress: a short light sliding along the bottom of the pill while Mickey works."""
        c = self.pill_g.c
        x0, x1, y = self._busy_span
        period = 70
        t = (i % period) / period
        e = t * t * (3 - 2 * t)
        head = x0 + (x1 - x0) * min(1.0, e * 1.25)
        tail = x0 + (x1 - x0) * max(0.0, e * 1.25 - 0.35)
        try:
            c.coords("busy", tail, y, head, y)
        except Exception:  # noqa: BLE001
            return
        self._busy_after = self.root.after(16, lambda: self._busy(i + 1))

    def _stop_busy(self):
        if self._busy_after:
            self.root.after_cancel(self._busy_after)
            self._busy_after = None

    def _meter_show(self, on: bool) -> None:
        self._meter_on = on

    def meter_set(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))

    def _wave(self):
        """The voice bars follow the microphone level, about 30 times a second, on every surface that shows them."""
        if self._wave_after:
            self.root.after_cancel(self._wave_after)
            self._wave_after = None
        groups = [v for v in self._waves.values() if v[1]]
        if not groups:
            return
        S = glasswin.S
        hs = glassui.wave(self._level, time.monotonic()) if not self.reduce_motion else [0.4 + 0.6 * self._level] * 5
        for c, items, h in groups:
            for it, v in zip(items, hs):
                try:
                    x0 = c.coords(it)[0]
                except Exception:  # noqa: BLE001
                    continue
                half = self._u(2) + v * (h * 0.24)
                c.coords(it, x0, S + h / 2 - half, x0, S + h / 2 + half)
        self._wave_after = self.root.after(33, self._wave)

    def pill_hide(self):
        self._meter_on = False
        self._waves.pop("pill", None)
        self._stop_busy()
        if self._wave_after:
            self.root.after_cancel(self._wave_after)
            self._wave_after = None
        self._hide(self.pill)

    # ===================================================================================================== frame + ring
    def frame_show(self, rect: list | Rect):
        r = rect if isinstance(rect, Rect) else Rect.from_list(rect)
        k = 3
        geo = [(r.left - k, r.top - k, r.width + 2 * k, k), (r.left - k, r.bottom, r.width + 2 * k, k),
               (r.left - k, r.top, k, r.height), (r.right, r.top, k, r.height)]
        for e, (x, y, w, h) in zip(self.edges, geo):
            e.geometry(f"{max(1, w)}x{max(1, h)}+{x}+{y}")
            e.deiconify()
            e.lift()
        self.root.after(20, self._register_own)

    def frame_hide(self):
        for e in self.edges:
            e.withdraw()
        self.root.after(20, self._register_own)

    def ring_at(self, rect: list | Rect, colour: Optional[str] = None):
        """A soft ring that contracts onto the target just before the click: "here, now"."""
        r = rect if isinstance(rect, Rect) else Rect.from_list(rect)
        cx, cy = r.center
        size = 64
        self.ring.geometry(f"{size}x{size}+{cx - size // 2}+{cy - size // 2}")
        self.ring.deiconify()
        self.ring.lift()
        col = colour or self.lk.accent
        c = self.ring_canvas
        frames = [28, 22, 16, 12] if not self.reduce_motion else [12]

        def draw(i=0):
            c.delete("all")
            if i >= len(frames):
                self.root.after(160, self.ring.withdraw)
                return
            rad = frames[i]
            c.create_oval(32 - rad, 32 - rad, 32 + rad, 32 + rad, outline=col, width=3)
            self.root.after(40, lambda: draw(i + 1))
        draw()

    # ===================================================================================================== choices
    def show_choices(self, question: str, options: list[dict]):
        """Numbered badges over each candidate, plus a compact card listing them. Press 1-9, or click a badge."""
        self.clear_badges()
        self._choices = options
        for o in options[:9]:
            r = Rect.from_list(o["rect"])
            b = _make_overlay(self.root)
            lb = tk.Label(b, text=str(o["mark"]), font=self.f_badge, fg="#ffffff", bg=self.lk.accent, padx=8, pady=1,
                          cursor="hand2")
            lb.pack()
            lb.bind("<Button-1>", lambda e, m=o["mark"]: self._pick(m))
            b.geometry(f"+{max(0, r.left - 10)}+{max(0, r.top - 10)}")
            b.deiconify()
            b.lift()
            self._badges.append(b)
        lines = "\n".join(f"{o['mark']}    {o['label']}" for o in options[:9])
        self._card(question, lines, ok_text=None, near=Rect.from_list(options[0]["rect"]).center if options else None,
                   kind="choices")

    def clear_badges(self):
        for b in self._badges:
            try:
                b.destroy()
            except Exception:  # noqa: BLE001
                pass
        self._badges = []
        self._choices = []
        self.root.after(20, self._register_own)

    def _pick(self, mark: int):
        if not self._choices or not any(o["mark"] == mark for o in self._choices):
            return
        self.clear_badges()
        self._hide(self.card)
        self._reply(mark)

    # ===================================================================================================== confirm / ask
    @staticmethod
    def _action_label(desc: str, fallback: str) -> str:
        """The filled button is named for what it does: 'Click “Delete” on INV-1001?' gets a "Delete" button."""
        import re
        m = re.match(r"\s*(?:click|press|select|choose|tap)\s+[“\"']([^”\"']{1,18})[”\"']", desc or "", re.I)
        return m.group(1).strip() if m else fallback

    @staticmethod
    def _plain_title(desc: str) -> str:
        """'Click “Delete” on INV-1001?' reads as "Delete INV-1001?": the question in the words of the action."""
        import re
        m = re.match(r"\s*(?:click|press|select|choose|tap)\s+[“\"']([^”\"']{1,24})[”\"']\s+(on|for|in)\s+(.+?)\??\s*$", desc or "", re.I)
        if not m:
            return desc
        prep = "" if m.group(2).lower() == "on" else m.group(2) + " "
        return f"{m.group(1).strip()} {prep}{m.group(3).strip()}?"

    def _card(self, title: str, body: str, ok_text: Optional[str] = "Do it", near=None, ask: bool = False,
              danger: bool = False, kind: str = "confirm", cancel_text: str = "Cancel",
              on_ok: Optional[Callable] = None, on_cancel: Optional[Callable] = None):
        """A dialog in place: a tinted icon, the question as the title, a line of detail, an answer field when it asks,
        and the buttons: the action filled (red when it can't be undone), Cancel as text."""
        lk, g, c = self.lk, self.card_g, self.card_g.c
        U, S = self._u, glasswin.S
        W, pad = U(self.CARD_W), U(24)
        g.clear()
        self._card_cb = (on_ok, on_cancel or (lambda: None)) if on_ok else None
        c.tag_unbind("glass", "<Button-1>")
        d = U(40)
        colour = lk.danger if danger else (lk.warn if kind == "confirm" else lk.accent)
        name = {"confirm": "warning", "ask": "help", "choices": "list", "offer": "mic"}.get(kind, "help")
        icx, icy = S + pad + d / 2, S + pad + d / 2
        g.glyph(icx, icy, name, 14, colour)
        y = S + pad + d + U(16)
        t = g.text(S + pad, y, self._plain_title(title) if kind == "confirm" else title, self.f_title, lk.text, width=W - 2 * pad)
        y = g.bottom(t) + U(8)
        if body:
            b = g.text(S + pad, y, body, self.f_body, lk.subtle, width=W - 2 * pad)
            y = g.bottom(b)
        self._card_ask = ask
        c.delete("cardentry")
        fields = []
        if ask:
            y += U(16)
            fh = self._line(self.f_body) + U(26)
            fr = (S + pad, y, S + W - pad, y + fh)
            fields.append(fr)
            sd = fh - U(12)
            g.icon_button(fr[2] - U(6) - sd / 2, y + fh / 2, sd, "send", 11, self._card_enter, primary=True)
            self._card_entry_at = (fr[0] + U(16), y + (fh - self._line(self.f_body) - U(4)) / 2,
                                   int(fr[2] - U(12) - sd - U(8) - (fr[0] + U(16))), self._line(self.f_body) + U(4), fr)
            self.card_entry.delete(0, "end")
            self.card_entry.bind("<Return>", lambda e: self._card_enter())
            self.card_entry.bind("<Escape>", lambda e: self._answer(None))
            y += fh
        y += U(24)
        bh = self._line(self.f_body) + U(14)
        right = S + W - pad
        self._card_has_ok = bool(ok_text) and not ask
        if ok_text and not ask:
            lab = self._action_label(title, ok_text.replace("⏎", "").strip())
            right = g.button(right, y, max(U(92), self._measure(self.f_body, lab) + U(40)), bh, lab, self.f_body,
                             self._card_enter, primary=True, danger=danger) - U(4)
        g.text_button(right, y, bh, cancel_text, self.f_body, lambda: self._answer(None))
        keys = "1–9 to choose  ·  Esc" if kind == "choices" else ("Enter  ·  Esc" if ok_text else "Esc to cancel")
        g.text(S + pad, y + bh / 2, keys, self.f_small, lk.faint, anchor="w")
        h = y + bh + pad - S
        if near is None and self.p is not None:
            near = self.p.cursor_pos()
        near = near or (self._screen().width // 2, self._screen().height // 2)
        px, py = self._spot(near[0], near[1], W, h, U(24), U(24))

        def deco(img):
            glassui.disc(img, icx, icy, d, colour, 0.16 if self.look_name == "dark" else 0.12)
            for fr in fields:
                glassui.field(img, fr, self.look_name, focus=True)
        g.paint(px, py, W, h, radius=U(24), tint=(46, 26, 24) if danger and self.look_name == "dark" else None, decorate=deco)
        if kind == "offer":
            c.tag_bind("glass", "<Button-1>", lambda e: self._card_enter())     # a click anywhere on the card is yes
            g.glow_start(self.reduce_motion, palette="aurora", speed=0.01, strength=0.8)
        if ask:
            ex, ey, ew, eh, fr = self._card_entry_at
            bg = g.colour_at(ex, fr[1] + U(6), ex + U(30), fr[3] - U(6))
            self.card_entry.configure(bg=bg, fg=lk.text)
            c.create_window(ex, ey, window=self.card_entry, anchor="nw", width=ew, height=eh, tags=("ui", "cardentry"))
        self._show(self.card)
        self.card.after(30, lambda: self._grab_focus(self.card, self.card_entry if ask else None))

    def _card_enter(self):
        if getattr(self, "_card_cb", None):
            ok, _ = self._card_cb
            self._card_cb = None
            self._hide(self.card)
            ok()
            return
        if self._card_ask:
            v = self.card_entry.get().strip()
            self._answer(v if v else None)
        elif self._card_has_ok:
            self._answer(True)

    def _answer(self, v):
        if getattr(self, "_card_cb", None):
            ok, cancel = self._card_cb
            self._card_cb = None
            self._hide(self.card)
            (ok if v else cancel)()
            return
        self.clear_badges()
        self._hide(self.card)
        self._reply(v)

    def _reply(self, v):
        """Answers the agent, tagged with the prompt the visible card belongs to."""
        pid, self._prompt = self._prompt, None
        try:
            self.on_answer(v, pid)
        except TypeError:   # a plain one-argument callback
            self.on_answer(v)

    def _dismiss_prompts(self):
        """Hides any open card or plan without answering (the task ended or was stopped)."""
        self._prompt = None
        self.clear_badges()
        for w in (self.card, self.plan):
            try:
                if w.winfo_viewable():
                    self._hide(w)
            except Exception:  # noqa: BLE001
                pass

    def confirm(self, desc: str, reason: str, target_rect=None):
        near = Rect.from_list(target_rect).center if target_rect else None
        if target_rect:
            self.ring_at(target_rect, self.lk.warn)
        danger = any(w in (reason or "").lower() for w in ("delete", "destructive", "can't be undone", "payment"))
        self._card(desc, reason, ok_text="Do it", near=near, danger=danger, kind="confirm")

    def ask(self, question: str):
        self._card(question, "Type a hint, or press Esc to stop.", ok_text="Send", ask=True, kind="ask")

    # ===================================================================================================== plan
    def show_plan(self, summary: str, steps: list[str], risky: bool):
        """The plan before anything happens: what it will do in one line, then the steps on a timeline, then Run."""
        lk, g, c = self.lk, self.plan_g, self.plan_g.c
        U, S = self._u, glasswin.S
        W, pad = U(self.PLAN_W), U(24)
        g.clear()
        d = U(32)
        icx, icy = S + pad + d / 2, S + pad + d / 2
        g.glyph(icx, icy, "list", 12, lk.accent)
        g.text(S + pad + d + U(10), icy, "Plan", self.f_small_b, lk.accent, anchor="w")
        n = len(steps[:8])
        g.text(S + W - pad, icy, f"{n} step{'s' if n != 1 else ''}", self.f_small, lk.faint, anchor="e")
        t = g.text(S + pad, S + pad + d + U(14), summary[:1].upper() + summary[1:] if summary else "Here's my plan",
                   self.f_title, lk.text, width=W - 2 * pad)
        y = g.bottom(t) + U(18)
        nd = self._line(self.f_small) + U(10)
        dots = []
        for i, s in enumerate(steps[:8], 1):
            row_top = y
            g.image(S + pad, row_top, glassui.number_chip(i, nd, self.look_name, accent=True))
            row = g.text(S + pad + nd + U(14), row_top + nd / 2, s, self.f_body, lk.text, width=W - 2 * pad - nd - U(14), anchor="w")
            b = c.bbox(row)
            if b and b[3] - b[1] > nd:          # a step that wraps: top-align it with its number
                c.itemconfigure(row, anchor="nw")
                c.coords(row, S + pad + nd + U(14), row_top + U(1))
            dots.append(row_top + nd / 2)
            y = max(g.bottom(row), row_top + nd) + U(12)
        for a, b2 in zip(dots, dots[1:]):
            ln = c.create_line(S + pad + nd / 2, a + nd / 2 + U(2), S + pad + nd / 2, b2 - nd / 2 - U(2), fill=lk.chip_line,
                               width=U(2), tags=("ui",))
            c.tag_lower(ln)           # under the numbers; the glass is lowered beneath everything when it is painted
        if risky:
            y += U(2)
            g.glyph(S + pad + U(8), y + self._line(self.f_small) / 2, "warning", 10, lk.warn)
            r = g.text(S + pad + U(24), y, "One step is hard to undo. I'll ask again right before it.", self.f_small, lk.warn,
                       width=W - 2 * pad - U(24))
            y = g.bottom(r) + U(4)
        y += U(14)
        bh = self._line(self.f_body) + U(14)
        right = g.button(S + W - pad, y, max(U(92), self._measure(self.f_body, "Run") + U(48)), bh, "Run", self.f_body,
                         lambda: self._plan_answer(True), primary=True) - U(4)
        g.text_button(right, y, bh, "Cancel", self.f_body, lambda: self._plan_answer(None))
        g.text(S + pad, y + bh / 2, "Move the mouse to stop me", self.f_small, lk.faint, anchor="w")
        h = y + bh + pad - S
        near = self.p.cursor_pos() if self.p is not None else None
        near = near or (self._screen().width // 2, self._screen().height // 2)
        px, py = self._spot(near[0], near[1], W, h, U(24), U(24))

        def deco(img):
            glassui.disc(img, icx, icy, d, lk.accent, 0.16 if self.look_name == "dark" else 0.12)
        g.paint(px, py, W, h, radius=U(24), decorate=deco)
        self._show(self.plan)
        self.plan.after(30, lambda: self._grab_focus(self.plan))

    def _plan_answer(self, v):
        self._hide(self.plan)
        self._reply(v)

    # ===================================================================================================== toast
    def toast_show(self, text: str, meta: str = "", ok: bool = True, feedback: bool = True, ms: int = 6000):
        """A snackbar at the bottom of the screen: what was done, how long it took, and two quiet buttons to say whether it
        was right (that is what teaches Mickey)."""
        lk, g = self.lk, self.toast_g
        U, S = self._u, glasswin.S
        pad = U(16)
        g.clear()
        d = U(32)
        fb = U(36)
        tw_max = U(self.SNACK_MAX) - pad - d - U(14) - pad - ((2 * fb + U(18)) if feedback else 0)
        tw = min(tw_max, max(self._measure(self.f_body, text), self._measure(self.f_small, meta or "") + U(4), U(200)))
        x_text = S + pad + d + U(14)
        t = g.text(x_text, S + pad, text, self.f_body, lk.text, width=tw)
        y = g.bottom(t)
        self._toast_meta = g.text(x_text, y + U(2), meta, self.f_small, lk.faint, width=tw)
        y = g.bottom(self._toast_meta) if meta else y + self._line(self.f_small) + U(2)
        h = max(y + pad - S, pad * 2 + d)
        icx, icy = S + pad + d / 2, S + h / 2
        colour = lk.ok if ok else lk.warn
        g.glyph(icx, icy, "check" if ok else "warning", 12, "#ffffff")
        w = x_text - S + tw + pad
        if feedback:
            bx = x_text + tw + U(18) + fb / 2
            g.icon_button(bx, S + h / 2, fb, "like", 11, lambda: self._feedback(True))
            g.icon_button(bx + fb + U(6), S + h / 2, fb, "dislike", 11, lambda: self._feedback(False))
            w = bx + fb + U(6) + fb / 2 + pad - S
        s = self._screen()
        w = int(w)

        def deco(img):
            glassui.disc(img, icx, icy, d, colour, 1.0)
        g.paint((s.width - w) // 2, s.bottom - h - U(72), w, h, radius=U(20), decorate=deco)
        self._show(self.toast)
        self._toast_ms = ms
        self._release_toast()

    def _hold_toast(self):
        if self._toast_after:
            self.root.after_cancel(self._toast_after)
            self._toast_after = None

    def _release_toast(self):
        self._hold_toast()
        self._toast_after = self.root.after(getattr(self, "_toast_ms", 6000), lambda: self._hide(self.toast))

    def _feedback(self, ok: bool):
        try:
            self.toast_g.c.itemconfigure(self._toast_meta, text="Thanks. I'll remember this." if ok
                                         else "Got it. I won't learn from this one.", fill=self.lk.subtle)
        except Exception:  # noqa: BLE001
            pass
        self.on_feedback(ok)
        self._hold_toast()
        self._toast_after = self.root.after(1400, lambda: self._hide(self.toast))

    # ===================================================================================================== event pump
    def post(self, kind: str, data: Optional[dict] = None) -> None:
        self.q.put((kind, data or {}))

    def _drain(self):
        try:
            while True:
                kind, d = self.q.get_nowait()
                try:
                    self._handle(kind, d)
                except Exception as e:  # noqa: BLE001 -- the UI must never die from one bad event
                    log.exception("ui event %s failed: %s", kind, e)
        except queue.Empty:
            pass
        self.root.after(16, self._drain)

    def _handle(self, kind: str, d: dict):
        if "prompt" in d:
            self._prompt = d["prompt"]
        if kind in ("done", "idle") or (kind == "state" and d.get("state") == "stopped"):
            self._dismiss_prompts()
        if kind in ("done", "idle", "error") or (kind == "state" and d.get("state") == "stopped"):
            if getattr(self, "_pointer_on", False):
                self._pointer_hide()                     # a finished or stopped task leaves nothing of the pointer's tag behind
        if kind == "level" and getattr(self, "_pointer_on", False) and getattr(self, "companion", None) is not None:
            self._pick_level = float(d.get("level", 0.0))                 # the pick's bars follow your voice, docked or not
            if getattr(self, "companion", None) is not None and not getattr(self, "pick_cursor", 0):
                self.companion.set_level(self._pick_level)
        if kind == "eye":                                 # the third eye: camera on, calibration dots, the gaze dot
            self._eye_event(d)
            return
        if kind in ("pointer", "pointer_hide"):          # the pointer is Mickey: it speaks for itself, even with the dock
            self._pointer_say(d) if kind == "pointer" else self._pointer_hide()
            return
        if getattr(self, "dock_mode", False) and self._dock_handle(kind, d):
            return
        if kind == "bar":
            self.show_bar(*d["at"], context_label=d.get("label", ""), suggestions=d.get("suggestions"),
                          text=d.get("text", ""))
        elif kind == "hide_bar":
            self.hide_bar()
        elif kind == "state":
            st = d.get("state")
            if st in ("thinking", "acting", "listening"):
                self.pill_show(d.get("text", ""), st)
                if st in ("listening", "thinking"):
                    self._companion("face", state=st)       # the pointer's disc shows the voice bars, or the turning ring
            elif st == "asking":
                self.pill_show(d.get("text", ""), "asking")
                self.ask(d.get("text", ""))
            elif st == "stopped":
                self._companion("hide")
                self.pill_show(d.get("text", "Stopped."), "stopped")
                self.root.after(1600, self.pill_hide)
                self.frame_hide()
        elif kind == "level":
            self.meter_set(float(d.get("level", 0.0)))
            self._companion("level", level=float(d.get("level", 0.0)))
        elif kind == "idle":
            if self._meter_on:
                self.pill_hide()
            self._companion("idle")
        elif kind == "lock":
            self.lock_show(bool(d.get("locked")))
        elif kind == "frame":
            self.frame_show(d["rect"])
        elif kind == "plan":
            self.pill_hide()
            self.show_plan(d.get("summary", ""), d.get("steps", []), bool(d.get("risky")))
        elif kind == "step":
            src = th.SOURCE_LABEL.get(d.get("source", ""), "")
            self.pill_show(d.get("desc", "") + (f"  ·  {src}" if src else ""), "acting")
            if d.get("target_rect"):
                self._companion("fly", d["target_rect"], "fast" if d.get("source") == "reflex" else "acting")   # the blue flash: a reflex
                self.ring_at(d["target_rect"])
        elif kind == "result":
            if not d.get("ok"):
                self.pill_show(f"Hmm, {d.get('how', 'that did not work')}. Trying another way.", "asking")
        elif kind == "confirm":
            if d.get("target_rect"):
                self._companion("fly", d["target_rect"], "confirm")
            self.confirm(d.get("desc", ""), d.get("reason", ""), d.get("target_rect"))
        elif kind == "choices":
            self.show_choices(d.get("question", "Which one?"), d.get("options", []))
        elif kind == "guide":
            if d.get("target_rect"):
                self._companion("fly", d["target_rect"], "guide", 4000)
                self.ring_at(d["target_rect"])
            self.pill_show(d.get("desc", ""), "done")
            self.root.after(4000, self.pill_hide)
        elif kind == "done":
            self._companion("done" if d.get("ok") else "hide")
            self.pill_hide()
            self.frame_hide()
            self.clear_badges()
            secs = d.get("ms", 0) / 1000.0
            meta = " · ".join(x for x in (f"{d.get('steps', 0)} steps" if d.get("steps") else "",
                                          f"{secs:.1f} s" if secs else "") if x)
            self.toast_show(d.get("summary", "Done."), meta, ok=bool(d.get("ok")),
                            feedback=bool(d.get("ok")) and d.get("steps", 0) > 0)
        elif kind == "error":
            self._companion("hide")
            self.pill_hide()
            self.frame_hide()
            self.toast_show(d.get("text", "Something went wrong."), "", ok=False, feedback=False, ms=7000)
        elif kind == "toast":
            self.toast_show(d.get("text", ""), d.get("meta", ""), ok=d.get("ok", True), feedback=False)
        elif kind == "offer_always":
            self.offer_always()
        elif kind == "offer_answer":
            if getattr(self, "_card_cb", None) and d.get("yes") and self.card.winfo_viewable():
                self._card_enter()
        elif kind == "always":
            (self.aura_show if d.get("on") else self.aura_hide)()
        elif kind == "heard":
            x, y = self._pointer()
            self.show_bar(x, y, "Heard you", text=d.get("text", ""), from_aura=self._always_on, run=bool(d.get("run")))
        elif kind == "call":                            # run something on the UI thread (the intro, the setup window)
            d["fn"]()
        elif kind == "quit":
            self.root.quit()

    def _companion(self, what: str, rect=None, state: str = "acting", linger_ms: int = 0, level: float = 0.0) -> None:
        """Drives the companion; a failure here must never break the event that triggered it."""
        c = getattr(self, "companion", None)
        if c is None:
            return
        if getattr(self, "dock_mode", False):
            return                                  # with the dock nothing chases the pointer: the bar says it all
        try:
            if what == "fly":
                c.fly_to(rect, state, linger_ms)
                self.root.after(20, self._register_own)
            elif what == "face":
                c.show_face(state)
            elif what == "level":
                c.set_level(level)
            elif what == "idle":
                if c.face in ("listening", "thinking"):      # a finished task's tick must not be cut short by the idle that follows it
                    c.hide()
            elif what == "done":
                c.mood("done")
                c.hide(after_ms=1200)
            else:
                c.hide()
        except Exception as e:  # noqa: BLE001
            log.warning("companion %s failed: %s", what, e)

    def run(self):
        self.root.mainloop()

    def close(self):
        for w in (self.bar, self.card, self.plan):
            _x11_blur(w)    # leave the keyboard where the user had it
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass
