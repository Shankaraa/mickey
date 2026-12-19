"""The companion: a small, friendly pointer that flies to where Mickey is about to act.

You should never be surprised by a click. Before each step the agent emits a `step` event with the target's rectangle
(`target_rect`) and only then acts, so the companion can fly there first: you see where Mickey is going a moment before
the click lands. It also shows a `guide` target ("where is Save?") and a `confirm` target (the risky control that
needs your OK), in the colour of that state.

Rules it keeps:
  * It never takes focus and never catches a click: on Windows it is a layered, click-through window; elsewhere it is
    a tiny override-redirect window that sits beside the target, not on it.
  * It is masked out of Mickey's own screenshots, like every other overlay surface (the overlay registers it).
  * `reduce_motion` makes it jump instead of fly. `MICKEY_COMPANION=0` turns it off.
  * It parks a little below-right of the target, so it points at the control without covering its label.
  * It is Mickey: the same pixel-art mouse and palette as the app's icons, shaped as a pointer. He keeps his colours in
    every state; a small badge ("!" for "needs your OK", a sparkle for "done") and his face say what is going on.

The geometry and the drawing are plain functions with no display, so they are unit tested; the Tk part is thin.
"""

from __future__ import annotations

import math
import os
import sys
from typing import Optional

from PIL import Image, ImageDraw

SIZE = 44              # the window, in pixels (art plus room for the shadow)
TIP = (2, 2)           # where the arrow's tip is inside the window (MARGIN, MARGIN)
PARK_OFFSET = 6        # how far below-right of the target's centre the tip rests

TRAVEL_MIN_MS, TRAVEL_MAX_MS = 140, 340


def enabled(cfg_ui=None) -> bool:
    """On unless MICKEY_COMPANION=0 or the UI config says `companion = false`."""
    if os.environ.get("MICKEY_COMPANION", "").strip().lower() in ("0", "false", "no", "off"):
        return False
    return bool(getattr(cfg_ui, "companion", True))


# ------------------------------------------------------------------------------------------------ geometry
def _rect4(rect) -> tuple[int, int, int, int]:
    if hasattr(rect, "left"):
        return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    left, top, right, bottom = (int(v) for v in list(rect)[:4])
    return left, top, right, bottom


def park_point(rect, screen: tuple[int, int, int, int], size: int = SIZE) -> tuple[int, int]:
    """Top-left corner for the companion window so its tip rests just below-right of the target's centre,
    kept fully on screen. `screen` is (left, top, right, bottom)."""
    left, top, right, bottom = _rect4(rect)
    cx, cy = (left + right) // 2, (top + bottom) // 2
    x, y = cx + PARK_OFFSET - TIP[0], cy + PARK_OFFSET - TIP[1]
    sl, st, sr, sb = screen
    return max(sl, min(x, sr - size)), max(st, min(y, sb - size))


def travel_ms(start: tuple[int, int], end: tuple[int, int], reduce_motion: bool = False) -> int:
    """How long the flight takes: quick for short hops, never long enough to slow a step down. 0 = jump."""
    if reduce_motion:
        return 0
    d = math.dist(start, end)
    if d < 4:
        return 0
    return int(max(TRAVEL_MIN_MS, min(TRAVEL_MAX_MS, 120 + 0.16 * d)))


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def flight_path(start: tuple[int, int], end: tuple[int, int], ms: int, frame_ms: int = 16) -> list[tuple[int, int]]:
    """Points to visit, one per frame, along a gentle arc that slows as it arrives. Always ends exactly at `end`.
    The arc bows to one side by 12% of the distance, which reads as "flying" rather than "sliding"."""
    if ms <= 0 or start == end:
        return [end]
    (x0, y0), (x1, y1) = start, end
    dx, dy = x1 - x0, y1 - y0
    d = math.hypot(dx, dy)
    # control point: the midpoint pushed sideways (perpendicular), always bowing upward on screen
    nx, ny = -dy / d, dx / d
    if ny > 0:
        nx, ny = -nx, -ny
    bow = 0.12 * d
    cx, cy = (x0 + x1) / 2 + nx * bow, (y0 + y1) / 2 + ny * bow
    n = max(2, round(ms / frame_ms))
    pts = []
    for i in range(1, n + 1):
        t = ease_out_cubic(i / n)
        u = 1 - t
        px = u * u * x0 + 2 * u * t * cx + t * t * x1
        py = u * u * y0 + 2 * u * t * cy + t * t * y1
        pts.append((round(px), round(py)))
    pts[-1] = end
    return pts


# ------------------------------------------------------------------------------------------------ drawing
# Mickey's own palette (docs/ICONS.md): cocoa fur, dark outline, cream belly, pink ears and blush, teal cable tail.
PALETTE = {
    "O": "#3c221e",   # outline
    "F": "#b07e60",   # fur
    "S": "#92624a",   # fur shade
    "C": "#f4e2ce",   # cream belly
    "P": "#fa8c96",   # pink: inner ear, nose
    "L": "#ffbec4",   # light pink: blush
    "W": "#ffffff",   # eye shine
    "E": "#28223a",   # eyes
    "T": "#3cd2be",   # teal cable
    "D": "#1e968c",   # teal shade (the plug)
}

# The pointer, drawn as Mickey: an arrow-shaped little mouse with a round ear on its back, a face, a cream belly and
# his teal cable tail. One character per pixel; "." is see-through. Drawn at PX screen pixels per art pixel, with no
# smoothing, so it matches the pixel-art icons. The face rows are filled in per mood by `_face`.
_ART = [
    "O...............",
    "OO..............",
    "OFO....OOO......",
    "OFFO..OPPPO.....",
    "OFFFO.OPPPO.....",
    "OFFFFOOPPO......",
    "OFFFFFFOO.......",
    "OFFFFFFFO.......",
    "OFFFFFFFFO......",
    "OFFFFFFFFFO.....",
    "OSFCCCFFFFFO....",
    "OSFCCCFFOOOOO...",
    "OSFFCFFFO.......",
    "OSSOOSFFFO......",
    "OSO..OSFFO......",
    "OO....OSFFO.....",
    "OTT...OSFFO.....",
    ".TT....OSSO.....",
    "..TDD...OO......",
    "...DD...........",
]
PX = 2                 # screen pixels per art pixel
MARGIN = 2             # room for the 1-pixel drop shadow


def _face(rows: list[str], mood: str) -> list[str]:
    g = [list(r) for r in rows]

    def put(x, y, c):
        g[y][x] = c
    if mood == "happy":                    # closed, smiling eyes: ^ ^
        for x in (2, 5):
            put(x, 7, "E"), put(x + 1, 6, "E")
    elif mood == "ask":                    # wide eyes, with shine
        for x in (2, 5):
            put(x, 6, "W"), put(x, 7, "E"), put(x + 1, 7, "E"), put(x + 1, 6, "E")
    else:                                  # busy: tall bean eyes, focused
        for x in (2, 5):
            put(x, 6, "E"), put(x, 7, "E")
    put(4, 8, "P")                         # nose
    put(1, 8, "L"), put(7, 8, "L")         # blush
    return ["".join(r) for r in g]


def art(mood: str = "busy") -> list[str]:
    """The pixel grid for a mood (for tests and previews)."""
    return _face(_ART, mood)


def _hex(c: str, a: int = 255) -> tuple[int, int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), a


def render(colour: str = "#7c9cff", mood: str = "busy") -> Image.Image:
    """The companion as an RGBA image of SIZE x SIZE: pixel-art Mickey as a pointer, with a hard 1-pixel shadow.
    Mickey keeps his own colours in every state; `colour` (the state's theme colour) only paints the small badge:
    "!" when he needs your OK (mood "ask") and a sparkle when he is done (mood "happy")."""
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    grid = art(mood)
    for y, row in enumerate(grid):                     # shadow first, one art pixel down-right
        for x, ch in enumerate(row):
            if ch != ".":
                x0, y0 = MARGIN + (x + 1) * PX, MARGIN + (y + 1) * PX
                d.rectangle([x0, y0, x0 + PX - 1, y0 + PX - 1], fill=(0, 0, 0, 70))
    for y, row in enumerate(grid):
        for x, ch in enumerate(row):
            if ch != ".":
                x0, y0 = MARGIN + x * PX, MARGIN + y * PX
                d.rectangle([x0, y0, x0 + PX - 1, y0 + PX - 1], fill=_hex(PALETTE[ch]))
    if mood in ("ask", "happy"):
        _badge(d, colour, mood)
    return img


# The badge sits top-right, clear of the art, so the target under the tip stays visible.
_BANG = ["OOOO", "OXXO", "OXXO", "OXXO", "OOOO", "OXXO", "OOOO"]
_SPARK = ["..O..", ".OXO.", "OXXXO", ".OXO.", "..O.."]


def _badge(d: ImageDraw.ImageDraw, colour: str, mood: str) -> None:
    shape = _BANG if mood == "ask" else _SPARK
    bx, by = SIZE - MARGIN - len(shape[0]) * PX - 2, MARGIN
    for y, row in enumerate(shape):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            fill = _hex(PALETTE["O"]) if ch == "O" else _hex(colour)
            x0, y0 = bx + x * PX, by + y * PX
            d.rectangle([x0, y0, x0 + PX - 1, y0 + PX - 1], fill=fill)


MOOD_FOR_STATE = {"acting": "busy", "step": "busy", "guide": "busy", "confirm": "ask", "asking": "ask",
                  "done": "happy"}
COLOUR_FOR_STATE = {"acting": "accent", "step": "accent", "guide": "accent", "confirm": "warn", "asking": "warn",
                    "done": "ok"}


# ------------------------------------------------------------------------------------------------ on screen
def _win_move(hwnd: int, x: int, y: int) -> None:
    """Windows: moves a layered window without redrawing it (SetWindowPos, no size, no activation)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               wintypes.UINT]
    u.SetWindowPos(hwnd, wintypes.HWND(-1), x, y, 0, 0, 0x0001 | 0x0010 | 0x0040)   # NOSIZE | NOACTIVATE | SHOWWINDOW


class Companion:
    """The on-screen part. Lives on the overlay's Tk thread; every method is called from there."""

    def __init__(self, root, theme, reduce_motion: bool = False, make_window=None, pointer=None):
        import tkinter as tk
        self.root = root
        self.t = theme
        self.reduce_motion = reduce_motion
        self.pointer = pointer          # () -> (x, y) of the real cursor, where the first flight starts
        self.win = make_window() if make_window else tk.Toplevel(root)
        self.pos: Optional[tuple[int, int]] = None
        self._key: Optional[tuple[str, str]] = None
        self._anim = None
        self._rest = None
        self._layered = sys.platform == "win32"
        self._photo = None
        self.canvas = None
        if not self._layered:
            # No per-pixel alpha in Tk here: show the art on a small chip in the theme's background colour.
            self.win.configure(bg=theme.bg)
            self.canvas = tk.Canvas(self.win, width=SIZE, height=SIZE, bg=theme.bg, highlightthickness=0)
            self.canvas.pack()
            try:
                self.win.attributes("-alpha", 0.95)
            except Exception:  # noqa: BLE001
                pass
        self.win.withdraw()

    @property
    def visible(self) -> bool:
        try:
            return bool(self.win.winfo_viewable()) or (self._layered and self.pos is not None)
        except Exception:  # noqa: BLE001
            return False

    def _screen(self) -> tuple[int, int, int, int]:
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _hwnd(self) -> int:
        self.win.update_idletasks()
        return int(self.win.wm_frame(), 16)

    def _paint(self, state: str, x: int, y: int) -> None:
        colour = getattr(self.t, COLOUR_FOR_STATE.get(state, "accent"))
        mood = MOOD_FOR_STATE.get(state, "busy")
        key = (colour, mood)
        if self._layered:
            if key != self._key or not self.win.winfo_viewable():
                from . import glass
                self.win.deiconify()
                glass.show_layered(self._hwnd(), render(colour, mood), x, y)
            else:
                _win_move(self._hwnd(), x, y)
        else:
            if key != self._key:
                from PIL import ImageTk
                bg = Image.new("RGBA", (SIZE, SIZE), _hex(self.t.bg))
                self._photo = ImageTk.PhotoImage(Image.alpha_composite(bg, render(colour, mood)))
                self.canvas.delete("all")
                self.canvas.create_image(0, 0, image=self._photo, anchor="nw")
            self.win.geometry(f"{SIZE}x{SIZE}+{x}+{y}")
            if not self.win.winfo_viewable():
                self.win.deiconify()
            self.win.lift()
        self._key = key
        self.pos = (x, y)

    def fly_to(self, rect, state: str = "acting", linger_ms: int = 0) -> int:
        """Flies to `rect` (Rect or [l, t, r, b]) and returns the flight time in ms. `linger_ms` > 0 hides it again
        that long after it lands (for `guide`, which points and leaves)."""
        if self._anim:
            self.root.after_cancel(self._anim)
            self._anim = None
        if self._rest:
            self.root.after_cancel(self._rest)
            self._rest = None
        end = park_point(rect, self._screen())
        start = self.pos
        if start is None or not self.visible:
            try:
                px, py = self.pointer() if self.pointer else self.root.winfo_pointerxy()
                start = (px + 14, py + 18)
            except Exception:  # noqa: BLE001
                start = end
        ms = travel_ms(start, end, self.reduce_motion)
        path = flight_path(start, end, ms)

        def frame(i=0):
            self._anim = None
            x, y = path[i]
            self._paint(state, x, y)
            if i + 1 < len(path):
                self._anim = self.root.after(16, lambda: frame(i + 1))
            elif linger_ms > 0:
                self._rest = self.root.after(linger_ms, self.hide)
        frame()
        return ms

    def mood(self, state: str) -> None:
        """Changes the face and colour where it is (e.g. "done" when the task finishes), then rests."""
        if self.pos is not None and self.visible:
            self._paint(state, *self.pos)

    def hide(self, after_ms: int = 0) -> None:
        if self._anim:
            self.root.after_cancel(self._anim)
            self._anim = None
        if self._rest:
            self.root.after_cancel(self._rest)
            self._rest = None
        if after_ms > 0:
            self._rest = self.root.after(after_ms, self.hide)
            return
        try:
            self.win.withdraw()
        except Exception:  # noqa: BLE001
            pass
        self.pos = None
        self._key = None
