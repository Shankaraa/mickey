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

import itertools
import os
import queue
import re
import sys
import time
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Rect
from . import iconset
from . import theme as th

log = get_logger("ui.overlay")

try:
    import tkinter as tk
    from tkinter import font as tkfont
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


_OVERLAY_NO = itertools.count(1)


def _toast_xy(rect: Optional[Rect], screen: Rect, w: int, h: int) -> tuple[int, int]:
    if rect is None:
        return int(screen.right - w - 24), int(screen.bottom - h - 64)
    x = max(rect.left + 12, rect.right - w - 24)
    y = max(rect.top + 12, rect.bottom - h - 24)
    x = min(x, screen.right - w - 12)
    y = min(y, screen.bottom - h - 12)
    return int(max(12, x)), int(max(12, y))


def _make_overlay(root, *, focus: bool = False):
    w = tk.Toplevel(root)
    # A unique title lets macOS find this exact NSWindow and make it key; borderless windows otherwise stay
    # behind the terminal and never receive typing.
    w.title(f"mickey-overlay-{next(_OVERLAY_NO)}")
    if sys.platform != "darwin":
        # macOS uses a managed window with its title bar removed natively in _show(); an override-redirect
        # window there cannot become the key window, so typing never reaches the entry.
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
                 on_stop: Optional[Callable[[], None]] = None,
                 on_cancel: Optional[Callable[[], None]] = None):
        if not TK_OK:
            raise RuntimeError("tkinter is not available")
        self.cfg = cfg_ui
        self.p = platform
        self.t = th.pick(cfg_ui.theme)
        self.reduce_motion = bool(cfg_ui.reduce_motion)
        self.on_submit = on_submit or (lambda s: None)
        self.on_answer = on_answer or (lambda a: None)
        self.on_feedback = on_feedback or (lambda ok: None)
        self.on_stop = on_stop or (lambda: None)
        self.on_cancel = on_cancel or (lambda: None)
        self.q: "queue.Queue[tuple[str, dict]]" = queue.Queue()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("mickey")
        guard = getattr(self.p, "guard_tk_activation", None) if self.p is not None else None
        if callable(guard):
            try:
                guard()
            except Exception as e:  # noqa: BLE001 -- a focus quirk; never fail to start the overlay
                log.debug("Tk activation guard failed: %s", e)
        self._set_app_icon()
        fams = set(tkfont.families(self.root))
        self.font_family = next((f for f in (self.t.font, "SF Pro Text", "Segoe UI Variable", "Segoe UI", "Cantarell",
                                             "Noto Sans", "DejaVu Sans") if f in fams), "TkDefaultFont")
        self.f_body = (self.font_family, 11)
        self.f_bar = (self.font_family, 14)
        self.f_small = (self.font_family, 9)
        self.f_badge = (self.font_family, 12, "bold")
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
        for w in (self.toast, self.pill, self.lockbox, self.ring, *self.edges):
            w.bind("<ButtonPress>", self._passive_click, add="+")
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
    def _build_bar(self):
        t = self.t
        self.bar = _make_overlay(self.root, focus=True)
        outer = tk.Frame(self.bar, bg=t.border, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        inner = tk.Frame(outer, bg=t.surface, padx=14, pady=10)
        inner.pack(fill="both", expand=True)
        self.bar_ctx = tk.Label(inner, text="", font=self.f_small, fg=t.subtle, bg=t.surface, anchor="w")
        self.bar_ctx.pack(fill="x")
        row = tk.Frame(inner, bg=t.surface)
        row.pack(fill="x", pady=(4, 0))
        self.bar_icon = tk.Label(row, text="◉", font=self.f_bar, fg=t.accent, bg=t.surface)
        self._set_icon(self.bar_icon, "listening", 32, "◉", t.accent)
        self.bar_icon.pack(side="left", padx=(0, 8))
        self.entry = tk.Entry(row, font=self.f_bar, bg=t.surface, fg=t.text, insertbackground=t.accent,
                              relief="flat", highlightthickness=0, width=38)
        self.entry.pack(side="left", fill="x", expand=True)
        self.bar_hint = tk.Label(inner, text="Enter to go  ·  Esc to close  ·  ↑ for recent", font=self.f_small,
                                 fg=t.subtle, bg=t.surface, anchor="w")
        self.bar_hint.pack(fill="x", pady=(6, 0))
        self.suggest = tk.Frame(inner, bg=t.surface)
        self.suggest.pack(fill="x")
        self.entry.bind("<Return>", lambda e: self._submit())
        self.entry.bind("<Escape>", lambda e: self.hide_bar())
        self.entry.bind("<Up>", lambda e: self._hist(-1))
        self.entry.bind("<Down>", lambda e: self._hist(1))
        self.entry.bind("<KeyRelease>", lambda e: self._live_hint())
        self.bar.bind("<FocusOut>", lambda e: self.root.after(150, self._maybe_hide_on_blur))

    def _build_pill(self):
        t = self.t
        self.pill = _make_overlay(self.root)
        self.pill_frame = tk.Frame(self.pill, bg=t.surface, padx=12, pady=6, highlightthickness=1,
                                   highlightbackground=t.border)
        self.pill_frame.pack()
        self.pill_dot = tk.Label(self.pill_frame, text="●", font=self.f_small, fg=t.accent, bg=t.surface)
        self._set_icon(self.pill_dot, "acting", 32, "●", t.accent)
        self.pill_dot.pack(side="left", padx=(0, 6))
        self.pill_text = tk.Label(self.pill_frame, text="", font=self.f_body, fg=t.text, bg=t.surface)
        self.pill_text.pack(side="left")
        self.pill_stop = tk.Label(self.pill_frame, text="  Stop", font=self.f_small, fg=t.subtle, bg=t.surface,
                                  cursor="hand2")
        self.pill_stop.pack(side="left")
        self.pill_stop.bind("<Button-1>", lambda e: self.on_stop())
        _rgba_alpha(self.pill, 0.96)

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
            e.configure(bg=self.t.accent)
            _rgba_alpha(e, 0.85)

    def _build_ring(self):
        self.ring = _make_overlay(self.root)
        key = "#010203"
        if sys.platform == "darwin":
            # macOS has no -transparentcolor key; a transparent window with a systemTransparent canvas lets only
            # the accent ring draw, without a black square around it.
            try:
                self.ring.configure(bg="systemTransparent")
                self.ring.attributes("-transparent", True)
                key = "systemTransparent"
            except Exception:  # noqa: BLE001
                pass
        self.ring.configure(bg=key)
        if sys.platform != "darwin":
            try:
                self.ring.attributes("-transparentcolor", key)   # Windows / X11 keyed transparency
            except Exception:  # noqa: BLE001
                pass
        self.ring_canvas = tk.Canvas(self.ring, width=64, height=64, bg=key, highlightthickness=0)
        self.ring_canvas.pack()
        if sys.platform != "darwin":
            _rgba_alpha(self.ring, 0.9)

    def _flat_button(self, parent, text: str, bg: str, fg: str, cmd, padx: int = 12, pady: int = 4):
        # macOS Aqua ignores bg/fg on tk.Button (rendering blank white buttons); a clickable Label looks right
        # on every platform.
        lb = tk.Label(parent, text=text, font=self.f_body, bg=bg, fg=fg, padx=padx, pady=pady, cursor="hand2",
                      highlightthickness=1, highlightbackground=self.t.border)
        lb.bind("<Button-1>", lambda e: cmd())
        return lb

    def _build_card(self):
        t = self.t
        self.card = _make_overlay(self.root, focus=True)
        f = tk.Frame(self.card, bg=t.surface, padx=14, pady=12, highlightthickness=1, highlightbackground=t.warn)
        f.pack()
        self.card_title = tk.Label(f, text="", font=(self.font_family, 12, "bold"), fg=t.text, bg=t.surface,
                                   anchor="w", justify="left", wraplength=340)
        self.card_title.pack(fill="x")
        self.card_body = tk.Label(f, text="", font=self.f_body, fg=t.subtle, bg=t.surface, anchor="w",
                                  justify="left", wraplength=340)
        self.card_body.pack(fill="x", pady=(4, 10))
        self.card_entry = tk.Entry(f, font=self.f_body, bg=t.bg, fg=t.text, insertbackground=t.accent, relief="flat",
                                   highlightthickness=1, highlightbackground=t.border, width=40)
        btns = tk.Frame(f, bg=t.surface)
        btns.pack(fill="x")
        self.card_btns = btns
        self.card_ok = self._flat_button(btns, "Do it  ⏎", t.accent, "#ffffff", self._card_enter)
        self.card_cancel = self._flat_button(btns, "Cancel  Esc", t.bg, t.text, lambda: self._answer(None))
        self.card_ok.pack(side="right")
        self.card_cancel.pack(side="right", padx=(0, 8))
        self.card.bind("<Return>", lambda e: self._card_enter())
        self.card.bind("<Escape>", lambda e: self._answer(None))
        for i in range(1, 10):
            self.card.bind(str(i), lambda e, i=i: self._pick(i))

    def _build_toast(self):
        t = self.t
        self.toast = _make_overlay(self.root)
        f = tk.Frame(self.toast, bg=t.surface, padx=14, pady=10, highlightthickness=1, highlightbackground=t.border)
        f.pack()
        self.toast_icon = tk.Label(f, text="✓", font=(self.font_family, 13, "bold"), fg=t.ok, bg=t.surface)
        self.toast_icon.pack(side="left", padx=(0, 8))
        col = tk.Frame(f, bg=t.surface)
        col.pack(side="left")
        self.toast_text = tk.Label(col, text="", font=self.f_body, fg=t.text, bg=t.surface, anchor="w",
                                   justify="left", wraplength=360)
        self.toast_text.pack(fill="x")
        self.toast_meta = tk.Label(col, text="", font=self.f_small, fg=t.subtle, bg=t.surface, anchor="w")
        self.toast_meta.pack(fill="x")
        self.toast_fb = tk.Frame(f, bg=t.surface)
        self.toast_fb.pack(side="left", padx=(12, 0))
        up = tk.Label(self.toast_fb, text="👍", font=self.f_bar, bg=t.surface, cursor="hand2")
        dn = tk.Label(self.toast_fb, text="👎", font=self.f_bar, bg=t.surface, cursor="hand2")
        up.pack(side="left")
        dn.pack(side="left", padx=(6, 0))
        up.bind("<Button-1>", lambda e: self._feedback(True))
        dn.bind("<Button-1>", lambda e: self._feedback(False))
        self.toast_thanks = tk.Label(self.toast_fb, text="", font=self.f_small, fg=t.subtle, bg=t.surface)
        self.toast_thanks.pack(side="left", padx=(8, 0))
        self.toast.bind("<Enter>", lambda e: self._hold_toast())
        self.toast.bind("<Leave>", lambda e: self._release_toast())

    def _build_plan(self):
        t = self.t
        self.plan = _make_overlay(self.root, focus=True)
        f = tk.Frame(self.plan, bg=t.surface, padx=16, pady=14, highlightthickness=1, highlightbackground=t.border)
        f.pack()
        self.plan_title = tk.Label(f, text="", font=(self.font_family, 12, "bold"), fg=t.text, bg=t.surface,
                                   anchor="w", justify="left", wraplength=380)
        self.plan_title.pack(fill="x")
        self.plan_list = tk.Frame(f, bg=t.surface)
        self.plan_list.pack(fill="x", pady=(8, 10))
        self.plan_note = tk.Label(f, text="", font=self.f_small, fg=t.subtle, bg=t.surface, anchor="w",
                                  justify="left", wraplength=380)
        self.plan_note.pack(fill="x", pady=(0, 8))
        b = tk.Frame(f, bg=t.surface)
        b.pack(fill="x")
        self._flat_button(b, "Go  ⏎", t.accent, "#ffffff", lambda: self._plan_answer(True),
                          padx=14).pack(side="right")
        self._flat_button(b, "Cancel  Esc", t.bg, t.text, lambda: self._plan_answer(None)).pack(side="right",
                                                                                                padx=(0, 8))
        self.plan.bind("<Return>", lambda e: self._plan_answer(True))
        self.plan.bind("<Escape>", lambda e: self._plan_answer(None))
        self._plan_rows: list = []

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

    def _register_own(self):
        """Tells the platform where our windows are, so they're masked out of screenshots."""
        if self.p is None:
            return
        rects = []
        for w in [self.bar, self.pill, self.ring, self.card, self.toast, self.plan, self.lockbox] + self.edges + self._badges:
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
            for w in [self.bar, self.pill, self.ring, self.card, self.toast, self.plan, self.lockbox] + self.edges + self._badges:
                try:
                    h = int(w.wm_frame(), 16)
                except Exception:  # noqa: BLE001
                    continue
                if h and h not in self.p.excluded_windows:
                    excl(h)

    def _passive_click(self, _event=None):
        # Clicking a toast/pill/lockbox activates the accessory app just to deliver the click. After the click is
        # handled, give keyboard focus back to the app the user was in (the bar/cards keep focus).
        self.root.after(120, self._restore_passive_focus)

    def _restore_passive_focus(self):
        for w in (self.bar, self.card, self.plan):
            try:
                if w.winfo_viewable():
                    return
            except Exception:  # noqa: BLE001
                pass
        restore = getattr(self.p, "restore_focus", None) if self.p is not None else None
        if callable(restore):
            try:
                restore()
            except Exception as e:  # noqa: BLE001
                log.debug("restore focus after overlay click failed: %s", e)

    def _borderless(self, win) -> bool:
        border = getattr(self.p, "borderless", None) if self.p is not None else None
        if callable(border):
            try:
                return bool(border(win))
            except Exception as e:  # noqa: BLE001 -- a title bar is cosmetic; never fail to show the surface
                log.debug("macOS borderless failed: %s", e)
        return False

    def _map(self, win):
        """Show a window at the geometry the caller asked for, on the active Space. macOS setStyleMask:0
        re-cascades the frame and Tk resets collectionBehavior when mapping, so both are restored after."""
        pos = ""
        try:
            win.update_idletasks()     # make sure the NSWindow exists so _borderless() can find it
            m = re.search(r"([+-]\d+)([+-]\d+)$", win.wm_geometry())
            pos = m.group(0) if m else ""
        except Exception:  # noqa: BLE001
            pass
        borderless = self._borderless(win)
        win.deiconify()
        if borderless and pos:
            win.geometry(pos)
        shown = getattr(self.p, "overlay_shown", None) if self.p is not None else None
        if callable(shown):
            try:
                shown(win)
            except Exception as e:  # noqa: BLE001 -- space behavior is best-effort; never fail to show
                log.debug("overlay_shown failed: %s", e)
        win.lift()

    def _show(self, win):
        self._gen[id(win)] = self._gen.get(id(win), 0) + 1
        self._map(win)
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
        if win in (getattr(self, "bar", None), getattr(self, "card", None), getattr(self, "plan", None)):
            restore = getattr(self.p, "restore_focus", None) if self.p is not None else None
            if callable(restore):
                try:
                    restore()
                except Exception as e:  # noqa: BLE001
                    log.debug("restore focus failed: %s", e)
        gen = self._gen.get(id(win), 0) + 1
        self._gen[id(win)] = gen
        if self.reduce_motion:
            win.withdraw()
        else:
            # if the window is shown again before the fade ends, the stale fade must not withdraw it
            self._fade(win, 0.97, 0.0, 100, lambda: self._gen.get(id(win)) == gen and win.withdraw())
        self.root.after(140, self._register_own)

    # ===================================================================================================== the bar
    def show_bar(self, x: int, y: int, context_label: str = "", suggestions: Optional[list[str]] = None):
        self.entry.delete(0, "end")
        self._live_hint()
        self.bar_ctx.configure(text=context_label or "Ask mickey to do something here")
        for c in self.suggest.winfo_children():
            c.destroy()
        for s in (suggestions or [])[:3]:
            lb = tk.Label(self.suggest, text=f"↵  {s}", font=self.f_small, fg=self.t.accent, bg=self.t.surface,
                          anchor="w", cursor="hand2")
            lb.pack(fill="x", pady=(4, 0))
            lb.bind("<Button-1>", lambda e, s=s: (self.entry.delete(0, "end"), self.entry.insert(0, s), self._submit()))
        self._mode = "bar"
        self._bar_shown_at = time.monotonic()
        self._place_near(self.bar, x, y, 12, 18)
        self._show(self.bar)
        self.bar.after(30, self._grab_focus)

    def _grab_focus(self, win=None, widget=None):
        """Puts the keyboard in `win` (the bar by default): Tk's focus, plus the real X focus on X11, where neither
        Tk nor the window manager ever hands it to an override-redirect window (see `_x11_focus`). On macOS the
        process also has to be brought forward; Tk's focus_force alone only moves focus inside the app."""
        win = win or self.bar
        focus = getattr(self.p, "focus_overlay", None) if self.p is not None else None
        if callable(focus):
            try:
                focus(win)
            except Exception as e:  # noqa: BLE001 -- never die from a focus call
                log.debug("macOS focus_overlay failed: %s", e)
        else:
            act = getattr(self.p, "activate", None) if self.p is not None else None
            if callable(act):
                try:
                    act()
                except Exception as e:  # noqa: BLE001 -- never die from a focus call
                    log.debug("macOS activate failed: %s", e)
        try:
            win.focus_force()
            (widget or (self.entry if win is self.bar else win)).focus_set()
        except Exception as e:  # noqa: BLE001 -- never die from a focus call on a window that just closed
            log.debug("tk focus failed: %s", e)
        _x11_focus(win)

    def hide_bar(self):
        was_bar = self._mode == "bar"
        if was_bar:
            self._mode = "idle"
        self._hide(self.bar)
        if was_bar:
            try:
                self.on_cancel()
            except Exception as e:  # noqa: BLE001
                log.debug("bar cancel callback failed: %s", e)

    def _maybe_hide_on_blur(self):
        try:
            focused = self.root.focus_get()
        except Exception:  # noqa: BLE001
            focused = None
        if self._mode == "bar" and focused is None and time.monotonic() - self._bar_shown_at > 0.6:
            self.hide_bar()

    def _submit(self):
        text = self.entry.get().strip()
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
        self._hist_i = max(0, min(len(self._history), self._hist_i + d))
        self.entry.delete(0, "end")
        if self._hist_i < len(self._history):
            self.entry.insert(0, self._history[self._hist_i])

    def _live_hint(self):
        s = self.entry.get().strip().lower()
        if s.startswith(("where", "how do", "show me", "which")):
            self.bar_hint.configure(text="I'll point at it. I won't click.")
        elif s.startswith(("record", "teach", "watch me")):
            self.bar_hint.configure(text="I'll watch and learn. Press Ctrl+Shift+Space again to finish.")
        elif s:
            self.bar_hint.configure(text="Enter to go  ·  you'll see the plan before anything risky")
        else:
            self.bar_hint.configure(text="Enter to go  ·  Esc to close  ·  ↑ for recent")

    # ===================================================================================================== status pill
    def pill_show(self, text: str, state: str = "acting", near: Optional[tuple[int, int]] = None):
        label, colour = th.STATES.get(state, ("", "accent"))
        self._set_icon(self.pill_dot, iconset.FOR_STATE.get(state, "acting"), 32, "●", getattr(self.t, colour))
        self.pill_text.configure(text=text if len(text) <= 70 else text[:67] + "…")
        self.pill_stop.configure(text="  Stop" if state in ("acting", "thinking") else "")
        if near is None and self.p is not None:
            try:
                near = self.p.cursor_pos()
            except Exception:  # noqa: BLE001
                near = None
        if near is None:
            s = self._screen()
            near = (s.width // 2, s.bottom - 120)
        self._place_near(self.pill, near[0], near[1], 22, 26)
        if not self.pill.winfo_viewable():
            self._show(self.pill)
        if not self.reduce_motion and state in ("acting", "thinking") and self.pill_dot.cget("image") in ("", None):
            self._pulse()   # the dot pulses only when there is no mascot icon to show instead

    def _pulse(self, i: int = 0):
        if self._pill_after:
            self.root.after_cancel(self._pill_after)
            self._pill_after = None
        if not self.pill.winfo_viewable():
            return
        shades = [self.t.accent, self.t.subtle]
        self.pill_dot.configure(fg=shades[i % 2])
        self._pill_after = self.root.after(520, lambda: self._pulse(i + 1))

    def pill_hide(self):
        if self._pill_after:
            self.root.after_cancel(self._pill_after)
            self._pill_after = None
        self._hide(self.pill)

    # ===================================================================================================== frame + ring
    def frame_show(self, rect: list | Rect):
        r = rect if isinstance(rect, Rect) else Rect.from_list(rect)
        k = 3
        geo = [(r.left - k, r.top - k, r.width + 2 * k, k), (r.left - k, r.bottom, r.width + 2 * k, k),
               (r.left - k, r.top, k, r.height), (r.right, r.top, k, r.height)]
        for e, (x, y, w, h) in zip(self.edges, geo):
            e.geometry(f"{max(1, w)}x{max(1, h)}+{x}+{y}")
            self._map(e)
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
        self._map(self.ring)
        col = colour or self.t.accent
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
            lb = tk.Label(b, text=str(o["mark"]), font=self.f_badge, fg="#ffffff", bg=self.t.accent, padx=6, pady=0,
                          cursor="hand2")
            lb.pack()
            lb.bind("<Button-1>", lambda e, m=o["mark"]: self._pick(m))
            b.geometry(f"+{max(0, r.left - 10)}+{max(0, r.top - 10)}")
            self._map(b)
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
              danger: bool = False):
        self.card_title.configure(text=title)
        self.card_body.configure(text=body)
        self.card_entry.pack_forget()
        self._card_ask = ask
        if ask:
            self.card_entry.delete(0, "end")
            self.card_entry.pack(fill="x", pady=(0, 10), before=self.card_btns)
            self.card_entry.bind("<Return>", self._ask_enter)
            self.card_entry.bind("<Escape>", self._ask_escape)
        if ok_text:
            self.card_ok.configure(text=ok_text, bg=self.t.danger if danger else self.t.accent)
            self.card_ok.pack(side="right")
        else:
            self.card_ok.pack_forget()
        if near is None and self.p is not None:
            near = self.p.cursor_pos()
        near = near or (self._screen().width // 2, self._screen().height // 2)
        self._place_near(self.card, near[0], near[1], 24, 24)
        self._show(self.card)
        self.card.after(30, lambda: self._grab_focus(self.card, self.card_entry if ask else None))

    def _ask_enter(self, _event=None):
        self._card_enter()
        return "break"          # don't also fire the card's Return binding

    def _ask_escape(self, _event=None):
        self._answer(None)
        return "break"

    def _card_enter(self):
        if self._card_ask:
            v = self.card_entry.get().strip()
            self._answer(v if v else None)
        elif self.card_ok.winfo_ismapped():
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
            self.ring_at(target_rect, self.t.warn)
        danger = any(w in (reason or "").lower() for w in ("delete", "destructive", "can't be undone", "payment"))
        self._card(desc, reason, ok_text="Do it  ⏎", near=near, danger=danger)

    def ask(self, question: str):
        self._card(question, "Type a hint and press Enter, or Esc to stop.", ok_text="Send  ⏎", ask=True)

    # ===================================================================================================== plan
    def show_plan(self, summary: str, steps: list[str], risky: bool):
        for r in self._plan_rows:
            r.destroy()
        self._plan_rows = []
        self.plan_title.configure(text=summary[:1].upper() + summary[1:] if summary else "Here's my plan")
        for i, s in enumerate(steps[:8], 1):
            row = tk.Label(self.plan_list, text=f"{i}.  {s}", font=self.f_body, fg=self.t.text, bg=self.t.surface,
                           anchor="w", justify="left", wraplength=380)
            row.pack(fill="x", pady=1)
            self._plan_rows.append(row)
        self.plan_note.configure(text=("⚠  This includes a step that's hard to undo. I'll ask again right before it."
                                       if risky else "Move the mouse at any time to stop me."),
                                 fg=self.t.warn if risky else self.t.subtle)
        near = self.p.cursor_pos() if self.p is not None else None
        near = near or (self._screen().width // 2, self._screen().height // 2)
        self._place_near(self.plan, near[0], near[1], 24, 24)
        self._show(self.plan)
        self.plan.after(30, lambda: self._grab_focus(self.plan))

    def _plan_answer(self, v):
        self._hide(self.plan)
        self._reply(v)

    # ===================================================================================================== toast
    def toast_show(self, text: str, meta: str = "", ok: bool = True, feedback: bool = True, ms: int = 6000,
                   rect: Optional[list] = None):
        self.toast_icon.configure(text="✓" if ok else "!", fg=self.t.ok if ok else self.t.warn)
        self.toast_text.configure(text=text)
        self.toast_meta.configure(text=meta)
        self.toast_thanks.configure(text="")
        if feedback:
            self.toast_fb.pack(side="left", padx=(12, 0))
        else:
            self.toast_fb.pack_forget()
        self.toast.update_idletasks()
        w, h = self.toast.winfo_reqwidth(), self.toast.winfo_reqheight()
        x, y = _toast_xy(Rect.from_list(rect) if rect else None, self._screen(), w, h)
        self.toast.geometry(f"+{x}+{y}")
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
        self.toast_thanks.configure(text="Thanks. I'll remember this." if ok else "Got it. I won't learn from this one.")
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
            self.show_bar(*d["at"], context_label=d.get("label", ""), suggestions=d.get("suggestions"))
        elif kind == "hide_bar":
            self.hide_bar()
        elif kind == "state":
            st = d.get("state")
            if st in ("thinking", "acting"):
                self.pill_show(d.get("text", ""), st)
            elif st == "asking":
                self.pill_show(d.get("text", ""), "asking")
                self.ask(d.get("text", ""))
            elif st == "stopped":
                self.pill_show(d.get("text", "Stopped."), "stopped")
                self.root.after(1600, self.pill_hide)
                self.frame_hide()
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
                self.ring_at(d["target_rect"])
        elif kind == "result":
            if not d.get("ok"):
                self.pill_show(f"Hmm, {d.get('how', 'that did not work')}. Trying another way.", "asking")
        elif kind == "confirm":
            self.confirm(d.get("desc", ""), d.get("reason", ""), d.get("target_rect"))
        elif kind == "choices":
            self.show_choices(d.get("question", "Which one?"), d.get("options", []))
        elif kind == "guide":
            if d.get("target_rect"):
                self.ring_at(d["target_rect"])
            self.pill_show(d.get("desc", ""), "done")
            self.root.after(4000, self.pill_hide)
        elif kind == "done":
            self.pill_hide()
            self.frame_hide()
            self.clear_badges()
            secs = d.get("ms", 0) / 1000.0
            meta = " · ".join(x for x in (f"{d.get('steps', 0)} steps" if d.get("steps") else "",
                                          f"{secs:.1f} s" if secs else "") if x)
            self.toast_show(d.get("summary", "Done."), meta, ok=bool(d.get("ok")),
                            feedback=bool(d.get("ok")) and d.get("steps", 0) > 0)
        elif kind == "error":
            self.pill_hide()
            self.frame_hide()
            self.toast_show(d.get("text", "Something went wrong."), "", ok=False, feedback=False, ms=7000)
        elif kind == "toast":
            self.toast_show(d.get("text", ""), d.get("meta", ""), ok=d.get("ok", True), feedback=False,
                            rect=d.get("rect"))
        elif kind == "quit":
            self.root.quit()

    def run(self):
        self.root.mainloop()

    def close(self):
        for w in (self.bar, self.card, self.plan):
            _x11_blur(w)    # leave the keyboard where the user had it
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass
