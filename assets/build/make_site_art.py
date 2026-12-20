"""The website's pictures, drawn by the same code as the README's (glass_pick.py), so the site and the README match.

    python assets/build/make_site_art.py           # draw everything, then copy it into site/assets/
    python assets/build/make_site_art.py --sync    # only copy assets/web/ into site/assets/ (to preview the site locally)

Every file the website serves lives in assets/web/. site/assets/ is a copy (git-ignored): this script makes it for a local preview,
and the Pages workflow makes it before it publishes. Writes into assets/web/:
  pick-body.png     the black glass pick with an empty, dark lens; the page draws the lens light and the symbol on top of it
  glyph/<name>.png  each symbol (m, mic, bars, ring, tick, cross, bang, square, lock, bolt, heart) in white, cropped to the lens; the
                    page melts one into the next with an SVG "goo" filter, so the M flows into the mic and on into the others
  pick.png, icon-256.png, favicon.ico   the mark (off: the white M), for logos and the tab
  cursor.png, cursor@2x.png             the mouse pointer fallback (the page replaces it with the live pick when it can)
  social-preview.png                    the link card (drawn by make_readme_art.py, kept as is here)
  mickey-word-ink.png, mickey-word-cream.png   the word "Mickey" (wordmark.py), dark ink and light, for the header and title
  logos/                                kept as they are
It prints the pointer's hotspot (where the tip is) for the CSS."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import glass_pick as gp  # noqa: E402
import wordmark as wm  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DST = ROOT / "assets" / "web"
SITE_COPY = ROOT / "site" / "assets"
GLYPHS = {"m": "off", "mic": "idle", "bars": "listening", "ring": "thinking", "tick": "done", "cross": "error", "bang": "asking",
          "square": "stopped", "lock": "locked", "bolt": "fast", "heart": "heart"}


def glyph(face: str, px: int = 256) -> Image.Image:
    cx, cy, r = gp.DISC
    m = gp._symbol(face)
    box = (int(cx - 1.3 * r), int(cy - 1.3 * r), int(cx + 1.3 * r), int(cy + 1.3 * r))
    m = m.crop(box).resize((px, px), Image.LANCZOS)
    img = Image.new("RGBA", (px, px), (255, 255, 255, 0))
    img.putalpha(m)
    return img


def tip_in_tight(size: int):
    """Where the pick's tip lands in gp.tight(size): the pointer's hotspot."""
    import numpy as np
    shape = gp._shape()
    left, top, right, bottom = shape.getbbox()
    row = np.asarray(shape)[top + 2]
    tip_x = float(np.where(row > 127)[0].mean())
    cl, ct, cr, cb = left - 30, top - 24, right + 30, bottom + 46
    s = size / max(cr - cl, cb - ct)
    ox = (size - (cr - cl) * s) / 2
    oy = (size - (cb - ct) * s) / 2
    return round((tip_x - cl) * s + ox), round((top - ct) * s + oy)


def main() -> None:
    DST.mkdir(parents=True, exist_ok=True)
    (DST / "glyph").mkdir(exist_ok=True)
    gp.render("off", symbol=False, shadow=False).save(DST / "pick-body.png", optimize=True)
    for name, face in GLYPHS.items():
        glyph(face).save(DST / "glyph" / f"{name}.png", optimize=True)
    gp.tight(720, "off").save(DST / "pick.png", optimize=True)
    gp.tight(256, "off").save(DST / "icon-256.png", optimize=True)
    gp.tight(256, "off").save(DST / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    for name, size in (("cursor.png", 36), ("cursor@2x.png", 72)):
        gp.tight(size, "off").save(DST / name, optimize=True)
    wm.word(420, (24, 24, 28)).save(DST / "mickey-word-ink.png", optimize=True)
    wm.word(420, (243, 240, 236)).save(DST / "mickey-word-cream.png", optimize=True)
    print("pointer hotspot at 36 px:", tip_in_tight(36))


def sync() -> None:
    """Copy assets/web/ to site/assets/, replacing what was there."""
    if SITE_COPY.exists():
        shutil.rmtree(SITE_COPY)
    shutil.copytree(DST, SITE_COPY)
    print("copied", DST.relative_to(ROOT).as_posix(), "->", SITE_COPY.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    if "--sync" not in sys.argv:
        main()
    sync()
