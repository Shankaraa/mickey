"""The first-run intro: Mickey arrives, then teaches the one thing you need, by having you do it.

    1. The M appears on its own.
    2. The black glass pick fades in behind it.
    3. The M flows into the lens (it overshoots a little and settles, like something liquid).
    4. Workstream 2's wake-up clip plays: the M melts into the mic and the light blooms.
    5. "I'm the Mickey pick. I point, click and type for you. Tap Ctrl twice to call me. Try it now." The two keys pulse in turn, and it waits.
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


HELLO = "I'm the Mickey pick. I point, click and type for you."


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
    """The intro. `summoned()` is called by the app when the user calls Mickey (any way): the tour ends.

    Every frame is one see-through image: the pick, the M and the words float on the desktop with no box behind them (a
    layered window on Windows). Words get a soft glow in the opposite colour instead of a panel, so they read on any
    wallpaper. Without a layered window (Linux) the same frames are shown on the page colour."""

    def __init__(self, root, on_end: Optional[Callable[[], None]] = None, dark: Optional[bool] = None,
                 hello: str = HELLO):
        from PIL import Image

        from . import brandtype, layered
        from .welcome import DARK, LIGHT, system_is_dark

        self.Image, self.bt = Image, brandtype
        self.dark = system_is_dark() if dark is None else dark
        self.c = DARK if self.dark else LIGHT
        self.ink = "#ffffff" if self.dark else "#1f1f1f"
        self.halo = "#000000" if self.dark else "#ffffff"
        self.on_end = on_end
        self.hello = hello                       # how the pick introduces itself, in the style chosen in Settings
        self.ended = False
        self.waiting = False
        self.root = root
        s = self.s = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.W, self.H = int(520 * s), int(690 * s)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        x, y = (sw - self.W) // 2, max(0, (sh - self.H) // 2 - int(20 * s))
        self.k = 1.25 * s                                          # the clip is 196x240; shown a little bigger
        m = Image.open(DIR / "m.png").convert("RGBA")
        l, t, r, b = m.getchannel("A").getbbox()
        self.m = m.crop((l, t, r, b))                              # just the letter: scaling it each frame stays cheap
        self.m_off = ((l + r) / 2 - m.width / 2, (t + b) / 2 - m.height / 2)   # its centre, from the frame's centre
        self.body = Image.open(DIR / "body.png").convert("RGBA")
        self.size = (int(self.body.width * self.k), int(self.body.height * self.k))
        self.clip = self._frames(DIR / "wake.png")
        self.cx, self.cy = self.W // 2, int(self.H * 0.38)        # the pick's centre
        self.lesson = None                                         # the words, drawn once
        self.keys_on = -1
        self.skip_box = None
        if layered.available():
            self.surface = layered.Layered(root, x, y, self.W, self.H)
            self.win = self.surface.win
            self.canvas = None
        else:
            import tkinter as tk
            self.surface = None
            self.win = tk.Toplevel(root)
            self.win.overrideredirect(True)
            self.win.attributes("-topmost", True)
            self.win.geometry(f"{self.W}x{self.H}+{x}+{y}")
            self.canvas = tk.Canvas(self.win, width=self.W, height=self.H, bg=self.c["page"], highlightthickness=0)
            self.canvas.pack()
        self.win.bind("<Button-1>", self._click)
        self.win.bind("<Escape>", lambda _e: self.end())
        self._skip = brandtype.text("Skip", int(13 * s), self.c["sub"] if not self.dark else "#c8ccd2", halo=self.halo)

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

    # ------------------------------------------------------------------------------------------------ frames
    def _m(self, white: float, scale: float):
        Image = self.Image
        w, h = max(1, int(self.m.width * self.k * scale)), max(1, int(self.m.height * self.k * scale))
        a = self.m.getchannel("A").resize((w, h), Image.LANCZOS)
        ink = self.bt._rgb(self.ink)
        col = tuple(int(ink[i] * (1 - white) + 255 * white) for i in range(3))
        im = Image.new("RGBA", (w, h), col + (0,))
        im.putalpha(a)
        return im

    def stage_image(self, tl: dict):
        """One frame of the arrival, see-through, centred on the pick."""
        Image = self.Image
        W, H = self.stage_size()
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if tl["pick_alpha"] > 0:
            ps = tl["pick_scale"]
            body = self.body.resize((max(1, int(self.size[0] * ps)), max(1, int(self.size[1] * ps))), Image.BILINEAR)
            body.putalpha(body.getchannel("A").point(lambda v, f=tl["pick_alpha"]: int(v * f)))
            out.alpha_composite(body, ((W - body.width) // 2, (H - body.height) // 2))
        if tl["m_alpha"] > 0:
            m = self._m(tl["m_white"], tl["m_scale"])
            if tl["m_lift"] > 0.05:                            # floating on its own: a soft shadow so it reads on any wallpaper
                from PIL import ImageFilter
                sh = Image.new("RGBA", m.size, self.bt._rgb(self.halo) + (0,))
                sh.putalpha(m.getchannel("A").filter(ImageFilter.GaussianBlur(max(2, m.width // 40))).point(lambda v: v // 2))
                m = Image.alpha_composite(sh, m)
            m.putalpha(m.getchannel("A").point(lambda v, f=tl["m_alpha"]: int(v * f)))
            mx = W / 2 + self.m_off[0] * self.k
            my = H / 2 + self.m_off[1] * self.k - tl["m_lift"] * self.size[1] * 0.36
            out.alpha_composite(m, (int(mx - m.width / 2), int(my - m.height / 2)))
        return out

    def stage_size(self) -> tuple[int, int]:
        return int(self.size[0] * 1.5), int(self.size[1] * 1.5)

    def _lesson(self):
        """'Meet Mickey', then 'Tap Ctrl twice to call me.', the keys, 'Try it now.' and the other ways in."""
        Image, bt, s, c = self.Image, self.bt, self.s, self.c
        lines = [bt.meet_mickey(int(46 * s), c, halo=self.halo),
                 bt.text(self.hello, int(16 * s), "#c8ccd2" if self.dark else c["sub"], halo=self.halo),
                 bt.text("Tap Ctrl twice to call me.", int(22 * s), self.ink, "SemiBold", halo=self.halo)]
        sub = "#c8ccd2" if self.dark else c["sub"]
        tail = [bt.text("Try it now.", int(17 * s), c["g1"] if self.dark else c["g2"], "SemiBold", halo=self.halo),
                bt.text("Or press Alt + M, say “Mickey”, or right-click my pick by the clock.", int(13 * s), sub,
                        halo=self.halo)]
        return lines, tail

    def _key(self, on: bool):
        """One Ctrl key: a rounded key, lit blue when it is its turn."""
        from PIL import ImageDraw, ImageFilter
        Image, bt, s, c = self.Image, self.bt, self.s, self.c
        w, h, k = int(84 * s), int(46 * s), 3
        img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if on:
            d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=12 * s * k, fill=bt._rgb("#2867e6") + (255,))
        else:
            fill = (24, 26, 32, 190) if self.dark else (255, 255, 255, 215)
            line = (255, 255, 255, 140) if self.dark else (31, 31, 31, 90)
            d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=12 * s * k, fill=fill, outline=line, width=int(1.5 * s * k))
        img = img.resize((w, h), Image.LANCZOS)
        label = bt.text("Ctrl", int(17 * s), "#ffffff" if on or self.dark else "#1f1f1f", "SemiBold")
        img.alpha_composite(label, ((w - label.width) // 2, (h - label.height) // 2))
        if on:                                                  # a soft blue light round the lit key
            glow = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
            g = Image.new("RGBA", img.size, (40, 103, 230, 0))
            g.putalpha(img.getchannel("A").point(lambda v: v // 2))
            glow.alpha_composite(g, (20, 20))
            glow = glow.filter(ImageFilter.GaussianBlur(10))
            glow.alpha_composite(img, (20, 20))
            return glow, 20
        return img, 0

    def frame(self, stage, keys_on: int = -1):
        """The whole window as one see-through image."""
        Image, s = self.Image, self.s
        out = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        out.alpha_composite(stage, (self.cx - stage.width // 2, self.cy - stage.height // 2))
        sk = self._skip
        self.skip_box = (self.W - sk.width - int(12 * s), int(10 * s), self.W - int(12 * s), int(10 * s) + sk.height)
        out.alpha_composite(sk, self.skip_box[:2])
        if self.lesson is not None:
            lines, tail = self.lesson
            y = self.cy + self.size[1] // 2 + int(14 * s)
            for im in lines:
                out.alpha_composite(im, ((self.W - im.width) // 2, y))
                y += im.height + int(8 * s)
            y += int(6 * s)
            gap = int(14 * s)
            kw = int(84 * s)
            for n in range(2):
                img, pad = self._key(n == keys_on)
                x0 = self.W // 2 - kw - gap // 2 + n * (kw + gap)
                out.alpha_composite(img, (x0 - pad, y - pad))
            y += int(46 * s) + int(18 * s)
            for im in tail:
                out.alpha_composite(im, ((self.W - im.width) // 2, y))
                y += im.height + int(4 * s)
        return out

    def _present(self, img, force: bool = False) -> None:
        if self.ended and not force:
            return
        self._last_img = img
        if self.surface is not None:
            self.surface.show(img)
            return
        from PIL import ImageTk
        bg = self.Image.new("RGBA", img.size, self.c["page"])
        bg.alpha_composite(img)
        self._photo = ImageTk.PhotoImage(bg)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")

    # ------------------------------------------------------------------------------------------------ playing
    def start(self) -> None:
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
        self._present(self.frame(self.stage_image(tl)))
        self.win.after(16, self._tick)

    def _clip_stage(self, i: int):
        img = self.clip[i][0]
        W, H = self.stage_size()
        out = self.Image.new("RGBA", (W, H), (0, 0, 0, 0))
        out.alpha_composite(img, ((W - img.width) // 2, (H - img.height) // 2))
        return out

    def _play(self, i: int) -> None:
        if self.ended:
            return
        if i >= len(self.clip):
            self._teach()
            return
        self._present(self.frame(self._clip_stage(i)))
        self.win.after(self.clip[i][1], lambda: self._play(i + 1))

    def _teach(self) -> None:
        """'Tap Ctrl twice to call me. Try it now.' and wait."""
        self.lesson = self._lesson()
        self._last_stage = self._clip_stage(len(self.clip) - 1)
        self.waiting = True
        self._pulse(0)

    def _pulse(self, n: int) -> None:
        if self.ended:
            return
        on = n % 3 if n % 3 < 2 else -1          # key one, key two, then a rest
        self._present(self.frame(self._last_stage, on))
        self.win.after(260 if n % 3 < 2 else 700, lambda: self._pulse(n + 1))

    def _click(self, e) -> None:
        b = self.skip_box
        if b and b[0] - 8 <= e.x <= b[2] + 8 and b[1] - 8 <= e.y <= b[3] + 8:
            self.end()

    # ------------------------------------------------------------------------------------------------ ending
    def summoned(self) -> None:
        """The user called Mickey: the lesson worked. The intro steps aside for the chat."""
        self.end()

    def end(self) -> None:
        if self.ended:
            return
        mark_done()
        self.ended = True
        self._fade(1.0, getattr(self, "_last_img", None))

    def _fade(self, a: float, img) -> None:
        if a <= 0.05 or img is None:
            self._close()
            return
        try:
            if self.surface is not None:
                f = img.copy()
                f.putalpha(img.getchannel("A").point(lambda v: int(v * a)))
                self.surface.show(f)
            else:
                self.win.attributes("-alpha", a)
        except Exception:  # noqa: BLE001
            self._close()
            return
        self.win.after(16, lambda: self._fade(a - 0.14, img))

    def _close(self) -> None:
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
        if self.on_end:
            self.on_end()