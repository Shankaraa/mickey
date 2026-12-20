"""The states sheet for the README: the pick as deep black glass, and what its lens shows in each state, on frosted glass cards over a
soft cloud, in the light and dark looks.

    python assets/build/make_faces.py

Writes assets/brand/faces-light.png and faces-dark.png, and assets/brand/wake.png (the wake-up as an animated PNG on a transparent
background, so one file serves the light and the dark page). Each pick is drawn by glass_pick.py, from code."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import glass_pick as gp  # noqa: E402
import glass_ui as gu  # noqa: E402
import make_studio as ms  # noqa: E402
import studio as st  # noqa: E402

FACES = [("off", "Off"), ("idle", "Awake"), ("listening", "Listening"), ("thinking", "Thinking"), ("asking", "Asking you"),
         ("done", "Done"), ("error", "Went wrong"), ("stopped", "Stopped"), ("locked", "Mouse locked"), ("fast", "Fast mode")]


def sheet(theme: str) -> Image.Image:
    cols, rows, cw, ch, pad = 5, 2, 300, 340, 28
    W, H = cols * cw + (cols + 1) * pad, rows * ch + (rows + 1) * pad
    img = gu.clouds(W, H, theme, seed=9)
    from PIL import ImageDraw
    for i, (face, label) in enumerate(FACES):
        x = pad + (i % cols) * (cw + pad)
        y = pad + (i // cols) * (ch + pad)
        gu.glass(img, (x, y, x + cw, y + ch), 36, theme)
        pk = gp.tight(236, face)
        img.alpha_composite(pk, (x + (cw - 236) // 2, y + 24))
        d = ImageDraw.Draw(img)
        st.T(d, (x + cw // 2, y + ch - 46), label, 30, gu.INK[theme], "SemiBold", anchor="mm")
    return img.convert("RGB")


def wake(px: int = 360, hold: int = 1400) -> Path:
    frames = []
    wake = gp.wake_frames()
    seq = wake + [dict(kw) for kw in gp.listen_frames()]      # wake (M melts into the mic, light blooms), then listen, then sleep
    for kw in seq:
        im = gp.render("idle", **kw)
        left, top, right, bottom = gp._shape().getbbox()
        im = im.crop((left - 40, top - 30, right + 40, bottom + 70))
        s = px / max(im.width, im.height)
        frames.append(im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS))
    w = max(f.width for f in frames); h = max(f.height for f in frames)
    out = []
    for f in frames:
        c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        c.alpha_composite(f, ((w - f.width) // 2, (h - f.height) // 2))
        out.append(c)
    durs = [55] * len(out); durs[0] = 900
    durs[len(wake) - 1] = 500                                  # the lit microphone holds a moment before it starts to listen
    p = ms.OUT / "wake.png"
    out[0].save(p, save_all=True, append_images=out[1:], duration=durs, loop=0, format="PNG")
    return p


if __name__ == "__main__":
    for theme in ("light", "dark"):
        p = ms.OUT / f"faces-{theme}.png"
        sheet(theme).save(p, optimize=True)
        print("wrote", p)
    print("wrote", wake())
