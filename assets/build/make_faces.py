"""The states sheet for the README: the pick as deep black glass, and what its lens shows in each state, in the soft white and soft black looks.

    python assets/build/make_faces.py

Writes assets/brand/faces-light.png and faces-dark.png, and assets/brand/wake.png (the wake-up as an animated PNG on a transparent
background, so one file serves the light and the dark page). Each pick is drawn by glass_pick.py, from code."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import glass_pick as gp  # noqa: E402
import make_studio as ms  # noqa: E402
import studio as st  # noqa: E402

FACES = [("off", "Off"), ("idle", "Awake"), ("listening", "Listening"), ("thinking", "Thinking"), ("asking", "Asking you"),
         ("done", "Done"), ("error", "Went wrong"), ("stopped", "Stopped"), ("locked", "Mouse locked"), ("fast", "Fast mode")]


def sheet(theme: str) -> Image.Image:
    ms.use(theme)
    T = ms.TH
    cols, rows, cw, ch, pad = 5, 2, 300, 330, 24
    W, H = cols * cw + (cols + 1) * pad, rows * ch + (rows + 1) * pad
    img = Image.new("RGB", (W, H), T["page"])
    d = ImageDraw.Draw(img)
    for i, (face, label) in enumerate(FACES):
        x = pad + (i % cols) * (cw + pad)
        y = pad + (i // cols) * (ch + pad)
        st.rr(d, (x, y, x + cw, y + ch), 34, fill=T["card"], outline=T["card_line"], w=2)
        pk = gp.tight(230, face)
        img.paste(pk, (x + (cw - 230) // 2, y + 26), pk)
        st.T(d, (x + cw // 2, y + ch - 44), label, 30, T["row_ink"], "SemiBold", anchor="mm")
    return img


def wake(px: int = 360, hold: int = 1400) -> Path:
    frames = []
    for kw in gp.wake_frames(44):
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
    durs = [55] * len(out); durs[0] = 900; durs[-1] = hold
    p = ms.OUT / "wake.png"
    out[0].save(p, save_all=True, append_images=out[1:], duration=durs, loop=0, format="PNG")
    return p


if __name__ == "__main__":
    for theme in ("light", "dark"):
        p = ms.OUT / f"faces-{theme}.png"
        sheet(theme).save(p, optimize=True)
        print("wrote", p)
    print("wrote", wake())
