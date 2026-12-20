"""The word "Mickey", lettered in the same brush style as the M in the mark.

The M is the hand-drawn one (assets/brand/m-source.png). The letters "ickey" are pen strokes with real pressure: a hairline
entry, a heavy downstroke, a fine flick at the end, like the M's own strokes. Because they are strokes, the word can be
drawn on, letter by letter, for the logo animation.

    mask = word_mask(height_px=200, progress=1.0)      # an 'L' image: 255 where there is ink

Design units: the M is 190 tall, the lower-case letters 100 tall ("x-height"); y grows upward in the definitions below.
Each stroke is a list of cubic Bezier segments plus pressure keyframes (position along the stroke 0..1, pressure 0..1).
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw

import make_brand as mb

M_H = 190.0
WMAX, WMIN = 27.0, 2.2                                    # the pen at full pressure (the M's thick strokes) and at a hairline
SS = 4


def _bez(p0, p1, p2, p3, n=150):
    return [((1-t)**3*p0[0]+3*(1-t)**2*t*p1[0]+3*(1-t)*t*t*p2[0]+t**3*p3[0],
             (1-t)**3*p0[1]+3*(1-t)**2*t*p1[1]+3*(1-t)*t*t*p2[1]+t**3*p3[1]) for t in [i/(n-1) for i in range(n)]]


def _chain(*segs):
    pts = []
    for s in segs:
        pts += _bez(*s)[(1 if pts else 0):]
    return pts


def _pressure(keys, t):
    """Smooth interpolation between pressure keyframes [(t, p), ...]."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, p0), (t1, p1) in zip(keys, keys[1:]):
        if t <= t1:
            u = (t - t0) / max(1e-6, t1 - t0)
            u = u * u * (3 - 2 * u)
            return p0 + (p1 - p0) * u
    return keys[-1][1]


# letter: (x offset, [(points, pressure keyframes)], [(dot x, dot y, radius)])
LETTERS = {
    "i": (0, [(_chain(((-18, 12), (-4, 38), (7, 68), (7, 98)), ((7, 98), (9, 64), (1, 30), (8, 8)), ((8, 8), (14, -5), (36, -3), (58, 28))),
               [(0, .06), (.2, .10), (.33, .95), (.6, 1.0), (.78, .55), (1, .04)])],
          [(14, 142, 14)]),
    "c": (82, [(_chain(((64, 92), (42, 110), (4, 100), (-2, 52)), ((-2, 52), (-7, 8), (34, -14), (68, 20))),
                [(0, .14), (.16, .75), (.5, 1.0), (.8, .5), (1, .05)])], []),
    "k": (166, [(_chain(((2, 198), (9, 140), (-2, 60), (5, 0)), ((5, 0), (8, -4), (14, -3), (24, 8))),
                 [(0, .10), (.15, 1.0), (.8, .85), (1, .05)]),
                (_chain(((72, 102), (46, 86), (20, 66), (6, 48)), ((6, 48), (30, 36), (48, 14), (74, 0))),
                 [(0, .06), (.35, .85), (.5, 1.0), (1, .05)])], []),
    "e": (258, [(_chain(((0, 44), (24, 50), (48, 58), (66, 62)), ((66, 62), (68, 108), (6, 110), (0, 58)), ((0, 58), (-6, 6), (40, -12), (76, 22))),
                [(0, .06), (.2, .45), (.4, .65), (.6, 1.0), (.82, .75), (1, .04)])], []),
    "y": (350, [(_chain(((-6, 100), (6, 62), (18, 26), (38, 4))), [(0, .12), (.35, .9), (1, .4)]),
                (_chain(((72, 106), (58, 54), (40, 6), (28, -34)), ((28, -34), (16, -70), (-14, -70), (-26, -40))),
                 [(0, .1), (.28, .95), (.55, 1.0), (.85, .5), (1, .05)])], []),
}
M_GAP = 10.0
YS = 1.14                                                 # the lower-case is drawn taller than the units above, for a more graceful word


def _m_ink() -> Image.Image:
    ink = mb._ink_mask(int(M_H * 1.25 * SS))
    return ink.resize((int(ink.width * M_H * SS / ink.height), int(M_H * SS)), Image.LANCZOS)


def layout():
    m = _m_ink(); mw = m.width / SS
    return mw, {k: mw + M_GAP + v[0] for k, v in LETTERS.items()}


def word_mask(height_px: int = 200, progress: float = 1.0, pad: int = 14) -> Image.Image:
    """The word as an 'L' mask `height_px` tall. progress 0..1 draws it on: the M wipes in, then each letter is pen-drawn."""
    m = _m_ink(); mw = m.width / SS
    total_w = mw + M_GAP + 350 + 110
    top, bottom = 230.0, -88.0
    W = int((total_w + 2 * pad) * SS); H = int((top - bottom + 2 * pad) * SS)
    big = Image.new("L", (W, H), 0)
    ox, oy = pad * SS, (top + pad) * SS
    mp = max(0.0, min(1.0, progress / 0.22))
    if mp > 0:
        mm = m.copy()
        if mp < 1:
            cut = int(mm.width * mp)
            soft = Image.linear_gradient("L").rotate(90).resize((max(1, int(mm.width * 0.18)), mm.height)).transpose(Image.FLIP_LEFT_RIGHT)
            mask = Image.new("L", mm.size, 0); mask.paste(255, (0, 0, max(0, cut - soft.width), mm.height))
            mask.paste(soft, (max(0, cut - soft.width), 0))
            mm = ImageChops.multiply(mm, mask)
        big.paste(mm, (int(ox), int(oy - mm.height + 8 * SS)), mm)
    names = list(LETTERS)
    for idx, name in enumerate(names):
        t0 = 0.22 + 0.78 * idx / len(names); t1 = 0.22 + 0.78 * (idx + 1) / len(names)
        frac = max(0.0, min(1.0, (progress - t0) / (t1 - t0)))
        if frac <= 0:
            continue
        x_off, strokes, dots = LETTERS[name]
        lay = Image.new("L", (W, H), 0); ld = ImageDraw.Draw(lay)
        for pts, keys in strokes:
            seg = [(x + mw + M_GAP + x_off, -y * YS) for x, y in pts]
            n = len(seg); upto = max(1, int(round(n * frac)))
            for i, (x, y) in enumerate(seg[:upto]):
                r = (WMIN + (WMAX - WMIN) * _pressure(keys, i / (n - 1))) / 2 * SS
                cx, cy = ox + x * SS, oy + y * SS
                ld.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
        for x, y, r in dots:
            if frac > 0.85:
                cx, cy = ox + (x + mw + M_GAP + x_off) * SS, oy - y * YS * SS
                k = (frac - 0.85) / 0.15
                rr_ = r * SS * k
                ld.ellipse((cx - rr_ * 1.05, cy - rr_, cx + rr_ * 1.05, cy + rr_), fill=255)
        big = ImageChops.lighter(big, lay)
    scale = height_px / (H / SS)
    return big.resize((max(1, int(W * scale / SS)), max(1, int(height_px))), Image.LANCZOS)


def word(height_px: int, colour, progress: float = 1.0) -> Image.Image:
    m = word_mask(height_px, progress)
    img = Image.new("RGBA", m.size, tuple(colour) + (0,)); img.putalpha(m)
    return img


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "wordmark_test.png"
    m = word_mask(300)
    img = Image.new("RGB", (m.width + 80, m.height + 80), (252, 248, 242))
    img.paste((30, 22, 17), (40, 40), m)
    img.save(out); print(m.size)
