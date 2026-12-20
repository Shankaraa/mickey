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
import sys
import time
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Rect
from . import companion as companion_mod
from . import iconset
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
    w.withdraw()
    return w


class Overlay:
    """All the visual surfaces. Thread-safe entry point: `post(kind, data)`."""

    def __init__(self, cfg_ui, platform=None, on_submit: Optional[Callable[[str], None]] = None,
                 on_answer: Optional[Callable[[object], None]] = None,
                 on_feedback: Optional[Callable[[bool], None]] = None,
                 on_stop: Optional[Callable[[], None]] = None):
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
        self.q: "queue.Queue[tuple[str, dict]]" = queue.Queue()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("mickey")
        self._set_app_icon()
        fams = set(tkfont.families(self.root))
        self.font_family = next((f for f in (self.t.font, "SF Pro Text", "Segoe UI Variable", "Segoe UI", "Cantarell",
                                             "Noto Sans", "DejaVu Sans") if f in fams), "TkDefaultFont")
        self.f_body = (self.font_family, 11)
        self.f_bar = (self.font_family, 15)
        self.f_small = (self.font_family, 9)
        self.f_badge = (self.font_family, 12, "bold")
        self.f_title = (self.font_family, 12, "bold")
        self.f_tiny = (self.font_family, 8, "bold")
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
    # round corners and a soft shadow. What sits on it is drawn on its canvas, laid out when it is shown.
    BAR_W, CARD_W, PLAN_W, TOAST_W = 600, 400, 440, 400
    PLACEHOLDER = "Ask Mickey to do something…"

    def _glass(self, win):
        g = glasswin.GlassWindow(win, self.look_name)
        g.c.bind("<Escape>", lambda e: None)
        return g

    def _build_bar(self):
        lk = self.lk
        self.bar = _make_overlay(self.root, focus=True)
        self.bar_g = self._glass(self.bar)
        self.entry = tk.Entry(self.bar_g.c, font=self.f_bar, relief="flat", bd=0, highlightthickness=0, fg=lk.text,
                              insertbackground=lk.accent, insertwidth=2, selectbackground=lk.accent, selectforeground="#ffffff")
        self._placeholder = False
        self._reveal_after = None
        self._shine_after = None
        self.entry.bind("<Return>", lambda e: self._submit())
        self.entry.bind("<Escape>", lambda e: self.hide_bar())
        self.entry.bind("<Up>", lambda e: self._hist(-1))
        self.entry.bind("<Down>", lambda e: self._hist(1))
        self.entry.bind("<Key>", self._on_key, add="+")
        self.entry.bind("<KeyRelease>", lambda e: (self._live_hint(), self._shine()))
        self.bar.bind("<FocusOut>", lambda e: self.root.after(150, self._maybe_hide_on_blur))

    def _build_pill(self):
        self.pill = _make_overlay(self.root)
        self.pill_g = self._glass(self.pill)
        self._level = 0.0
        self._meter_on = False
        self._wave_after = None
        self._wave_items: list = []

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

    def _own_windows(self) -> list:
        own = [self.bar, self.pill, self.ring, self.card, self.toast, self.plan, self.lockbox] + self.edges + self._badges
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

    def _show(self, win):
        self._gen[id(win)] = self._gen.get(id(win), 0) + 1
        win.deiconify()
        win.lift()
        if not self.reduce_motion:
            _rgba_alpha(win, 0.0)
            self._fade(win, 0.0, 0.97, 120)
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

    def _hide(self, win):
        _x11_blur(win)      # give the keyboard back before the window goes away (no-op for the passive surfaces)
        gen = self._gen.get(id(win), 0) + 1
        self._gen[id(win)] = gen
        if self.reduce_motion:
            win.withdraw()
        else:
            # if the window is shown again before the fade ends, the stale fade must not withdraw it
            self._fade(win, 0.97, 0.0, 100, lambda: self._gen.get(id(win)) == gen and win.withdraw())
        self.root.after(140, self._register_own)

    # ===================================================================================================== the bar
    def show_bar(self, x: int, y: int, context_label: str = "", suggestions: Optional[list[str]] = None,
                 text: str = ""):
        """The glass bar at the pointer. Typed text sits on the glass with a blue caret, and a thin light runs along under it
        as you type. What was heard by voice flows in word by word."""
        self.pill_hide()
        lk, g, c = self.lk, self.bar_g, self.bar_g.c
        U = self._u
        S, W, pad = glasswin.S, U(self.BAR_W), U(22)
        self._cancel_reveal()
        g.clear()
        heard = bool(text)
        label = context_label or "Ask Mickey to do something here"
        y0 = S + U(16)
        g.text(S + pad, y0, label, self.f_small, lk.subtle, width=W - 2 * pad)
        row = y0 + self._line(self.f_small) + U(8)
        ico = U(44)
        eh = self._line(self.f_bar) + U(10)
        g.image(S + pad, row + eh / 2, iconset.glass("listening" if heard else "idle", ico), anchor="w", tags=("baricon",))
        ex = S + pad + ico + U(12)
        ew = W - pad - (ex - S)
        line_y = row + eh + U(4)
        c.create_line(ex, line_y, ex + ew, line_y, fill=lk.chip_line, width=1, tags=("ui",))
        c.create_line(ex, line_y, ex, line_y, fill=lk.accent, width=2, capstyle="round", tags=("ui", "shine"))
        self._shine_span = (ex, ex + ew, line_y)
        self.bar_hint = g.text(S + pad, line_y + U(12), "", self.f_small, lk.faint, width=W - 2 * pad)
        ly = line_y + U(12) + self._line(self.f_small) + U(12)
        chips_x = S + pad
        chh = self._line(self.f_small) + U(10)
        for s in (suggestions or [])[:3]:
            lab = f"↵  {s if len(s) <= 34 else s[:33] + '…'}"
            cw = self._measure(self.f_small, lab) + U(26)
            if chips_x + cw > S + W - pad:
                chips_x, ly = S + pad, ly + chh + U(8)
            tag = f"sug{chips_x}_{ly}"
            g.image(chips_x, ly, glassui.pill_button(cw, chh, self.look_name, False), tags=(tag,))
            g.text(chips_x + cw / 2, ly + chh / 2, lab, self.f_small, lk.accent, anchor="center", tags=(tag,))
            c.tag_bind(tag, "<Button-1>", lambda e, s=s: self._run_suggestion(s))
            chips_x += cw + U(8)
        h = (ly + chh + U(18) if suggestions else ly + U(2)) - S
        px, py = self._spot(x, y, W, h, U(12), U(18))
        g.paint(px, py, W, h)
        self.entry.configure(bg=g.colour_at(ex, row, ex + ew, row + eh), fg=lk.text, disabledbackground=g.colour_at(ex, row, ex + ew, row + eh))
        c.delete("entry")
        c.create_window(ex, row + U(3), window=self.entry, anchor="nw", width=ew, height=eh - U(6), tags=("ui", "entry"))
        self.entry.delete(0, "end")
        self._placeholder = False
        self._mode = "bar"
        self._bar_shown_at = time.monotonic()
        self._show(self.bar)
        self.bar.after(30, self._grab_focus)
        if heard:
            self._reveal(text)
        else:
            self._set_placeholder()
        self._live_hint()

    def _run_suggestion(self, s: str):
        self._clear_placeholder()
        self.entry.delete(0, "end")
        self.entry.insert(0, s)
        self._submit()

    # the placeholder: Tk has none, so the hint is the entry's own text in a faint colour until the first key
    def _set_placeholder(self):
        self.entry.delete(0, "end")
        self.entry.insert(0, self.PLACEHOLDER)
        self.entry.configure(fg=self.lk.faint)
        self.entry.icursor(0)
        self._placeholder = True

    def _clear_placeholder(self):
        if self._placeholder:
            self.entry.delete(0, "end")
            self.entry.configure(fg=self.lk.text)
            self._placeholder = False

    def _on_key(self, e):
        if self._placeholder and e.keysym not in ("Up", "Down", "Escape", "Return", "Shift_L", "Shift_R", "Control_L",
                                                  "Control_R", "Alt_L", "Alt_R", "Left", "Right", "Home", "End"):
            self._clear_placeholder()

    def _entry_text(self) -> str:
        return "" if self._placeholder else self.entry.get().strip()

    def _reveal(self, text: str, step: int = 0):
        """What was heard flows into the bar a word at a time, with the light running under it, then the caret waits at the end."""
        self._reveal_after = None
        self.entry.configure(fg=self.lk.text)
        n = len(text.split(" "))
        if self.reduce_motion or step >= n:
            self.entry.delete(0, "end")
            self.entry.insert(0, text)
            self.entry.icursor("end")
            self._swap_bar_icon("idle")
            return
        self.entry.delete(0, "end")
        self.entry.insert(0, glassui.reveal(text, step + 1))
        self.entry.icursor("end")
        self._shine()
        self._reveal_after = self.root.after(70, lambda: self._reveal(text, step + 1))

    def _cancel_reveal(self):
        if getattr(self, "_reveal_after", None):
            self.root.after_cancel(self._reveal_after)
            self._reveal_after = None

    def _swap_bar_icon(self, state: str):
        c = self.bar_g.c
        img = iconset.glass(state, self._u(44))
        if img is not None:
            for it in c.find_withtag("baricon"):
                c.itemconfigure(it, image=img)

    def _shine(self, i: int = 0):
        """A short light that runs along the line under the text: it says "got it" for each key without a sound."""
        span = getattr(self, "_shine_span", None)
        if span is None:
            return
        x0, x1, ly = span
        c = self.bar_g.c
        if self.reduce_motion:
            return
        if i == 0 and self._shine_after:
            self.root.after_cancel(self._shine_after)
        steps = 14
        if i > steps:
            c.coords("shine", x0, ly, x0, ly)
            self._shine_after = None
            return
        t = i / steps
        e = t * t * (3 - 2 * t)
        head = x0 + (x1 - x0) * e
        tail = x0 + (x1 - x0) * max(0.0, e - 0.35)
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
        if self._mode == "bar":
            self._mode = "idle"
        self._hide(self.bar)

    def _maybe_hide_on_blur(self):
        try:
            focused = self.root.focus_get()
        except Exception:  # noqa: BLE001
            focused = None
        if self._mode == "bar" and focused is None and time.monotonic() - self._bar_shown_at > 0.6:
            self.hide_bar()

    def _submit(self):
        self._cancel_reveal()
        text = self._entry_text() if not self._reveal_after else self.entry.get().strip()
        if not text:
            return
        if not self._history or self._history[-1] != text:
            self._history.append(text)
        self._hist_i = len(self._history)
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

    def _live_hint(self):
        s = self._entry_text().lower()
        if s.startswith(("where", "how do", "show me", "which")):
            hint = "I'll point at it. I won't click."
        elif s.startswith(("record", "teach", "watch me")):
            hint = "I'll watch and learn. Press Ctrl+Shift+Space again to finish."
        elif s:
            hint = "Enter to go  ·  you'll see the plan before anything risky"
        else:
            hint = "Enter to go  ·  Esc to close  ·  ↑ for recent"
        try:
            self.bar_g.c.itemconfigure(self.bar_hint, text=hint)
        except Exception:  # noqa: BLE001
            pass

    # ===================================================================================================== status pill
    def pill_show(self, text: str, state: str = "acting", near: Optional[tuple[int, int]] = None):
        """A glass capsule near the pointer: the pick showing the state, a few words, the voice bars while it listens, and Stop
        while it works."""
        lk, g, c = self.lk, self.pill_g, self.pill_g.c
        U = self._u
        S = glasswin.S
        h = max(U(46), self._line(self.f_body) + U(20))
        self._pill_h = h
        text = text if len(text) <= 70 else text[:67] + "…"
        listening = state == "listening"
        stop = state in ("acting", "thinking")
        g.clear()
        x = S + U(10)
        g.image(x, S + h / 2, iconset.glass(state, U(30)), anchor="w")
        x += U(30) + U(10)
        colour = {"asking": lk.warn, "done": lk.ok, "error": lk.danger}.get(state, lk.text)
        g.text(x, S + h / 2, text, self.f_body, colour, anchor="w")
        x += self._measure(self.f_body, text)
        self._wave_items = []
        if listening:
            x += U(14)
            for i in range(5):
                bx = x + i * U(8)
                self._wave_items.append(c.create_line(bx, S + h / 2 - 3, bx, S + h / 2 + 3, fill=lk.accent, width=U(4),
                                                      capstyle="round", tags=("ui",)))
            x += 5 * U(8) - U(4)
        if stop:
            x += U(14)
            bw, bh = self._measure(self.f_small, "Stop") + U(28), self._line(self.f_small) + U(10)
            x = g.button(x + bw, S + (h - bh) / 2, bw, bh, "Stop", self.f_small, self.on_stop) + bw
        w = int(x - S + U(16))
        if near is None and self.p is not None:
            try:
                near = self.p.cursor_pos()
            except Exception:  # noqa: BLE001
                near = None
        if near is None:
            s = self._screen()
            near = (s.width // 2 - w // 2, s.bottom - 120)
        px, py = self._spot(near[0], near[1], w, h, U(22), U(26))
        g.paint(px, py, w, h, radius=h // 2)
        self._meter_on = listening
        if not self.pill.winfo_viewable():
            self._show(self.pill)
        if listening:
            self._wave()

    def _meter_show(self, on: bool) -> None:
        self._meter_on = on

    def meter_set(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))

    def _wave(self):
        """The voice bars follow the microphone level, about 30 times a second, while the pill is listening."""
        if self._wave_after:
            self.root.after_cancel(self._wave_after)
            self._wave_after = None
        if not self._meter_on or not self._wave_items:
            return
        c, S, h = self.pill_g.c, glasswin.S, getattr(self, "_pill_h", 46)
        hs = glassui.wave(self._level, time.monotonic()) if not self.reduce_motion else [0.4 + 0.6 * self._level] * 5
        for it, v in zip(self._wave_items, hs):
            x0, _, _, _ = c.coords(it)
            half = self._u(3) + v * (h * 0.26)
            c.coords(it, x0, S + h / 2 - half, x0, S + h / 2 + half)
            c.itemconfigure(it, fill=self.lk.warn if self._level > 0.92 else self.lk.accent)
        self._wave_after = self.root.after(33, self._wave)

    def pill_hide(self):
        self._meter_on = False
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
            lb = tk.Label(b, text=str(o["mark"]), font=self.f_badge, fg="#ffffff", bg=self.lk.accent, padx=7, pady=1,
                          cursor="hand2")
            lb.pack()
            lb.bind("<Button-1>", lambda e, m=o["mark"]: self._pick(m))
            b.geometry(f"+{max(0, r.left - 10)}+{max(0, r.top - 10)}")
            b.deiconify()
            b.lift()
            self._badges.append(b)
        lines = "\n".join(f"{o['mark']}   {o['label']}" for o in options[:9])
        self._card(question, lines, ok_text=None, near=Rect.from_list(options[0]["rect"]).center if options else None)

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
    def _card(self, title: str, body: str, ok_text: Optional[str] = "Do it  ⏎", near=None, ask: bool = False,
              danger: bool = False, state: str = "asking"):
        lk, g, c = self.lk, self.card_g, self.card_g.c
        U = self._u
        S, W, pad = glasswin.S, U(self.CARD_W), U(20)
        ic = U(30)
        bh = self._line(self.f_body) + U(12)
        g.clear()
        g.image(S + pad, S + pad - U(2), iconset.glass(state, ic))
        tx = S + pad + ic + U(10)
        t = g.text(tx, S + pad, title, self.f_title, lk.text, width=W - (tx - S) - pad)
        y = max(g.bottom(t), S + pad + ic) + U(6)
        if body:
            b = g.text(tx, y, body, self.f_body, lk.subtle, width=W - (tx - S) - pad)
            y = g.bottom(b) + U(14)
        else:
            y += U(8)
        self._card_ask = ask
        c.delete("cardentry")
        if ask:
            ew = W - 2 * pad
            eh = self._line(self.f_body) + U(14)
            g.image(S + pad, y, glassui.pill_button(ew, eh, self.look_name, False))
            self.card_entry.configure(bg=lk.chip, fg=lk.text)
            self.card_entry.delete(0, "end")
            c.create_window(S + pad + U(16), y + U(7), window=self.card_entry, anchor="nw", width=ew - U(32), height=eh - U(14),
                            tags=("ui", "cardentry"))
            self.card_entry.bind("<Return>", lambda e: self._card_enter())
            self.card_entry.bind("<Escape>", lambda e: self._answer(None))
            y += eh + U(14)
        right = S + W - pad
        self._card_has_ok = bool(ok_text)
        if ok_text:
            right = g.button(right, y, max(U(96), self._measure(self.f_body, ok_text) + U(32)), bh, ok_text, self.f_body,
                             self._card_enter, primary=True, danger=danger) - U(8)
        g.button(right, y, max(U(96), self._measure(self.f_body, "Cancel  Esc") + U(28)), bh, "Cancel  Esc", self.f_body,
                 lambda: self._answer(None))
        h = y + bh + pad - S
        if near is None and self.p is not None:
            near = self.p.cursor_pos()
        near = near or (self._screen().width // 2, self._screen().height // 2)
        px, py = self._spot(near[0], near[1], W, h, U(24), U(24))
        g.paint(px, py, W, h, tint=(46, 28, 22) if danger and self.look_name == "dark" else None)
        self._show(self.card)
        self.card.after(30, lambda: self._grab_focus(self.card, self.card_entry if ask else None))

    def _card_enter(self):
        if self._card_ask:
            v = self.card_entry.get().strip()
            self._answer(v if v else None)
        elif self._card_has_ok:
            self._answer(True)

    def _answer(self, v):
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
        self._card(desc, reason, ok_text="Do it  ⏎", near=near, danger=danger)

    def ask(self, question: str):
        self._card(question, "Type a hint and press Enter, or Esc to stop.", ok_text="Send  ⏎", ask=True)

    # ===================================================================================================== plan
    def show_plan(self, summary: str, steps: list[str], risky: bool):
        lk, g = self.lk, self.plan_g
        U = self._u
        S, W, pad = glasswin.S, U(self.PLAN_W), U(22)
        bh = self._line(self.f_body) + U(12)
        nd = self._line(self.f_body) + U(2)
        g.clear()
        g.text(S + pad, S + pad, "THE PLAN", self.f_tiny, lk.accent)
        t = g.text(S + pad, S + pad + self._line(self.f_tiny) + U(4), summary[:1].upper() + summary[1:] if summary else "Here's my plan", self.f_title,
                   lk.text, width=W - 2 * pad)
        y = g.bottom(t) + U(14)
        for i, s in enumerate(steps[:8], 1):
            g.image(S + pad, y, glassui.number_chip(i, nd, self.look_name))
            row = g.text(S + pad + nd + U(12), y, s, self.f_body, lk.text, width=W - 2 * pad - nd - U(12))
            y = max(g.bottom(row), y + nd) + U(8)
        note = ("This includes a step that's hard to undo. I'll ask again right before it." if risky
                else "Move the mouse at any time to stop me.")
        n = g.text(S + pad, y + U(6), note, self.f_small, lk.warn if risky else lk.subtle, width=W - 2 * pad)
        y = g.bottom(n) + U(16)
        right = g.button(S + W - pad, y, U(96), bh, "Go  ⏎", self.f_body, lambda: self._plan_answer(True), primary=True) - U(8)
        g.button(right, y, max(U(116), self._measure(self.f_body, "Cancel  Esc") + U(28)), bh, "Cancel  Esc", self.f_body, lambda: self._plan_answer(None))
        h = y + bh + pad - S
        near = self.p.cursor_pos() if self.p is not None else None
        near = near or (self._screen().width // 2, self._screen().height // 2)
        px, py = self._spot(near[0], near[1], W, h, U(24), U(24))
        g.paint(px, py, W, h)
        self._show(self.plan)
        self.plan.after(30, lambda: self._grab_focus(self.plan))

    def _plan_answer(self, v):
        self._hide(self.plan)
        self._reply(v)

    # ===================================================================================================== toast
    def toast_show(self, text: str, meta: str = "", ok: bool = True, feedback: bool = True, ms: int = 6000):
        lk, g = self.lk, self.toast_g
        U = self._u
        S, W, pad = glasswin.S, U(self.TOAST_W), U(18)
        ic = U(30)
        fw, fh = U(44), self._line(self.f_body) + U(10)
        g.clear()
        g.image(S + pad, S + pad - U(2), iconset.glass("done" if ok else "asking", ic))
        tx = S + pad + ic + U(12)
        tw = W - (tx - S) - pad - (2 * fw + U(16) if feedback else 0)
        t = g.text(tx, S + pad, text, self.f_body, lk.text, width=tw)
        y = g.bottom(t)
        if meta:
            y = g.bottom(g.text(tx, y + U(3), meta, self.f_small, lk.faint, width=tw))
        if feedback:
            bx = S + W - pad
            bx = g.button(bx, S + pad - U(2), fw, fh, "👎", self.f_body, lambda: self._feedback(False)) - U(6)
            g.button(bx, S + pad - U(2), fw, fh, "👍", self.f_body, lambda: self._feedback(True))
        self._toast_thanks = g.text(tx, y + U(4), "", self.f_small, lk.subtle, width=tw)
        h = max(y, S + pad + max(ic, fh)) + pad - S
        s = self._screen()
        g.paint(s.right - W - U(24), s.bottom - h - U(64), W, h)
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
            self.toast_g.c.itemconfigure(self._toast_thanks, text="Thanks. I'll remember this." if ok
                                         else "Got it. I won't learn from this one.")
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
            if self._meter_on:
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
        elif kind == "quit":
            self.root.quit()

    def _companion(self, what: str, rect=None, state: str = "acting", linger_ms: int = 0, level: float = 0.0) -> None:
        """Drives the companion; a failure here must never break the event that triggered it."""
        c = getattr(self, "companion", None)
        if c is None:
            return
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
