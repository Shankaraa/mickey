"""The app's own icons, drawn from the black glass pick (assets/pick/<state>.png, written by make_animations.py).

    python assets/build/make_app_icons.py

Writes into mickey/ui/icons/:
    mickey.ico, mickey_256.png            the app, the exe, the installer, the window and the Linux AppImage
    <state>_{24,32,40,80}.png             the state icons (tray menu, lock box, overlay fallbacks)
    glass/<state>_128.png                 the live pointer (mickey/ui/pickface.py), sharp at any screen scale
"""
from __future__ import annotations

from pathlib import Path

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


def edged(src: Image.Image, px: int) -> Image.Image:
    """src at px, with a crisp 1 px white line round the pick drawn at that size, so the black glass shows on a dark
    taskbar (a line drawn at full size shrinks to nothing at 16 px)."""
    from PIL import ImageChops, ImageFilter
    im = src.resize((px, px), Image.LANCZOS)
    shape = im.getchannel("A").point(lambda a: 255 if a > 170 else 0)       # the glass, not its soft shadow
    edge = ImageChops.subtract(shape, shape.filter(ImageFilter.MinFilter(3)))
    line = Image.new("RGBA", im.size, (255, 255, 255, 0))
    line.putalpha(edge.point(lambda p: int(p * (0.55 if px <= 32 else 0.45))))
    im.alpha_composite(line)
    return im


def main() -> None:
    for icon, state in STATE.items():
        src = still(state)
        for px in (24, 32, 40, 80):
            src.resize((px, px), Image.LANCZOS).save(ICONS / f"{icon}_{px}.png", optimize=True)
    for state in GLASS:
        still(state).resize((128, 128), Image.LANCZOS).save(ICONS / "glass" / f"{state}_128.png", optimize=True)
    # the app's face is our M (the pick at rest), not the microphone: the taskbar, the tray, the exe and the installer
    app = still("off")
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    frames = [edged(app, s) for s in sizes]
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
