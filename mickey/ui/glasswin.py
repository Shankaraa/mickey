"""A Tk window whose whole background is frosted glass (glassui.panel), with helpers to draw on it: text, buttons, chips.

Everything on a surface is drawn on one Canvas, so nothing paints an opaque box over the glass. The one exception is an
Entry (Tk has no see-through text field); it gets the average colour of the glass under it, which on frosted glass is all the
eye expects.
"""
from __future__ import annotations

import sys
import time
from typing import Callable, Optional

import tkinter as tk

from PIL import ImageTk

from . import glassui

S = glassui.SHADOW


class GlassWindow:
    def __init__(self, win, theme: str):
        self.win = win
        self.theme = theme
        self.lk = glassui.look(theme)
        self.c = tk.Canvas(win, highlightthickness=0, bd=0, bg=glassui._hex(self.lk.fallback_bottom))
        self.c.pack(fill="both", expand=True)
        self.img = None
        self._photo = None
        self._back = None
        self._keep: list = []          # PhotoImages on the canvas (Tk drops an image nobody holds)
        self.panel_xy = (0, 0)
        self.size = (0, 0)

    # ------------------------------------------------------------------------------------------------------------ glass
    def paint(self, x: int, y: int, w: int, h: int, tint: Optional[tuple] = None, radius: int = glassui.RADIUS):
        """Makes the window a w x h glass panel with its top-left corner at (x, y) on the screen (plus the shadow margin
        round it) and returns the drawn background (a PIL image, for colour_at)."""
        X, Y, W, H = int(x - S), int(y - S), int(w + 2 * S), int(h + 2 * S)
        try:
            visible = bool(self.win.winfo_viewable())
        except Exception:  # noqa: BLE001
            visible = False
        back = None
        # Windows leaves Mickey's own windows out of a screen capture, so a visible surface can be captured again; elsewhere
        # a visible one would capture itself, so it reuses the last capture (blurred, a stretch never shows)
        if not visible or sys.platform == "win32":
            back = glassui.capture(X, Y, W, H)
        if back is None and visible and self._back is not None:
            back = self._back.resize((W, H))
        self._back = back
        self.img = glassui.panel(w, h, self.theme, back, radius=radius, tint=tint)
        self._photo = ImageTk.PhotoImage(self.img, master=self.win)
        self.c.delete("glass")
        self.c.create_image(0, 0, anchor="nw", image=self._photo, tags="glass")
        self.c.tag_lower("glass")
        self.c.configure(width=W, height=H)
        self.win.geometry(f"{W}x{H}+{X}+{Y}")
        self.panel_xy, self.size = (X + S, Y + S), (w, h)
        return self.img

    def colour_at(self, x0: int, y0: int, x1: int, y1: int) -> str:
        """The glass colour under a region given in canvas coordinates."""
        if self.img is None:
            return glassui._hex(self.lk.fallback_bottom)
        return glassui.colour_at(self.img, (int(x0), int(y0), int(x1), int(y1)))

    # ------------------------------------------------------------------------------------------------------------ drawing
    def clear(self):
        self.c.delete("ui")
        self._keep = []

    def text(self, x, y, s, font, fill, width: int = 0, anchor: str = "nw", tags=()):
        return self.c.create_text(x, y, text=s, font=font, fill=fill, anchor=anchor, width=width or 0, tags=("ui",) + tuple(tags))

    def bottom(self, item) -> int:
        b = self.c.bbox(item)
        return b[3] if b else 0

    def image(self, x, y, img, anchor: str = "nw", tags=()):
        if img is None:
            return None
        ph = img if isinstance(img, (tk.PhotoImage, ImageTk.PhotoImage)) else ImageTk.PhotoImage(img, master=self.win)
        self._keep.append(ph)
        return self.c.create_image(x, y, image=ph, anchor=anchor, tags=("ui",) + tuple(tags))

    def button(self, x, y, w, h, label: str, font, command: Callable, primary: bool = False, danger: bool = False):
        """A rounded button whose right edge is at x (buttons line up from the right); returns its left edge."""
        tag = f"btn{len(self._keep)}_{int(time.monotonic() * 1000) % 100000}"
        img = glassui.pill_button(w, h, self.theme, primary, danger)
        self.image(x - w, y, img, tags=(tag,))
        fg = "#ffffff" if primary else self.lk.text
        self.text(x - w / 2, y + h / 2, label, font, fg, anchor="center", tags=(tag,))
        self.c.tag_bind(tag, "<Button-1>", lambda e: command())
        self.c.tag_bind(tag, "<Enter>", lambda e: self.c.configure(cursor="hand2"))
        self.c.tag_bind(tag, "<Leave>", lambda e: self.c.configure(cursor=""))
        return x - w
