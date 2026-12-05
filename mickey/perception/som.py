"""Set-of-Mark: draws numbered labels on a screenshot so a vision model picks "#14" instead of guessing coordinates.

It turns coordinate regression into multiple choice, which is faster, more accurate, and works with smaller models.
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from ..core.types import Element, Rect

_PALETTE = [(230, 57, 70), (29, 120, 220), (42, 157, 80), (240, 140, 0), (142, 68, 173), (0, 150, 160)]


def render(image: Image.Image, elements: list[Element], origin: tuple[int, int], max_marks: int = 120) -> Image.Image:
    img = image.convert("RGB").copy()
    d = ImageDraw.Draw(img, "RGBA")
    try:
        font = ImageFont.load_default(size=13)
    except TypeError:
        font = ImageFont.load_default()
    for el in elements[:max_marks]:
        if not el.mark:
            continue
        c = _PALETTE[el.mark % len(_PALETTE)]
        r = el.rect.offset(-origin[0], -origin[1])
        d.rectangle((r.left, r.top, r.right, r.bottom), outline=c + (220,), width=2)
        label = str(el.mark)
        tw = 8 * len(label) + 6
        lx, ly = max(0, r.left), max(0, r.top - 16)
        d.rectangle((lx, ly, lx + tw, ly + 16), fill=c + (235,))
        d.text((lx + 3, ly + 1), label, fill=(255, 255, 255), font=font)
    return img


def crop_window(image: Image.Image, window_rect: Rect, screen_origin: tuple[int, int] = (0, 0)) -> Image.Image:
    l, t = window_rect.left - screen_origin[0], window_rect.top - screen_origin[1]
    return image.crop((l, t, l + window_rect.width, t + window_rect.height))
