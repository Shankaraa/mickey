"""Real screenshots of Mickey's real interface: the actual Tk overlay, running on this machine, captured from the screen.

    python assets/build/make_gallery.py           # Windows; needs a display. Takes about 30 seconds and puts windows on screen.

assets/brand/ui-light.png and ui-dark.png: the command bar, the listening pointer, the plan, a confirmation, the result and the
lock box, each exactly as the app draws it. The only thing added is the soft backdrop behind them, so the pieces sit on something calm
instead of whatever was on the desktop. Nothing here is drawn or mocked: if the app's look changes, run this again.
"""
from __future__ import annotations

import ctypes
import math
import sys
import time
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw, ImageGrab, ImageTk

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parents[1]))
import make_studio as ms  # noqa: E402
import studio as st  # noqa: E402

from mickey.core.config import UIConfig  # noqa: E402
from mickey.ui.overlay import Overlay  # noqa: E402

OUT = ms.OUT
TILE_W, TILE_H = 700, 470


class Pointer:
    """The one thing the overlay asks a platform for here: where the pointer is (so the pill appears next to it, as in real use)."""
    pos = (0, 0)

    def cursor_pos(self):
        return self.pos


def capture_theme(theme: str) -> list[tuple[str, Image.Image]]:
    import numpy as np
    ms.use(theme)
    ptr = Pointer()
    o = Overlay(UIConfig(theme=theme), platform=ptr)
    sw, sh = o.root.winfo_screenwidth(), o.root.winfo_screenheight()
    # a calm backdrop under the real interface (a window of its own, below everything the app draws)
    back = tk.Toplevel(o.root); back.overrideredirect(True); back.geometry(f"{sw}x{sh}+0+0"); back.attributes("-topmost", True)
    mesh = st.mesh(sw * 2, sh * 2, ms.TH["mesh"], base=ms.TH["base"]).resize((sw, sh)).convert("RGB")
    photo = ImageTk.PhotoImage(mesh); lbl = tk.Label(back, image=photo, borderwidth=0); lbl.image = photo; lbl.pack()
    back.update()
    hwnd = int(back.wm_frame(), 16)
    ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)     # topmost, without moving, resizing or activating it
    failed: list[str] = []
    for _ in range(25):                                  # let the backdrop paint fully before anything is captured
        o.root.update(); time.sleep(0.05)
    shots: list[tuple[str, Image.Image]] = []

    def grab(box):
        img = ImageGrab.grab(include_layered_windows=True)
        s = img.width / sw
        x0, y0, x1, y1 = box
        return img.crop((int(max(0, x0) * s), int(max(0, y0) * s), int(min(sw, x1) * s), int(min(sh, y1) * s)))

    BW, BH = 460, 300                                   # every tile is the same size of screen, so the pieces keep their real relative size

    def around(cx, cy):
        x0 = max(0, min(sw - BW, cx - BW // 2)); y0 = max(0, min(sh - BH, cy - BH // 2))
        return (x0, y0, x0 + BW, y0 + BH)

    def rect_of(w, pad=0):
        w.update_idletasks()
        return around(w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2)

    def clean(img, box, name):
        """A tile must show only the soft backdrop and Mickey's own windows. Its four border bands are compared with the exact backdrop that
        should be behind them; if anything else on this machine shows there (a terminal, the taskbar), the capture is refused."""
        x0, y0, x1, y1 = box
        want = mesh.crop((x0, y0, x1, y1)).resize(img.size, Image.LANCZOS)
        a = np.asarray(img.convert("RGB"), np.float32); b_ = np.asarray(want, np.float32)
        n = 8
        for label, sl in (("top", (slice(0, n), slice(None))), ("bottom", (slice(-n, None), slice(None))),
                          ("left", (slice(None), slice(0, n))), ("right", (slice(None), slice(-n, None)))):
            d = float(np.abs(a[sl] - b_[sl]).mean())
            if d > 7.0:
                failed.append(f"{theme}: '{name}' shows something other than the backdrop on its {label} edge (difference {d:.1f})")
        return img

    def tight(img, box):
        """Crop to what the app drew, plus a margin, so the interface fills the picture instead of sitting in empty backdrop."""
        x0, y0, x1, y1 = box
        want = mesh.crop((x0, y0, x1, y1)).resize(img.size, Image.LANCZOS)
        diff = np.abs(np.asarray(img.convert("RGB"), np.int16) - np.asarray(want, np.int16)).max(axis=2) > 14
        ys, xs = np.where(diff)
        if not len(xs):
            return img
        m = int(48 * img.width / (x1 - x0) * 1.0)
        l, t, r, b = max(0, xs.min() - m), max(0, ys.min() - m), min(img.width, xs.max() + m), min(img.height, ys.max() + m)
        w, h = r - l, b - t
        if w < 0.62 * h * 1.6:                         # keep every tile at least a landscape-ish shape
            grow = int(0.62 * h * 1.6 - w) // 2; l, r = max(0, l - grow), min(img.width, r + grow)
        return img.crop((l, t, r, b))

    def snap(name, box_fn):
        box = box_fn()
        shots.append((name, tight(clean(grab(box), box, name), box)))

    steps = []
    at = lambda ms_, fn: steps.append((ms_, fn))
    pointer_tk = (int(sw * 0.30), int(sh * 0.34))
    pointer_px = (int(pointer_tk[0] * 1.5), int(pointer_tk[1] * 1.5))
    ptr.pos = pointer_tk

    # 1. the command bar, where the pointer is
    def bar():
        ctypes.windll.user32.SetCursorPos(*pointer_px)
        o.post("bar", {"at": (int(sw * 0.20), int(sh * 0.30)), "label": "Acme Billing  ·  pointing at “Export PDF”", "suggestions": ["export invoice 1003 as pdf"]})
    at(300, bar)
    at(900, lambda: (o.entry.insert(0, "export invoice 1003 as pdf"), o._live_hint()))
    at(1300, lambda: snap("The command bar, at your pointer", lambda: rect_of(o.bar)))
    at(1500, lambda: o.post("hide_bar"))

    # 2. listening: the pointer's disc becomes four bars that follow your voice
    def listen():
        ctypes.windll.user32.SetCursorPos(*pointer_px)
        ptr.pos = pointer_tk
        o.post("state", {"state": "listening", "text": "Listening… release to stop"})

    def level(i=0):
        o.post("level", {"level": 0.2 + 0.8 * abs(math.sin(i / 2.6)) * (0.6 + 0.4 * math.sin(i / 6.0))})
        if i < 40:
            o.root.after(55, lambda: level(i + 1))
    at(2000, listen); at(2100, level)
    def listening_box():
        c = o.companion
        x0, y0 = o.pill.winfo_rootx(), o.pill.winfo_rooty()
        pos = c.pos or (x0, y0)
        return around((min(x0, pos[0]) + max(x0 + o.pill.winfo_width(), pos[0] + 64)) // 2, (min(y0, pos[1]) + max(y0 + o.pill.winfo_height(), pos[1] + 64)) // 2)
    at(2900, lambda: snap("Listening: the disc becomes your voice", listening_box))
    at(3300, lambda: o.post("idle", {}))

    # 3. the plan, before anything runs
    at(4700, lambda: o.post("plan", {"summary": "Export invoice INV-1003 as PDF", "steps": ["Open Invoices", "Open INV-1003", "Click Export PDF"], "risky": False, "prompt": 1}))
    at(5500, lambda: snap("The plan, before anything runs", lambda: rect_of(o.plan)))
    at(5700, lambda: o.post("idle", {}))

    # 4. asks before anything risky
    at(6100, lambda: o.post("confirm", {"desc": "Click button “Delete”", "reason": "Check this: “Delete” looks irreversible.",
                                        "target_rect": [int(sw * 0.45), int(sh * 0.45), int(sw * 0.45) + 110, int(sh * 0.45) + 36], "prompt": 2}))
    at(6900, lambda: snap("It asks first when something is risky", lambda: rect_of(o.card)))
    at(7100, lambda: o.post("idle", {}))

    # 5. the result
    at(7500, lambda: o.post("done", {"ok": True, "summary": "Exported INV-1003 as PDF", "steps": 3, "ms": 2900}))
    at(8300, lambda: snap("Done, and you can say how it went", lambda: rect_of(o.toast)))
    at(8500, lambda: o.post("idle", {}))

    # 6. the lock box
    at(9000, lambda: o.post("lock", {"locked": True}))
    at(9800, lambda: snap("The mouse is locked; any key unlocks it", lambda: around(sw - 240, 110)))
    at(10200, lambda: o.post("quit", {}))

    for t, fn in steps:
        o.root.after(t, fn)
    o.run()
    try:
        o.close()
    except Exception:  # noqa: BLE001
        pass
    if failed or len(shots) != 6:
        raise RuntimeError("refusing to write the gallery: " + "; ".join(failed or [f"only {len(shots)} of 6 tiles were captured"]))
    return shots


def compose(shots: list[tuple[str, Image.Image]], theme: str, title: bool = False) -> Image.Image:
    ms.use(theme)
    T = ms.TH
    cols, rows = 3, 2
    pad = 40
    W = cols * TILE_W + (cols + 1) * pad
    top = 140 if title else 0
    H = rows * (TILE_H + 90) + (rows + 1) * pad + top
    img = Image.new("RGB", (W, H), T["page"])
    d = ImageDraw.Draw(img)
    if title:
        st.T(d, (pad + 6, 44), "Real screenshots", 54, T["row_ink"], "SemiBold", -0.02)
        st.T(d, (pad + 8, 108), "Mickey's actual interface on Windows 11, exactly as the app draws it. Nothing here is mocked.", 24, T["body"], "Regular")
    for i, (name, shot) in enumerate(shots[:cols * rows]):
        cx = pad + (i % cols) * (TILE_W + pad)
        cy = top + pad + (i // cols) * (TILE_H + 90 + pad)
        st.rr(d, (cx, cy, cx + TILE_W, cy + TILE_H), 30, fill=T["card"], outline=T["card_line"], w=2)
        s = shot.copy()
        s.thumbnail((TILE_W - 40, TILE_H - 40), Image.LANCZOS)
        mask = Image.new("L", s.size, 0); ImageDraw.Draw(mask).rounded_rectangle((0, 0, s.width, s.height), 18, fill=255)
        img.paste(s, (cx + (TILE_W - s.width) // 2, cy + (TILE_H - s.height) // 2), mask)
        st.T(d, (cx + 8, cy + TILE_H + 22), name, 26, T["row_ink"], "SemiBold")
    return img


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.exit("make_gallery.py captures the real overlay and is written for Windows.")
    for theme in ("light", "dark"):
        shots = capture_theme(theme)
        print(theme, "captured:", [n for n, _ in shots])
        compose(shots, theme).save(OUT / f"ui-{theme}.png", optimize=True)
        site = OUT.parent.parent / "site" / "assets"            # the website uses the same pictures without the title baked in, as sharp WebP
        site.mkdir(parents=True, exist_ok=True)
        for n, (name, shot) in enumerate(shots, 1):                 # and each tile on its own, so a phone can show them one by one
            shot.save(site / f"ui-{theme}-{n}.webp", quality=90, method=5)
        time.sleep(1.0)
    print("wrote", OUT / "ui-light.png", OUT / "ui-dark.png")
