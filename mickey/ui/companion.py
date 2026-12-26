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
  * It is the Mickey pick, the same mark as the app icon (docs/BRAND.md). Everything it says happens inside its gold disc: the M
    at rest, bars that follow your voice while it listens, a ring that turns while it thinks, "!" when it needs you, a tick when it is
    done (mickey/ui/pickface.py), so colour is never the only signal.

The geometry and the drawing are plain functions with no display, so they are unit tested; the Tk part is thin.
"""

from __future__ import annotations

import math
import os
import sys
import time
from typing import Optional

from PIL import Image, ImageDraw

SIZE = 64              # the window, in pixels (the pick plus room for its shadow)
TIP = (29, 6)          # where the glass pick's top is inside the window, as on the website's cursor. It rests on the target.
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
# The pointer is the pick; everything it says happens inside its gold disc (mickey/ui/pickface.py, docs/BRAND.md): the M at rest,
# bars that follow your voice while it listens, a ring that turns while it thinks, a tick, a cross, an exclamation mark.
_STATIC: dict = {}
FACE_SCALE = 0.9                                         # a margin round the pick, for its shadow
ANIMATED = ("listening", "thinking")
FACE_FOR_STATE = {"acting": "idle", "step": "idle", "guide": "idle", "idle": "idle", "confirm": "asking", "asking": "asking",
                  "done": "done", "error": "error", "stopped": "stopped", "listening": "listening", "thinking": "thinking", "fast": "fast"}


def _fallback() -> Image.Image:
    """If the face files are missing (a broken install), a plain brown pick, so the companion still shows."""
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    d.polygon([(32, 4), (52, 46), (44, 58), (20, 58), (12, 46)], fill=(176, 122, 88, 255), outline=(60, 34, 30, 255))
    d.ellipse([22, 34, 42, 54], fill=(255, 206, 84, 255))
    return img


def face_image(face: str = "idle", t: float = 0.0, level: float = 0.5) -> Image.Image:
    """The pointer showing `face` ("idle", "listening", "thinking", "asking", "done", "error", ...), SIZE x SIZE RGBA.
    `t` (seconds) and `level` (0..1) move the bars and turn the ring; the still faces are cached."""
    try:
        from . import pickface
        if not pickface.available():
            return _fallback()
        if face in ANIMATED:
            return pickface.render(face, SIZE, t=t, level=level, scale=FACE_SCALE, shadow=True)
        if face not in _STATIC:
            _STATIC[face] = pickface.render(face, SIZE, scale=FACE_SCALE, shadow=True)
        return _STATIC[face].copy()
    except Exception:  # noqa: BLE001 -- never let a drawing problem stop the flight
        return _fallback()


def render(colour: str = "", mood: str = "busy") -> Image.Image:
    """The companion for a mood ("busy", "ask", "happy"/"done"), SIZE x SIZE RGBA. `colour` is kept so existing callers still work."""
    return face_image({"busy": "idle", "ask": "asking", "happy": "done", "done": "done"}.get(mood, "idle"))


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
        self._key: Optional[str] = None
        self._anim = None
        self._rest = None
        self.face = "idle"
        self.level = 0.0
        self._t0 = time.monotonic()
        self._tick_job = None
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

    def _paint(self, face: str, x: int, y: int) -> None:
        self.face = face
        animated = face in ANIMATED
        t = 0.3 if self.reduce_motion else time.monotonic() - self._t0
        img = face_image(face, t, self.level) if (animated or face != self._key) else None
        if self._layered:
            if img is not None or not self.win.winfo_viewable():
                from . import glass
                self.win.deiconify()
                glass.show_layered(self._hwnd(), img or face_image(face), x, y)
            else:
                _win_move(self._hwnd(), x, y)
        else:
            if img is not None:
                from PIL import ImageTk
                bg = Image.new("RGBA", (SIZE, SIZE), _hex(self.t.bg))
                self._photo = ImageTk.PhotoImage(Image.alpha_composite(bg, img))
                self.canvas.delete("all")
                self.canvas.create_image(0, 0, image=self._photo, anchor="nw")
            self.win.geometry(f"{SIZE}x{SIZE}+{x}+{y}")
            if not self.win.winfo_viewable():
                self.win.deiconify()
            self.win.lift()
        self._key = None if animated else face
        self.pos = (x, y)

    # ------------------------------------------------------------------------------------------ listening and thinking
    def show_face(self, face: str) -> None:
        """Shows `face` where the pointer is (or where the companion already is): the listening bars, the thinking ring."""
        face = FACE_FOR_STATE.get(face, face)
        self._cancel_flight()
        if self.pos is None or not self.visible:
            try:
                px, py = self.pointer() if self.pointer else self.root.winfo_pointerxy()
            except Exception:  # noqa: BLE001
                px, py = self.root.winfo_screenwidth() // 2, self.root.winfo_screenheight() // 2
            sl, st, sr, sb = self._screen()
            x = max(sl, min(px - TIP[0] + 18, sr - SIZE))
            y = max(st, min(py - TIP[1] + 22, sb - SIZE))
        else:
            x, y = self.pos
        self._paint(face, x, y)
        self._schedule_tick()

    def follow(self, px: int, py: int) -> None:
        """Moves the shown pick with the mouse arrow (it rests just below-right of it, as show_face places it)."""
        if self.pos is None or not self.visible:
            return
        sl, st, sr, sb = self._screen()
        x = max(sl, min(px - TIP[0] + 18, sr - SIZE))
        y = max(st, min(py - TIP[1] + 22, sb - SIZE))
        if (x, y) == self.pos:
            return
        self.pos = (x, y)
        if self._layered:
            _win_move(self._hwnd(), x, y)
        else:
            self.win.geometry(f"{SIZE}x{SIZE}+{x}+{y}")

    def set_level(self, level: float) -> None:
        """The voice level (0..1), from the microphone, for the listening bars."""
        self.level = max(0.0, min(1.0, float(level)))
        if self.face == "listening" and self.reduce_motion and self.pos is not None and self.visible:
            self._paint("listening", *self.pos)          # no tick loop with reduced motion: repaint when the level changes

    def _schedule_tick(self) -> None:
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job); self._tick_job = None
        if self.face in ANIMATED and not self.reduce_motion:
            self._tick_job = self.root.after(66, self._tick)

    def _tick(self) -> None:
        self._tick_job = None
        if self.face in ANIMATED and self.pos is not None and self.visible:
            self._paint(self.face, *self.pos)
            self._schedule_tick()

    def _cancel_flight(self) -> None:
        if self._anim:
            self.root.after_cancel(self._anim); self._anim = None
        if self._rest:
            self.root.after_cancel(self._rest); self._rest = None

    def fly_to(self, rect, state: str = "acting", linger_ms: int = 0) -> int:
        """Flies to `rect` (Rect or [l, t, r, b]) and returns the flight time in ms. `linger_ms` > 0 hides it again
        that long after it lands (for `guide`, which points and leaves)."""
        self._cancel_flight()
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job); self._tick_job = None
        face = FACE_FOR_STATE.get(state, "idle")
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
            self._paint(face, x, y)
            if i + 1 < len(path):
                self._anim = self.root.after(16, lambda: frame(i + 1))
            elif linger_ms > 0:
                self._rest = self.root.after(linger_ms, self.hide)
        frame()
        return ms

    def mood(self, state: str) -> None:
        """Changes the face and colour where it is (e.g. "done" when the task finishes), then rests."""
        if self.pos is not None and self.visible:
            if self._tick_job is not None:
                self.root.after_cancel(self._tick_job); self._tick_job = None
            self._paint(FACE_FOR_STATE.get(state, "idle"), *self.pos)

    def hide(self, after_ms: int = 0) -> None:
        self._cancel_flight()
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job); self._tick_job = None
        if after_ms > 0:
            self._rest = self.root.after(after_ms, self.hide)
            return
        try:
            self.win.withdraw()
        except Exception:  # noqa: BLE001
            pass
        self.pos = None
        self._key = None
        self.face = "idle"
