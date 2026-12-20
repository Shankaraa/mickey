"""Builds Mickey's whole icon family from one design: the pick with the M.

    python assets/build/make_brand.py            # app icon, state icons, cursor sprites, README banner, social card

Inputs (assets/brand/):
    pick.svg         the pick's outline, its light edge and the yellow circle (three paths, point up)
    m-source.png     the hand-drawn M (dark ink on white paper)
Outputs:
    mickey/ui/icons/ mickey.ico, mickey_256.png, <state>_{24,32,40,80}.png, cursor_{busy,ask,done}.png
    assets/brand/    banner.png, social-preview.png, mark-1024.png

Change the artwork in assets/brand/ and run this again: everything that shows the pick is rebuilt from it.
Needs Pillow, numpy. Nothing here is used when Mickey runs; the built PNGs are what ships.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / "assets" / "brand"
ICONS = ROOT / "mickey" / "ui" / "icons"

# the palette (docs/BRAND.md)
BROWN, GOLD, SLATE = (176, 122, 88), (255, 206, 84), (67, 74, 84)
GREEN, AMBER, RED, GREY = (76, 195, 138), (255, 138, 76), (232, 90, 90), (140, 148, 160)   # AMBER is a clear orange, apart from the gold
S = 4                                                          # supersampling
TILT = 8.0                                                     # degrees the pick leans to the left, so it reads like a mouse pointer


# ------------------------------------------------------------------------------------------ the pick's curves
def _bez(p0, p1, p2, p3, n=28):
    return [((1-t)**3*p0[0]+3*(1-t)**2*t*p1[0]+3*(1-t)*t*t*p2[0]+t**3*p3[0],
             (1-t)**3*p0[1]+3*(1-t)**2*t*p1[1]+3*(1-t)*t*t*p2[1]+t**3*p3[1]) for t in [i/n for i in range(1, n+1)]]


def _parse(d):
    toks = re.findall(r"[MmCcSsLlHhVvZz]|-?\d*\.?\d+", d); i = 0; cur = (0.0, 0.0); pts = []; cmd = None; lastc = None
    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]; i += 1
            if cmd in "Zz": continue
        if cmd in "Mm":
            x, y = float(toks[i]), float(toks[i+1]); i += 2; cur = (x, y) if cmd == "M" else (cur[0]+x, cur[1]+y); pts.append(cur); cmd = "l" if cmd == "m" else "L"
        elif cmd in "Cc":
            v = [float(t) for t in toks[i:i+6]]; i += 6
            if cmd == "c": v = [cur[0]+v[0], cur[1]+v[1], cur[0]+v[2], cur[1]+v[3], cur[0]+v[4], cur[1]+v[5]]
            pts += _bez(cur, (v[0], v[1]), (v[2], v[3]), (v[4], v[5])); lastc = (v[2], v[3]); cur = (v[4], v[5])
        elif cmd in "Ss":
            v = [float(t) for t in toks[i:i+4]]; i += 4
            if cmd == "s": v = [cur[0]+v[0], cur[1]+v[1], cur[0]+v[2], cur[1]+v[3]]
            c1 = (2*cur[0]-lastc[0], 2*cur[1]-lastc[1]) if lastc else cur
            pts += _bez(cur, c1, (v[0], v[1]), (v[2], v[3])); lastc = (v[0], v[1]); cur = (v[2], v[3])
        elif cmd in "Ll":
            x, y = float(toks[i]), float(toks[i+1]); i += 2; cur = (x, y) if cmd == "L" else (cur[0]+x, cur[1]+y); pts.append(cur)
        elif cmd in "Hh":
            x = float(toks[i]); i += 1; cur = (x if cmd == "H" else cur[0]+x, cur[1]); pts.append(cur)
    return pts


def _paths():
    svg = (BRAND / "pick.svg").read_text(encoding="utf-8")
    out = {}
    for pid in ("body", "sheen", "disc"):
        out[pid] = re.search(rf'id="{pid}"[^>]* d="([^"]+)"', svg, re.S).group(1)
    return out


_P = None
_DISC_C, _DISC_R = (255.995, 192.0), 85.33          # from the original circle, before the half turn


def _geometry():
    global _P
    if _P is None:
        raw = _paths()
        flip = lambda p: (512 - p[0], 512 - p[1])
        _P = {"body": [flip(p) for p in _parse(raw["body"])], "sheen": [flip(p) for p in _parse(raw["sheen"])]}
    return _P


# ------------------------------------------------------------------------------------------ the M
_INK = None


def _ink_mask(width_px: int) -> Image.Image:
    """The hand-drawn M as a smooth mask `width_px` wide: the paper drops out, and the edges are re-smoothed so a small
    source stays clean when enlarged (a blur, then a hard-ish threshold, at 4x the final size)."""
    global _INK
    if _INK is None:
        im = Image.open(BRAND / "m-source.png").convert("RGBA")
        lum = np.asarray(im.convert("RGB"), np.float32).mean(axis=2)
        a = np.asarray(im.getchannel("A"), np.float32) / 255.0
        m = np.clip((235.0 - lum) / 160.0, 0, 1) * a
        m[:6, :] = 0; m[-6:, :] = 0; m[:, :6] = 0; m[:, -6:] = 0          # the file has a thin border strip: not the M
        ys, xs = np.where(m > 0.08)
        _INK = Image.fromarray((m[ys.min():ys.max()+1, xs.min():xs.max()+1] * 255).astype(np.uint8))
    big_w = width_px * 4
    big = _INK.resize((big_w, int(big_w * _INK.height / _INK.width)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(big_w * 0.006))
    big = big.point(lambda v: int(max(0, min(255, (v - 105) * 255 / 45))))
    return big.resize((width_px, int(width_px * _INK.height / _INK.width)), Image.LANCZOS)


# ------------------------------------------------------------------------------------------ the pick
def _poly(pts, size):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).polygon([(x * size / 512.0, y * size / 512.0) for x, y in pts], fill=255)
    return m


def _fill(rgb, m, alpha=255):
    l = Image.new("RGBA", m.size, (0, 0, 0, 0)); l.paste(Image.new("RGBA", m.size, rgb + (alpha,)), (0, 0), m); return l


def pick(size: int = 512, pad: float = 0.94, shadow: bool = False, mark: bool = True, tilt: float = TILT) -> Image.Image:
    """The pick at `size` px square: brown body, light edge, yellow circle and the M. Transparent background."""
    g = _geometry(); big = size * S
    k = pad
    place = lambda pts: [(256 + (x - 256) * k, 256 + (y - 256) * k) for x, y in pts]
    body, sheen = place(g["body"]), place(g["sheen"])
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    if shadow:
        sh = _poly([(x + 0, y + 14) for x, y in body], big).filter(ImageFilter.GaussianBlur(big * 0.018))
        img = Image.alpha_composite(img, _fill((0, 0, 0), sh, 90))
    img = Image.alpha_composite(img, _fill(BROWN, _poly(body, big)))
    img = Image.alpha_composite(img, _fill((255, 255, 255), _poly(sheen, big), 51))
    cx, cy = 512 - _DISC_C[0], 512 - _DISC_C[1]
    cx, cy = 256 + (cx - 256) * k, 256 + (cy - 256) * k; r = _DISC_R * k
    disc = Image.new("L", (big, big), 0)
    ImageDraw.Draw(disc).ellipse([(cx - r) * big / 512, (cy - r) * big / 512, (cx + r) * big / 512, (cy + r) * big / 512], fill=255)
    img = Image.alpha_composite(img, _fill(GOLD, disc))
    if mark:
        mw = int(200 * k * big / 512)
        ink = _ink_mask(mw)
        full = Image.new("L", (big, big), 0)
        full.paste(ink, (int(cx * big / 512 - ink.width / 2), int((cy + 6 * k) * big / 512 - ink.height / 2)))
        img = Image.alpha_composite(img, _fill(SLATE, full))
    if tilt:                                                         # lean left (counter-clockwise), then centre it again
        img = img.rotate(tilt, resample=Image.BICUBIC, center=(big / 2, big / 2))
        l, _t, r, _b = img.getchannel("A").getbbox()
        img = ImageChops.offset(img, int(big / 2 - (l + r) / 2), 0)
    return img.resize((size, size), Image.LANCZOS)


# ------------------------------------------------------------------------------------------ state badges
def _badge(state: str, size: int) -> Image.Image:
    """A round badge for the bottom-right corner of the pick: colour plus a simple glyph. Drawn at 4x, then reduced."""
    big = size * S
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    colour = {"listening": GOLD, "thinking": (244, 226, 206), "acting": GOLD, "asking": AMBER, "done": GREEN,
              "stopped": GREY, "error": RED, "locked": AMBER}[state]
    r = 0.205 * big; cx, cy = 0.745 * big, 0.745 * big
    d.ellipse([cx - r - 0.02 * big, cy - r - 0.02 * big, cx + r + 0.02 * big, cy + r + 0.02 * big], fill=(30, 22, 18, 255))   # a dark ring lifts it off the pick
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=colour + (255,))
    ink = (30, 22, 18, 255) if state in ("listening", "acting", "asking", "locked", "thinking") else (255, 255, 255, 255)
    u = r / 10.0
    w = max(2, int(2.1 * u))
    if state == "listening":                                         # a little sound wave: five bars
        for i, h in enumerate((3, 6, 9, 6, 3)):
            x = cx + (i - 2) * 3.1 * u
            d.rounded_rectangle([x - 1.0 * u, cy - h * u * 0.9, x + 1.0 * u, cy + h * u * 0.9], radius=1 * u, fill=ink)
    elif state == "thinking":                                        # three dots
        for i in (-1, 0, 1): d.ellipse([cx + i * 4.6 * u - 1.7 * u, cy - 1.7 * u, cx + i * 4.6 * u + 1.7 * u, cy + 1.7 * u], fill=ink)
    elif state == "acting":                                          # a play arrow
        d.polygon([(cx - 3 * u, cy - 5.2 * u), (cx - 3 * u, cy + 5.2 * u), (cx + 5.6 * u, cy)], fill=ink)
    elif state == "asking":                                          # an exclamation mark
        d.rounded_rectangle([cx - 1.5 * u, cy - 6.3 * u, cx + 1.5 * u, cy + 1.8 * u], radius=1.4 * u, fill=ink)
        d.ellipse([cx - 1.7 * u, cy + 3.4 * u, cx + 1.7 * u, cy + 6.8 * u], fill=ink)
    elif state == "done":                                            # a tick
        d.line([(cx - 5 * u, cy + 0.4 * u), (cx - 1.6 * u, cy + 4 * u), (cx + 5.4 * u, cy - 4 * u)], fill=ink, width=w + 1, joint="curve")
    elif state == "stopped":                                         # a square
        d.rounded_rectangle([cx - 4.4 * u, cy - 4.4 * u, cx + 4.4 * u, cy + 4.4 * u], radius=1.2 * u, fill=ink)
    elif state == "error":                                           # a cross
        for a, b in (((-4, -4), (4, 4)), ((-4, 4), (4, -4))):
            d.line([(cx + a[0] * u, cy + a[1] * u), (cx + b[0] * u, cy + b[1] * u)], fill=ink, width=w + 1)
    elif state == "locked":                                          # a padlock
        d.rounded_rectangle([cx - 4.6 * u, cy - 0.6 * u, cx + 4.6 * u, cy + 5.6 * u], radius=1.2 * u, fill=ink)
        d.arc([cx - 3.2 * u, cy - 6.4 * u, cx + 3.2 * u, cy + 1.4 * u], 180, 360, fill=ink, width=w)
    return img


STATES = ("idle", "listening", "thinking", "acting", "asking", "done", "stopped", "error", "locked")
ICON_SIZES = (24, 32, 40, 80)


def state_icon(state: str, size: int) -> Image.Image:
    base = pick(size * 2, pad=0.9)                                   # built at 2x then reduced, so small sizes stay crisp
    img = base.resize((size * S, size * S), Image.LANCZOS) if size * S != base.width else base
    if state != "idle":
        img = Image.alpha_composite(img, _badge(state, size))
    return img.resize((size, size), Image.LANCZOS)


# ------------------------------------------------------------------------------------------ the cursor sprites
CURSOR = 64


def cursor_sprite(mood: str) -> Image.Image:
    """The on-screen companion: the pick with a soft shadow, a corner badge for 'ask' and 'done'. Its tip is at the top."""
    img = pick(CURSOR * 2, pad=0.84, shadow=True).resize((CURSOR * S, CURSOR * S), Image.LANCZOS)
    if mood in ("ask", "done"):
        img = Image.alpha_composite(img, _badge("asking" if mood == "ask" else "done", CURSOR))
    return img.resize((CURSOR, CURSOR), Image.LANCZOS)


# ------------------------------------------------------------------------------------------ banner and social card
def _font(size, bold=True):
    for name in (("segoeuib.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "arial.ttf")):
        for base in (r"C:\Windows\Fonts", "/usr/share/fonts/truetype/dejavu", ""):
            try:
                return ImageFont.truetype(str(Path(base) / name) if base else name, size)
            except OSError:
                continue
    return ImageFont.load_default()


def card(w: int, h: int, mark_px: int, title_px: int, tag_px: int) -> Image.Image:
    img = Image.new("RGBA", (w, h), (21, 19, 22, 255))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    glow = np.clip(1 - np.hypot((xx - w * 0.2) / (w * 0.5), (yy - h * 0.45) / (h * 0.9)), 0, 1) ** 2
    layer = Image.new("RGBA", (w, h), GOLD + (0,)); layer.putalpha(Image.fromarray((glow * 46).astype(np.uint8)))
    img = Image.alpha_composite(img, layer)
    m = pick(mark_px, pad=0.92, shadow=True)
    img.alpha_composite(m, (int(h * 0.09), (h - mark_px) // 2))
    d = ImageDraw.Draw(img); x = int(h * 0.09) + mark_px + int(h * 0.04)
    d.text((x, int(h * 0.28)), "Mickey", font=_font(title_px), fill=(250, 246, 240, 255))
    d.text((x + 3, int(h * 0.28) + int(title_px * 1.2)), "See it  ·  Hear you  ·  Click for you", font=_font(tag_px, False), fill=GOLD + (255,))
    d.text((x + 3, int(h * 0.28) + int(title_px * 1.2) + int(tag_px * 1.6)), "Open source. You stay in charge.", font=_font(int(tag_px * 0.8), False), fill=(176, 170, 164, 255))
    return img.convert("RGB")


def build() -> list[Path]:
    out: list[Path] = []
    ICONS.mkdir(parents=True, exist_ok=True)
    for st in STATES:
        for px in ICON_SIZES:
            p = ICONS / f"{st}_{px}.png"; state_icon(st, px).save(p); out.append(p)
    app = pick(256, pad=0.94, shadow=False)
    p = ICONS / "mickey_256.png"; app.save(p); out.append(p)
    p = ICONS / "mickey.ico"
    pick(256, pad=0.94).save(p, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]); out.append(p)
    for mood in ("busy", "ask", "done"):
        p = ICONS / f"cursor_{mood}.png"; cursor_sprite(mood).save(p); out.append(p)
    p = BRAND / "mark-1024.png"; pick(1024, pad=0.96).save(p); out.append(p)
    # the hero, social card, how-it-works, logos and animation are drawn by make_studio.py
    return out


if __name__ == "__main__":
    for p in build():
        print("wrote", p.relative_to(ROOT))
