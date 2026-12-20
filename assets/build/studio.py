"""Mickey's studio look: a lit, dimensional pick, warm colour-field backdrops and refined type.

The flat pick in make_brand.py is for small sizes (icons, the pointer). At display sizes the pick is rendered here as a
physical object: a bevelled body lit from the top left, a gold disc that glows like a jewel, the M inlaid in dark ink,
and a soft shadow underneath. Everything is drawn from code; nothing here is used when Mickey runs.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_brand as mb  # noqa: E402
import wordmark as wm  # noqa: E402

INK = (30, 22, 17)
MUTED = (112, 100, 90)
_F = {}


def bf(size: int, weight: str = "Regular"):
    """Bahnschrift (a variable grotesk that ships with Windows) at a weight; falls back to Segoe UI."""
    key = (size, weight)
    if key not in _F:
        try:
            f = ImageFont.truetype(r"C:\Windows\Fonts\bahnschrift.ttf", size)
            f.set_variation_by_name(weight)
        except Exception:  # noqa: BLE001
            try:
                f = ImageFont.truetype(r"C:\Windows\Fonts\segoeui.ttf", size)
            except OSError:
                f = ImageFont.load_default()
        _F[key] = f
    return _F[key]


def T(d, xy, s, size, fill, weight="Regular", track=0.0, anchor="la"):
    """Text with optional tracking (in em, negative = tighter)."""
    f = bf(size, weight)
    if not track:
        d.text(xy, s, font=f, fill=fill, anchor=anchor); return xy[0] + f.getlength(s)
    x, y = xy
    total = sum(f.getlength(c) + track * size for c in s) - track * size
    if anchor[0] == "m": x -= total / 2
    elif anchor[0] == "r": x -= total
    for c in s:
        d.text((x, y), c, font=f, fill=fill, anchor="l" + anchor[1]); x += f.getlength(c) + track * size
    return x


def width(s, size, weight="Regular", track=0.0):
    f = bf(size, weight); return sum(f.getlength(c) + track * size for c in s) - track * size if track else f.getlength(s)


# ------------------------------------------------------------------------------------------ colour fields
def mesh(w: int, h: int, blobs, base=(250, 240, 226), grain=2.0, seed=3) -> Image.Image:
    """A smooth colour field: gaussian blobs of colour blended together, with a hint of grain to avoid banding."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    acc = np.zeros((h, w, 3), np.float32); wsum = np.full((h, w), 0.02, np.float32)
    acc += np.array(base, np.float32) * 0.02
    for cx, cy, sg, col in blobs:
        wgt = np.exp(-0.5 * (((xx - cx * w) / (sg * w)) ** 2 + ((yy - cy * h) / (sg * w)) ** 2))
        acc += wgt[..., None] * np.array(col, np.float32); wsum += wgt
    out = acc / wsum[..., None]
    out += np.random.default_rng(seed).normal(0, grain, (h, w, 1)).astype(np.float32)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).convert("RGBA")


WARM = [(0.08, 0.10, 0.34, (255, 214, 150)), (0.52, 0.02, 0.26, (252, 232, 206)), (0.98, 0.12, 0.30, (240, 150, 112)),
        (0.18, 0.98, 0.32, (226, 128, 92)), (0.78, 0.96, 0.34, (255, 190, 120)), (0.60, 0.55, 0.30, (246, 214, 186)),
        (1.02, 0.62, 0.22, (196, 96, 80)), (-0.04, 0.55, 0.22, (255, 226, 176))]


# ------------------------------------------------------------------------------------------ the lit pick
def _blur(m: Image.Image, r: float) -> np.ndarray:
    return np.asarray(m.filter(ImageFilter.GaussianBlur(r)), np.float32) / 255.0


def _lam(mask: Image.Image, sigma: float, light=(-0.55, -0.65), lift=0.55):
    """How much each point of a softly rounded surface faces the light (0 in shade, about 1 facing it)."""
    h = _blur(mask, sigma)
    gy, gx = np.gradient(h)
    nz = 1.0 / (sigma * lift)
    nrm = np.sqrt(gx * gx + gy * gy + nz * nz * 0.0 + 1.0)
    nx, ny, nzz = -gx * sigma, -gy * sigma, 1.0
    n = np.sqrt(nx * nx + ny * ny + nzz * nzz)
    lz = math.sqrt(max(0.0, 1 - light[0] ** 2 - light[1] ** 2))
    return (nx * light[0] + ny * light[1] + nzz * lz) / n, h


def _layer(color, mask, alpha=1.0):
    lay = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    lay.paste(Image.new("RGBA", mask.size, tuple(color) + (255,)), (0, 0), mask.point(lambda v: int(v * alpha)))
    return lay


def _from_array(rgb: np.ndarray, mask: Image.Image) -> Image.Image:
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    img.putalpha(mask)
    return img


def pick_rich(size: int = 600, tilt: float = mb.TILT, shadow: float = 0.5, mark: bool = True) -> Image.Image:
    big = size * 2
    g = mb._geometry(); k = 0.84
    place = lambda pts: [(256 + (x - 256) * k, 256 + (y - 256) * k) for x, y in pts]
    body = place(g["body"])
    mb_ = mb._poly(body, big)
    yy, xx = np.mgrid[0:big, 0:big].astype(np.float32)
    t = np.clip((xx + yy) / (2.0 * big) * 1.25 - 0.1, 0, 1)[..., None]
    c0, c1 = np.array((214, 156, 112), np.float32), np.array((132, 82, 54), np.float32)
    base = c0 * (1 - t) + c1 * t
    lam, h = _lam(mb_, big * 0.030)
    lam = np.clip(lam, 0, 1.4)[..., None]
    rgb = base * (0.74 + 0.55 * lam)
    spec = np.clip(lam - 0.98, 0, 1) ** 1.2 * 520
    rgb = rgb + spec
    # a broad soft sheen across the upper left, like light on a satin surface
    sheen = np.exp(-0.5 * (((xx - big * 0.40) / (big * 0.16)) ** 2 + ((yy - big * 0.30) / (big * 0.10)) ** 2))[..., None]
    rgb = rgb + sheen * 42
    body_img = _from_array(rgb, mb_)
    d_ = max(2, int(big * 0.007))
    lite = ImageChops.subtract(mb_, ImageChops.offset(mb_, d_, d_)).filter(ImageFilter.GaussianBlur(big * 0.0022))
    dark_ = ImageChops.subtract(mb_, ImageChops.offset(mb_, -2 * d_, -2 * d_)).filter(ImageFilter.GaussianBlur(big * 0.004))
    body_img = Image.alpha_composite(body_img, _layer((255, 234, 208), lite, 0.85))
    body_img = Image.alpha_composite(body_img, _layer((74, 40, 22), dark_, 0.55))
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    if shadow:
        sh = ImageChops.offset(mb_, int(big * 0.004), int(big * 0.045)).filter(ImageFilter.GaussianBlur(big * 0.035))
        out = Image.alpha_composite(out, _layer((46, 24, 12), sh, shadow))
    out = Image.alpha_composite(out, body_img)
    # the gold disc: a glowing jewel set into the pick
    cx, cy = 512 - mb._DISC_C[0], 512 - mb._DISC_C[1]
    cx, cy = 256 + (cx - 256) * k, 256 + (cy - 256) * k; r = mb._DISC_R * k
    dm = Image.new("L", (big, big), 0)
    ImageDraw.Draw(dm).ellipse([(cx - r) * big / 512, (cy - r) * big / 512, (cx + r) * big / 512, (cy + r) * big / 512], fill=255)
    glow = dm.filter(ImageFilter.GaussianBlur(big * 0.03))
    out = Image.alpha_composite(out, _layer((255, 196, 90), glow, 0.55))
    dlam, _ = _lam(dm, big * 0.045, lift=0.8)
    dlam = np.clip(dlam, 0, 1.3)[..., None]
    rr_ = np.hypot(xx - cx * big / 512, yy - cy * big / 512) / (r * big / 512)
    cen, edg = np.array((255, 238, 176), np.float32), np.array((238, 168, 48), np.float32)
    drgb = cen * (1 - np.clip(rr_, 0, 1)[..., None] ** 1.3) + edg * (np.clip(rr_, 0, 1)[..., None] ** 1.3)
    drgb = drgb * (0.80 + 0.40 * dlam) + np.clip(dlam - 1.0, 0, 1) * 160
    out = Image.alpha_composite(out, _from_array(drgb, dm))
    rim = ImageChops.subtract(dm, ImageChops.offset(dm.filter(ImageFilter.GaussianBlur(big * 0.004)), int(big * 0.003), int(big * 0.004)))
    out = Image.alpha_composite(out, _layer((255, 250, 220), rim, 0.55))
    if mark:
        mw = int(mb.M_W * k * big / 512)
        ink = mb._ink_mask(mw)
        full = Image.new("L", (big, big), 0)
        full.paste(ink, (int(cx * big / 512 - ink.width / 2), int((cy + 6 * k) * big / 512 - ink.height / 2)))
        edge = ImageChops.offset(full, 0, int(big * 0.003))
        out = Image.alpha_composite(out, _layer((255, 248, 214), edge, 0.55))              # a hairline of light under the inlay
        mrgb = np.array((54, 60, 72), np.float32) * np.ones((big, big, 1), np.float32)
        mrgb = mrgb * (1.15 - 0.45 * np.clip(yy / big, 0, 1)[..., None])
        out = Image.alpha_composite(out, _from_array(mrgb, full))
    if tilt:
        out = out.rotate(tilt, resample=Image.BICUBIC, center=(big / 2, big / 2))
        l, _t, r_, _b = out.getchannel("A").getbbox()
        out = ImageChops.offset(out, int(big / 2 - (l + r_) / 2), 0)
    return out.resize((size, size), Image.LANCZOS)


def drop_shadow(img: Image.Image, blur: float, dy: int, alpha: float, color=(40, 20, 8)):
    """Returns (image with its shadow, margin): the canvas is padded first so the blur is never clipped."""
    m = int(blur * 3 + abs(dy) + 4)
    canvas = Image.new("RGBA", (img.width + 2 * m, img.height + 2 * m), (0, 0, 0, 0))
    canvas.alpha_composite(img, (m, m))
    sh = Image.new("RGBA", canvas.size, tuple(color) + (0,))
    sh.putalpha(canvas.getchannel("A").point(lambda v: int(v * alpha)))
    sh = ImageChops.offset(sh, 0, dy).filter(ImageFilter.GaussianBlur(blur))
    return Image.alpha_composite(sh, canvas), m


def rr(d, box, r, fill=None, outline=None, w=1):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=w)


def layer_draw(img, fn):
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0)); fn(ImageDraw.Draw(lay)); img.alpha_composite(lay)


# ------------------------------------------------------------------------------------------ the hero
def panel(img, x0, y0, x1, y1, fill=(247, 243, 237, 244), shadow=(70, 30, 10, 120), outline=None):
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    rr(ImageDraw.Draw(sh), (x0, y0 + 30, x1, y1 + 30), 46, fill=shadow)
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(46)))
    layer_draw(img, lambda d: rr(d, (x0, y0, x1, y1), 46, fill=fill, outline=outline, w=2))


ROWS = [("INV-1002", "Lumen", "$860.00", "Paid"), ("INV-1003", "Globex Corp", "$500.00", "Due")]


def hero(w=1600, h=800) -> Image.Image:
    img = mesh(w, h, WARM)
    # the product, close up: a light panel that bleeds off the right and bottom edges
    px0, py0 = 820, 126
    panel(img, px0, py0, w + 120, h + 120)
    d = ImageDraw.Draw(img)
    T(d, (px0 + 64, py0 + 54), "Invoices", 44, INK, "SemiBold", -0.01)
    T(d, (px0 + 64, py0 + 112), "128 invoices  ·  3 due this week", 22, MUTED, "Regular")
    ry = py0 + 190
    for i, (inv, cust, amt, st) in enumerate(ROWS):
        y = ry + i * 112
        if i == 1:
            layer_draw(img, lambda dd, y=y: rr(dd, (px0 + 36, y - 8, w + 40, y + 92), 26, fill=(255, 226, 150, 130), outline=(236, 186, 84, 230), w=3))
        d = ImageDraw.Draw(img)
        T(d, (px0 + 70, y + 12), inv, 30, INK, "SemiBold")
        T(d, (px0 + 292, y + 12), cust, 30, (70, 60, 52), "Regular")
        T(d, (px0 + 560, y + 12), amt, 30, INK, "Regular")
        chip = {"Paid": (92, 160, 120), "Due": (200, 130, 40)}[st]
        T(d, (px0 + 700, y + 18), st, 22, chip, "SemiBold")
    # Mickey: the lit pick pointer on the row, and its label below, in the open space
    pick = pick_rich(250)
    tip = (px0 + 232, ry + 112 + 64)
    shaded, m = drop_shadow(pick, 16, 20, 0.40)
    img.alpha_composite(shaded, (int(tip[0] - 0.42 * 250 - m), int(tip[1] - 0.06 * 250 - m)))
    label = "Export INV-1003 as PDF"
    lw = int(width(label, 27, "Regular") + 150)
    lx0, ly0 = px0 + 372, ry + 112 + 168
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0)); ld = ImageDraw.Draw(lay)
    rr(ld, (lx0, ly0 + 12, lx0 + lw, ly0 + 94), 41, fill=(40, 16, 4, 100))
    img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(20)))
    layer_draw(img, lambda dd: rr(dd, (lx0, ly0, lx0 + lw, ly0 + 82), 41, fill=(26, 22, 22, 252)))
    d = ImageDraw.Draw(img)
    for i, hh in enumerate((12, 22, 32, 22, 14)):
        rr(d, (lx0 + 34 + i * 10, ly0 + 41 - hh / 2, lx0 + 40 + i * 10, ly0 + 41 + hh / 2), 3, fill=(255, 206, 84))
    T(d, (lx0 + 108, ly0 + 41), label, 27, (250, 246, 240), "Regular", anchor="lm")
    # the words
    mark = pick_rich(120, shadow=0.35)
    img.alpha_composite(mark, (92, 70))
    img.alpha_composite(wm.word(86, INK), (206, 88))
    d = ImageDraw.Draw(img)
    T(d, (100, 300), "Say it.", 108, INK, "SemiBold", -0.03)
    word = wm.word(int(108 * 1.30), INK)
    asc = bf(108, "SemiBold").getmetrics()[0]
    y2 = 300 + 118
    img.alpha_composite(word, (92, int(y2 + asc - 0.702 * word.height)))
    T(d, (92 + word.width + 6, y2), "does it.", 108, INK, "SemiBold", -0.03)
    T(d, (104, 590), "The open-source voice and screen agent for any app.", 26, (88, 74, 64), "Regular")
    T(d, (104, 628), "Any model. You stay in charge.", 26, (88, 74, 64), "Regular")
    T(d, (104, 716), "Windows  ·  Linux  ·  Apache-2.0", 17, (132, 112, 96), "SemiBold", 0.04)
    return img.convert("RGB")


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "hero_studio.png"
    hero().save(out); print("saved", out)
