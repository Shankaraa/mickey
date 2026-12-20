"""The word "Mickey", lettered in the same brush style as the M in the mark.

The M is the hand-drawn one (assets/brand/m-source.png). The letters "ickey" are drawn here as pen strokes, each a curve with
a width that swells in the middle and thins to a flick at its ends, like the M's strokes. Because they are strokes, the
word can be drawn on, letter by letter, for the logo animation.

    mask = word_mask(height_px=200, progress=1.0)      # an 'L' image: 255 where there is ink

Design units: the M is 190 tall, the lower-case letters 100 tall ("x-height"), y grows upward in the definitions below.
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw

import make_brand as mb

M_H = 190.0
WMAX = 33.0                                              # the pen at its widest, matching the M's strokes
SS = 4


def _bez(p0, p1, p2, p3, n=40):
    return [((1-t)**3*p0[0]+3*(1-t)**2*t*p1[0]+3*(1-t)*t*t*p2[0]+t**3*p3[0],
             (1-t)**3*p0[1]+3*(1-t)**2*t*p1[1]+3*(1-t)*t*t*p2[1]+t**3*p3[1]) for t in [i/(n-1) for i in range(n)]]


def _chain(*segs):
    pts = []
    for s in segs:
        pts += _bez(*s)[(1 if pts else 0):]
    return pts


# each letter: (x offset, [strokes]); a stroke is (points, start taper, end taper, widest) and "dots" are (x, y, radius)
LETTERS = {
    "i": (0, [(_chain(((2, 100), (4, 62), (0, 22), (16, 4)), ((16, 4), (26, -4), (40, 2), (54, 20))), 0.30, 0.55, 1.0)],
          [(12, 148, 16)]),
    "c": (74, [(_chain(((66, 86), (42, 112), (2, 96), (0, 50)), ((0, 50), (-3, 10), (38, -12), (70, 22))), 0.45, 0.6, 1.0)], []),
    "k": (160, [(_chain(((4, 198), (6, 140), (0, 60), (4, 2)), ((4, 2), (8, -2), (14, 0), (22, 8))), 0.10, 0.5, 1.0),
                (_chain(((66, 98), (42, 80), (20, 64), (4, 46)), ((4, 46), (26, 38), (44, 16), (70, 4))), 0.4, 0.55, 1.0)], []),
    "e": (250, [(_chain(((2, 46), (22, 50), (44, 56), (64, 60)), ((64, 60), (66, 104), (6, 108), (0, 56)),
                        ((0, 56), (-5, 4), (42, -12), (72, 22))), 0.35, 0.6, 1.0)], []),
    "y": (340, [(_chain(((-2, 100), (6, 62), (16, 26), (34, 6))), 0.3, 0.25, 1.0),
                (_chain(((66, 102), (52, 50), (34, 4), (22, -34)), ((22, -34), (12, -64), (-16, -66), (-22, -40))), 0.35, 0.55, 1.0)], []),
}
M_GAP = 12.0


def _m_ink() -> Image.Image:
    ink = mb._ink_mask(int(M_H * 1.25 * SS))
    return ink.resize((int(ink.width * M_H * SS / ink.height), int(M_H * SS)), Image.LANCZOS)


def _width(t, a, b, wmax):
    up = min(1.0, t / a) if a > 0 else 1.0
    dn = min(1.0, (1 - t) / b) if b > 0 else 1.0
    return wmax * (0.10 + 0.90 * (up ** 0.55) * (dn ** 0.55))


def _paint_stroke(d, pts, a, b, w, frac):
    n = len(pts); upto = max(1, int(round(n * frac)))
    for i, (x, y) in enumerate(pts[:upto]):
        r = _width(i / (n - 1), a, b, w) / 2 * SS
        # pts are in design units, y up; the caller flips and offsets
        d.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=255)


def layout():
    """Total width and the left edge of every letter, in design units."""
    m = _m_ink(); mw = m.width / SS
    return mw, {k: mw + M_GAP + v[0] for k, v in LETTERS.items()}


def word_mask(height_px: int = 200, progress: float = 1.0, pad: int = 12) -> Image.Image:
    """The word as an 'L' mask `height_px` tall (cap height M_H maps to about 0.62 of it, leaving room for the descender and dot).
    progress 0..1 draws the word on: the M wipes in first, then each letter is pen-drawn in turn."""
    m = _m_ink(); mw = m.width / SS
    total_w = mw + M_GAP + 340 + 100
    top, bottom = 205.0, -80.0                                       # design-unit extent: ascender top, descender bottom
    W = int((total_w + 2 * pad) * SS); H = int((top - bottom + 2 * pad) * SS)
    big = Image.new("L", (W, H), 0)
    ox, oy = pad * SS, (top + pad) * SS                              # pixel position of design (0, 0): baseline
    # the M, wiped in from the left over the first fifth of the time
    mp = max(0.0, min(1.0, progress / 0.22))
    if mp > 0:
        mm = m.copy()
        if mp < 1:
            cut = int(mm.width * mp); soft = Image.linear_gradient("L").rotate(90).resize((int(mm.width * 0.18), mm.height))
            mask = Image.new("L", mm.size, 0); mask.paste(255, (0, 0, max(0, cut - soft.width), mm.height))
            mask.paste(soft.transpose(Image.FLIP_LEFT_RIGHT), (max(0, cut - soft.width), 0))
            mm = Image.composite(mm, Image.new("L", mm.size, 0), mask.crop((0, 0, mm.width, mm.height)))
        big.paste(mm, (int(ox), int(oy - mm.height + 8 * SS)), mm)
    d = ImageDraw.Draw(big)
    names = list(LETTERS)
    for idx, name in enumerate(names):
        t0 = 0.22 + 0.78 * idx / len(names); t1 = 0.22 + 0.78 * (idx + 1) / len(names)
        frac = max(0.0, min(1.0, (progress - t0) / (t1 - t0)))
        if frac <= 0: continue
        x_off, strokes, dots = LETTERS[name]
        lay = Image.new("L", (W, H), 0); ld = ImageDraw.Draw(lay)
        for pts, a, b, w in strokes:
            seg = [((x + mw + M_GAP + x_off), -y) for x, y in pts]       # flip y: design y is up, pixels are down
            n = len(seg); upto = max(1, int(round(n * frac)))
            for i, (x, y) in enumerate(seg[:upto]):
                r = _width(i / (n - 1), a, b, w * WMAX) / 2 * SS
                cx, cy = ox + x * SS, oy + y * SS
                ld.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
        for x, y, r in dots:
            if frac > 0.85:
                cx, cy = ox + (x + mw + M_GAP + x_off) * SS, oy - y * SS
                k = (frac - 0.85) / 0.15; rr = r * SS * k
                ld.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=255)
        big = ImageChops_add(big, lay)
    scale = height_px / (H / SS)
    return big.resize((max(1, int(W * scale / SS)), max(1, int(height_px))), Image.LANCZOS)


def ImageChops_add(a, b):
    from PIL import ImageChops
    return ImageChops.lighter(a, b)


def word(height_px: int, colour, progress: float = 1.0) -> Image.Image:
    m = word_mask(height_px, progress)
    img = Image.new("RGBA", m.size, tuple(colour) + (0,)); img.putalpha(m)
    return img


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "wordmark_test.png"
    m = word_mask(300)
    img = Image.new("RGB", (m.width + 80, m.height + 80), (20, 16, 18))
    img.paste((246, 240, 233), (40, 40), m)
    img.save(out); print(m.size)
