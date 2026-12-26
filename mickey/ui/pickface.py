"""The face of the pick: everything Mickey shows happens inside the gold disc.

    idle / acting   the M
    listening       four bars that rise and fall with your voice (the M is a wave, so the disc becomes one)
    thinking        a black ring that turns
    done            a tick on a green disc            error    a cross on a red disc
    fast            a white flash (bolt) on a blue disc: muscle memory fired a reflex
    asking          an exclamation mark on orange     stopped  a square          locked   a padlock

One drawing path serves both the files that ship (the state icons, the app icon: built by assets/build/make_brand.py) and the live
on-screen pointer, which redraws the face many times a second, so the two can never drift apart. It needs three small files in
`icons/`: the pick with an EMPTY disc, the M, and the disc's position (`pick_base.png`, `pick_m.png`, `pickface.json`). Pillow and
numpy only; nothing here touches the screen.
"""
from __future__ import annotations

import functools
import json
import math
from pathlib import Path
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageFilter

DIR = Path(__file__).resolve().parent / "icons"
FACES = ("idle", "listening", "thinking", "acting", "asking", "done", "stopped", "error", "locked", "fast", "eye")
SS = 4                                                   # supersampling for smooth edges
SLATE = (67, 74, 84)                                     # the M's ink
GLYPH = (30, 26, 28)                                     # bars, ring and square: near black, like the ring in the brief
WHITE = (255, 255, 255)
TINT = {"asking": (255, 138, 76), "done": (76, 195, 138), "error": (232, 90, 90), "locked": (255, 138, 76),
        "fast": (58, 134, 255)}   # the disc changes colour too
ON_TINT = set(TINT)                                      # these faces draw their glyph in white
_PHASE = (0.0, 1.7, 3.4, 5.1)


def available() -> bool:
    if (DIR / "glass" / "awake_128.png").is_file():
        return True
    return all((DIR / n).is_file() for n in ("pick_base.png", "pick_m.png", "pickface.json"))


@functools.lru_cache(maxsize=1)
def _assets():
    base = Image.open(DIR / "pick_base.png").convert("RGBA")
    m = Image.open(DIR / "pick_m.png").convert("L")
    info = json.loads((DIR / "pickface.json").read_text(encoding="utf-8"))
    return base, m, info


@functools.lru_cache(maxsize=32)
def _base(px: int) -> Image.Image:
    return _assets()[0].resize((px, px), Image.LANCZOS)


@functools.lru_cache(maxsize=32)
def _m_mask(px: int) -> Image.Image:
    m = _assets()[1]
    return m.resize((px, max(1, int(px * m.height / m.width))), Image.LANCZOS)


def clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def _glyph(face: str, d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, t: float, level: float) -> None:
    ink = WHITE if face in ON_TINT else GLYPH
    w = r * 0.20                                         # a stroke
    if face == "listening":
        lv = clamp01(level)
        bw, gap = r * 0.17, r * 0.15
        total = 4 * bw + 3 * gap
        for i in range(4):
            amp = clamp01(lv * (0.55 + 0.45 * math.sin(t * 9.0 + _PHASE[i])) + 0.07)
            h = r * (0.30 + 0.88 * amp)
            x0 = cx - total / 2 + i * (bw + gap)
            d.rounded_rectangle((x0, cy - h / 2, x0 + bw, cy + h / 2), radius=bw / 2, fill=ink)
    elif face == "thinking":
        rr = r * 0.50                                                  # the centre line of the ring
        ro = rr + w / 2                                                # Pillow draws a stroke INSIDE its box, so the box is the outer edge
        d.ellipse((cx - ro, cy - ro, cx + ro, cy + ro), outline=GLYPH + (46,), width=int(w))     # the faint track
        a0 = (t * 330.0) % 360.0
        d.arc((cx - ro, cy - ro, cx + ro, cy + ro), a0, a0 + 250, fill=ink, width=int(w))
        for ang in (a0, a0 + 250):                                                                 # round ends
            x, y = cx + rr * math.cos(math.radians(ang)), cy + rr * math.sin(math.radians(ang))
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=ink)
    elif face == "done":
        pts = [(cx - 0.40 * r, cy + 0.02 * r), (cx - 0.11 * r, cy + 0.32 * r), (cx + 0.43 * r, cy - 0.30 * r)]
        d.line(pts, fill=ink, width=int(w * 1.1), joint="curve")
        for x, y in pts:
            d.ellipse((x - w * 0.55, y - w * 0.55, x + w * 0.55, y + w * 0.55), fill=ink)
    elif face == "error":
        a = 0.34 * r
        for p, q in (((-a, -a), (a, a)), ((-a, a), (a, -a))):
            d.line((cx + p[0], cy + p[1], cx + q[0], cy + q[1]), fill=ink, width=int(w * 1.1))
        for x, y in ((-a, -a), (a, a), (-a, a), (a, -a)):
            d.ellipse((cx + x - w * 0.55, cy + y - w * 0.55, cx + x + w * 0.55, cy + y + w * 0.55), fill=ink)
    elif face == "asking":
        d.rounded_rectangle((cx - w * 0.6, cy - 0.50 * r, cx + w * 0.6, cy + 0.10 * r), radius=w * 0.6, fill=ink)
        d.ellipse((cx - w * 0.68, cy + 0.30 * r, cx + w * 0.68, cy + 0.30 * r + w * 1.36), fill=ink)
    elif face == "fast":                                 # the flash: muscle memory, no full read of the screen
        pts = [(0.12, -0.62), (-0.36, 0.08), (-0.02, 0.08), (-0.12, 0.62), (0.36, -0.12), (0.02, -0.12)]
        d.polygon([(cx + x * r, cy + y * r) for x, y in pts], fill=ink)
    elif face == "eye":                                  # the third eye: an eye on its side, an almond standing up with its iris
        top = [(cx + 0.36 * r * (1 - x * x) ** 0.9, cy + x * 0.64 * r) for x in [i / 12 - 1 for i in range(25)]]
        bot = [(cx - 0.36 * r * (1 - x * x) ** 0.9, cy + x * 0.64 * r) for x in [1 - i / 12 for i in range(25)]]
        d.line(top + bot + [top[0]], fill=ink, width=int(w * 0.8), joint="curve")
        ri = 0.22 * r
        d.ellipse((cx - ri, cy - ri, cx + ri, cy + ri), fill=ink)
        rh = 0.065 * r
        d.ellipse((cx - 0.08 * r - rh, cy - 0.07 * r - rh, cx - 0.08 * r + rh, cy - 0.07 * r + rh), fill=WHITE)
    elif face == "stopped":
        s = 0.30 * r
        d.rounded_rectangle((cx - s, cy - s, cx + s, cy + s), radius=s * 0.28, fill=ink)
    elif face == "locked":
        d.rounded_rectangle((cx - 0.38 * r, cy - 0.02 * r, cx + 0.38 * r, cy + 0.50 * r), radius=r * 0.09, fill=ink)
        d.arc((cx - 0.25 * r, cy - 0.52 * r, cx + 0.25 * r, cy + 0.20 * r), 180, 360, fill=ink, width=int(r * 0.13))


GLASS_FACE = {"idle": "awake", "acting": "awake", "eye": "listening", "listening": "listening", "thinking": "thinking", "asking": "asking",
              "done": "done", "stopped": "stopped", "error": "error", "locked": "locked", "fast": "fast"}


@functools.lru_cache(maxsize=16)
def _glass(face: str) -> Optional[Image.Image]:
    p = DIR / "glass" / f"{GLASS_FACE.get(face, 'awake')}_128.png"
    return Image.open(p).convert("RGBA") if p.is_file() else None


def render(face: str = "idle", size: int = 64, t: float = 0.0, level: float = 0.5, scale: float = 1.0,
           shadow: bool = False) -> Image.Image:
    """The pick showing `face`, as an RGBA image `size` px square: the black glass pick, its lens lit in the state's colour.
    `t` (seconds) and `level` (0..1, how loud the voice is) make it breathe while listening and thinking. `scale` < 1 leaves a
    margin round the pick (the pointer uses it so the shadow fits)."""
    if face not in FACES:
        face = "idle"
    g = _glass(face)
    if g is not None:
        k = scale
        if face == "listening":
            k *= 0.94 + 0.06 * clamp01(level) * (0.5 + 0.5 * math.sin(t * 9.0))
        elif face == "thinking":
            k *= 0.97 + 0.03 * math.sin(t * 4.0)
        big = size * SS
        bs = max(8, int(big * k))
        canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        canvas.alpha_composite(g.resize((bs, bs), Image.LANCZOS), ((big - bs) // 2, (big - bs) // 2))
        if face == "eye":                                    # the listening pick with its bars wiped off the lens and an eye drawn instead
            info = _assets()[2]
            off = (big - bs) // 2
            cx, cy, r = off + info["cx"] * bs, off + info["cy"] * bs, info["r"] * bs
            lens = canvas.getpixel((int(cx + 0.84 * r), int(cy)))
            lay = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            d = ImageDraw.Draw(lay)
            d.ellipse((cx - r * 0.94, cy - r * 0.94, cx + r * 0.94, cy + r * 0.94), fill=lens[:3] + (255,))
            _glyph("eye", d, cx, cy, r, t, level)
            canvas.alpha_composite(lay)
        if shadow:
            sh = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            sh.putalpha(canvas.getchannel("A").point(lambda v: int(v * 0.35)))
            sh = ImageChops.offset(sh, 0, int(size * 0.035 * SS)).filter(ImageFilter.GaussianBlur(size * 0.03 * SS))
            canvas = Image.alpha_composite(sh, canvas)
        return canvas.resize((size, size), Image.LANCZOS)
    base_img, _m, info = _assets()
    big = size * SS
    bs = max(8, int(big * scale))
    off = (big - bs) // 2
    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    canvas.alpha_composite(_base(bs), (off, off))
    cx, cy, r = off + info["cx"] * bs, off + info["cy"] * bs, info["r"] * bs
    lay = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    if face in TINT:
        rt = r * 1.015                                               # a hair bigger, so no gold fringe shows round the tint
        d.ellipse((cx - rt, cy - rt, cx + rt, cy + rt), fill=TINT[face] + (255,))
    canvas.alpha_composite(lay)
    lay = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    if face in ("idle", "acting"):
        mw = int(2 * r * info["m_ratio"])
        mm = _m_mask(mw)
        ink = Image.new("RGBA", mm.size, SLATE + (0,)); ink.putalpha(mm)
        lay.alpha_composite(ink, (int(cx - mm.width / 2), int(cy + 0.035 * r - mm.height / 2)))
    else:
        _glyph(face, d, cx, cy, r, t, level)
    canvas.alpha_composite(lay)
    if shadow:
        sh = Image.new("RGBA", (big, big), (40, 20, 8, 0))
        sh.putalpha(canvas.getchannel("A").point(lambda v: int(v * 0.38)))
        sh = ImageChops.offset(sh, 0, int(size * 0.035 * SS)).filter(ImageFilter.GaussianBlur(size * 0.03 * SS))
        canvas = Image.alpha_composite(sh, canvas)
    return canvas.resize((size, size), Image.LANCZOS)


def disc_of(size: int, scale: float = 1.0) -> tuple[float, float, float]:
    """(centre x, centre y, radius) of the disc in a render() of this size and scale, in pixels."""
    info = _assets()[2]
    bs = size * scale
    off = (size - bs) / 2
    return off + info["cx"] * bs, off + info["cy"] * bs, info["r"] * bs
