"""The first-run intro: Mickey arrives, then teaches the one thing you need, by having you do it.

    1. The M appears on its own.
    2. The black glass pick fades in behind it.
    3. The M flows into the lens (it overshoots a little and settles, like something liquid).
    4. Workstream 2's wake-up clip plays: the M melts into the mic and the light blooms.
    5. "Tap Ctrl twice to call me. Try it now." The two keys pulse in turn, and it waits.
    6. When you do it, the intro steps aside and the floating chat opens where you are.

It lives in the overlay's own Tk root (one Tk per process), drawn in the website's palette. Nothing here touches the
network, the microphone or the screen outside its window. `timeline(t)` is the whole animation as numbers, so it is tested
without a display.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Callable, Optional

from ..core.log import get_logger

log = get_logger("ui.intro")

DIR = Path(__file__).resolve().parent / "icons" / "intro"
MARKER = "intro.done"

# seconds
M_IN, PICK_IN, MERGE, CLIP_START = 0.0, 0.9, 1.7, 2.9


def marker_path() -> Path:
    from ..core.log import data_dir
    return data_dir() / MARKER


def needed() -> bool:
    if os.environ.get("MICKEY_NO_WELCOME") or os.environ.get("MICKEY_PLATFORM") == "fake":
        return False
    return not marker_path().exists() and available()


def mark_done() -> None:
    try:
        marker_path().write_text("done\n", encoding="utf-8")
    except OSError:
        pass


def available() -> bool:
    return all((DIR / n).is_file() for n in ("m.png", "body.png", "wake.png"))


def _ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _settle(x: float) -> float:
    """0 -> 1 with a small overshoot and a settle: the M lands like a drop."""
    x = min(1.0, max(0.0, x))
    return 1 - math.exp(-6 * x) * math.cos(9 * x) if x < 1 else 1.0


def timeline(t: float) -> dict:
    """Where everything is at `t` seconds, before the clip takes over.
    m_alpha, m_scale (1 = its size in the lens), m_lift (0 = in the lens, 1 = at the middle of the stage), m_white
    (0 = ink colour, 1 = white), pick_alpha, pick_scale, clip (True once the wake-up clip plays)."""
    m_alpha = _ease((t - M_IN) / 0.6)
    pick = _ease((t - PICK_IN) / 0.6)
    k = (t - MERGE) / (CLIP_START - MERGE)
    s = _settle(k) if k > 0 else 0.0
    return {"m_alpha": m_alpha, "m_scale": 2.1 + (1.0 - 2.1) * s, "m_lift": 1.0 - s, "m_white": _ease(k * 1.4),
            "pick_alpha": pick, "pick_scale": 0.86 + 0.14 * pick, "clip": t >= CLIP_START}


class Tour:
    """The intro window. `summoned()` is called by the app when the user calls Mickey (any way): the tour ends."""

    def __init__(self, root, on_end: Optional[Callable[[], None]] = None, dark: Optional[bool] = None):
        import tkinter as tk

        from PIL import Image, ImageTk

        from .welcome import DARK, FONT, LIGHT, system_is_dark, title_image

        self.tk, self.Image, self.ImageTk = tk, Image, ImageTk
        self.c = DARK if (system_is_dark() if dark is None else dark) else LIGHT
        self.on_end = on_end
        self.ended = False
        self.waiting = False
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        s = self.s = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.W, self.H = int(560 * s), int(560 * s)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        self.win.geometry(f"{self.W}x{self.H}+{(sw - self.W) // 2}+{max(0, (sh - self.H) // 2 - int(30 * s))}")
        self.font = FONT[0] if FONT[0] in root.tk.call("font", "families") else FONT[1]
        self.cv = tk.Canvas(self.win, width=self.W, height=self.H, bg=self.c["page"], highlightthickness=1,
                            highlightbackground=self.c["line"])
        self.cv.pack(fill="both", expand=True)
        k = 1.25 * s                                               # the clip is 196x240; shown a little bigger
        self.k = k
        m = Image.open(DIR / "m.png").convert("RGBA")
        l, t, r, b = m.getchannel("A").getbbox()
        self.m = m.crop((l, t, r, b))                              # just the letter: scaling it each frame stays cheap
        self.m_off = ((l + r) / 2 - m.width / 2, (t + b) / 2 - m.height / 2)   # its centre, from the frame's centre
        self.body = Image.open(DIR / "body.png").convert("RGBA")
        self.size = (int(self.body.width * k), int(self.body.height * k))
        self.clip = self._frames(DIR / "wake.png")
        self.cx, self.cy = self.W // 2, int(self.H * 0.36)        # the pick's centre on the stage
        self._keep: list = []
        self._title = title_image(self.c, int(34 * s))
        self.cv.create_text(self.W - int(18 * s), int(16 * s), text="Skip", anchor="ne", fill=self.c["faint"],
                            font=(self.font, 10), tags=("skip",))
        self.cv.tag_bind("skip", "<Button-1>", lambda _e: self.end())
        self.win.bind("<Escape>", lambda _e: self.end())
        self.t0 = None

    def _frames(self, path):
        im = self.Image.open(path)
        out = []
        for i in range(getattr(im, "n_frames", 1)):
            im.seek(i)
            d = int(im.info.get("duration", 55))
            if i == 0:
                d = 120                                            # the first frame is where the merge ends: don't hold it
            d = min(d, 700)                                        # and the lit mic holds only briefly before the lesson
            out.append((im.convert("RGBA").resize(self.size, self.Image.LANCZOS), d))
        return out

    # ------------------------------------------------------------------------------------------------ drawing
    def _photo(self, img):
        p = self.ImageTk.PhotoImage(img)
        self._keep.append(p)
        return p

    def _ink_m(self, white: float, scale: float):
        Image = self.Image
        w, h = int(self.m.width * self.k * scale), int(self.m.height * self.k * scale)
        a = self.m.getchannel("A").resize((w, h), Image.LANCZOS)
        ink = tuple(int(int(self.c["ink"][i:i + 2], 16) * (1 - white) + 255 * white) for i in (1, 3, 5))
        im = Image.new("RGBA", (w, h), ink + (0,))
        im.putalpha(a)
        return im

    def start(self) -> None:
        import time
        self.win.deiconify()
        self.win.lift()
        self.t, self.last = 0.0, None
        self.win.after(120, self._tick)            # let the window appear first, so the start is seen

    def _tick(self) -> None:
        import time
        if self.ended:
            return
        now = time.monotonic()
        if self.last is not None:
            self.t += min(now - self.last, 0.06)       # a stall slows the film rather than skipping the M's flight
        self.last = now
        tl = timeline(self.t)
        if tl["clip"]:
            self._play(0)
            return
        self._show(self.stage_image(tl))
        self.win.after(16, self._tick)

    def _show(self, img) -> None:
        p = self._photo(img)
        if getattr(self, "_stage_id", None) is None:
            self._stage_id = self.cv.create_image(self.cx, self.cy, image=p, tags=("stage",))
        else:
            self.cv.itemconfigure(self._stage_id, image=p)
        self._keep = self._keep[-3:]

    def stage_image(self, tl: dict):
        """One frame of the arrival, as one image centred on the pick (the clip's frame size, with room above)."""
        Image = self.Image
        W, H = self.stage_size()
        out = Image.new("RGBA", (W, H), self.c["page"])
        if tl["pick_alpha"] > 0:
            ps = tl["pick_scale"]
            body = self.body.resize((max(1, int(self.size[0] * ps)), max(1, int(self.size[1] * ps))), Image.BILINEAR)
            body.putalpha(body.getchannel("A").point(lambda v, f=tl["pick_alpha"]: int(v * f)))
            out.alpha_composite(body, ((W - body.width) // 2, (H - body.height) // 2))
        if tl["m_alpha"] > 0:
            sc = tl["m_scale"]
            m = self._ink_m(tl["m_white"], sc)
            m.putalpha(m.getchannel("A").point(lambda v, f=tl["m_alpha"]: int(v * f)))
            # in the lens the M sits where it is in the clip's first frame; lifted, it floats higher, on its own
            mx = W / 2 + self.m_off[0] * self.k
            my = H / 2 + self.m_off[1] * self.k - tl["m_lift"] * self.size[1] * 0.42
            out.alpha_composite(m, (int(mx - m.width / 2), int(my - m.height / 2)))
        return out

    def stage_size(self) -> tuple[int, int]:
        return int(self.size[0] * 1.5), int(self.size[1] * 1.5)

    def _play(self, i: int) -> None:
        if self.ended:
            return
        if i >= len(self.clip):
            self._teach()
            return
        img, d = self.clip[i]
        self._show(img)                                    # see-through PNG straight onto the page-coloured canvas
        self.win.after(d, lambda: self._play(i + 1))

    def _teach(self) -> None:
        """'Tap Ctrl twice to call me. Try it now.' and wait."""
        s, c, f = self.s, self.c, self.font
        y = self.cy + self.size[1] // 2 + int(26 * s)
        self.cv.create_image(self.W // 2, y, image=self._photo(self._title), tags=("teach",))
        y += int(42 * s)
        self.cv.create_text(self.W // 2, y, text="Tap  Ctrl  twice to call me.", fill=c["ink"],
                            font=(f, 15, "bold"), tags=("teach",))
        y += int(40 * s)
        self.keys = []
        kw, kh, gap = int(74 * s), int(40 * s), int(14 * s)
        for n in range(2):
            x0 = self.W // 2 - kw - gap // 2 + n * (kw + gap)
            r = self.cv.create_rectangle(x0, y, x0 + kw, y + kh, fill=c["panel"], outline=c["line"], width=1, tags=("teach",))
            t = self.cv.create_text(x0 + kw // 2, y + kh // 2, text="Ctrl", fill=c["ink"], font=(f, 12, "bold"), tags=("teach",))
            self.keys.append((r, t))
        y += kh + int(26 * s)
        self.cv.create_text(self.W // 2, y, text="Try it now.", fill=c["g2"], font=(f, 12, "bold"), tags=("teach",))
        y += int(34 * s)
        self.cv.create_text(self.W // 2, y, width=int(460 * s), justify="center", fill=c["sub"], font=(f, 10),
                            text="Or press Alt + M, say â€œMickeyâ€, or right-click my pick by the clock.",
                            tags=("teach",))
        self.waiting = True
        self._pulse(0)

    def _pulse(self, n: int) -> None:
        if self.ended:
            return
        c = self.c
        for i, (r, t) in enumerate(self.keys):
            on = i == n % 3                     # key one, key two, then a rest
            self.cv.itemconfigure(r, fill=c["g2"] if on else c["panel"], outline=c["g2"] if on else c["line"])
            self.cv.itemconfigure(t, fill="#ffffff" if on else c["ink"])
        self.win.after(260 if n % 3 < 2 else 700, lambda: self._pulse(n + 1))

    # ------------------------------------------------------------------------------------------------ ending
    def summoned(self) -> None:
        """The user called Mickey: the lesson worked. The intro steps aside for the chat."""
        self.end()

    def end(self) -> None:
        if self.ended:
            return
        self.ended = True
        mark_done()
        try:
            self._fade(1.0)
        except Exception:  # noqa: BLE001
            self._close()

    def _fade(self, a: float) -> None:
        if a <= 0.05:
            self._close()
            return
        self.win.attributes("-alpha", a)
        self.win.after(16, lambda: self._fade(a - 0.12))

    def _close(self) -> None:
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
        if self.on_end:
            self.on_end()
