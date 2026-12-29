"""Frosted glass for every surface of the overlay: the bar you type in, the status pill, the plan and confirm cards and the toast.

Tk cannot blur what is behind a window, so the glass is made the way a camera would: just before a surface appears, the screen
under it is captured, and the picture becomes the window's background. Inside the panel it is blurred, tinted and given a sheen
and a light rim (frosted glass); outside the rounded corners the capture is left sharp, with a soft shadow on top, so the corners
are round and the shadow falls on the real desktop although the window itself is a plain rectangle. Mickey's own windows are
excluded from screen capture on Windows (WDA_EXCLUDEFROMCAPTURE), so a surface never captures itself.

When the screen can't be captured (Wayland, a locked session, an error), the panel is a soft gradient in the same colours.

Everything here is pure drawing (Pillow), so it is tested and previewed without a display: `python -m mickey.ui.glassui` writes
a preview of every surface to glass_preview.png.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

SHADOW = 18          # room round a panel for its shadow, in pixels
RADIUS = 18          # the panel's corner radius


@dataclass(frozen=True)
class Look:
    """The glass for one theme. Colours are RGB tuples; alphas 0..255."""
    tint: tuple          # the colour laid over the blurred backdrop
    tint_a: int
    rim: tuple           # the thin light edge
    rim_a: int
    hair: tuple          # a hairline just outside the rim, so the panel separates from a busy desktop
    hair_a: int
    sheen_a: int         # the light across the top of the panel
    shadow_a: int
    text: str            # Tk colours for what is drawn on the glass
    subtle: str
    faint: str
    accent: str          # Mickey blue (the README and website's gradient)
    accent2: str
    ok: str
    warn: str
    danger: str
    chip: str            # the fill of a small control sitting on the glass
    chip_line: str
    fallback_top: tuple  # the gradient used when there is no backdrop
    fallback_bottom: tuple


DARK = Look(tint=(18, 19, 24), tint_a=172, rim=(255, 255, 255), rim_a=46, hair=(0, 0, 0), hair_a=90, sheen_a=26, shadow_a=120,
            text="#f4f6fb", subtle="#b3bac8", faint="#818999", accent="#5b9dff", accent2="#9cc2ff",
            ok="#4cc38a", warn="#ff9a5c", danger="#ff6b6b", chip="#2a2d36", chip_line="#3a3e4a",
            fallback_top=(40, 42, 52), fallback_bottom=(20, 21, 27))
LIGHT = Look(tint=(250, 251, 254), tint_a=205, rim=(255, 255, 255), rim_a=200, hair=(16, 24, 40), hair_a=34, sheen_a=60,
             shadow_a=70, text="#101828", subtle="#4f5869", faint="#7a8395", accent="#2f6fe4", accent2="#6aa0ff",
             ok="#1f9d63", warn="#c2521f", danger="#d64545", chip="#eef1f7", chip_line="#dde2ec",
             fallback_top=(252, 253, 255), fallback_bottom=(236, 240, 247))


def look(theme: str) -> Look:
    return LIGHT if theme == "light" else DARK


def _hex(rgb: tuple) -> str:
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb[:3])


# ------------------------------------------------------------------------------------------------------------------- capture
def capture(x: int, y: int, w: int, h: int) -> Optional[Image.Image]:
    """The screen in the rectangle, as RGB, or None when it can't be read (no display, Wayland, a locked session)."""
    if w <= 0 or h <= 0:
        return None
    if sys.platform.startswith("linux") and (os.environ.get("XDG_SESSION_TYPE") or "").lower() == "wayland":
        return None
    try:
        from PIL import ImageGrab
        kw = {"all_screens": True} if sys.platform == "win32" else {}
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h), **kw)
        return img.convert("RGB") if img.size == (w, h) else img.convert("RGB").resize((w, h))
    except Exception:  # noqa: BLE001 -- the gradient fallback is drawn instead
        return None


# ------------------------------------------------------------------------------------------------------------------- the glass
def _round_mask(size: tuple, box: tuple, radius: int, k: int = 3) -> Image.Image:
    """An anti-aliased rounded rectangle (drawn at k x and scaled down)."""
    w, h = size
    m = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(m).rounded_rectangle([c * k for c in box], radius=radius * k, fill=255)
    return m.resize((w, h), Image.LANCZOS)


def panel(w: int, h: int, theme: str = "dark", backdrop: Optional[Image.Image] = None, radius: int = RADIUS,
          margin: int = SHADOW, tint: Optional[tuple] = None) -> Image.Image:
    """The background of a surface `w` x `h` (the panel), drawn inside a margin for the shadow, as an RGB image of
    (w + 2 margin) x (h + 2 margin). `backdrop` is the screen under that whole area; without one, a gradient is used.
    `tint` replaces the theme's tint colour (a warning card is tinted warm, for example)."""
    lk = look(theme)
    W, H = w + 2 * margin, h + 2 * margin
    box = (margin, margin, margin + w - 1, margin + h - 1)
    if backdrop is None:
        g = Image.linear_gradient("L").resize((W, H))
        base = Image.composite(Image.new("RGB", (W, H), lk.fallback_bottom), Image.new("RGB", (W, H), lk.fallback_top), g)
        outside = None
    else:
        base = backdrop.convert("RGB").resize((W, H)) if backdrop.size != (W, H) else backdrop.convert("RGB")
        outside = base.copy()
    # inside: blur, a little more colour (glass makes colours richer), then the tint
    frost = base.filter(ImageFilter.GaussianBlur(36)) if backdrop is not None else base
    if backdrop is not None:
        frost = ImageEnhance.Color(frost).enhance(1.25)
    col = tint or lk.tint
    if backdrop is not None:
        # adaptive, area by area: dark glass gets denser where the content behind is bright, light glass where it is dark,
        # so a surface reads the same over a white document and a dark wallpaper (and its text keeps its contrast)
        lo, hi = lk.tint_a, 236
        lum = frost.convert("L")
        if theme == "light":
            lum = lum.point(lambda p: 255 - p)
        frost = Image.composite(Image.new("RGB", (W, H), col), frost, lum.point(lambda p: int(lo + p / 255 * (hi - lo))))
    if backdrop is not None:
        frost = _grain(frost)
    # the sheen: light falling from the top, fading out by the middle
    sheen = Image.linear_gradient("L").rotate(180).resize((W, H)).point(lambda p: max(0, int((p - 128) * 2 * lk.sheen_a / 255)))
    frost.paste(Image.new("RGB", (W, H), (255, 255, 255)), (0, 0), sheen)
    mask = _round_mask((W, H), box, radius)
    if outside is None:
        out = Image.new("RGB", (W, H), lk.fallback_bottom)
        out = Image.composite(frost, out, mask)
    else:
        sh = Image.new("L", (W, H), 0)
        ImageDraw.Draw(sh).rounded_rectangle([box[0], box[1] + 6, box[2], box[3] + 6], radius=radius, fill=lk.shadow_a)
        sh = sh.filter(ImageFilter.GaussianBlur(10))
        outside.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), sh)
        out = Image.composite(frost, outside, mask)
    # the hairline outside and the light rim inside
    hair = ImageChops.subtract(_round_mask((W, H), (box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1), radius + 1), mask)
    out.paste(Image.new("RGB", (W, H), lk.hair), (0, 0), hair.point(lambda p: p * lk.hair_a // 255))
    inner = _round_mask((W, H), (box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1), radius - 1)
    rim = ImageChops.subtract(mask, inner)
    top = Image.linear_gradient("L").rotate(180).resize((W, H)).point(lambda p: 90 + p * 165 // 255)   # brighter at the top
    out.paste(Image.new("RGB", (W, H), lk.rim), (0, 0), ImageChops.multiply(rim, top).point(lambda p: p * lk.rim_a // 255))
    return out


def _grain(img: Image.Image) -> Image.Image:
    """A whisper of noise, so the blur reads as frosted glass rather than a smudge (and never bands)."""
    n = Image.effect_noise(img.size, 18).convert("RGB")
    return Image.blend(img, n, 0.025)


def colour_at(img: Image.Image, box: tuple) -> str:
    """The average colour of a region of a drawn panel, as a Tk colour: the background for a widget sitting on the glass
    (an Entry can't be see-through, but on frosted glass one flat colour is all the eye expects)."""
    region = img.crop(box).resize((1, 1), Image.BOX)
    return _hex(region.getpixel((0, 0)))


# ------------------------------------------------------------------------------------------------------------------- small parts
def pill_button(w: int, h: int, theme: str, primary: bool, danger: bool = False, k: int = 3) -> Image.Image:
    """A rounded button as RGBA: primary is Mickey's blue gradient (red when it does something that can't be undone),
    the other is a quiet glass chip with a hairline."""
    lk = look(theme)
    W, H = w * k, h * k
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, W - 1, H - 1], radius=H // 2, fill=255)
    if primary:
        a, b = ((232, 90, 90), (255, 128, 110)) if danger else (_rgb(lk.accent), _rgb(lk.accent2))
        g = Image.linear_gradient("L").rotate(90).resize((W, H))
        fill = Image.composite(Image.new("RGB", (W, H), b), Image.new("RGB", (W, H), a), g).convert("RGBA")
        hl = Image.linear_gradient("L").rotate(180).resize((W, H)).point(lambda p: max(0, (p - 150) // 2))
        fill.paste(Image.new("RGBA", (W, H), (255, 255, 255, 255)), (0, 0), hl)
    else:
        fill = Image.new("RGBA", (W, H), _rgb(lk.chip) + (235,))
        line = Image.new("L", (W, H), 0)
        ImageDraw.Draw(line).rounded_rectangle([0, 0, W - 1, H - 1], radius=H // 2, outline=255, width=k)
        fill.paste(Image.new("RGBA", (W, H), _rgb(lk.chip_line) + (255,)), (0, 0), line)
    fill.putalpha(ImageChops.multiply(fill.getchannel("A"), m))
    return fill.resize((w, h), Image.LANCZOS)


def number_chip(n: int, d: int, theme: str, font: Optional[ImageFont.FreeTypeFont] = None, k: int = 3,
                accent: bool = False) -> Image.Image:
    """A small circle with a step number, for the plan (accent: a blue ring and number, Google's stepper)."""
    lk = look(theme)
    img = Image.new("RGBA", (d * k, d * k), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    line, ink = (lk.accent, lk.accent) if accent else (lk.chip_line, lk.subtle)
    fill = _rgb(lk.chip) + (255,) if not accent else (_rgb(lk.accent) + (40,))
    dr.ellipse([k, k, d * k - 1 - k, d * k - 1 - k], fill=fill, outline=_rgb(line) + (255,), width=int(1.5 * k))
    f = font or _font(int(d * 0.5) * k, bold=accent)
    dr.text((d * k / 2, d * k / 2), str(n), font=f, fill=_rgb(ink) + (255,), anchor="mm")
    return img.resize((d, d), Image.LANCZOS)


SOLID = {"dark": (27, 29, 36), "light": (246, 248, 252)}


def solid_key(theme: str) -> tuple:
    """The colour that Windows treats as see-through for a solid panel: one level off the panel's own colour, so the
    anti-aliased edge (a blend of the two) is invisible against the panel and the screen shows through outside it."""
    r, g, b = SOLID["light" if theme == "light" else "dark"]
    return (r, g, b - 1) if b > 0 else (r, g, b + 1)


def solid_panel(w: int, h: int, theme: str = "dark", radius: int = RADIUS, margin: int = SHADOW) -> Image.Image:
    """A flat rounded panel, w x h inside a margin, on the see-through key colour. No picture of the screen is
    taken, so nothing behind it can ever go stale and bleed through (the Mickey bar uses this)."""
    lk = look(theme)
    W, H = w + 2 * margin, h + 2 * margin
    k = 3
    key = solid_key(theme)
    fill = SOLID["light" if theme == "light" else "dark"]
    m = Image.new("L", (W * k, H * k), 0)
    ImageDraw.Draw(m).rounded_rectangle([margin * k, margin * k, (margin + w) * k - 1, (margin + h) * k - 1],
                                        radius=radius * k, fill=255)
    m = m.resize((W, H), Image.LANCZOS)
    out = Image.composite(Image.new("RGB", (W, H), fill), Image.new("RGB", (W, H), key), m)
    # a hairline round the edge, so the pill reads on a light page and a dark one
    ring = Image.new("L", (W * k, H * k), 0)
    ImageDraw.Draw(ring).rounded_rectangle([margin * k, margin * k, (margin + w) * k - 1, (margin + h) * k - 1],
                                           radius=radius * k, outline=255, width=k)
    ring = ring.resize((W, H), Image.LANCZOS)
    rim = (255, 255, 255) if theme != "light" else (16, 24, 40)
    out.paste(Image.new("RGB", (W, H), rim), (0, 0), ring.point(lambda p: int(p * (0.16 if theme != "light" else 0.18))))
    return out


def solid_badge(img: Image.Image, cx: float, cy: float, r: float, theme: str) -> None:
    """A small round badge drawn into a solid panel's own picture (so it is part of the same window): the panel's
    colour with the same hairline round it. Smooth edges, and nothing extra to keep in step with the screen behind."""
    k = 4
    x0, y0 = int(cx - r - 3), int(cy - r - 3)
    w = h = int(2 * r + 7)
    fill = SOLID["light" if theme == "light" else "dark"]
    m = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(m).ellipse([(cx - r - x0) * k, (cy - r - y0) * k, (cx + r - x0) * k, (cy + r - y0) * k], fill=255)
    m = m.resize((w, h), Image.LANCZOS)
    ring = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(ring).ellipse([(cx - r - x0) * k, (cy - r - y0) * k, (cx + r - x0) * k, (cy + r - y0) * k], outline=255, width=k)
    ring = ring.resize((w, h), Image.LANCZOS)
    rim = (255, 255, 255) if theme != "light" else (16, 24, 40)
    region = img.crop((x0, y0, x0 + w, y0 + h))
    region.paste(Image.new("RGB", (w, h), fill), (0, 0), m)
    region.paste(Image.new("RGB", (w, h), rim), (0, 0), ring.point(lambda p: int(p * (0.16 if theme != "light" else 0.18))))
    img.paste(region, (x0, y0))


def _rgb(c: str) -> tuple:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _font(px: int, bold: bool = False):
    from . import fonts
    if bold:
        names = ["segoeuib.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf",
                 "FreeSansBold.ttf", "Ubuntu-B.ttf", "NotoSans-Bold.ttf", "arialbd.ttf"]
    else:
        names = ["SegUIVar.ttf", "segoeui.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf",
                 "FreeSans.ttf", "Ubuntu-R.ttf", "NotoSans-Regular.ttf", "arial.ttf"]
    return fonts.load(names, px)


# ------------------------------------------------------------------------------------------------------------------- inlays
FIELD = {"dark": "#23262e", "light": "#ffffff"}


def field(img: Image.Image, box: tuple, theme: str, radius: Optional[int] = None, focus: bool = False,
          line_colour: Optional[str] = None) -> None:
    """Draws an input field into a panel image, in place: a lighter rounded inlay with a hairline (accent when focused).
    The field's fill is opaque, so the Entry laid on top of it (colour_at) matches it exactly."""
    lk = look(theme)
    x0, y0, x1, y1 = [int(v) for v in box]
    r = radius if radius is not None else (y1 - y0) // 2
    k = 3
    w, h = x1 - x0, y1 - y0
    m = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=r * k, fill=255)
    m = m.resize((w, h), Image.LANCZOS)
    # a solid surface (Google's input fields are), so the Entry on it matches whatever is behind the glass
    fill = FIELD["light" if theme == "light" else "dark"]
    region = img.crop((x0, y0, x1, y1))
    region = Image.composite(Image.new("RGB", (w, h), _rgb(fill)), region, m)
    line = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(line).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=r * k, outline=255, width=int(1.4 * k) if focus else k)
    line = line.resize((w, h), Image.LANCZOS)
    col = _rgb(line_colour or lk.accent) if (focus or line_colour) else ((255, 255, 255) if theme == "dark" else (16, 24, 40))
    la = 0.95 if line_colour else 0.85 if focus else (0.10 if theme == "dark" else 0.10)
    if line_colour:                       # a state colour: a slightly thicker line so it reads at a glance
        line = Image.new("L", (w * k, h * k), 0)
        ImageDraw.Draw(line).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=r * k, outline=255, width=int(2 * k))
        line = line.resize((w, h), Image.LANCZOS)
    region.paste(Image.new("RGB", (w, h), col), (0, 0), line.point(lambda p: int(p * la)))
    img.paste(region, (x0, y0))


def disc(img: Image.Image, cx: float, cy: float, d: int, colour: str, alpha: float = 1.0, k: int = 3) -> None:
    """A filled circle drawn into a panel image, in place (the tinted circle behind an icon)."""
    x0, y0 = int(cx - d / 2), int(cy - d / 2)
    m = Image.new("L", (d * k, d * k), 0)
    ImageDraw.Draw(m).ellipse([0, 0, d * k - 1, d * k - 1], fill=int(255 * alpha))
    m = m.resize((d, d), Image.LANCZOS)
    img.paste(Image.new("RGB", (d, d), _rgb(colour)), (x0, y0), m)


def mix(a: str, b: str, t: float) -> str:
    """Tk colour between a and b."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(round(x + (y - x) * t) for x, y in zip(ra, rb)))


# ------------------------------------------------------------------------------------------------------------------- glow
GLOW = {"dark": ["#3a86ff", "#7cc4ff", "#a78bfa", "#38bdf8", "#3a86ff"],
        "light": ["#2563eb", "#3b82f6", "#8b5cf6", "#0ea5e9", "#2563eb"],
        # always listen: purple, blue, pink and green, drifting slowly round the edge
        "aurora": ["#a855f7", "#3b82f6", "#ec4899", "#22c55e", "#a855f7"],
        "aurora-light": ["#9333ea", "#2563eb", "#db2777", "#16a34a", "#9333ea"]}


class Glow:
    """A light that runs round the panel's edge, in Mickey's blues with a touch of violet: it says "I'm listening" or
    "I'm writing down what you said". `frame(phase)` returns the panel with the glow at that point of its turn."""

    def __init__(self, base: Image.Image, w: int, h: int, theme: str = "dark", radius: int = RADIUS, margin: int = SHADOW,
                 palette: Optional[str] = None, strength: float = 1.0):
        import numpy as np
        self.np = np
        W, H = base.size
        box = (margin, margin, margin + w - 1, margin + h - 1)
        yy, xx = np.mgrid[0:H, 0:W]
        self.ang = (np.arctan2((yy - H / 2) * (W / max(1, H)), xx - W / 2) / (2 * np.pi)) % 1.0
        outer = np.asarray(_round_mask((W, H), (box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6), radius + 6), float) / 255
        inner = np.asarray(_round_mask((W, H), (box[0] + 2, box[1] + 2, box[2] - 2, box[3] - 2), max(1, radius - 2)), float) / 255
        edge = np.asarray(_round_mask((W, H), box, radius), float) / 255
        halo = Image.fromarray((np.clip(outer - inner, 0, 1) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(4))
        line = np.clip(edge - inner, 0, 1)
        self.alpha = np.clip(np.asarray(halo, float) / 255 * 0.55 + line * 0.95, 0, 1) * strength
        self.base = np.asarray(base.convert("RGB"), float)
        key = palette or "dark"
        if theme == "light":
            key = {"dark": "light", "aurora": "aurora-light"}.get(key, key)
        cols = [_rgb(c) for c in GLOW[key]]
        self.pal = np.array(cols, float)

    def frame(self, phase: float) -> Image.Image:
        np = self.np
        t = (self.ang + phase) % 1.0
        n = len(self.pal) - 1
        f = t * n
        i = np.clip(f.astype(int), 0, n - 1)
        u = (f - i)[..., None]
        col = self.pal[i] * (1 - u) + self.pal[i + 1] * u
        pulse = 0.65 + 0.35 * np.cos(2 * np.pi * (t * 2 - phase * 3))
        a = (self.alpha * pulse)[..., None]
        out = self.base * (1 - a) + col * a
        return Image.fromarray(np.clip(out, 0, 255).astype("uint8"), "RGB")


def morph_frame(final: Image.Image, back: Image.Image, rect: tuple, radius: float, theme: str) -> Image.Image:
    """One frame of a surface growing out of another: the finished glass shows only inside `rect` (a rounded rectangle in
    the image's coordinates), the real screen everywhere else, with the light rim on the growing edge."""
    lk = look(theme)
    W, H = final.size
    x0, y0, x1, y1 = [int(round(v)) for v in rect]
    r = int(max(2, min(radius, (y1 - y0) / 2, (x1 - x0) / 2)))
    mask = _round_mask((W, H), (x0, y0, x1, y1), r, k=2)
    base = back.convert("RGB").resize((W, H)) if back.size != (W, H) else back.convert("RGB")
    out = Image.composite(final, base, mask)
    inner = _round_mask((W, H), (x0 + 1, y0 + 1, x1 - 1, y1 - 1), max(1, r - 1), k=2)
    rim = ImageChops.subtract(mask, inner)
    out.paste(Image.new("RGB", (W, H), lk.rim), (0, 0), rim.point(lambda p: p * lk.rim_a // 255))
    return out


# ------------------------------------------------------------------------------------------------------------------- icons
# Segoe Fluent Icons (Windows 11) and Segoe MDL2 Assets (Windows 10) share these code points; elsewhere a plain character
ICON = {"send": ("\ue724", "➜"), "ear": ("\ue720", "●"), "mic": ("\ue720", "●"), "stop": ("\ue71a", "■"), "close": ("\ue711", "✕"),
        "check": ("\ue73e", "✓"), "like": ("\ue8e1", "+"), "dislike": ("\ue8e0", "−"), "warning": ("\ue7ba", "!"),
        "list": ("\ue8fd", "≡"), "help": ("\ue897", "?"), "history": ("\ue81c", "↺"), "bulb": ("\uea80", "•"),
        "delete": ("\ue74d", "✕"), "pin": ("\ue718", "•"), "sparkle": ("\ue945", "✦"),
        "lock": ("\ue72e", "■"), "unlock": ("\ue785", "□"), "eye": ("\ue7b3", "◉")}


def icon(name: str, have_icon_font: bool) -> str:
    a, b = ICON.get(name, ("", ""))
    return a if have_icon_font else b


# ------------------------------------------------------------------------------------------------------------------- motion
def reveal(text: str, step: int) -> str:
    """The first `step` words of `text`, for the transcription flowing into the bar word by word."""
    words = text.split(" ")
    return " ".join(words[:max(0, step)])


def wave(level: float, t: float, n: int = 5) -> list[float]:
    """Heights (0..1) of the listening bars at time t for a microphone level 0..1: they follow the voice, each a little
    out of step with the next, and never quite flat, so you can see it is listening even in a quiet room."""
    import math
    lv = max(0.0, min(1.0, level))
    out = []
    for i in range(n):
        sway = 0.55 + 0.45 * math.sin(t * 8.0 + i * 1.3)
        centre = 1.0 - abs(i - (n - 1) / 2) / n          # the middle bars reach higher
        out.append(max(0.16, min(1.0, 0.16 + lv * sway * (0.6 + 0.4 * centre) * 1.25)))
    return out


if __name__ == "__main__":
    # a preview of the glass over a busy, colourful "desktop", in both looks
    W, H = 760, 560
    desk = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(desk)
    for i in range(0, W, 38):
        d.rectangle([i, 0, i + 19, H], fill=(40 + i % 200, 90, 200 - i % 150))
    d.ellipse([80, 60, 380, 360], fill=(255, 180, 60))
    d.text((420, 120), "Invoices  INV-1001  INV-1002  INV-1003", fill=(255, 255, 255), font=_font(22))
    sheet = Image.new("RGB", (W * 2, H), (0, 0, 0))
    for j, theme in enumerate(("dark", "light")):
        img = desk.copy()
        for (x, y, w, h) in ((60, 70, 560, 118), (90, 260, 340, 52), (380, 340, 330, 160)):
            back = img.crop((x - SHADOW, y - SHADOW, x + w + SHADOW, y + h + SHADOW))
            img.paste(panel(w, h, theme, back), (x - SHADOW, y - SHADOW))
            b = pill_button(120, 34, theme, True)
            img.paste(b, (x + w - 136, y + h - 50), b)
        sheet.paste(img, (j * W, 0))
    sheet.save("glass_preview.png")
    print("wrote glass_preview.png")
