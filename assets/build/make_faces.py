"""The states sheet for the README: the pick and the faces its gold disc shows, in the soft white and soft black looks.

    python assets/build/make_faces.py

Writes assets/brand/faces-light.png and faces-dark.png. Each pick is drawn by the same code the app uses (mickey/ui/pickface.py),
so this is the real face, not a copy of it. The bars and the ring are caught mid-motion."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import make_studio as ms  # noqa: E402
import studio as st  # noqa: E402
from mickey.ui import pickface  # noqa: E402

FACES = [("idle", "Working"), ("listening", "Listening"), ("thinking", "Thinking"), ("asking", "Asking you"),
         ("done", "Done"), ("error", "Went wrong"), ("stopped", "Stopped"), ("locked", "Mouse locked"), ("fast", "Fast mode")]


def sheet(theme: str) -> Image.Image:
    ms.use(theme)
    T = ms.TH
    cols, rows, cw, ch, pad = 3, 3, 360, 330, 28
    W, H = cols * cw + (cols + 1) * pad, rows * ch + (rows + 1) * pad
    img = Image.new("RGB", (W, H), T["page"])
    d = ImageDraw.Draw(img)
    for i, (face, label) in enumerate(FACES):
        x = pad + (i % cols) * (cw + pad)
        y = pad + (i // cols) * (ch + pad)
        st.rr(d, (x, y, x + cw, y + ch), 34, fill=T["card"], outline=T["card_line"], w=2)
        pk = pickface.render(face, 230, t=0.30, level=0.8, scale=0.84, shadow=True)
        img.paste(pk, (x + (cw - 230) // 2, y + 22), pk)
        st.T(d, (x + cw // 2, y + ch - 52), label, 32, T["row_ink"], "SemiBold", anchor="mm")
    return img


if __name__ == "__main__":
    for theme in ("light", "dark"):
        p = ms.OUT / f"faces-{theme}.png"
        sheet(theme).save(p, optimize=True)
        print("wrote", p)
