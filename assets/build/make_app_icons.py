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


def main() -> None:
    for icon, state in STATE.items():
        src = still(state)
        for px in (24, 32, 40, 80):
            src.resize((px, px), Image.LANCZOS).save(ICONS / f"{icon}_{px}.png", optimize=True)
    for state in GLASS:
        still(state).resize((128, 128), Image.LANCZOS).save(ICONS / "glass" / f"{state}_128.png", optimize=True)
    app = still("awake")
    app.resize((256, 256), Image.LANCZOS).save(ICONS / "mickey_256.png", optimize=True)
    app.save(ICONS / "mickey.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("app icons written to", ICONS)


if __name__ == "__main__":
    main()
