"""Mickey's type, as docs/BRAND.md sets it: the name "Mickey" always in Mickey's own lettering (the final wordmark, a brush
M and a microphone for the dot of the i), every other word in Bahnschrift (SemiBold for headlines, Regular for text), with
Segoe UI or DejaVu where Bahnschrift isn't installed. Drawn with Pillow, so it looks the same in every window."""
from __future__ import annotations

import functools
import os
import sys
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

ICONS = Path(__file__).resolve().parent / "icons"
_FILES = (r"C:\Windows\Fonts\bahnschrift.ttf", r"C:\Windows\Fonts\segoeui.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
_BOLD_FALLBACK = (r"C:\Windows\Fonts\segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def _rgb(c: str) -> tuple:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


@functools.lru_cache(maxsize=64)
def font(px: int, weight: str = "Regular"):
    """Bahnschrift at `px` pixels; weight "Regular", "SemiBold" or "Bold"."""
    from . import fonts
    path = fonts.find(*_FILES)
    if path is not None:
        ft = ImageFont.truetype(path, px)
        if os.path.basename(path).lower() == "bahnschrift.ttf":
            try:
                ft.set_variation_by_name(weight)
            except Exception:  # noqa: BLE001
                pass
            return ft
        if weight != "Regular":
            bold = fonts.find(*_BOLD_FALLBACK)
            if bold is not None:
                return ImageFont.truetype(bold, px)
        return ft
    return ImageFont.load_default()


def family() -> str:
    """The Tk font family name for the same type (for Tk text that can't be an image, like a text field)."""
    from . import fonts
    if fonts.find("bahnschrift.ttf"):
        return "Bahnschrift"
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return "Helvetica Neue"
    return "DejaVu Sans"


def text(s: str, px: int, colour: str, weight: str = "Regular", halo: Optional[str] = None) -> Image.Image:
    """`s` as a see-through image. `halo` adds a soft glow of that colour round the letters (no box), so words stay
    readable floating over any desktop."""
    f = font(px, weight)
    l, t, r, b = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), s, font=f)
    pad = max(2, px // 3) if halo else 1
    w, h = r - l + 2 * pad, b - t + 2 * pad
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((pad - l, pad - t), s, font=f, fill=255)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if halo:
        from PIL import ImageFilter
        glow = mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(max(2, px // 6)))
        g = Image.new("RGBA", (w, h), _rgb(halo) + (0,))
        g.putalpha(glow.point(lambda v: int(min(255, v * 1.6) * 0.75)))
        out.alpha_composite(g)
    ink = Image.new("RGBA", (w, h), _rgb(colour) + (0,))
    ink.putalpha(mask)
    out.alpha_composite(ink)
    return out


@functools.lru_cache(maxsize=1)
def _word() -> Image.Image:
    return Image.open(ICONS / "welcome_word.png").convert("RGBA")


def wordmark(height: int, colours: tuple = ("#2660de", "#162c6e")) -> Image.Image:
    """"Mickey" in its own lettering, `height` px tall, filled with a left-to-right gradient (one colour: pass it twice)."""
    w = _word()
    w = w.resize((max(1, int(w.width * height / w.height)), height), Image.LANCZOS)
    a, b = _rgb(colours[0]), _rgb(colours[-1])
    row = Image.new("RGB", (w.width, 1))
    row.putdata([tuple(int(a[k] + (b[k] - a[k]) * x / max(1, w.width - 1)) for k in range(3)) for x in range(w.width)])
    out = row.resize((w.width, height)).convert("RGBA")
    out.putalpha(w.getchannel("A"))
    return out


def with_halo(img: Image.Image, colour: str, px: int) -> Image.Image:
    """A soft glow of `colour` round what is drawn (no box), so it reads over any wallpaper."""
    from PIL import ImageFilter
    pad = px * 2
    out = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    a = Image.new("L", out.size, 0)
    a.paste(img.getchannel("A"), (pad, pad))
    glow = a.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(px))
    g = Image.new("RGBA", out.size, _rgb(colour) + (0,))
    g.putalpha(glow.point(lambda v: int(min(255, v * 1.6) * 0.75)))
    out.alpha_composite(g)
    out.alpha_composite(img, (pad, pad))
    return out


def meet_mickey(height: int, c: dict, halo: Optional[str] = None) -> Image.Image:
    """"Meet" in Bahnschrift and "Mickey" in its lettering, both in the blue gradient: the README's and the website's title."""
    meet = text("Meet", int(height * 0.62), c["g1"], "SemiBold")
    word = wordmark(height, (c["g2"], c["g3"]))
    gap = int(height * 0.22)
    out = Image.new("RGBA", (meet.width + gap + word.width, max(meet.height, word.height)), (0, 0, 0, 0))
    out.alpha_composite(meet, (0, out.height - meet.height - int(height * 0.12)))
    out.alpha_composite(word, (meet.width + gap, 0))
    return with_halo(out, halo, max(3, height // 10)) if halo else out
