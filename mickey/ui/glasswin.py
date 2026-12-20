"""A Tk window whose whole background is frosted glass (glassui.panel), with helpers to draw on it: text, buttons, icons,
an animated edge glow, and a short rise when it appears.

Everything on a surface is drawn on one Canvas, so nothing paints an opaque box over the glass. The one exception is an
Entry (Tk has no see-through text field); it sits on a field drawn into the glass (glassui.field) and takes that field's
colour, so the seam never shows.
"""
from __future__ import annotations

import sys
from typing import Callable, Optional

import tkinter as tk

from PIL import ImageTk

from . import glassui

S = glassui.SHADOW


class GlassWindow:
    def __init__(self, win, theme: str, icon_font: Optional[str] = None):
        self.win = win
        self.theme = theme
        self.lk = glassui.look(theme)
        self.icon_font = icon_font
        self.c = tk.Canvas(win, highlightthickness=0, bd=0, bg=glassui._hex(self.lk.fallback_bottom))
        self.c.pack(fill="both", expand=True)
        self.img = None
        self._photo = None
        self._back = None
        self._keep: list = []          # PhotoImages on the canvas (Tk drops an image nobody holds)
        self._glow = None
        self._glow_after = None
        self._glow_phase = 0.0
        self.geo = (0, 0, 0, 0)
        self.size = (0, 0)
        self.radius = glassui.RADIUS
        self._n = 0

    # ------------------------------------------------------------------------------------------------------------ glass
    def paint(self, x: int, y: int, w: int, h: int, tint: Optional[tuple] = None, radius: int = glassui.RADIUS,
              decorate: Optional[Callable] = None):
        """Makes the window a w x h glass panel with its top-left corner at (x, y) on the screen (plus the shadow margin
        round it). `decorate(img)` may draw fields and circles into the glass before it is shown. Returns the image."""
        self.glow_stop()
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
        img = glassui.panel(w, h, self.theme, back, radius=radius, tint=tint)
        if decorate is not None:
            decorate(img)
        self.img = img
        self._photo = ImageTk.PhotoImage(self.img, master=self.win)
        self.c.delete("glass")
        self.c.create_image(0, 0, anchor="nw", image=self._photo, tags="glass")
        self.c.tag_lower("glass")
        self.c.configure(width=W, height=H)
        self.win.geometry(f"{W}x{H}+{X}+{Y}")
        self.geo, self.size, self.radius = (X, Y, W, H), (w, h), radius
        return self.img

    def colour_at(self, x0, y0, x1, y1) -> str:
        """The glass colour under a region given in canvas coordinates."""
        if self.img is None:
            return glassui._hex(self.lk.fallback_bottom)
        return glassui.colour_at(self.img, (int(x0), int(y0), int(x1), int(y1)))

    # ------------------------------------------------------------------------------------------------------------ motion
    def rise(self, reduce_motion: bool = False, dy: int = 10, ms: int = 180):
        """Slides up into place as it fades in (the fade is the overlay's); ease-out, no bounce."""
        if reduce_motion:
            return
        X, Y, W, H = self.geo
        steps = max(1, ms // 16)

        def step(i=0):
            t = i / steps
            e = 1 - (1 - t) ** 3
            try:
                self.win.geometry(f"{W}x{H}+{X}+{int(Y + dy * (1 - e))}")
            except Exception:  # noqa: BLE001
                return
            if i < steps:
                self.win.after(16, lambda: step(i + 1))
        step()

    def glow_start(self, reduce_motion: bool = False):
        """The light running round the edge (listening, writing down what was heard)."""
        if self.img is None:
            return
        try:
            self._glow = glassui.Glow(self.img, self.size[0], self.size[1], self.theme, self.radius)
        except Exception:  # noqa: BLE001 -- no numpy, or anything else: no glow, nothing breaks
            self._glow = None
            return
        if reduce_motion:
            self._photo.paste(self._glow.frame(0.1))
            return
        self._glow_tick()

    def _glow_tick(self):
        if self._glow is None:
            return
        self._glow_phase = (self._glow_phase + 0.018) % 1.0
        try:
            self._photo.paste(self._glow.frame(self._glow_phase))
        except Exception:  # noqa: BLE001
            self._glow = None
            return
        self._glow_after = self.win.after(40, self._glow_tick)

    def glow_stop(self):
        if self._glow_after:
            try:
                self.win.after_cancel(self._glow_after)
            except Exception:  # noqa: BLE001
                pass
            self._glow_after = None
        if self._glow is not None and self.img is not None and self._photo is not None:
            try:
                self._photo.paste(self.img)
            except Exception:  # noqa: BLE001
                pass
        self._glow = None

    # ------------------------------------------------------------------------------------------------------------ drawing
    def clear(self):
        self.c.delete("ui")
        self._keep = []

    def _tag(self) -> str:
        self._n += 1
        return f"w{self._n}"

    def text(self, x, y, s, font, fill, width: int = 0, anchor: str = "nw", tags=()):
        return self.c.create_text(x, y, text=s, font=font, fill=fill, anchor=anchor, width=width or 0, tags=("ui",) + tuple(tags))

    def bottom(self, item) -> int:
        b = self.c.bbox(item)
        return b[3] if b else 0

    def right(self, item) -> int:
        b = self.c.bbox(item)
        return b[2] if b else 0

    def image(self, x, y, img, anchor: str = "nw", tags=()):
        if img is None:
            return None
        ph = img if isinstance(img, (tk.PhotoImage, ImageTk.PhotoImage)) else ImageTk.PhotoImage(img, master=self.win)
        self._keep.append(ph)
        return self.c.create_image(x, y, image=ph, anchor=anchor, tags=("ui",) + tuple(tags))

    def _clickable(self, tag, command, hover_item=None, hover_fill=None, rest_fill=None):
        self.c.tag_bind(tag, "<Button-1>", lambda e: command())

        def enter(e):
            self.c.configure(cursor="hand2")
            if hover_item is not None:
                self.c.itemconfigure(hover_item, fill=hover_fill)

        def leave(e):
            self.c.configure(cursor="")
            if hover_item is not None:
                self.c.itemconfigure(hover_item, fill=rest_fill)
        self.c.tag_bind(tag, "<Enter>", enter)
        self.c.tag_bind(tag, "<Leave>", leave)

    def button(self, x, y, w, h, label: str, font, command: Callable, primary: bool = False, danger: bool = False):
        """A filled (primary) or quiet rounded button whose right edge is at x; returns its left edge."""
        tag = self._tag()
        img = glassui.pill_button(w, h, self.theme, primary, danger)
        self.image(x - w, y, img, tags=(tag,))
        fg = "#ffffff" if primary else self.lk.text
        self.text(x - w / 2, y + h / 2, label, font, fg, anchor="center", tags=(tag,))
        self._clickable(tag, command)
        return x - w

    def text_button(self, x, y, h, label: str, font, command: Callable, pad: int = 14):
        """A text-only button (Google's "Cancel"): accent text, no fill; right edge at x; returns its left edge."""
        tag = self._tag()
        t = self.text(x - pad, y + h / 2, label, font, self.lk.accent, anchor="e", tags=(tag,))
        b = self.c.bbox(t)
        hit = self.c.create_rectangle(b[0] - pad, y, x, y + h, outline="", fill="", tags=("ui", tag))
        self.c.tag_lower(hit, t)
        self._clickable(tag, command, t, glassui.mix(self.lk.accent, self.lk.text, 0.35), self.lk.accent)
        return b[0] - pad

    def icon_button(self, cx, cy, d, name: str, size: int, command: Callable, primary: bool = False, fg: Optional[str] = None):
        """A round icon button centred on (cx, cy)."""
        tag = self._tag()
        self.image(cx - d / 2, cy - d / 2, glassui.pill_button(d, d, self.theme, primary), tags=(tag,))
        glyph = glassui.icon(name, bool(self.icon_font))
        font = (self.icon_font, size) if self.icon_font else ("TkDefaultFont", size)
        item = self.text(cx, cy, glyph, font, fg or ("#ffffff" if primary else self.lk.text), anchor="center", tags=(tag,))
        self._clickable(tag, command)
        return item

    def glyph(self, cx, cy, name: str, size: int, fill: str, tags=()):
        glyph = glassui.icon(name, bool(self.icon_font))
        font = (self.icon_font, size) if self.icon_font else ("TkDefaultFont", size)
        return self.text(cx, cy, glyph, font, fill, anchor="center", tags=tags)
