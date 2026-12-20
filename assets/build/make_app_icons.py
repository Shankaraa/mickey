"""The app's own icons, drawn from the black glass pick (assets/pick/<state>.png, written by make_animations.py); the app's own icon
is our M alone (assets/source/pick_m.png) in the brand's blue.

    python assets/build/make_app_icons.py

Writes into mickey/ui/icons/:
    mickey.ico, mickey_256.png            the app, the exe, the installer, the window and the Linux AppImage
    <state>_{24,32,40,80}.png             the state icons (tray menu, lock box, overlay fallbacks)
    glass/<state>_128.png                 the live pointer (mickey/ui/pickface.py), sharp at any screen scale
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
PICK = ROOT / "assets" / "pick"
ICONS = ROOT / "mickey" / "ui" / "icons"

# the app's icon names -> the glass pick's states
STATE = {"idle": "awake", "acting": "awake", "listening": "listening", "thinking": "thinking", "asking": "asking",
         "done": "done", "stopped": "stopped", "error": "error", "locked": "locked"}
GLASS = ("awake", "listening", "thinking", "asking", "done", "stopped", "error", "locked", "fast", "off")


def still(name: str) -> Image.Image:
    im = Image.open(PICK / f"{name}.png").convert("RGBA")
    box = im.getchannel("A").getbbox()
    im = im.crop(box)
    side = int(max(im.size) * 1.04)          # a hair of room, so no edge is clipped
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.alpha_composite(im, ((side - im.width) // 2, (side - im.height) // 2))
    return sq


M_SRC = ROOT / "assets" / "source" / "pick_m.png"
M_TOP, M_BOTTOM = (90, 150, 250), (40, 100, 230)     # the site's gradient (#5a96fa to #2867e6), light top-left to deep


def m_icon(px: int) -> Image.Image:
    """Our M alone (assets/source/pick_m.png), filling the width of a px square, in the brand's blue gradient. Blue shows
    on a light and a dark taskbar alike. Drawn at 8x and scaled down once, so each size is sharp."""
    k = 8
    S = px * k
    src = Image.open(M_SRC).convert("L")
    src = src.crop(src.point(lambda a: 255 if a > 24 else 0).getbbox())
    pad = 0.04 if px >= 32 else 0.0                       # the smallest sizes use every pixel
    w = int(S * (1 - 2 * pad))
    h = int(w * src.height / src.width)
    m = Image.new("L", (S, S), 0)
    m.paste(src.resize((w, h), Image.LANCZOS), ((S - w) // 2, (S - h) // 2 + int(S * 0.02)))
    yy, xx = np.mgrid[0:S, 0:S]
    t = np.clip((xx * 0.45 + yy * 0.55) / S, 0, 1)[..., None]
    rgb = (np.array(M_TOP) * (1 - t) + np.array(M_BOTTOM) * t).astype(np.uint8)
    out = Image.fromarray(np.dstack([rgb, np.asarray(m)]), "RGBA")
    return out.resize((px, px), Image.LANCZOS)


def main() -> None:
    for icon, state in STATE.items():
        src = still(state)
        for px in (24, 32, 40, 80):
            src.resize((px, px), Image.LANCZOS).save(ICONS / f"{icon}_{px}.png", optimize=True)
    for state in GLASS:
        still(state).resize((128, 128), Image.LANCZOS).save(ICONS / "glass" / f"{state}_128.png", optimize=True)
    # the app's face is our M on its own, in the brand's blue: the taskbar, the tray, the exe and the installer
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    frames = [m_icon(s) for s in sizes]
    frames[-1].save(ICONS / "mickey_256.png", optimize=True)
    frames[-1].save(ICONS / "mickey.ico", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    intro()
    print("app icons written to", ICONS)


def intro() -> None:
    """The first-run intro (mickey/ui/intro.py): the wake-up clip, and its first frame split into the white M and the
    pick without it, so the M can fly in on its own and land exactly where the clip starts."""
    import shutil

    import numpy as np
    from scipy import ndimage

    out = ICONS / "intro"
    out.mkdir(exist_ok=True)
    clip = ROOT / "assets" / "animation" / "wake-up.png"
    shutil.copyfile(clip, out / "wake.png")
    first = np.asarray(Image.open(clip).convert("RGBA")).astype(np.float32)
    rgb, a = first[..., :3], first[..., 3]
    lum = rgb.mean(axis=2)
    h, w = lum.shape
    yy, xx = np.mgrid[0:h, 0:w]
    lens = (np.hypot(xx - w * 0.5, yy - h * 0.6) < w * 0.27) & (a > 250)      # the lens: the lower middle of the pick
    m_alpha = np.clip((lum - 120) / 110, 0, 1) * lens                          # the white M, soft edges kept
    m = np.zeros((h, w, 4), np.uint8)
    m[..., :3] = 255
    m[..., 3] = (m_alpha * 255).astype(np.uint8)
    Image.fromarray(m).save(out / "m.png", optimize=True)
    hole = ndimage.binary_dilation(m_alpha > 0.02, iterations=5)
    keep = (~hole & lens).astype(np.float32)
    body = first.copy()
    for ch in range(3):                                                       # fill the hole from the lens round it
        num = ndimage.gaussian_filter(rgb[..., ch] * keep, 6)
        den = ndimage.gaussian_filter(keep, 6) + 1e-6
        body[..., ch] = np.where(hole, num / den, rgb[..., ch])
    Image.fromarray(body.clip(0, 255).astype(np.uint8)).save(out / "body.png", optimize=True)


if __name__ == "__main__":
    main()
