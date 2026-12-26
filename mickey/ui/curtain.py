"""The curtain: a small up arrow above the Mickey bar. Click it and a panel slowly rises above the bar with the chat so far;
it never opens by itself, except to show your own words in full while they are too long for the bar (then only those words,
and it goes away again). The bar never moves.

Two small solid windows (see glasswin.paint(solid=True)): the arrow tab, and the panel. The panel is drawn once at its full
height and revealed from the bottom edge upward, so the rise is just the window growing.
"""
from __future__ import annotations

import sys
import tkinter as tk
from typing import Optional

from . import glassui, glasswin

S = glasswin.S


class Curtain:
    TAB_W, TAB_H = 46, 20
    PANEL_W, PANEL_MAX_H, PANEL_MIN_H = 560, 360, 120
    GAP = 6
    EMPTY = "Nothing yet. What you and Mickey say shows up here."

    def __init__(self, ov, panel_win):
        self.ov = ov
        self.win, self.g = panel_win, ov._glass(panel_win)
        self.messages: list[tuple[str, str]] = []      # ("you" | "mickey", text)
        self.draft = ""
        self.is_open = False
        self.auto = False                              # opened by itself (a long sentence), so it also goes away by itself
        self.locked = False                            # the small lock: while on, only the arrow or the x puts it away
        self._watch_job = None
        self._was_down = False
        self._full_h = 0
        self._shown_h = 0
        self._anim = None
        self._close_after = None
        self.text: Optional[tk.Text] = None
        self._geo = None                               # (x, y, w, h) of the panel's bottom-left anchor when fully open

    # ------------------------------------------------------------------------------------------------ the arrow
    def draw_arrow(self, cx: float, cy: float, d: float):
        """The small arrow inside the bar's own field (called while the bar is drawn): up to open, down to put away."""
        ov, U = self.ov, self.ov._u
        g, c = ov.bar_g, ov.bar_g.c
        has = bool(self.messages or self.draft.strip())
        col = ov.lk.accent if has else ov.lk.faint      # grey until there is something to read
        w, h = U(6), U(3)
        # up arrow: ends low, tip high.  down arrow: ends high, tip low.
        lo, hi = cy + h, cy - h
        pts = [cx - w, hi, cx, lo, cx + w, hi] if self.is_open else [cx - w, lo, cx, hi, cx + w, lo]
        line = c.create_line(*pts, fill=col, width=max(2, U(2)), capstyle="round", joinstyle="round", tags=("ui", "arrow"))
        hit = c.create_rectangle(cx - d / 2, cy - d / 2, cx + d / 2, cy + d / 2, outline="", fill="", tags=("ui", "arrow"))
        c.tag_lower(hit)
        g._clickable("arrow", self.toggle, line, ov.lk.accent, col)

    def place(self):
        """Remembers where the bar is; the panel rises from just above it. Called after every bar paint."""
        ov, U = self.ov, self.ov._u
        bx, by, bw, bh = ov.bar_g.geo
        self._left, self._width = bx + S, bw - 2 * S
        self._tab_top = by + S                        # the bar's top edge; the panel rises from just above it
        if self.is_open:
            self._layout()
    # ------------------------------------------------------------------------------------------------ the messages
    def add(self, who: str, text: str):
        text = " ".join((text or "").split())
        if not text:
            return
        if self.messages and self.messages[-1] == (who, text):
            return
        first = not self.messages
        self.messages.append((who, text))
        del self.messages[:-200]
        if first and not self.is_open:
            self._repaint_bar()                          # the arrow turns blue
        if self.is_open:
            self._layout()

    def set_draft(self, text: str):
        """What is being typed: shown live at the bottom while the curtain is open."""
        self.draft = text or ""
        if self.is_open:
            self._layout()

    def overflow(self, font, text: str, limit: int) -> bool:
        return self.ov._measure(font, text) > limit

    # ------------------------------------------------------------------------------------------------ opening and closing
    def toggle(self):
        self.auto = False
        self._cancel_close()
        if self.is_open:
            self.close()
        else:
            self.open()

    def open(self, auto: bool = False):
        if self.is_open:
            if not auto:
                self.auto = False
            return
        if not getattr(self.ov, "docked", False):
            return
        self.is_open = True
        self.auto = auto
        self._repaint_bar()                          # flips the arrow, and lays the panel out
        self.ov._show(self.win, rise=False)
        self._was_down = True                        # the click that opened it is not an outside click
        self._watch()

    def close(self):
        if not self.is_open:
            return
        self.is_open = False
        self.locked = False                          # an explicit close also lets go of the lock
        self._cancel_close()
        self._stop_watch()
        self._animate(0, then=lambda: self.ov._hide(self.win))
        self._repaint_bar()

    def _repaint_bar(self):
        ov = self.ov
        ov._paint_bar(getattr(ov, "_bar_w", ov.BAR_W_SMALL))
        if ov._placeholder:
            ov._set_placeholder()                    # a repaint must not turn the faint hint into real-looking text

    def close_soon(self, ms: int):
        """An auto-opened curtain goes away by itself, unless it was touched."""
        if not self.auto or self.locked:
            return
        self._cancel_close()
        self._close_after = self.ov.root.after(ms, lambda: self.auto and not self.locked and self.close())

    def _cancel_close(self):
        if self._close_after is not None:
            try:
                self.ov.root.after_cancel(self._close_after)
            except Exception:  # noqa: BLE001
                pass
            self._close_after = None

    def hide_all(self):
        self.is_open = False
        self.locked = False
        self._cancel_close()
        self._stop_watch()
        self.ov._hide(self.win)

    # ------------------------------------------------------------------------------------------------ a click outside closes it
    def _stop_watch(self):
        if self._watch_job is not None:
            try:
                self.ov.root.after_cancel(self._watch_job)
            except Exception:  # noqa: BLE001
                pass
            self._watch_job = None

    def _inside(self, x: int, y: int) -> bool:
        """Is the point on the chat window, or on the bar (the bar is the remote control: tapping the mic or typing there
        must not drop the history)?"""
        for w in (self.win, self.ov.bar):
            try:
                if w.winfo_viewable() and w.winfo_rootx() <= x < w.winfo_rootx() + w.winfo_width() and \
                        w.winfo_rooty() <= y < w.winfo_rooty() + w.winfo_height():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def _watch(self):
        """While the chat is open and not locked: a mouse press anywhere outside it (and outside the bar) puts it away."""
        self._watch_job = None
        if not self.is_open:
            return
        if sys.platform == "win32" and not self.locked:
            try:
                import ctypes
                down = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
                if down and not self._was_down:
                    p = getattr(self.ov, "p", None)
                    x, y = p.cursor_pos() if p is not None else self.ov.root.winfo_pointerxy()
                    if not self._inside(x, y):
                        self.close()
                        return
                self._was_down = down
            except Exception:  # noqa: BLE001
                pass
        self._watch_job = self.ov.root.after(40, self._watch)

    def toggle_lock(self):
        self.locked = not self.locked
        self._cancel_close()
        self._layout()

    # ------------------------------------------------------------------------------------------------ the panel
    def _lines(self) -> list[tuple[str, str]]:
        if self.auto:                                # it opened by itself: only what you are saying, not the whole chat
            mine = self.draft.strip() or next((s for who, s in reversed(self.messages) if who == "you"), "")
            return [("draft" if self.draft.strip() else "you", mine)] if mine else []
        out = list(self.messages)
        if self.draft.strip():
            out.append(("draft", self.draft.strip()))
        return out

    def _layout(self, grow: bool = False):
        """Fills the text box, sizes the panel to its content (up to a limit) and keeps the newest line in view."""
        ov, U = self.ov, self.ov._u
        g, c, lk = self.g, self.g.c, self.ov.lk
        W = min(U(self.PANEL_W), self._width if getattr(self, "_width", 0) else U(self.PANEL_W))
        W = max(W, U(360))
        pad = U(16)
        if self.text is None or self.text.master is not c:
            self.text = tk.Text(c, wrap="word", relief="flat", bd=0, highlightthickness=0, cursor="arrow",
                                font=ov.f_body, padx=0, pady=0, spacing1=U(2), spacing3=U(2), takefocus=0)
            self.text.bind("<MouseWheel>", lambda e: self.text.yview_scroll(-1 * (e.delta // 120) * 3, "units") or "break")
            self.text.bind("<Button-1>", lambda e: self._touched())
        fill = glassui._hex(glassui.SOLID["light" if ov.look_name == "light" else "dark"])
        t = self.text
        t.configure(state="normal", bg=fill, fg=lk.text, selectbackground=lk.accent, inactiveselectbackground=lk.accent)
        t.delete("1.0", "end")
        t.tag_configure("who_you", font=ov.f_small_b, foreground=lk.faint, spacing1=U(8))
        t.tag_configure("who_mickey", font=ov.f_small_b, foreground=lk.accent, spacing1=U(8))
        t.tag_configure("who_draft", font=ov.f_small_b, foreground=lk.faint, spacing1=U(8))
        t.tag_configure("you", foreground=lk.text)
        t.tag_configure("mickey", foreground=lk.text)
        t.tag_configure("draft", foreground=lk.subtle)
        lines = self._lines()
        if not lines:
            t.insert("end", self.EMPTY, "draft")
        for i, (who, s) in enumerate(lines):
            label = {"you": "You", "mickey": "Mickey", "draft": "You"}[who]
            t.insert("end", ("\n" if i else "") + label + "\n", "who_" + who)
            t.insert("end", s, who)
        t.configure(state="disabled")
        t.update_idletasks()
        # how tall the text wants to be: lines are counted with the font itself, because the box has no size yet
        hdr = U(28)                                  # a thin strip on top for the small lock and the x
        inner = W - 2 * pad - U(6)
        line_h = ov._line(ov.f_body) + U(4)
        content = 0
        for who, s in (lines or [("draft", self.EMPTY)]):
            content += (ov._line(ov.f_small_b) + U(10)) if lines else 0
            content += self._wrapped(s, ov.f_body, inner) * line_h
        content += U(8)
        h = int(max(U(self.PANEL_MIN_H), min(U(self.PANEL_MAX_H), content + 2 * pad + hdr)))
        self._full_h = h
        x0 = int(self._left + (self._width - W) // 2)
        bottom = int(self._tab_top - U(self.GAP))
        self._geo = (x0, bottom - h, W, h)
        g.clear()
        c.create_window(S + pad, S + pad + hdr, window=t, anchor="nw", width=W - 2 * pad, height=h - 2 * pad - hdr, tags=("ui", "txt"))
        g.paint(x0, bottom - h, W, h, radius=U(18), solid=True)
        self._controls(W, pad, hdr)
        t.see("end")
        c.configure(scrollregion=(0, 0, W + 2 * S, h + 2 * S))
        self._animate(h if grow or self._shown_h else h)

    def _controls(self, W: int, pad: int, hdr: int):
        """The small x (put the chat away) and the small lock (keep it open, as it is, until the x or the arrow)."""
        ov, U, g, c, lk = self.ov, self.ov._u, self.g, self.g.c, self.ov.lk
        cy = S + U(8) + hdr / 2 - U(4)
        d = U(22)
        for name, cx, cmd, col in (("cx_close", S + W - pad - U(6), self.close, lk.subtle),
                                   ("cx_lock", S + W - pad - U(6) - d - U(4), self.toggle_lock, lk.accent if self.locked else lk.faint)):
            glyph = "close" if name == "cx_close" else ("lock" if self.locked else "unlock")
            g.glyph(cx, cy, glyph, 9, col, tags=("ui", name))
            hit = c.create_rectangle(cx - d / 2, cy - d / 2, cx + d / 2, cy + d / 2, outline="", fill="", tags=("ui", name))
            c.tag_lower(hit)
            g._clickable(name, cmd)

    def _wrapped(self, s: str, font, width: int) -> int:
        """How many lines `s` takes at `width` pixels, breaking at spaces."""
        n, cur = 1, 0
        space = self.ov._measure(font, " ")
        for word in s.split():
            w = self.ov._measure(font, word)
            if cur and cur + space + w > width:
                n, cur = n + 1, w
            else:
                cur = cur + (space if cur else 0) + w
            while cur > width:                       # a word wider than the box breaks anywhere
                n, cur = n + 1, cur - width
        return n

    def _touched(self):
        was, self.auto = self.auto, False
        self._cancel_close()
        if was and self.is_open:                     # you clicked it: now it is yours, with the whole chat
            self._layout()

    def _animate(self, target: int, then=None):
        """The window's height eases to `target`; the panel is revealed from its bottom edge, like a curtain going up."""
        ov = self.ov
        if self._anim is not None:
            try:
                ov.root.after_cancel(self._anim)
            except Exception:  # noqa: BLE001
                pass
            self._anim = None
        start = self._shown_h
        full = max(self._full_h, 1)
        total = full + 2 * S
        steps = 1 if ov.reduce_motion else 14
        x0, y0, W, h = self._geo or (0, 0, 0, full)
        bottom = y0 + h

        def apply(vis: int):
            vis_h = int(vis + (2 * S if vis else 0))
            if vis_h <= 0:
                return
            self.win.geometry(f"{W + 2 * S}x{vis_h}+{x0 - S}+{bottom + S - vis_h}")
            self.g.c.configure(height=vis_h)
            self.g.c.yview_moveto((total - vis_h) / total)
            self._shown_h = vis

        def step(i=1):
            tt = i / steps
            ease = 1 - (1 - tt) ** 3
            vis = int(start + (target - start) * ease) if i < steps else target
            apply(vis if vis > 0 else 0)
            if i < steps:
                self._anim = ov.root.after(16, lambda: step(i + 1))
            else:
                self._anim = None
                self._shown_h = target
                if then:
                    then()
        step()
