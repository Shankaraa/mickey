"""Mickey's launch visuals, drawn from code: the hero, the social card, the "how it works" card, the logo lockups and a
short looping animation of Mickey's pick flying to a button.

    python assets/build/make_promo.py

Everything here is an ILLUSTRATION: a drawn app window and a drawn pointer, not a screen recording. The README says so
under each one. They use the brand in docs/BRAND.md (the pick from assets/build/make_brand.py) and nothing from the old
mouse mascot. Needs Pillow and numpy; uses Windows fonts (Segoe UI) when present and falls back to Pillow's default.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_brand as mb  # noqa: E402
import wordmark as wm  # noqa: E402

ROOT = mb.ROOT
OUT = ROOT / "assets" / "brand"

# ------------------------------------------------------------------------------------------ palette and type
NIGHT_TOP, NIGHT_BOT = (20, 16, 18), (58, 38, 28)
GOLD, BROWN, SLATE, CREAM = mb.GOLD, mb.BROWN, mb.SLATE, (244, 232, 214)
GREEN, ORANGE = mb.GREEN, mb.AMBER
WIN_BG, WIN_SIDE, WIN_LINE, WIN_ROW = (29, 26, 30), (36, 32, 36), (52, 46, 52), (38, 34, 39)
INK, SUB = (246, 240, 233), (168, 160, 154)

_FONTS = {}


def font(size: int, weight: str = "regular"):
    key = (size, weight)
    if key not in _FONTS:
        names = {"black": ("seguibl.ttf",), "bold": ("segoeuib.ttf",), "regular": ("segoeui.ttf",), "light": ("segoeuil.ttf",),
                 "mono": ("consola.ttf",)}[weight]
        f = None
        for base in (r"C:\Windows\Fonts", "/usr/share/fonts/truetype/dejavu", "/Library/Fonts"):
            for n in names + ("DejaVuSans-Bold.ttf" if weight in ("black", "bold") else "DejaVuSans.ttf",):
                try:
                    f = ImageFont.truetype(str(Path(base) / n), size); break
                except OSError:
                    continue
            if f:
                break
        _FONTS[key] = f or ImageFont.load_default()
    return _FONTS[key]


def text(d, xy, s, size, fill, weight="regular", anchor="la", spacing=0):
    f = font(size, weight)
    if spacing:
        x, y = xy
        for ch in s:
            d.text((x, y), ch, font=f, fill=fill, anchor=anchor); x += f.getlength(ch) + spacing
        return x
    d.text(xy, s, font=f, fill=fill, anchor=anchor)
    return xy[0] + f.getlength(s)


def width(s, size, weight="regular", spacing=0):
    return font(size, weight).getlength(s) + spacing * len(s)


def rr(d, box, r, fill=None, outline=None, w=1):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=w)


def layer_draw(img, fn):
    """Draws translucent shapes on a clear layer and composites it: Pillow overwrites, not blends, on an RGBA canvas."""
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0)); fn(ImageDraw.Draw(lay)); img.alpha_composite(lay)


def lerp(a, b, t):
    return a + (b - a) * t


def ease(t):
    t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3


def ease_io(t):
    t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)


def bez(p0, p1, p2, p3, t):
    u = 1 - t
    return (u**3*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t**3*p3[0], u**3*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t**3*p3[1])


def night(w, h):
    """The background: a warm cocoa night with a faint gold glow low on the left and a little dust."""
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    top, bot = np.array(NIGHT_TOP, np.float32), np.array(NIGHT_BOT, np.float32)
    a = top * (1 - y ** 1.4) + bot * (y ** 1.4)
    a = np.broadcast_to(a, (h, w, 3)).copy()
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    glow = np.clip(1 - np.hypot((xx - w * 0.12) / (w * 0.55), (yy - h * 1.02) / (h * 0.7)), 0, 1) ** 2
    a += glow[..., None] * np.array([90, 56, 18], np.float32) * 0.9
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).convert("RGBA")
    rng = np.random.default_rng(7); d = ImageDraw.Draw(img)
    for _ in range(70):
        x, y0 = rng.integers(0, w), rng.integers(0, int(h * 0.62)); r = rng.choice([1, 1, 1, 2]); c = int(rng.integers(60, 150))
        d.ellipse([x - r, y0 - r, x + r, y0 + r], fill=(255, 226, 170, c))
    return img


# ------------------------------------------------------------------------------------------ the drawn app
WX, WY, WW, WH = 740, 118, 800, 500                          # the app window on the 1600 x 800 canvas
ROWS = [("INV-1001", "Northwind", "$1,240.00", "Paid"), ("INV-1002", "Lumen", "$860.00", "Paid"),
        ("INV-1003", "Globex Corp", "$500.00", "Due"), ("INV-1004", "Kitehouse", "$2,310.00", "Due"),
        ("INV-1005", "Fieldline", "$395.00", "Draft")]
ROW_Y0, ROW_H = WY + 196, 54
BTN = (WX + WW - 196, WY + 78, WX + WW - 36, WY + 122)      # Export PDF
ROW3 = (WX + 20, ROW_Y0 + 2 * ROW_H, WX + WW - 20, ROW_Y0 + 3 * ROW_H - 6)


def app_window(highlight_row: bool = False, button_on: bool = False, done: bool = False) -> Image.Image:
    img = Image.new("RGBA", (1600, 800), (0, 0, 0, 0))
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    rr(ImageDraw.Draw(sh), (WX, WY + 24, WX + WW, WY + WH + 24), 22, fill=(0, 0, 0, 150))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(34)))
    d = ImageDraw.Draw(img)
    rr(d, (WX, WY, WX + WW, WY + WH), 22, fill=WIN_BG, outline=WIN_LINE, w=2)
    d.rounded_rectangle((WX + 1, WY + 1, WX + 190, WY + WH - 1), radius=21, fill=WIN_SIDE)
    d.rectangle((WX + 170, WY + 1, WX + 190, WY + WH - 1), fill=WIN_SIDE)
    d.line((WX + 190, WY + 1, WX + 190, WY + WH - 2), fill=WIN_LINE, width=2)
    for i, c in enumerate(((255, 96, 92), (255, 189, 68), (0, 202, 78))):                # window dots
        d.ellipse((WX + 20 + i * 24, WY + 20, WX + 34 + i * 24, WY + 34), fill=c)
    text(d, (WX + 28, WY + 66), "Acme Billing", 20, INK, "bold")
    for i, (name, n, on) in enumerate((("Invoices", "128", True), ("Customers", "46", False), ("Payments", "312", False), ("Reports", "", False))):
        y = WY + 118 + i * 46
        if on: rr(d, (WX + 14, y - 8, WX + 176, y + 30), 10, fill=(58, 48, 40))
        d.ellipse((WX + 28, y + 4, WX + 40, y + 16), fill=GOLD if on else (84, 76, 82))
        text(d, (WX + 52, y), name, 17, INK if on else SUB, "bold" if on else "regular")
        if n: text(d, (WX + 168, y + 2), n, 14, SUB, anchor="ra")
    text(d, (WX + 218, WY + 64), "Invoices", 28, INK, "bold")
    text(d, (WX + 218, WY + 100), "128 invoices  ·  3 due this week", 15, SUB)
    rr(d, BTN, 12, fill=GOLD if button_on else (56, 49, 56), outline=GOLD if not button_on else None, w=2)
    text(d, ((BTN[0] + BTN[2]) // 2, (BTN[1] + BTN[3]) // 2 - 1), "Export PDF", 18, (36, 26, 14) if button_on else INK, "bold", anchor="mm")
    for x, label in ((WX + 220, "Invoice"), (WX + 380, "Customer"), (WX + 560, "Amount"), (WX + 690, "Status")):
        text(d, (x, WY + 160), label, 13, SUB, "bold")
    d.line((WX + 218, WY + 188, WX + WW - 36, WY + 188), fill=WIN_LINE, width=1)
    for i, (inv, cust, amt, st) in enumerate(ROWS):
        y = ROW_Y0 + i * ROW_H
        if i == 2 and highlight_row:
            rr(d, (WX + 206, y + 2, WX + WW - 26, y + ROW_H - 6), 10, fill=(70, 56, 34), outline=(GOLD[0], GOLD[1], GOLD[2]), w=2)
        elif i % 2 == 0:
            rr(d, (WX + 206, y + 2, WX + WW - 26, y + ROW_H - 6), 10, fill=WIN_ROW)
        text(d, (WX + 222, y + 14), inv, 17, INK, "bold"); text(d, (WX + 380, y + 14), cust, 17, INK)
        text(d, (WX + 560, y + 14), amt, 17, INK)
        col = {"Paid": (76, 195, 138), "Due": (245, 177, 76), "Draft": (150, 150, 160)}[st]
        label = "Exported" if (i == 2 and done) else st
        col = GREEN if (i == 2 and done) else col
        w = width(label, 14, "bold") + 24
        rr(d, (WX + 690, y + 10, WX + 690 + w, y + 38), 14, fill=(col[0] // 4, col[1] // 4, col[2] // 4))
        text(d, (WX + 702, y + 14), label, 14, col, "bold")
    return img


def pill(typed: str, caret: bool, level: float, label: str = "Listening") -> Image.Image:
    img = Image.new("RGBA", (1600, 800), (0, 0, 0, 0))
    x0, y0, x1, y1 = 880, 672, 1396, 738
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0)); rr(ImageDraw.Draw(sh), (x0, y0 + 10, x1, y1 + 10), 33, fill=(0, 0, 0, 160))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(img)
    rr(d, (x0, y0, x1, y1), 33, fill=(34, 29, 33, 245), outline=(70, 62, 66), w=2)
    base = (10, 18, 28, 36, 28, 18, 10)
    for i in range(7):                                          # the voice meter: a fixed waveform shape that swells with the voice
        h = base[i] * (0.55 + 0.7 * level + 0.25 * math.sin(i * 1.7 + level * 9)) + 4
        rr(d, (x0 + 28 + i * 11, (y0 + y1) / 2 - h / 2, x0 + 35 + i * 11, (y0 + y1) / 2 + h / 2), 3, fill=GOLD)
    end = text(d, (x0 + 112, (y0 + y1) / 2 - 15), typed, 25, INK, "regular")
    if caret: d.rectangle((end + 3, (y0 + y1) / 2 - 15, end + 5, (y0 + y1) / 2 + 15), fill=GOLD)
    text(d, (x1 - 28, (y0 + y1) / 2 - 1), label, 15, SUB, "bold", anchor="rm")
    return img


_SPRITES: dict = {}


def sprite(px: int, badge: str | None = None) -> Image.Image:
    key = (px, badge)
    if key not in _SPRITES:
        big = px * mb.S
        im = mb.pick(px * 2, pad=0.84, shadow=True).resize((big, big), Image.LANCZOS)
        if badge:
            im = Image.alpha_composite(im, mb._badge(badge, px))
        _SPRITES[key] = im.resize((px, px), Image.LANCZOS)
    return _SPRITES[key]


TIPFRAC = (27 / 64, 5 / 64)                                      # where the point is inside the sprite


def put_pick(img, tip, px=112, badge=None, alpha=1.0, scale=1.0):
    s = sprite(px, badge)
    if scale != 1.0:
        s = s.resize((int(px * scale), int(px * scale)), Image.LANCZOS)
    if alpha < 1.0:
        s = s.copy(); s.putalpha(s.getchannel("A").point(lambda v: int(v * alpha)))
    img.alpha_composite(s, (int(tip[0] - TIPFRAC[0] * s.width), int(tip[1] - TIPFRAC[1] * s.height)))


def trail(img, pts, upto, strength=1.0):
    n = len(pts)

    def go(d):
        for i, (x, y) in enumerate(pts[:upto]):
            if i % 3: continue
            a = int(200 * strength * (i / max(1, n)) ** 1.2); r = 2 + 3 * (i / max(1, n))
            d.ellipse((x - r, y - r, x + r, y + r), fill=(GOLD[0], GOLD[1], GOLD[2], a))
    layer_draw(img, go)


def ring(img, c, t):
    r = lerp(54, 16, ease(t)); a = int(255 * (1 - 0.5 * ease(t)))
    layer_draw(img, lambda d: d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), outline=(GOLD[0], GOLD[1], GOLD[2], a), width=4))


def frame_gold(img, a):
    if a <= 0.01: return
    layer_draw(img, lambda d: rr(d, (WX - 5, WY - 5, WX + WW + 5, WY + WH + 5), 26, outline=(GOLD[0], GOLD[1], GOLD[2], int(230 * a)), w=4))


def toast(img, t):
    k = ease(t); x = WX + WW - 372 + (1 - k) * 60; y = WY + WH - 44
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    rr(d, (x, y, x + 330, y + 66), 16, fill=(30, 28, 31, 250), outline=(70, 62, 66), w=2)
    d.ellipse((x + 18, y + 17, x + 50, y + 49), fill=GREEN)
    d.line([(x + 26, y + 33), (x + 31, y + 39), (x + 43, y + 26)], fill=(255, 255, 255), width=4, joint="curve")
    text(d, (x + 64, y + 12), "Exported INV-1003.pdf", 18, INK, "bold"); text(d, (x + 64, y + 38), "Saved to Documents  ·  3 steps  ·  2.9 s", 13, SUB)
    lay.putalpha(lay.getchannel("A").point(lambda v: int(v * k)))
    img.alpha_composite(lay)


def label_chip(img, at, s):
    w = width(s, 17, "bold") + 28

    def go(d):
        rr(d, (at[0], at[1], at[0] + w, at[1] + 38), 19, fill=(30, 26, 30, 245), outline=(70, 62, 66), w=2)
        d.ellipse((at[0] + 12, at[1] + 13, at[0] + 24, at[1] + 25), fill=GOLD)
        text(d, (at[0] + 32, at[1] + 7), s, 17, INK, "bold")
    layer_draw(img, go)


# ------------------------------------------------------------------------------------------ the animation
TYPED = "Export invoice 1003 as PDF"
P_START = (1368, 706)
P_ROW = (WX + 240, ROW_Y0 + 2 * ROW_H + 26)
P_BTN = (BTN[2] - 34, BTN[3] - 10)                              # the point rests on the button's corner, so its label stays readable
PATH1 = [bez(P_START, (1230, 560), (900, 560), P_ROW, i / 60) for i in range(61)]
PATH2 = [bez(P_ROW, (900, 300), (1180, 150), P_BTN, i / 40) for i in range(41)]
DUR = 5.6


def scene(t: float, base_bg: Image.Image) -> Image.Image:
    typing = max(0.0, min(1.0, (t - 0.35) / 1.2))
    n = int(len(TYPED) * ease_io(typing))
    listening = t < 1.75
    level = (0.35 + 0.65 * abs(math.sin(t * 9.0))) if 0.3 < t < 1.7 else 0.3
    busy = 1.75 <= t < 4.15
    has_row = 3.05 <= t
    btn = 4.0 <= t < 4.5
    done = t >= 4.1
    img = base_bg.copy()
    img.alpha_composite(app_window(has_row and not done, btn, done))
    if busy or done:
        frame_gold(img, ease((t - 1.75) / 0.3) if t < 4.2 else max(0.0, 1 - (t - 4.2) / 0.6))
    img.alpha_composite(pill(TYPED[:n], listening and int(t * 3) % 2 == 0, level, "Listening" if listening else ("Working" if not done else "Done")))
    # the pick
    if t < 1.75:
        pass
    elif t < 2.1:                                                # appears at the pill
        k = ease((t - 1.75) / 0.35); put_pick(img, P_START, alpha=k, scale=0.7 + 0.3 * k)
    elif t < 3.05:                                               # flies to the row
        k = ease_io((t - 2.1) / 0.95); i = int(k * 60)
        trail(img, PATH1, i); put_pick(img, PATH1[i])
    elif t < 3.45:                                               # rings the target
        k = (t - 3.05) / 0.4; trail(img, PATH1, 60, 1 - k); ring(img, P_ROW, k); put_pick(img, P_ROW)
        label_chip(img, (P_ROW[0] + 64, P_ROW[1] - 6), "Open INV-1003")
    elif t < 4.05:                                               # on to the button
        k = ease_io((t - 3.45) / 0.6); i = int(k * 40)
        trail(img, PATH2, i); put_pick(img, PATH2[i])
    elif t < 4.5:
        ring(img, P_BTN, (t - 4.05) / 0.45); put_pick(img, P_BTN, badge=None if t < 4.15 else "done")
    else:
        put_pick(img, P_BTN, badge="done")
    if t >= 4.15:
        toast(img, (t - 4.15) / 0.4)
    return img


def card_text(img):
    """The hero's words, on the left."""
    mark = mb.pick(96, pad=0.9)
    img.alpha_composite(mark, (88, 78))
    img.alpha_composite(wm.word(92, INK), (186, 82))
    d = ImageDraw.Draw(img)
    chip = "Open source  ·  Windows and Linux"
    w = width(chip, 17, "bold") + 36
    layer_draw(img, lambda dd: rr(dd, (88, 218, 88 + w, 260), 21, fill=(255, 206, 84, 34), outline=(255, 206, 84, 130), w=2))
    d = ImageDraw.Draw(img)
    text(d, (106, 227), chip, 17, GOLD, "bold")
    size = 100
    tail = "does it."

    def build_word(sz):
        return wm.word(int(sz * 1.32), GOLD)

    word = build_word(size)
    while word.width + 10 + width(tail, size, "black", -3) > 600:
        size -= 2
        word = build_word(size)
    asc = font(size, "black").getmetrics()[0]
    text(d, (84, 292), "Say it.", size, INK, "black", spacing=-3)
    y2 = 292 + int(size * 1.24)
    base2 = y2 + asc
    img.alpha_composite(word, (76, int(base2 - 0.702 * word.height)))
    text(d, (76 + word.width + 4, y2), tail, size, GOLD, "black", spacing=-3)
    size_for_sub = size
    sub = ["The voice and screen agent for any app.", "Any model. You stay in charge."]
    for i, line in enumerate(sub):
        text(d, (90, 292 + int(size_for_sub * 2.18) + 52 + i * 38), line, 27, (206, 198, 190), "regular")
    x = 90
    for fact in ("Safety gate on every action", "Esc stops it", "Local models welcome"):   # all true today (README, "What works today")
        w = width(fact, 17, "bold") + 44
        layer_draw(img, lambda dd, x=x, w=w: rr(dd, (x, 668, x + w, 710), 21, fill=(255, 255, 255, 14), outline=(255, 255, 255, 46), w=2))
        d = ImageDraw.Draw(img)
        d.ellipse((x + 16, 683, x + 26, 693), fill=GOLD)
        text(d, (x + 34, 678), fact, 17, (214, 206, 198), "bold")
        x += w + 14


def hero(w=1600, h=800) -> Image.Image:
    bg = night(1600, 800)
    img = scene(4.9, bg)
    card_text(img)
    return img.convert("RGB").resize((w, h), Image.LANCZOS) if (w, h) != (1600, 800) else img.convert("RGB")


LOGO_T, BLEND_T = 3.1, 0.5
TOTAL = LOGO_T + BLEND_T + DUR - 0.4


def back(t):
    """Ease out with a small overshoot, for the pick dropping in."""
    t = max(0.0, min(1.0, t)); c1, c3 = 1.4, 2.4
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def logo_scene(t: float, bg: Image.Image) -> Image.Image:
    img = bg.copy()
    k = back(t / 0.9)
    glow = ease(t / 1.2) * (0.6 + 0.4 * math.sin(t * 2.2))
    yy, xx = np.mgrid[0:800, 0:1600].astype(np.float32)
    g = np.clip(1 - np.hypot((xx - 560) / 420, (yy - 380) / 330), 0, 1) ** 2.2
    gl = Image.new("RGBA", img.size, (255, 190, 80, 0))
    gl.putalpha(Image.fromarray((g * 70 * glow).astype(np.uint8)))
    img = Image.alpha_composite(img, gl)
    big = sprite(330)
    ang = (1 - ease(t / 1.0)) * -28
    s_ = big.resize((int(330 * (0.55 + 0.45 * k)),) * 2, Image.LANCZOS).rotate(ang, resample=Image.BICUBIC, expand=True)
    cy = 372 - (1 - min(1.0, k)) * 220
    img.alpha_composite(s_, (int(560 - s_.width / 2), int(cy - s_.height / 2)))
    prog = max(0.0, min(1.0, (t - 0.75) / 1.55))
    if prog > 0:
        w = wm.word(330, INK, prog)
        img.alpha_composite(w, (700, 232))
    if t > 2.1:
        k2 = ease((t - 2.1) / 0.5)
        lay = Image.new("RGBA", img.size, (0, 0, 0, 0)); dd = ImageDraw.Draw(lay)
        text(dd, (720, 590), "Say it. Mickey does it.", 40, GOLD, "bold")
        lay.putalpha(lay.getchannel("A").point(lambda v: int(v * k2)))
        img.alpha_composite(lay)
    return img


def flow_scene(t: float, bg: Image.Image) -> Image.Image:
    f = scene(t, bg); card_text(f); return f


def timeline(t: float, bg: Image.Image) -> Image.Image:
    if t < LOGO_T:
        return logo_scene(t, bg)
    if t < LOGO_T + BLEND_T:
        k = (t - LOGO_T) / BLEND_T                                   # fade the logo out to the night sky, then the app in
        if k < 0.5:
            return Image.blend(logo_scene(LOGO_T, bg), bg, ease_io(k * 2))
        return Image.blend(bg, flow_scene(0.0, bg), ease_io(k * 2 - 1))
    return flow_scene(t - LOGO_T - BLEND_T + 0.0, bg)


def hook_frames(fps=15, scale=0.5):
    bg = night(1600, 800)
    out = []
    for i in range(int(TOTAL * fps)):
        out.append(timeline(i / fps, bg).convert("RGB").resize((int(1600 * scale), int(800 * scale)), Image.LANCZOS))
    return out


# ------------------------------------------------------------------------------------------ how it works (light card)
def how_it_works() -> Image.Image:
    W, H = 1600, 900
    img = Image.new("RGB", (W, H), (247, 243, 238)); d = ImageDraw.Draw(img)
    text(d, (96, 70), "How it works", 78, (38, 28, 22), "black", spacing=-2)
    text(d, (98, 170), "It looks at the screen, decides, checks it is safe, then acts. You can stop it at any time.", 26, (110, 100, 92))
    steps = [("1", "Hear or read you", "Speak, or type in the bar.", "Your voice is turned into text on your own computer."),
             ("2", "See the screen", "Accessibility, OCR, a pixel detector.", "A vision model only if you turn it on."),
             ("3", "Decide", "Memory first, then a quick decision, then your model.", "What worked once is remembered and repeated free."),
             ("4", "Safety gate", "Allows, asks or blocks every action.", "Delete, send, pay and submit always ask first."),
             ("5", "Click and type", "Real mouse and keyboard, in any app.", "Then it checks the result before the next step.")]
    cw, gap, x0, y0, ch = 270, 26, 96, 300, 360
    for i, (n, title, l1, l2) in enumerate(steps):
        x = x0 + i * (cw + gap)
        card = Image.new("RGBA", (W, H), (0, 0, 0, 0)); cd = ImageDraw.Draw(card)
        rr(cd, (x, y0 + 8, x + cw, y0 + ch + 8), 24, fill=(60, 40, 20, 40))
        img.paste(Image.alpha_composite(img.convert("RGBA"), card.filter(ImageFilter.GaussianBlur(14))).convert("RGB"))
        d = ImageDraw.Draw(img)
        rr(d, (x, y0, x + cw, y0 + ch), 24, fill=(255, 255, 255), outline=(232, 222, 210), w=2)
        d.ellipse((x + 24, y0 + 24, x + 72, y0 + 72), fill=GOLD if i != 3 else (255, 138, 76))
        text(d, (x + 48, y0 + 47), n, 24, (40, 28, 18), "black", anchor="mm")
        text(d, (x + 24, y0 + 98), title, 28, (38, 28, 22), "black")
        for j, line in enumerate(_wrap(l1, 24, cw - 48, "bold")): text(d, (x + 24, y0 + 150 + j * 30), line, 20, (70, 58, 48), "bold")
        for j, line in enumerate(_wrap(l2, 19, cw - 48, "regular")): text(d, (x + 24, y0 + 250 + j * 27), line, 19, (120, 110, 102))
        if i < len(steps) - 1:
            ax = x + cw + 4; ay = y0 + 48
            d.line((ax, ay, ax + gap - 8, ay), fill=BROWN, width=4); d.polygon([(ax + gap - 8, ay - 8), (ax + gap + 2, ay), (ax + gap - 8, ay + 8)], fill=BROWN)
    by = y0 + ch + 56
    rr(d, (96, by, W - 96, by + 112), 24, fill=(255, 246, 224), outline=(240, 214, 150), w=2)
    mark = mb.pick(88, pad=0.9); img.paste(mark, (122, by + 12), mark)
    text(d, (236, by + 20), "You stay in charge", 30, (38, 28, 22), "black")
    text(d, (236, by + 62), "Move the mouse or press Esc and everything stops. Nothing runs past the safety gate. Everything it learns stays on your computer.", 20, (110, 98, 84))
    return img


def _wrap(s, size, maxw, weight):
    words, lines, cur = s.split(), [], ""
    for w_ in words:
        t = (cur + " " + w_).strip()
        if width(t, size, weight) <= maxw: cur = t
        else: lines.append(cur); cur = w_
    if cur: lines.append(cur)
    return lines


# ------------------------------------------------------------------------------------------ logo lockups
def lockup(dark: bool) -> Image.Image:
    W, H = 1300, 330
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    mark = mb.pick(270, pad=0.92, shadow=dark)
    img.alpha_composite(mark, (24, 28))
    word = wm.word(300, INK if dark else (38, 28, 22))
    img.alpha_composite(word, (310, 10))
    return img


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    out = []
    h = hero(); p = OUT / "hero.png"; h.save(p, optimize=True); out.append(p)
    p = OUT / "banner.png"; h.save(p, optimize=True); out.append(p)
    p = OUT / "social-preview.png"; h.resize((1280, 640), Image.LANCZOS).save(p, optimize=True); out.append(p)
    p = OUT / "how-it-works.png"; how_it_works().save(p, optimize=True); out.append(p)
    for dark in (True, False):
        p = OUT / f"logo-{'dark' if dark else 'light'}.png"; lockup(dark).save(p); out.append(p)
    fr = hook_frames()
    pal = [f.quantize(colors=160, method=Image.MEDIANCUT, dither=Image.NONE) for f in fr]
    durs = [66] * len(pal); durs[-1] = 1800
    p = OUT / "hook.gif"
    pal[0].save(p, save_all=True, append_images=pal[1:], duration=durs, loop=0, optimize=True, disposal=1); out.append(p)
    p = OUT / "hook.webp"
    fr[0].save(p, save_all=True, append_images=fr[1:], duration=durs, loop=0, quality=82, method=4); out.append(p)
    return out


if __name__ == "__main__":
    for p in build():
        print("wrote", p.relative_to(ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
