"""Builds Mickey's launch visuals in the studio look (see studio.py), in a WHITE and a BLACK version:

    python assets/build/make_studio.py

    assets/brand/hero-light.png, hero-dark.png        the README header (1600 x 800); hero.png and banner.png are the light one
    assets/brand/social-preview.png                   the GitHub card (1280 x 640)
    assets/brand/how-it-works-light.png, -dark.png    five steps on soft cards
    assets/brand/logo-light.png, logo-dark.png        the mark and the lettering, for light / dark backgrounds
    assets/brand/hook-light.webp, hook-dark.webp      a looping animation (about 6.5 s); hook-light.gif is a small fallback

Everything is an ILLUSTRATION drawn from code (the app window is drawn, the pointer path is scripted); the README says so.
The headline is "Meet" in a normal typeface and "Mickey" in Mickey's own lettering (wordmark.py). Needs Pillow and numpy; uses
Windows fonts (Bahnschrift) when present.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import studio as st  # noqa: E402
import wordmark as wm  # noqa: E402

ROOT = st.mb.ROOT
OUT = ROOT / "assets" / "brand"
W, H = 1600, 800
PX0, PY0 = 820, 126
RY = PY0 + 190
ROW_H = 112
GOLD = (255, 206, 84)
GREEN = (84, 160, 118)

ROWS = [("INV-1002", "Lumen", "$860.00", "Paid"), ("INV-1003", "Globex Corp", "$500.00", "Due")]

THEMES = {
    "light": dict(
        mesh=[(0.04, 0.06, 0.36, (255, 238, 218)), (0.52, 0.00, 0.26, (255, 252, 247)), (1.00, 0.08, 0.30, (252, 226, 205)),
              (0.16, 1.00, 0.30, (252, 228, 208)), (0.80, 0.96, 0.34, (255, 238, 214)), (0.60, 0.55, 0.30, (254, 248, 241)),
              (1.02, 0.60, 0.22, (250, 222, 202)), (-0.04, 0.55, 0.22, (255, 240, 222))], base=(253, 250, 245), ink=(30, 22, 17), sub=(88, 74, 64), faint=(132, 112, 96),
        panel=(255, 255, 255, 250), panel_shadow=(90, 50, 20, 70), panel_line=(236, 230, 222), row_ink=(30, 22, 17), row_sub=(70, 60, 52),
        hi_fill=(255, 226, 150, 130), hi_line=(236, 186, 84, 230), due=(200, 130, 40), paid=GREEN,
        pill=(26, 22, 22, 252), pill_text=(250, 246, 240), wave=GOLD, mark_shadow=0.35,
        sheet=(244, 241, 236), page=(255, 255, 255), card=(255, 255, 255), card_line=(228, 222, 214), tile=(250, 240, 228), tile_gate=(255, 236, 176),
        icon=(120, 80, 52), icon_gate=(150, 96, 36), step=(170, 150, 130), body=(96, 86, 78), arrow=(190, 170, 148), strip=(255, 244, 214), strip_text=(96, 70, 28)),
    "dark": dict(
        mesh=[(0.06, 0.08, 0.34, (58, 38, 26)), (0.52, 0.00, 0.26, (22, 18, 18)), (1.00, 0.12, 0.30, (78, 42, 30)),
              (0.16, 1.00, 0.32, (70, 40, 26)), (0.80, 0.96, 0.34, (92, 58, 30)), (0.60, 0.55, 0.30, (28, 23, 22)),
              (1.02, 0.60, 0.22, (62, 34, 28)), (-0.04, 0.55, 0.22, (48, 32, 22))],
        base=(14, 12, 12), ink=(246, 240, 233), sub=(196, 184, 172), faint=(160, 144, 128),
        panel=(24, 22, 23, 250), panel_shadow=(0, 0, 0, 190), panel_line=(58, 52, 52), row_ink=(246, 240, 233), row_sub=(196, 184, 172),
        hi_fill=(255, 206, 84, 36), hi_line=(255, 206, 84, 170), due=(240, 170, 70), paid=(110, 196, 150),
        pill=(246, 241, 234, 252), pill_text=(30, 22, 17), wave=(214, 150, 30), mark_shadow=0.55,
        sheet=(30, 27, 28), page=(16, 14, 15), card=(40, 36, 37), card_line=(66, 60, 60), tile=(60, 50, 42), tile_gate=(92, 72, 28),
        icon=(255, 206, 84), icon_gate=(255, 214, 110), step=(150, 134, 118), body=(196, 184, 172), arrow=(120, 106, 94), strip=(58, 48, 22), strip_text=(255, 214, 110)),
}
TH = THEMES["light"]
TN = "light"
_C = {}


def use(name: str):
    global TH, TN
    TH, TN = THEMES[name], name


def cached(key, fn):
    k = (TN,) + (key if isinstance(key, tuple) else (key,))
    if k not in _C:
        _C[k] = fn()
    return _C[k]


def ease(t):
    t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3


def ease_io(t):
    t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)


def bez(p0, p1, p2, p3, t):
    u = 1 - t
    return (u**3*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t**3*p3[0], u**3*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t**3*p3[1])


def alpha(img: Image.Image, a: float) -> Image.Image:
    img = img.copy(); img.putalpha(img.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, a))))); return img


# ------------------------------------------------------------------------------------------ the parts of the scene
def bg():
    return cached("bg", lambda: st.mesh(W, H, TH["mesh"], base=TH["base"]))


HEAD = 124                                   # size of "Meet"
BRUSH_H = 186                                # height of the lettered "Mickey" (its cap height is about 0.55 of this)
BASE_Y = 424


def brush_pos():
    meet_w = st.width("Meet", HEAD, "SemiBold", -0.02)
    return int(100 + meet_w + 16), int(BASE_Y - 0.705 * BRUSH_H)


def words(brush_progress: float = 1.0) -> Image.Image:
    """The left column: the mark, the headline ("Meet" in type, "Mickey" in our lettering), the subhead and the details."""
    def static():
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img.alpha_composite(st.pick_rich(112, shadow=TH["mark_shadow"]), (96, 70))
        d = ImageDraw.Draw(img)
        st.T(d, (100, BASE_Y), "Meet", HEAD, TH["ink"], "SemiBold", -0.02, anchor="ls")
        st.T(d, (104, 508), "Say it. Mickey does it.", 40, TH["ink"], "Regular", -0.005, anchor="ls")
        st.T(d, (104, 566), "The open-source voice and screen agent for any app.", 25, TH["sub"], "Regular", anchor="ls")
        st.T(d, (104, 602), "Any model. You stay in charge.", 25, TH["sub"], "Regular", anchor="ls")
        st.T(d, (104, 716), "Windows  ·  Linux  ·  Apache-2.0", 17, TH["faint"], "SemiBold", 0.04)
        return img
    img = cached("words", static).copy()
    if brush_progress > 0:
        x, y = brush_pos()
        img.alpha_composite(wm.word(BRUSH_H, TH["ink"], brush_progress), (x, y))
    return img


def panel_layer(exported: bool) -> Image.Image:
    def build():
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        st.panel(img, PX0, PY0, W + 120, H + 120, fill=TH["panel"], shadow=TH["panel_shadow"], outline=TH["panel_line"])
        d = ImageDraw.Draw(img)
        st.T(d, (PX0 + 64, PY0 + 54), "Invoices", 44, TH["row_ink"], "SemiBold", -0.01)
        st.T(d, (PX0 + 64, PY0 + 112), "128 invoices  ·  3 due this week", 22, TH["faint"], "Regular")
        for i, (inv, cust, amt, status) in enumerate(ROWS):
            y = RY + i * ROW_H
            st.T(d, (PX0 + 70, y + 12), inv, 30, TH["row_ink"], "SemiBold")
            st.T(d, (PX0 + 292, y + 12), cust, 30, TH["row_sub"], "Regular")
            st.T(d, (PX0 + 560, y + 12), amt, 30, TH["row_ink"], "Regular")
            label, col = (("Exported", TH["paid"]) if (i == 1 and exported) else (status, TH["paid"] if status == "Paid" else TH["due"]))
            st.T(d, (PX0 + 700, y + 18), label, 22, col, "SemiBold")
        return img
    return cached(("panel", exported), build)


def highlight(a: float) -> Image.Image:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if a > 0:
        y = RY + ROW_H
        f, o = TH["hi_fill"], TH["hi_line"]
        st.rr(ImageDraw.Draw(img), (PX0 + 36, y - 8, W + 40, y + 92), 26, fill=f[:3] + (int(f[3] * a),), outline=o[:3] + (int(o[3] * a),), w=3)
    return img


def _pill_base(w: int):
    lay = Image.new("RGBA", (w + 80, 170), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    st.rr(d, (40, 52, 40 + w, 134), 41, fill=(40, 16, 4, 100 if TN == "light" else 150))
    lay = lay.filter(ImageFilter.GaussianBlur(20)); d = ImageDraw.Draw(lay)
    st.rr(d, (40, 40, 40 + w, 122), 41, fill=TH["pill"])
    return lay, d


def pill(text: str, a: float = 1.0, wave: float = 0.0) -> Image.Image:
    w = int(st.width("Export INV-1003 as PDF", 27, "Regular") + 150)
    lay, d = _pill_base(w)
    for i, hh in enumerate((12, 22, 32, 22, 14)):
        hh = hh * (0.6 + 0.8 * wave * (0.5 + 0.5 * math.sin(i * 1.6 + wave * 7))) + 2
        st.rr(d, (74 + i * 10, 81 - hh / 2, 80 + i * 10, 81 + hh / 2), 3, fill=TH["wave"])
    st.T(d, (148, 81), text, 27, TH["pill_text"], "Regular", anchor="lm")
    return alpha(lay, a)


def toast(a: float) -> Image.Image:
    lay, d = _pill_base(400)
    d.ellipse((66, 62, 100, 96), fill=GREEN)
    d.line([(74, 79), (81, 87), (93, 70)], fill=(255, 255, 255), width=5, joint="curve")
    st.T(d, (118, 81), "Exported INV-1003.pdf", 27, TH["pill_text"], "Regular", anchor="lm")
    return alpha(lay, a)


def pick(px=250):
    return cached(("pick", px), lambda: st.drop_shadow(st.pick_rich(px), 16, 20, 0.40 if TN == "light" else 0.6))


def put_pick(img, tip, px=250, a=1.0, scale=1.0):
    sh, m = pick(px)
    if scale != 1.0:
        sh = sh.resize((int(sh.width * scale), int(sh.height * scale)), Image.LANCZOS); m = int(m * scale); px = int(px * scale)
    if a < 1.0:
        sh = alpha(sh, a)
    img.alpha_composite(sh, (int(tip[0] - 0.42 * px - m), int(tip[1] - 0.06 * px - m)))


TIP_ROW = (PX0 + 190, RY + ROW_H + 64)
LABEL_AT = (PX0 + 262, RY + ROW_H + 120)


def final_scene() -> Image.Image:
    img = bg().copy()
    img.alpha_composite(words()); img.alpha_composite(panel_layer(False)); img.alpha_composite(highlight(1.0))
    put_pick(img, TIP_ROW)
    img.alpha_composite(pill("Export INV-1003 as PDF", 1.0, 0.4), (LABEL_AT[0] - 40, LABEL_AT[1] - 40))
    return img.convert("RGB")


# ------------------------------------------------------------------------------------------ how it works
def line_icon(d, kind, cx, cy, s, col, w=4):
    if kind == "mic":
        st.rr(d, (cx - s * 0.18, cy - s * 0.42, cx + s * 0.18, cy + s * 0.12), s * 0.18, outline=col, w=w)
        d.arc((cx - s * 0.34, cy - s * 0.30, cx + s * 0.34, cy + s * 0.28), 20, 160, fill=col, width=w)
        d.line((cx, cy + s * 0.28, cx, cy + s * 0.44), fill=col, width=w)
    elif kind == "eye":
        d.arc((cx - s * 0.46, cy - s * 0.30, cx + s * 0.46, cy + s * 0.62), 200, 340, fill=col, width=w)
        d.arc((cx - s * 0.46, cy - s * 0.62, cx + s * 0.46, cy + s * 0.30), 20, 160, fill=col, width=w)
        d.ellipse((cx - s * 0.12, cy - s * 0.12, cx + s * 0.12, cy + s * 0.12), outline=col, width=w)
    elif kind == "spark":
        for ang in range(0, 360, 45):
            a = math.radians(ang); r0, r1 = s * 0.14, s * (0.44 if ang % 90 == 0 else 0.30)
            d.line((cx + r0 * math.cos(a), cy + r0 * math.sin(a), cx + r1 * math.cos(a), cy + r1 * math.sin(a)), fill=col, width=w)
    elif kind == "shield":
        pts = [(cx - s * 0.34, cy - s * 0.38), (cx + s * 0.34, cy - s * 0.38), (cx + s * 0.34, cy + s * 0.04), (cx, cy + s * 0.46), (cx - s * 0.34, cy + s * 0.04)]
        d.line(pts + [pts[0]], fill=col, width=w, joint="curve")
        d.line((cx - s * 0.14, cy + s * 0.02, cx - s * 0.03, cy + s * 0.14, cx + s * 0.18, cy - s * 0.12), fill=col, width=w, joint="curve")
    elif kind == "cursor":
        pts = [(cx - s * 0.30, cy - s * 0.40), (cx - s * 0.30, cy + s * 0.32), (cx - s * 0.10, cy + s * 0.14), (cx + s * 0.02, cy + s * 0.44), (cx + s * 0.14, cy + s * 0.38), (cx + s * 0.04, cy + s * 0.10), (cx + s * 0.32, cy + s * 0.10)]
        d.line(pts + [pts[0]], fill=col, width=w, joint="curve")


def _wrap(s, size, maxw, weight):
    words_, lines, cur = s.split(), [], ""
    for w_ in words_:
        t = (cur + " " + w_).strip()
        if st.width(t, size, weight) <= maxw:
            cur = t
        else:
            lines.append(cur); cur = w_
    if cur:
        lines.append(cur)
    return lines


def how_it_works() -> Image.Image:
    img = Image.new("RGB", (W, 900), TH["page"]); d = ImageDraw.Draw(img)
    st.rr(d, (40, 40, W - 40, 860), 44, fill=TH["sheet"])
    st.T(d, (100, 96), "How Mickey works", 66, TH["row_ink"], "SemiBold", -0.02)
    st.T(d, (102, 184), "It looks at the screen, decides, checks it is safe, then acts. You can stop it at any time.", 28, TH["body"], "Regular")
    steps = [("mic", "Hear you", "Speak or type. Speech is turned into text on your computer."),
             ("eye", "See the screen", "Accessibility, OCR and a pixel detector. A vision model only if you allow it."),
             ("spark", "Decide", "Memory first, then a quick decision, then your model. What worked once repeats free."),
             ("shield", "Safety gate", "Every action is allowed, asked about or blocked. Delete, send, pay and submit always ask."),
             ("cursor", "Click and type", "The real mouse and keyboard, in any app. Then it checks the result.")]
    cw, gap, x0, y0 = 270, 24, 100, 300
    for i, (icon, title, body) in enumerate(steps):
        x = x0 + i * (cw + gap)
        gate = icon == "shield"
        st.rr(d, (x, y0, x + cw, y0 + 460), 30, fill=TH["card"], outline=TH["card_line"], w=2)
        st.rr(d, (x + 28, y0 + 28, x + 116, y0 + 116), 24, fill=TH["tile_gate"] if gate else TH["tile"])
        line_icon(d, icon, x + 72, y0 + 72, 70, TH["icon_gate"] if gate else TH["icon"], 4)
        st.T(d, (x + 28, y0 + 150), f"{i + 1}", 20, TH["step"], "SemiBold")
        st.T(d, (x + 28, y0 + 184), title, 34, TH["row_ink"], "SemiBold", -0.01)
        yy = y0 + 244
        for ln in _wrap(body, 21, cw - 56, "Regular"):
            st.T(d, (x + 28, yy), ln, 21, TH["body"], "Regular"); yy += 31
        if i < len(steps) - 1:
            ax = x + cw + 3
            d.line((ax, y0 + 72, ax + gap - 6, y0 + 72), fill=TH["arrow"], width=3)
            d.polygon([(ax + gap - 10, y0 + 66), (ax + gap - 2, y0 + 72), (ax + gap - 10, y0 + 78)], fill=TH["arrow"])
    d.rounded_rectangle((100, 786, W - 100, 836), radius=25, fill=TH["strip"])
    st.T(d, (130, 811), "You stay in charge.  Move the mouse or press Esc and everything stops. What it learns stays on your computer.", 22, TH["strip_text"], "SemiBold", anchor="lm")
    return img


# ------------------------------------------------------------------------------------------ logos
def lockup(dark_bg: bool) -> Image.Image:
    img = Image.new("RGBA", (1300, 340), (0, 0, 0, 0))
    img.alpha_composite(st.pick_rich(280, shadow=0.5 if dark_bg else 0.30), (20, 28))
    img.alpha_composite(wm.word(310, (246, 240, 233) if dark_bg else (30, 22, 17)), (322, 10))
    return img


# ------------------------------------------------------------------------------------------ the animation
DUR = 6.8
SHOW_WORDS = True            # the site shows the headline as real text, so its animation leaves the left column out


def scene(t: float) -> Image.Image:
    img = bg().copy()
    if SHOW_WORDS:
        img.alpha_composite(alpha(words(brush_progress=ease_io((t - 0.25) / 1.25)), ease(t / 0.7)))
    slide = (1 - ease((t - 0.5) / 1.0)) * 260
    img.alpha_composite(alpha(panel_layer(t >= 4.95), ease((t - 0.5) / 0.6)), (int(slide), 0))
    if t < 1.7:
        return img.convert("RGB")
    start = (PX0 + 560, RY + ROW_H + 260)
    if t < 2.3:                                                  # the pick drops in, the label appears
        a = ease((t - 1.7) / 0.5)
        put_pick(img, start, a=a, scale=0.85 + 0.15 * a)
        typed = "Export INV-1003 as PDF"[: int(22 * ease_io((t - 1.85) / 0.45))]
        if typed:
            img.alpha_composite(pill(typed, a, 1.0), (start[0] + 30, start[1] - 20))
    elif t < 3.5:                                                # it glides to the row
        u = ease_io((t - 2.3) / 1.0)
        pos = bez(start, (start[0] - 90, start[1] - 80), (TIP_ROW[0] + 120, TIP_ROW[1] + 120), TIP_ROW, u)
        img.alpha_composite(highlight(ease((t - 3.1) / 0.4)))
        put_pick(img, pos)
        img.alpha_composite(pill("Export INV-1003 as PDF", 1.0, 0.7 + math.sin(t * 9) * 0.3), (int(pos[0] + 72 - 40), int(pos[1] + 56 - 40)))
    elif t < 4.95:                                               # it rests on the row; then the click
        img.alpha_composite(highlight(1.0))
        press = max(0.0, 1 - abs((t - 4.4) / 0.12))
        put_pick(img, (TIP_ROW[0], TIP_ROW[1] + int(6 * press)))
        img.alpha_composite(pill("Export INV-1003 as PDF", 1.0, 0.4 if t < 4.3 else 0.0), (LABEL_AT[0] - 40, LABEL_AT[1] - 40))
    else:                                                        # done
        f = ease((t - 4.95) / 0.5)
        img.alpha_composite(highlight(1.0 - 0.7 * f))
        put_pick(img, TIP_ROW)
        img.alpha_composite(toast(f), (LABEL_AT[0] - 40, LABEL_AT[1] - 40 + int((1 - f) * 16)))
    return img.convert("RGB")


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    out = []
    for name in ("light", "dark"):
        use(name)
        p = OUT / f"hero-{name}.png"; final_scene().save(p, optimize=True); out.append(p)
        p = OUT / f"how-it-works-{name}.png"; how_it_works().save(p, optimize=True); out.append(p)
        p = OUT / f"logo-{name}.png"; lockup(name == "dark").save(p); out.append(p)
    hero_l = Image.open(OUT / "hero-light.png")
    for n in ("hero.png", "banner.png"):
        p = OUT / n; hero_l.save(p, optimize=True); out.append(p)
    p = OUT / "social-preview.png"; hero_l.resize((1280, 640), Image.LANCZOS).save(p, optimize=True); out.append(p)
    (ROOT / "assets" / "social-preview.png").write_bytes(p.read_bytes())
    fps = 15
    for name in ("light", "dark"):
        use(name)
        frames = [scene(i / fps).resize((800, 400), Image.LANCZOS) for i in range(int(DUR * fps))]
        durs = [int(1000 / fps)] * len(frames); durs[-1] = 2000
        p = OUT / f"hook-{name}.webp"
        frames[0].save(p, save_all=True, append_images=frames[1:], duration=durs, loop=0, quality=76, method=4); out.append(p)
        if name == "light":
            small = [f.resize((640, 320), Image.LANCZOS).quantize(colors=120, method=Image.MEDIANCUT, dither=Image.NONE) for f in frames]
            p = OUT / "hook-light.gif"
            small[0].save(p, save_all=True, append_images=small[1:], duration=durs, loop=0, optimize=True, disposal=1); out.append(p)
    out += site_assets()
    return out


def site_assets():
    """The few images the website (site/) needs: the lettering as a transparent PNG, the lit pick, and copies of the pictures."""
    import shutil
    dst = ROOT / "site" / "assets"
    dst.mkdir(parents=True, exist_ok=True)
    out = []
    for name, col in (("mickey-word-ink.png", (30, 22, 17)), ("mickey-word-cream.png", (246, 240, 233))):
        p = dst / name; wm.word(420, col).save(p); out.append(p)
    p = dst / "pick.png"; st.pick_rich(720).save(p); out.append(p)
    for name in ("how-it-works-light.png", "how-it-works-dark.png", "social-preview.png"):
        shutil.copy(OUT / name, dst / name); out.append(dst / name)
    # the site's own animation: the same scene without the left column (the page has that as text), cropped to the product
    global SHOW_WORDS
    SHOW_WORDS = False
    try:
        for theme in ("light", "dark"):
            use(theme)
            t0 = 1.6                                   # start with the list already in place, so the first frame is a picture, not an empty box
            frames = [scene(t0 + i / 15).crop((560, 40, 1600, 800)).resize((780, 570), Image.LANCZOS) for i in range(int((DUR - t0) * 15))]
            durs = [66] * len(frames); durs[-1] = 2200
            p = dst / f"flow-{theme}.webp"
            frames[0].save(p, save_all=True, append_images=frames[1:], duration=durs, loop=0, quality=78, method=4); out.append(p)
    finally:
        SHOW_WORDS = True
    shutil.copy(ROOT / "mickey" / "ui" / "icons" / "mickey.ico", dst / "favicon.ico")
    shutil.copy(ROOT / "mickey" / "ui" / "icons" / "mickey_256.png", dst / "icon-256.png")
    out += [dst / "favicon.ico", dst / "icon-256.png"]
    return out


if __name__ == "__main__":
    if "--site" in sys.argv:
        for p in site_assets():
            print("wrote", p.relative_to(ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
        sys.exit(0)
    for p in build():
        print("wrote", p.relative_to(ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
