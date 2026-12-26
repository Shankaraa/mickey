"""The Mickey bar introduces itself, the first time you press Launch: "Hi! I'm the Mickey bar", then one line for each of its
buttons with a ring round the one it is talking about. After it, the Mickey pick has its own entrance (intro.py).

The words sit on the same solid panel as the bar, so nothing behind them shows through. It moves on by itself; a click on the
words goes to the next, Skip or Esc ends it. `STEPS` is all it says, so it can be read and tested
without a display.
"""
from __future__ import annotations

import math
import time
from typing import Callable, Optional

from ..core.log import get_logger

log = get_logger("ui.bartour")

# (which button, what the bar says, the smaller line under it)
STEPS = (
    ("", "Hi! I'm the Mickey bar.", "Think of me as your remote control."),
    ("mic", "This is my ear.", "Tap it and talk. Pull it up and I keep listening."),
    ("curtain", "This arrow opens our chat.", "Everything we said, whenever you want it."),
    ("lock", "This lends me your mouse.", "Press Esc and it is yours again."),
    ("send", "Rather type? Write in me and press this.", "While I work, it is the Stop button."),
    ("", "That's me!", "Now meet the one who does the work."),
)


def seconds(step: tuple) -> float:
    """Long enough to read it without hurrying."""
    return 1.3 + 0.26 * len((step[1] + " " + step[2]).split())


class BarTour:
    def __init__(self, root, bar_box: tuple, spots: dict, on_end: Optional[Callable[[bool], None]] = None,
                 dark: Optional[bool] = None, still: bool = False):
        """`bar_box`: the bar on the screen (x, y, w, h). `spots`: button name -> (x, y, its size) on the screen.
        `on_end(finished)`: False when it was skipped."""
        from PIL import Image

        from . import brandtype, glassui, layered
        from .welcome import DARK, LIGHT, system_is_dark
        self.Image, self.bt, self.gu = Image, brandtype, glassui
        self.dark = system_is_dark() if dark is None else dark
        self.c = DARK if self.dark else LIGHT
        self.ink = "#ffffff" if self.dark else "#1f1f1f"
        self.sub = "#c8ccd2" if self.dark else self.c["sub"]
        self.on_end, self.still, self.ended, self.i = on_end, still, False, 0
        s = self.s = max(1.0, root.winfo_fpixels("1i") / 96.0)
        bx, by, bw, bh = bar_box
        self.W = max(int(620 * s), bw + int(40 * s))
        self.above = int(180 * s)                          # room for the words over the bar
        self.H = self.above + bh + int(6 * s)
        self.x = max(0, min(root.winfo_screenwidth() - self.W, bx + bw // 2 - self.W // 2))
        self.y = max(0, by - self.above)
        self.spots = {k: (x - self.x, y - self.y, d) for k, (x, y, d) in spots.items()}
        self.skip_box = None
        if layered.available():
            self.surface = layered.Layered(root, self.x, self.y, self.W, self.H)
            self.win, self.canvas = self.surface.win, None
        else:                                              # no see-through windows here: the words on the page colour, above the bar
            import tkinter as tk
            self.surface = None
            self.win = tk.Toplevel(root)
            self.win.overrideredirect(True)
            self.win.attributes("-topmost", True)
            self.win.geometry(f"{self.W}x{self.above}+{self.x}+{self.y}")
            self.canvas = tk.Canvas(self.win, width=self.W, height=self.above, bg=self.c["page"], highlightthickness=0)
            self.canvas.pack()
        self.win.bind("<Button-1>", self._click)
        self.win.bind("<Escape>", lambda _e: self.end(False))
        self._words: dict = {}
        self._cards: dict = {}
        self._skip = brandtype.text("Skip", int(13 * s), self.sub)

    # ------------------------------------------------------------------------------------------------ one picture
    def _lines(self, i: int):
        if i not in self._words:
            _spot, big, small = STEPS[i]
            self._words[i] = (self.bt.text(big, int(24 * self.s), self.ink, "SemiBold"),
                              self.bt.text(small, int(16 * self.s), self.sub))
        return self._words[i]

    def _card(self, w: int, h: int):
        """The bar's own panel colour and hairline, with see-through corners."""
        from PIL import ImageDraw
        if (w, h) not in self._cards:
            k, r = 3, int(20 * self.s)
            fill = self.gu.SOLID["dark" if self.dark else "light"] + (255,)
            rim = (255, 255, 255, 60) if self.dark else (16, 24, 40, 60)
            im = self.Image.new("RGBA", (w * k, h * k), fill[:3] + (0,))
            ImageDraw.Draw(im).rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=r * k, fill=fill)
            edge = self.Image.new("RGBA", im.size, (0, 0, 0, 0))
            ImageDraw.Draw(edge).rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=r * k, outline=rim, width=k)
            self._cards[(w, h)] = self.Image.alpha_composite(im, edge).resize((w, h), self.Image.LANCZOS)
        return self._cards[(w, h)]

    def frame(self, i: int, t: float):
        """Step `i`, `t` seconds in, as one see-through image."""
        from PIL import ImageDraw
        Image, s = self.Image, self.s
        a = 1.0 if self.still else min(1.0, t / 0.28)
        a = 1 - (1 - a) ** 3
        words = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        big, small = self._lines(i)
        spot = self.spots.get(STEPS[i][0])
        rise = int((1 - a) * 12 * s)
        pad, m, skip = int(22 * s), self.gu.SHADOW, self._skip
        w = min(self.W - 2 * m, max(big.width, small.width) + 2 * pad + skip.width + int(14 * s))
        h = big.height + small.height + int(26 * s)
        left, top0 = (self.W - w) // 2, self.above - int(26 * s) - h + rise
        words.alpha_composite(self._card(w, h), (left, max(0, top0)))
        y = top0 + int(12 * s)
        for im in (big, small):
            words.alpha_composite(im, (left + pad, y))
            y += im.height
        sx = left + w - skip.width - int(16 * s)
        words.alpha_composite(skip, (sx, top0 + int(12 * s)))
        self.skip_box = (sx, top0 + int(12 * s), sx + skip.width, top0 + int(12 * s) + skip.height)
        if spot is not None:                               # a ring that breathes round the button, and a short stem up to the words
            k = 3
            x, yy, d = spot
            beat = 0.0 if self.still else 0.5 - 0.5 * math.cos(t * 2 * math.pi / 1.1)
            r = (d / 2 + (2 + 4 * beat) * s) * (1.5 - 0.5 * a)
            box = (int(x - r - 6 * s), int(yy - r - 6 * s), int(x + r + 6 * s), int(yy + r + 6 * s))
            ring = Image.new("RGBA", ((box[2] - box[0]) * k, (box[3] - box[1]) * k), (0, 0, 0, 0))
            cx, cy = (x - box[0]) * k, (yy - box[1]) * k
            ImageDraw.Draw(ring).ellipse((cx - r * k, cy - r * k, cx + r * k, cy + r * k), outline=(59, 130, 246, 255), width=max(3, int(2.6 * s * k)))
            ring = ring.resize((box[2] - box[0], box[3] - box[1]), Image.LANCZOS)
            words.paste(ring, box[:2], ring)
            top, end = top0 + h, int(yy - r - 3 * s)
            if end - top > 4 * s:
                ImageDraw.Draw(words).line((x, top, x, end), fill=(59, 130, 246, 230), width=max(2, int(2 * s)))
        if a < 1:
            words.putalpha(words.getchannel("A").point(lambda v: int(v * a)))
        return words

    def _present(self, img) -> None:
        if self.surface is not None:
            self.surface.show(img)
            return
        from PIL import ImageTk
        bg = self.Image.new("RGBA", img.size, self.c["page"])
        bg.alpha_composite(img)
        self._photo = ImageTk.PhotoImage(bg)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")

    # ------------------------------------------------------------------------------------------------ playing
    def start(self) -> None:
        self.t0 = time.monotonic()
        self._tick()

    def _tick(self) -> None:
        if self.ended:
            return
        t = time.monotonic() - self.t0
        if t >= seconds(STEPS[self.i]):
            self.next()
            return
        try:
            self._present(self.frame(self.i, t))
            self.win.after(200 if self.still else 33, self._tick)
        except Exception as e:  # noqa: BLE001 -- an introduction must never keep Mickey from starting
            log.warning("the bar's introduction stopped: %s", e)
            self.end(True)

    def next(self) -> None:
        self.i += 1
        self.t0 = time.monotonic()
        if self.i >= len(STEPS):
            self.end(True)
        else:
            self._tick_soon()

    def _tick_soon(self) -> None:
        self.win.after(1, self._tick)

    def _click(self, e) -> None:
        b = self.skip_box
        if b and b[0] - 8 <= e.x <= b[2] + 8 and b[1] - 8 <= e.y <= b[3] + 8:
            self.end(False)
        else:
            self.t0 = -1e9                                 # the next tick moves on

    def summoned(self) -> None:
        """You called Mickey in the middle of it: you know enough."""
        self.end(False)

    def end(self, finished: bool = True) -> None:
        if self.ended:
            return
        self.ended = True
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
        if self.on_end:
            self.on_end(finished)
