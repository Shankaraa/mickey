"""The README's design kit (its "kitchen sink"): the pieces every picture is built from, so the whole page reads as one system.

White page, very light rounded panels, a soft blue cloud glow, floating white cards, gradient-blue accents, big centred
headlines, four-column rows of a bold title over grey text, pill buttons, and two-column "text beside a panel" layouts. Type is
Segoe UI Variable (Display for headlines, Text for body), falling back to Segoe UI. A light and a dark look of every colour.
Pillow and numpy, build time only."""
from __future__ import annotations

import functools
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W = 1600
FONT_VAR = Path("C:/Windows/Fonts/SegUIVar.ttf")
FALLBACK = {"Regular": "segoeui.ttf", "Semibold": "seguisb.ttf", "Bold": "segoeuib.ttf", "Light": "segoeuil.ttf"}
MONO = Path("C:/Windows/Fonts/consola.ttf")

THEME = {
    "light": dict(page=(255, 255, 255), panel=(240, 243, 248), ink=(31, 31, 31), sub=(95, 99, 104), faint=(128, 134, 139),
                  card=(255, 255, 255), card_line=(226, 230, 236), chip=(240, 243, 248), glow=(168, 204, 255),
                  g1=(78, 141, 245), g2=(38, 96, 222), g3=(22, 44, 110), red=(217, 72, 72), green=(30, 142, 92)),
    "dark": dict(page=(13, 17, 23), panel=(24, 29, 38), ink=(232, 234, 237), sub=(160, 166, 174), faint=(124, 130, 140),
                 card=(32, 37, 48), card_line=(52, 58, 72), chip=(44, 50, 64), glow=(46, 86, 180),
                 g1=(138, 180, 248), g2=(100, 150, 240), g3=(190, 210, 255), red=(242, 120, 120), green=(110, 210, 160)),
}


@functools.lru_cache(maxsize=256)
def font(size: int, weight: str = "Regular") -> ImageFont.FreeTypeFont:
    if FONT_VAR.is_file():
        f = ImageFont.truetype(str(FONT_VAR), size)
        opt = "Display" if size >= 28 else "Text"
        name = f"{weight} {opt}" if weight != "Regular" or opt != "Display" else "Regular Display"
        try:
            f.set_variation_by_name(name)
        except (OSError, ValueError):
            f.set_variation_by_name("Regular")
        return f
    return ImageFont.truetype(FALLBACK.get(weight, "segoeui.ttf"), size)


def mono(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(MONO), size) if MONO.is_file() else font(size)


def width(s: str, size: int, weight: str = "Regular") -> int:
    return int(font(size, weight).getlength(s))


def wrap(s: str, size: int, maxw: int, weight: str = "Regular") -> list[str]:
    out, cur = [], ""
    for w_ in s.split():
        t = (cur + " " + w_).strip()
        if width(t, size, weight) <= maxw:
            cur = t
        else:
            out.append(cur)
            cur = w_
    if cur:
        out.append(cur)
    return out


def text(img: Image.Image, xy, s: str, size: int, colour, weight: str = "Regular", anchor: str = "la", f=None) -> None:
    ImageDraw.Draw(img).text(xy, s, font=f or font(size, weight), fill=tuple(colour), anchor=anchor)


def gradient_fill(mask: Image.Image, c1, c2) -> Image.Image:
    """A left-to-right gradient from c1 to c2, cut to `mask`."""
    w, h = mask.size
    t = np.linspace(0, 1, w)[None, :, None]
    rgb = (np.array(c1)[None, None, :] * (1 - t) + np.array(c2)[None, None, :] * t) * np.ones((h, 1, 1))
    img = Image.fromarray(rgb.astype("uint8"), "RGB").convert("RGBA")
    img.putalpha(mask)
    return img


def gradient_text(img: Image.Image, xy, s: str, size: int, c1, c2, weight: str = "Semibold", anchor: str = "la") -> int:
    f = font(size, weight)
    l, t, r, b = f.getbbox(s, anchor=anchor)
    m = Image.new("L", (r - l + 4, b - t + 4), 0)
    ImageDraw.Draw(m).text((-l + 2, -t + 2), s, font=f, fill=255, anchor=anchor)
    img.alpha_composite(gradient_fill(m, c1, c2), (int(xy[0] + l - 2), int(xy[1] + t - 2)))
    return r - l


def _aa_round(size, box, r) -> Image.Image:
    k = 4
    m = Image.new("L", (size[0] * k, size[1] * k), 0)
    ImageDraw.Draw(m).rounded_rectangle([v * k for v in box], r * k, fill=255)
    return m.resize(size, Image.LANCZOS)


def panel(img: Image.Image, box, r: int, colour) -> None:
    layer = Image.new("RGBA", img.size, tuple(colour) + (255,))
    layer.putalpha(_aa_round(img.size, box, r))
    img.alpha_composite(layer)


def glow(img: Image.Image, cx, cy, rx, ry, colour, strength: float = 0.8, blur: int = 90, clip=None) -> None:
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * strength))
    if clip is not None:
        x0, y0, x1, y1, r = clip
        m = Image.fromarray((np.asarray(m, dtype=float) * np.asarray(_aa_round(img.size, (x0, y0, x1, y1), r), dtype=float) / 255).astype("uint8"))
    layer = Image.new("RGBA", img.size, tuple(colour) + (255,))
    layer.putalpha(m)
    img.alpha_composite(layer)


def card(img: Image.Image, box, r: int, theme: str, shadow: float = 1.0) -> None:
    """A floating white card: a soft wide shadow, a hairline edge."""
    T = THEME[theme]
    x0, y0, x1, y1 = box
    sh = Image.new("L", img.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 14, x1, y1 + 14), r, fill=255)
    sh = sh.filter(ImageFilter.GaussianBlur(30)).point(lambda v: int(v * (0.14 if theme == "light" else 0.5) * shadow))
    s_layer = Image.new("RGBA", img.size, (30, 50, 110, 255) if theme == "light" else (0, 0, 0, 255))
    s_layer.putalpha(sh)
    img.alpha_composite(s_layer)
    panel(img, box, r, T["card_line"])
    panel(img, (x0 + 1.5, y0 + 1.5, x1 - 1.5, y1 - 1.5), r - 1, T["card"])


def pill(img: Image.Image, box, theme: str, label: str, size: int = 22, fill=None, colour=None, weight="Semibold") -> None:
    T = THEME[theme]
    x0, y0, x1, y1 = box
    if fill == "gradient":
        g = gradient_fill(Image.new("L", (int(x1 - x0), int(y1 - y0)), 255), (90, 150, 250) if theme == "light" else T["g1"], (40, 100, 230) if theme == "light" else T["g2"])
        g.putalpha(_aa_round((int(x1 - x0), int(y1 - y0)), (0, 0, int(x1 - x0) - 1, int(y1 - y0) - 1), int(y1 - y0) // 2))
        img.alpha_composite(g, (int(x0), int(y0)))
        colour = colour or (255, 255, 255)
    else:
        panel(img, box, (y1 - y0) // 2, fill or T["chip"])
    text(img, ((x0 + x1) / 2, (y0 + y1) / 2), label, size, colour or T["ink"], weight, anchor="mm")


def headline(img: Image.Image, y: int, s: str, theme: str, size: int = 56, weight: str = "Semibold") -> int:
    text(img, (W / 2, y), s, size, THEME[theme]["ink"], weight, anchor="mt")
    return y + int(size * 1.25)


def para(img: Image.Image, x: int, y: int, s: str, theme: str, size: int = 24, maxw: int = 900, centre: bool = True,
         colour=None, weight: str = "Regular", lh: float = 1.5) -> int:
    for ln in wrap(s, size, maxw, weight):
        if centre:
            text(img, (x, y), ln, size, colour or THEME[theme]["sub"], weight, anchor="mt")
        else:
            text(img, (x, y), ln, size, colour or THEME[theme]["sub"], weight)
        y += int(size * lh)
    return y


def columns(img: Image.Image, y: int, items, theme: str, x0: int = 60, x1: int = W - 60, gap: int = 48,
            title_size: int = 32, body_size: int = 21) -> int:
    """Gemini-style rows: a bold title over a few lines of grey text, no boxes."""
    n = len(items)
    cw = (x1 - x0 - gap * (n - 1)) // n
    bottom = y
    for i, (title, body) in enumerate(items):
        x = x0 + i * (cw + gap)
        text(img, (x, y), title, title_size, THEME[theme]["ink"], "Semibold")
        yy = para(img, x, y + int(title_size * 1.55), body, theme, body_size, cw, centre=False, lh=1.55)
        bottom = max(bottom, yy)
    return bottom


def bullets(img: Image.Image, x: int, y: int, items, theme: str, size: int = 24) -> int:
    for it in items:
        ImageDraw.Draw(img).ellipse((x, y + size * 0.42, x + 7, y + size * 0.42 + 7), fill=THEME[theme]["ink"])
        text(img, (x + 24, y), it, size, THEME[theme]["ink"])
        y += int(size * 1.6)
    return y


def canvas(h: int, theme: str) -> Image.Image:
    return Image.new("RGBA", (W, h), THEME[theme]["page"] + (255,))


def glow_panel(img: Image.Image, box, theme: str, r: int = 44, centre=None, rx=None, ry=None) -> None:
    """A light rounded panel with a soft blue cloud in it (the product-moment backdrop)."""
    T = THEME[theme]
    x0, y0, x1, y1 = box
    panel(img, box, r, T["panel"])
    cx, cy = centre or ((x0 + x1) / 2, (y0 + y1) / 2)
    glow(img, cx, cy, rx or (x1 - x0) * 0.32, ry or (y1 - y0) * 0.34, T["glow"], 0.9 if theme == "light" else 0.7, 80, clip=(x0, y0, x1, y1, r))
