"""Pixel change tracking for incremental perception (phase L2).

Re-reading a whole window after every action is the biggest cost left in a step: the detector and, much more, OCR
run over pixels that did not change. This module answers "which parts of the window changed?" with an exact pixel
comparison, so the observer re-reads only those parts and keeps everything else from the previous observation.

Exact means exact. A tile counts as changed if any pixel in it differs, so nothing that moved can be missed; the
only risk is doing more work than needed (a blinking caret re-reads one small tile, not the window). Everything
here is plain Pillow + numpy (+ scipy when present for grouping tiles).
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PIL import ImageChops

try:  # optional: groups neighbouring changed tiles into separate regions
    from scipy import ndimage as _ndi  # type: ignore
except Exception:  # noqa: BLE001
    _ndi = None

TILE = 32
Box = tuple[int, int, int, int]      # left, top, right, bottom in image pixels


def _rgb(img):
    return img if img.mode == "RGB" else img.convert("RGB")


def comparable(a, b) -> bool:
    return a is not None and b is not None and a.size == b.size


def same(a, b) -> bool:
    """True only when both images exist, have the same size, and every pixel is identical."""
    if not comparable(a, b):
        return False
    return ImageChops.difference(_rgb(a), _rgb(b)).getbbox() is None


def dirty_boxes(a, b, tile: int = TILE, grow: int = 1) -> Optional[list[Box]]:
    """The regions where `a` and `b` differ, as boxes in image pixels.

    []    nothing changed
    None  not comparable (a missing image or a different size): treat the whole window as changed
    Changed tiles are grown by `grow` tiles and neighbouring ones are merged into one box each."""
    if not comparable(a, b):
        return None
    diff = ImageChops.difference(_rgb(a), _rgb(b))
    if diff.getbbox() is None:
        return []
    g = np.asarray(diff).max(axis=2)   # any channel: a greyscale conversion would round a 1-level change to nothing
    h, w = g.shape
    th, tw = -(-h // tile), -(-w // tile)
    pad = np.zeros((th * tile, tw * tile), dtype=bool)
    pad[:h, :w] = g > 0
    tiles = pad.reshape(th, tile, tw, tile).any(axis=(1, 3))
    if _ndi is not None:
        tiles = _ndi.binary_dilation(tiles, iterations=grow)
        lab, _n = _ndi.label(tiles)
        boxes = [(s[1].start * tile, s[0].start * tile, min(w, s[1].stop * tile), min(h, s[0].stop * tile))
                 for s in _ndi.find_objects(lab) if s is not None]
    else:
        ys, xs = np.nonzero(tiles)
        boxes = [(max(0, int(xs.min()) - grow) * tile, max(0, int(ys.min()) - grow) * tile,
                  min(w, (int(xs.max()) + 1 + grow) * tile), min(h, (int(ys.max()) + 1 + grow) * tile))]
    return merge_boxes(boxes)


def area(b: Box) -> int:
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def touches(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def merge_boxes(boxes: list[Box]) -> list[Box]:
    """Boxes that overlap or touch become one (repeated until stable)."""
    out = list(boxes)
    changed = True
    while changed:
        changed = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                if touches(out[i], out[j]):
                    out[i] = union(out[i], out[j])
                    del out[j]
                    changed = True
                    break
            if changed:
                break
    return out


def clamp(b: Box, w: int, h: int) -> Box:
    return (max(0, b[0]), max(0, b[1]), min(w, b[2]), min(h, b[3]))


def grow_box(b: Box, px: int, w: int, h: int) -> Box:
    return clamp((b[0] - px, b[1] - px, b[2] + px, b[3] + px), w, h)


def coverage(boxes: list[Box], w: int, h: int) -> float:
    return sum(area(b) for b in boxes) / float(max(1, w * h))
