"""Soft cloud backgrounds and frosted-glass cards for the README pictures, drawn from code (Pillow and numpy, build time only).

`clouds()` is a smooth, grain-dithered sky: near-white and cool grey in the light look, deep slate and indigo in the dark look.
`glass()` lays a frosted card on top of whatever is already drawn: the backdrop is blurred, tinted, lit from the top and edged with a
thin bright line, so the cloud shows through it softly. `band()` is a divider: a cloud puff with a small glass pick, transparent at
the edges so it sits on a white or a black page alike."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio as st  # noqa: E402

CLOUD = {
    "light": dict(base=(244, 247, 253), blobs=[
        (0.02, 0.02, 0.46, (255, 255, 255)), (0.50, -0.02, 0.34, (205, 222, 250)), (1.02, 0.06, 0.40, (226, 214, 250)),
        (0.06, 1.02, 0.40, (200, 230, 246)), (0.84, 0.98, 0.42, (255, 255, 255)), (0.56, 0.52, 0.36, (236, 243, 254)),
        (1.04, 0.58, 0.30, (208, 226, 252)), (-0.04, 0.48, 0.30, (250, 250, 255)), (0.28, 0.74, 0.24, (255, 232, 218)),
        (0.74, 0.30, 0.22, (222, 238, 252))]),
    "dark": dict(base=(9, 11, 16), blobs=[
        (0.04, 0.04, 0.44, (30, 42, 78)), (0.52, -0.02, 0.30, (13, 16, 24)), (1.02, 0.08, 0.38, (48, 36, 88)),
        (0.10, 1.02, 0.38, (16, 54, 66)), (0.82, 0.98, 0.40, (36, 42, 86)), (0.56, 0.52, 0.34, (15, 18, 28)),
        (1.04, 0.58, 0.28, (34, 30, 70)), (-0.04, 0.48, 0.28, (20, 30, 52)), (0.30, 0.74, 0.22, (46, 28, 40))]),
}
INK = {"light": (22, 26, 36), "dark": (240, 244, 250)}
SUB = {"light": (78, 88, 104), "dark": (176, 186, 202)}
FAINT = {"light": (120, 130, 146), "dark": (130, 142, 160)}
ACCENT = {"light": (58, 110, 220), "dark": (130, 170, 255)}


def clouds(w: int, h: int, theme: str, seed: int = 5) -> Image.Image:
    c = CLOUD[theme]
    return st.mesh(w, h, c["blobs"], base=c["base"], grain=1.4, seed=seed).convert("RGBA")


def _round_mask(size, box, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle(box, r, fill=255)
    return m


def glass(img: Image.Image, box, r: int, theme: str, tint: float = 1.0, shadow: bool = True) -> None:
    """Draw a frosted glass card over `img` (RGBA, edited in place)."""
    x0, y0, x1, y1 = (int(v) for v in box)
    light = theme == "light"
    if shadow:
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 10, x1, y1 + 10), r, fill=(52, 72, 120, 54) if light else (0, 0, 0, 150))
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(24)))
    pad = 40
    cx0, cy0, cx1, cy1 = max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad)
    region = img.crop((cx0, cy0, cx1, cy1)).filter(ImageFilter.GaussianBlur(16))
    glassy = region.crop((x0 - cx0, y0 - cy0, x1 - cx0, y1 - cy0))
    w, h = glassy.size
    wash = Image.new("RGBA", (w, h), (255, 255, 255, int((150 if light else 16) * tint)))
    glassy = Image.alpha_composite(glassy, wash)
    top = np.linspace(1.0, 0.0, h)[:, None] ** 1.8 * np.ones((1, w))
    hi = np.dstack([np.full((h, w), 255.0)] * 3 + [top * (95 if light else 26)])
    glassy = Image.alpha_composite(glassy, Image.fromarray(hi.astype("uint8"), "RGBA"))
    m = _round_mask((w, h), (0, 0, w - 1, h - 1), r)
    img.paste(glassy, (x0, y0), m)
    edge = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ed = ImageDraw.Draw(edge)
    ed.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), r, outline=(255, 255, 255, 235 if light else 56), width=2)
    ed.rounded_rectangle((x0 + 2, y0 + 2, x1 - 3, y1 - 3), r - 2, outline=(255, 255, 255, 60 if light else 12), width=1)
    img.alpha_composite(edge)


def icon_tile(img: Image.Image, box, r: int, theme: str, accent=None) -> None:
    """A small glass tile for a line icon."""
    glass(img, box, r, theme, tint=1.25, shadow=False)
    if accent:
        t = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(t).rounded_rectangle(box, r, fill=accent + (46,))
        img.alpha_composite(t)


def band(theme: str, w: int = 1600, h: int = 110, pick: Image.Image | None = None) -> Image.Image:
    """A divider: a hairline that fades out at both ends, a soft glow, and a small glass pill with a pick in the middle."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    light = theme == "light"
    xs = np.arange(w)
    fall = np.clip(1 - np.abs(xs - w / 2) / (w * 0.46), 0, 1) ** 1.4
    line = np.zeros((h, w))
    y = h // 2
    line[y - 1:y + 1, :] = fall[None, :] * (150 if light else 120)
    col = (150, 166, 198) if light else (120, 140, 200)
    layer = np.dstack([np.full((h, w), c, dtype=float) for c in col] + [line]).astype("uint8")
    img.alpha_composite(Image.fromarray(layer, "RGBA"))
    gm = Image.new("L", (w, h), 0)                     # blur the mask, not the colour, so no grey fringe appears
    ImageDraw.Draw(gm).ellipse((w / 2 - 190, h / 2 - 34, w / 2 + 190, h / 2 + 34), fill=255)
    gm = gm.filter(ImageFilter.GaussianBlur(26)).point(lambda v: int(v * (0.30 if light else 0.28)))
    glow = Image.new("RGBA", (w, h), ((196, 214, 250) if light else (70, 90, 170)) + (255,))
    glow.putalpha(gm)
    img.alpha_composite(glow)
    pw, ph = 150, 60
    box = (w // 2 - pw // 2, h // 2 - ph // 2, w // 2 + pw // 2, h // 2 + ph // 2)
    glass(img, box, ph // 2, theme, tint=1.2, shadow=False)
    if pick is not None:
        s = 50
        p = pick.resize((s, int(s * pick.height / pick.width)), Image.LANCZOS)
        img.alpha_composite(p, (w // 2 - p.width // 2, h // 2 - p.height // 2 + 1))
    return img
