"""Draws assets/demo.gif and assets/demo.png from the REAL output of `mickey demo`, in Mickey's look.

    python assets/build/make_demo.py

It runs `python -m mickey demo -y` (the actual agent on the simulated desktop; no model, no network, nothing on your real
screen), splits the output into its three chapters, and draws them into a terminal window, one line at a time. Only the
colours, the window and the captions are drawn; every line of text is what the command printed. Needs Pillow and numpy.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_studio as ms  # noqa: E402
import studio as st  # noqa: E402
from PIL import ImageFont  # noqa: E402


class mp:  # a tiny shim over the studio helpers, so the drawing code below reads the same as before
    ROOT = st.mb.ROOT
    GOLD, GREEN, INK = (255, 206, 84), (110, 196, 150), (246, 240, 233)
    ImageFont = ImageFont
    rr = staticmethod(st.rr)

    @staticmethod
    def night(w, h):
        t = ms.THEMES["dark"]
        return st.mesh(w, h, t["mesh"], base=t["base"])

    @staticmethod
    def font(size, weight="regular"):
        if weight == "mono":
            return ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", size)
        return st.bf(size, "Regular")

    @staticmethod
    def width(s, size, weight="regular"):
        return st.width(s, size, "Regular")

    @staticmethod
    def text(d, xy, s, size, fill, weight="regular", anchor="la"):
        st.T(d, xy, s, size, fill, "Regular", anchor=anchor)

ROOT = mp.ROOT
W, H = 1200, 720
CAPTIONS = ["1  ·  It learns a task once.", "2  ·  Then repeats a different one from memory. No model.", "3  ·  Anything risky? It asks first."]


def real_output() -> list[str]:
    env = dict(os.environ, MICKEY_PLATFORM="fake", PYTHONIOENCODING="utf-8", MICKEY_HOME=tempfile.mkdtemp(prefix="mickey-demo-"))
    env["MICKEY_CONFIG"] = str(Path(env["MICKEY_HOME"]) / "config.json")
    out = subprocess.run([sys.executable, "-W", "ignore", "-m", "mickey", "demo", "-y"], cwd=ROOT, env=env, capture_output=True,
                         text=True, encoding="utf-8", timeout=180).stdout
    return re.sub(r"\x1b\[[0-9;]*m", "", out).splitlines()


def chapters(lines: list[str]) -> list[list[str]]:
    chs, cur = [], None
    for ln in lines:
        if re.match(r"^\d\)", ln):
            cur = [ln]; chs.append(cur)
        elif cur is not None:
            cur.append(ln)
    out = []
    for ch in chs:
        keep = [ln.rstrip() for ln in ch if ln.strip() and not ln.strip().startswith("Go? [Y/n]")]
        out.append(keep[:14])
    return out


def colour(line: str):
    s = line.strip()
    if re.match(r"^\d\)", s):
        return mp.GOLD
    if s.startswith("·"):
        return (150, 142, 136)
    if s.startswith("✓") or s.startswith("→ you say") or "👍" in s:
        return mp.GREEN
    if s.startswith("⚠"):
        return (255, 138, 76)
    if s.startswith("→"):
        return mp.INK
    if s.startswith("Final screen") or s.startswith("Invoice screen"):
        return mp.GOLD
    if s.startswith("Was that right") or s.startswith("I read it"):
        return (150, 142, 136)
    return mp.INK


SYMBOLS = set("⚠✓✔")


def put(d, x, y, s, f, fill):
    """Draws text in the mono font, taking the few symbols it lacks (warning sign, tick) from Segoe UI Symbol."""
    sym = mp.ImageFont.truetype(r"C:\Windows\Fonts\seguisym.ttf", 19) if os.path.exists(r"C:\Windows\Fonts\seguisym.ttf") else f
    for ch in s:
        ff = sym if ch in SYMBOLS else f
        d.text((x, y + (1 if ch in SYMBOLS else 0)), ch, font=ff, fill=fill)
        x += ff.getlength(ch) if ch in SYMBOLS else f.getlength(ch)
    return x


def draw_line(d, x, y, line, f):
    s = line.rstrip(); c = colour(line)
    # step lines: "→ Open Invoices  (from memory · 8 ms)" shows the source in gold
    m = re.match(r"^(\s*→ .*?)(\s+\(.*\))$", s)
    if m:
        x2 = put(d, x, y, m.group(1), f, mp.INK)
        put(d, x2, y, m.group(2), f, mp.GOLD)
    else:
        put(d, x, y, s, f, c)


def frame(bg, lines, shown, caption, cursor=False):
    img = bg.copy()
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    mp.rr(ImageDraw.Draw(sh), (60, 74, W - 60, 604), 22, fill=(0, 0, 0, 170))
    from PIL import ImageFilter
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(26)))
    d = ImageDraw.Draw(img)
    mp.rr(d, (60, 50, W - 60, 580), 22, fill=(27, 24, 28), outline=(58, 52, 58), w=2)
    d.rounded_rectangle((61, 51, W - 61, 98), radius=21, fill=(38, 34, 39)); d.rectangle((61, 80, W - 61, 98), fill=(38, 34, 39))
    for i, c in enumerate(((255, 96, 92), (255, 189, 68), (0, 202, 78))):
        d.ellipse((86 + i * 26, 66, 100 + i * 26, 80), fill=c)
    mp.text(d, (W // 2, 74), "mickey demo", 17, (150, 142, 136), "regular", anchor="mm")
    f = mp.font(20, "mono")
    for i, ln in enumerate(lines[:shown]):
        draw_line(d, 92, 122 + i * 31, ln, f)
    if cursor and shown <= len(lines):
        d.rectangle((92, 122 + shown * 31 + 3, 104, 122 + shown * 31 + 24), fill=mp.GOLD)
    if caption:
        w = mp.width(caption, 23, "regular") + 60
        x0 = (W - w) / 2
        mp.rr(d, (x0, 626, x0 + w, 684), 29, fill=(33, 29, 33), outline=(72, 64, 70), w=2)
        mp.text(d, (W / 2, 655), caption, 23, mp.INK, "regular", anchor="mm")
    return img


def build():
    chs = chapters(real_output())
    assert len(chs) == 3, f"expected 3 chapters, got {len(chs)}"
    bg = mp.night(W, H)
    frames, durs = [], []
    for k, lines in enumerate(chs):
        for n in range(1, len(lines) + 1):
            frames.append(frame(bg, lines, n, CAPTIONS[k], cursor=True)); durs.append(240)
        frames.append(frame(bg, lines, len(lines), CAPTIONS[k])); durs.append(2200)
    final = frame(bg, chs[2], len(chs[2]), CAPTIONS[2])
    final.convert("RGB").save(ROOT / "assets" / "demo.png", optimize=True)
    small = [f.convert("RGB").resize((960, 576), Image.LANCZOS) for f in frames]
    pal = [f.quantize(colors=112, method=Image.MEDIANCUT, dither=Image.NONE) for f in small]
    pal[0].save(ROOT / "assets" / "demo.gif", save_all=True, append_images=pal[1:], duration=durs, loop=0, optimize=True, disposal=1)
    return [ROOT / "assets" / "demo.png", ROOT / "assets" / "demo.gif"]


if __name__ == "__main__":
    for p in build():
        print("wrote", p.relative_to(ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
