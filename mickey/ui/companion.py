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
  * It is the Mickey pick, the same mark as the app icon (docs/BRAND.md). The pick keeps its look in every state; a
    small round badge ("!" for "needs your OK", a tick for "done") says what is going on, so colour is never the only
    signal. The sprites are built by assets/build/make_brand.py and shipped in ui/icons.

The geometry and the drawing are plain functions with no display, so they are unit tested; the Tk part is thin.
"""

from __future__ import annotations

import math
import os
import sys
from typing import Optional

from PIL import Image, ImageDraw

SIZE = 64              # the window, in pixels (the pick plus room for its shadow)
TIP = (27, 5)          # where the pick's point is inside the window: top, a little left of centre (it leans left). It rests on the target.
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
_SPRITES: dict = {}


def _sprite_name(mood: str) -> str:
    return {"happy": "done", "done": "done", "ask": "ask"}.get(mood, "busy")


def _fallback() -> Image.Image:
    """If the sprite file is missing (a broken install), a plain brown pick, so the companion still shows."""
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.polygon([(32, 4), (52, 46), (44, 58), (20, 58), (12, 46)], fill=(176, 122, 88, 255), outline=(60, 34, 30, 255))
    d.ellipse([24, 36, 40, 52], fill=(255, 206, 84, 255))
    return img


def render(colour: str = "", mood: str = "busy") -> Image.Image:
    """The companion as an RGBA image of SIZE x SIZE: the Mickey pick for `mood` ("busy", "ask" or "happy"/"done").
    `colour` is kept for callers of the old pixel-art companion and is ignored: the badge colours are in the sprite."""
    name = _sprite_name(mood)
    if name not in _SPRITES:
        try:
            from . import iconset
            p = iconset.DIR / f"cursor_{name}.png"
            im = Image.open(p).convert("RGBA")
            _SPRITES[name] = im if im.size == (SIZE, SIZE) else im.resize((SIZE, SIZE), Image.LANCZOS)
        except Exception:  # noqa: BLE001 -- never let a missing file stop the flight
            _SPRITES[name] = _fallback()
    return _SPRITES[name].copy()


def _hex(c: str, a: int = 255) -> tuple[int, int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), a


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
