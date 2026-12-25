"""Hand gestures for the third eye: the same camera, a second MediaPipe model, nothing saved.

    open palm held still for half a second   -> stop (the same as the Stop button)
    a hand swiped up or down                 -> scroll up or down where the pointer is
    pinch (thumb and index finger together)  -> click the control you are looking at (the gaze snaps to the nearest one)

Everything here is plain geometry on 21 hand points, so it is tested without a camera. A gesture must be held or clearly
made (no single frame counts), and the app sends every click through the same safety gate as the rest of Mickey.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Callable, Optional

from .core.log import data_dir
from .eye import EyeUnavailable, ensure_file

HAND_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
HAND_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"

PALM_HOLD_S = 0.5            # the open palm must stay still this long to mean stop
PALM_STILL = 0.05            # ...moving less than this fraction of the picture
SWIPE_RISE = 0.20            # a swipe covers this fraction of the picture height...
SWIPE_WITHIN_S = 0.45        # ...within this long
SWIPE_COOLDOWN_S = 0.8
PINCH_CLOSE, PINCH_OPEN = 0.30, 0.45      # thumb-index gap as a share of the hand's size (closing / opening again)
CLICK_COOLDOWN_S = 0.8
LOST_S = 0.35                # no hand for this long: forget what was happening


def model_path():
    d = data_dir() / "eye"
    d.mkdir(parents=True, exist_ok=True)
    return d / "hand_landmarker.task"


def ensure_model(download: Optional[Callable] = None):
    return ensure_file(model_path(), HAND_URL, HAND_SHA256, "hand", download)


def _d(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


class GestureEngine:
    """feed(points, t) with the 21 hand points (or None for no hand) -> a list of events: stop, click, scroll_up, scroll_down."""

    def __init__(self):
        self._palm_since: Optional[float] = None
        self._palm_anchor = None
        self._stopped = False
        self._pinched = False
        self._open_seen = False
        self._last_click = -9.0
        self._last_swipe = -9.0
        self._trail: deque = deque()
        self._seen = 0.0

    @staticmethod
    def poses(p) -> dict:
        size = max(1e-6, _d(p[0], p[9]))
        ext = [_d(p[t], p[0]) > 1.15 * _d(p[b], p[0]) for t, b in ((8, 6), (12, 10), (16, 14), (20, 18))]
        thumb_out = _d(p[4], p[5]) > 0.6 * size
        return {"size": size, "ext": ext, "palm": all(ext) and thumb_out,
                "gap": _d(p[4], p[8]) / size,
                "centre": (sum(p[i].x for i in (0, 5, 9, 13, 17)) / 5, sum(p[i].y for i in (0, 5, 9, 13, 17)) / 5)}

    def feed(self, p, t: float) -> list[str]:
        out: list[str] = []
        if p is None or len(p) < 21:
            if t - self._seen > LOST_S:
                self._palm_since, self._stopped, self._trail = None, False, deque()
                self._pinched, self._open_seen = False, False
            return out
        self._seen = t
        s = self.poses(p)
        cx, cy = s["centre"]
        # -- stop: an open palm that stays put
        if s["palm"]:
            if self._palm_since is None or math.hypot(cx - self._palm_anchor[0], cy - self._palm_anchor[1]) > PALM_STILL:
                self._palm_since, self._palm_anchor, self._stopped = t, (cx, cy), False
            elif not self._stopped and t - self._palm_since >= PALM_HOLD_S:
                self._stopped = True
                out.append("stop")
        else:
            self._palm_since, self._stopped = None, False
        # -- pinch: closing the thumb and index finger is one click
        if self._pinched:
            if s["gap"] > PINCH_OPEN:
                self._pinched = False
        elif s["gap"] < PINCH_CLOSE and self._open_seen and t - self._last_click > CLICK_COOLDOWN_S:
            self._pinched, self._last_click = True, t
            out.append("click")
        if s["gap"] >= PINCH_OPEN:
            self._open_seen = True                           # an open hand has been seen: a pinch now is a deliberate one
        elif self._pinched:
            self._open_seen = False                          # must open again before the next click
        # -- swipe: a flat hand (index and middle finger out) that travels up or down quickly
        self._trail.append((t, cx, cy))
        while self._trail and t - self._trail[0][0] > SWIPE_WITHIN_S:
            self._trail.popleft()
        if len(self._trail) >= 4 and t - self._last_swipe > SWIPE_COOLDOWN_S and s["ext"][0] and s["ext"][1] and not self._pinched:
            t0, x0, y0 = self._trail[0]
            dy, dx = cy - y0, cx - x0
            if abs(dy) >= SWIPE_RISE and abs(dy) > 2 * abs(dx):
                self._last_swipe = t
                self._trail.clear()
                self._palm_since = None                      # a swipe is not a stop
                out.append("scroll_up" if dy < 0 else "scroll_down")
        return out


# ---------------------------------------------------------------------------------------------------------------- snapping
CLICKABLE = {"Button", "Hyperlink", "Link", "MenuItem", "TabItem", "CheckBox", "RadioButton", "ListItem", "TreeItem",
             "SplitButton", "ComboBox", "Edit", "Document", "Text"}


def snap(elements, gaze, radius: int = 260):
    """The control nearest to where the person looks. The eye tracker is only good to about 250 px, so the click goes to a
    named control from the window's own list (never to the raw gaze point), and to none at all when nothing is near."""
    gx, gy = gaze
    best, best_d = None, 1e9
    for el in elements:
        if not getattr(el, "enabled", True) or not (el.name or "").strip():
            continue
        if not (el.interactive or el.role in CLICKABLE):
            continue
        if el.rect.width * el.rect.height > 600 * 400:       # a whole pane or document is not a control
            continue
        cx, cy = el.center
        inside = el.rect.contains(gx, gy)
        d = 0.0 if inside else math.hypot(cx - gx, cy - gy)
        if d < best_d and d <= radius:
            best, best_d = el, d
    return best
