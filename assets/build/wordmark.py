"""The word "Mickey": the final lettering (assets/source/mickey-wordmark.png), a brush-style M and a microphone for the dot of
the i. Every place that shows the word (the README's title, the social card, the website's header and title) takes it from
here, so it is the same everywhere.

    mask = word_mask(height_px=200)           # an 'L' image: 255 where there is ink, transparent elsewhere
    mask = word_mask(200, progress=0.5)       # half drawn on, left to right (for animations)

The source is black lettering on white; the ink is lifted off the paper (darkness becomes opacity, so the edges stay smooth)
and cropped to the word. BASELINE is where the letters sit, as a fraction of the mask's height, for lining it up with text.
"""
from __future__ import annotations

import functools
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops

SRC = Path(__file__).resolve().parents[1] / "source" / "mickey-wordmark.png"
PAD = 0.04            # room round the word, as a fraction of the mask's height, on every side
BASELINE = 0.69       # the letters' baseline, from the top of the mask, as a fraction of its height (the y hangs below)


@functools.lru_cache(maxsize=1)
def _ink() -> Image.Image:
    """The lettering as an 'L' mask at the source's own resolution, cropped to the ink."""
    a = 255.0 - np.asarray(Image.open(SRC).convert("L"), dtype=float)
    a = np.clip((a - 12.0) * 255.0 / (240.0 - 12.0), 0, 255)          # paper to 0, ink to 255, edges in between
    ink = Image.fromarray(a.astype("uint8"), "L")
    return ink.crop(ink.point(lambda v: 255 if v > 24 else 0).getbbox())


def word_mask(height_px: int = 200, progress: float = 1.0) -> Image.Image:
    """The word as an 'L' mask `height_px` tall (padding included). progress 0..1 wipes it on from the left."""
    ink = _ink()
    pad = round(height_px * PAD)
    ih = max(1, height_px - 2 * pad)
    iw = max(1, round(ink.width * ih / ink.height))
    out = Image.new("L", (iw + 2 * pad, height_px), 0)
    out.paste(ink.resize((iw, ih), Image.LANCZOS), (pad, pad))
    p = max(0.0, min(1.0, progress))
    if p < 1.0:
        w = out.width
        edge = max(2, int(w * 0.08))
        cut = int((w + edge) * p)
        wipe = Image.new("L", out.size, 0)
        if cut > edge:
            wipe.paste(255, (0, 0, min(w, cut - edge), out.height))
        ramp = Image.linear_gradient("L").rotate(90).transpose(Image.FLIP_LEFT_RIGHT).resize((edge, out.height))   # 255 on the left, 0 on the right
        x = cut - edge
        if x < 0:                                    # the soft edge is still coming in from the left
            ramp = ramp.crop((-x, 0, edge, out.height))
            x = 0
        if ramp.width > 0:
            wipe.paste(ramp, (x, 0))
        out = ImageChops.multiply(out, wipe)
    return out


def word(height_px: int, colour, progress: float = 1.0) -> Image.Image:
    """The word in one colour, on a transparent background."""
    m = word_mask(height_px, progress)
    img = Image.new("RGBA", m.size, tuple(colour) + (0,))
    img.putalpha(m)
    return img


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "wordmark_test.png"
    m = word_mask(300)
    img = Image.new("RGB", (m.width + 80, m.height + 80), (255, 255, 255))
    img.paste((20, 20, 24), (40, 40), m)
    img.save(out)
    print(m.size)
