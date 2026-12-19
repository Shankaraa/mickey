"""Every picture the README shows, from code: a soft white cloud sky, frosted glass and the deep black glass pick.

    python assets/build/make_readme_art.py

Writes into assets/brand/ (a light and a dark look of each): hero, cards, faces, how-it-works, safety, models, plus wake (the pick
waking up, one transparent animated PNG for both looks), thanks, social-preview and hero.png/banner.png. Nothing brown, no old pick.
It does not touch the website (site/) or the app's own icons."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import glass_pick as gp  # noqa: E402
import glass_ui as gu  # noqa: E402
import make_faces  # noqa: E402
import make_studio as ms  # noqa: E402
import studio as st  # noqa: E402
import wordmark as wm  # noqa: E402

W = 1600
OUT = ms.OUT


def _glow(img: Image.Image, cx, cy, rx, ry, colour, strength, blur) -> None:
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * strength))
    layer = Image.new("RGBA", img.size, tuple(colour) + (255,))
    layer.putalpha(m)
    img.alpha_composite(layer)


def _text_w(s, size, weight):
    return st.width(s, size, weight)


def hero(theme: str) -> Image.Image:
    """The pick, large and centred, floating in a cloud sky, with the lettering under it."""
    h = 800
    light = theme == "light"
    img = gu.clouds(W, h, theme, seed=3)
    _glow(img, W / 2, 250, 330, 230, (255, 255, 255) if light else (90, 110, 210), 0.95 if light else 0.35, 70)
    _glow(img, W / 2, 384, 160, 16, (40, 56, 100) if light else (0, 0, 0), 0.22 if light else 0.6, 16)     # a soft floor shadow
    pk = gp.tight(330, "idle")
    img.alpha_composite(pk, (W // 2 - pk.width // 2, 64))
    ink = gu.INK[theme]
    d = ImageDraw.Draw(img)
    meet_size = 96
    word = wm.word(150, ink)
    mw = _text_w("Meet", meet_size, "SemiBold")
    gap = 26
    total = mw + gap + word.width
    x0 = (W - total) // 2
    base_y = 548
    st.T(d, (x0, base_y - 92), "Meet", meet_size, ink, "SemiBold", -0.02)
    img.alpha_composite(word, (int(x0 + mw + gap), base_y - 122))
    tag = "Say it. Mickey does it."
    st.T(d, (W // 2, 640), tag, 40, ink, "Regular", anchor="mm")
    st.T(d, (W // 2, 704), "Open source  ·  Windows and Linux  ·  Any model", 24, gu.FAINT[theme], "Regular", anchor="mm")
    return img.convert("RGB")


def icon(d, kind, cx, cy, s, col, w=5):
    if kind == "window":
        st.rr(d, (cx - s * 0.42, cy - s * 0.34, cx + s * 0.42, cy + s * 0.34), s * 0.10, outline=col, w=w)
        d.line((cx - s * 0.42, cy - s * 0.14, cx + s * 0.42, cy - s * 0.14), fill=col, width=w)
        d.ellipse((cx - s * 0.32, cy - s * 0.26, cx - s * 0.24, cy - s * 0.18), fill=col)
    elif kind == "esc":
        st.rr(d, (cx - s * 0.44, cy - s * 0.30, cx + s * 0.44, cy + s * 0.30), s * 0.12, outline=col, w=w)
        st.T(d, (cx, cy + 1), "Esc", int(s * 0.30), col, "SemiBold", anchor="mm")
    elif kind == "chip":
        st.rr(d, (cx - s * 0.30, cy - s * 0.30, cx + s * 0.30, cy + s * 0.30), s * 0.08, outline=col, w=w)
        for k in (-0.12, 0.12):
            d.line((cx + k * s, cy - s * 0.44, cx + k * s, cy - s * 0.30), fill=col, width=w)
            d.line((cx + k * s, cy + s * 0.30, cx + k * s, cy + s * 0.44), fill=col, width=w)
            d.line((cx - s * 0.44, cy + k * s, cx - s * 0.30, cy + k * s), fill=col, width=w)
            d.line((cx + s * 0.30, cy + k * s, cx + s * 0.44, cy + k * s), fill=col, width=w)
    elif kind == "cloud":
        d.arc((cx - s * 0.44, cy - s * 0.10, cx - s * 0.04, cy + s * 0.30), 90, 270, fill=col, width=w)
        d.arc((cx - s * 0.26, cy - s * 0.36, cx + s * 0.20, cy + s * 0.10), 180, 340, fill=col, width=w)
        d.arc((cx + s * 0.02, cy - s * 0.14, cx + s * 0.44, cy + s * 0.30), 270, 90, fill=col, width=w)
        d.line((cx - s * 0.24, cy + s * 0.30, cx + s * 0.23, cy + s * 0.30), fill=col, width=w)
    else:
        ms.line_icon(d, kind, cx, cy, s, col, w)


def _card(img, theme, box, kind, title, body, accent=None, title_size=36, body_size=23):
    x0, y0, x1, y1 = box
    gu.glass(img, box, 38, theme)
    acc = accent or gu.ACCENT[theme]
    gu.icon_tile(img, (x0 + 32, y0 + 32, x0 + 120, y0 + 120), 26, theme, accent=acc)
    d = ImageDraw.Draw(img)
    icon(d, kind, x0 + 76, y0 + 76, 64, acc, 5)
    st.T(d, (x0 + 32, y0 + 150), title, title_size, gu.INK[theme], "SemiBold", -0.01)
    yy = y0 + 150 + title_size + 20
    for ln in ms._wrap(body, body_size, (x1 - x0) - 64, "Regular"):
        st.T(d, (x0 + 32, yy), ln, body_size, gu.SUB[theme], "Regular"); yy += int(body_size * 1.42)


def cards(theme: str) -> Image.Image:
    h = 440
    img = gu.clouds(W, h, theme, seed=21)
    items = [("window", "Any app", "It looks, points, clicks and types like a person, so an app does not need an API."),
             ("spark", "Any model", "Hosted, or running on your own computer. You choose, and your key stays yours."),
             ("shield", "You stay in charge", "It asks before it deletes, sends or pays. Move the mouse or press Esc and everything stops.")]
    m, gap = 56, 28
    cw = (W - 2 * m - 2 * gap) // 3
    for i, (kind, title, body) in enumerate(items):
        x = m + i * (cw + gap)
        _card(img, theme, (x, 46, x + cw, h - 46), kind, title, body)
    return img.convert("RGB")


def how(theme: str) -> Image.Image:
    h = 900
    img = gu.clouds(W, h, theme, seed=33)
    d = ImageDraw.Draw(img)
    steps = [("mic", "Hear you", "Speak or type. Speech is turned into text on your computer."),
             ("eye", "See the screen", "Accessibility, OCR and a pixel detector. A vision model only if you allow it."),
             ("spark", "Decide", "Memory first, then a quick decision, then your model. What worked once repeats free."),
             ("shield", "Safety gate", "Every action is allowed, asked about or blocked. Delete, send, pay and submit always ask."),
             ("cursor", "Click and type", "The real mouse and keyboard, in any app. Then it checks the result.")]
    cw, gap, x0, y0 = 276, 22, 56, 110
    for i, (kind, title, body) in enumerate(steps):
        x = x0 + i * (cw + gap)
        gate = kind == "shield"
        acc = (222, 150, 30) if gate else gu.ACCENT[theme]
        gu.glass(img, (x, y0, x + cw, y0 + 500), 36, theme)
        gu.icon_tile(img, (x + 28, y0 + 30, x + 116, y0 + 118), 26, theme, accent=acc)
        d = ImageDraw.Draw(img)
        icon(d, kind, x + 72, y0 + 74, 64, acc, 4)
        st.T(d, (x + 30, y0 + 152), f"0{i + 1}", 22, gu.FAINT[theme], "SemiBold")
        st.T(d, (x + 30, y0 + 186), title, 32, gu.INK[theme], "SemiBold", -0.01)
        yy = y0 + 246
        for ln in ms._wrap(body, 22, cw - 60, "Regular"):
            st.T(d, (x + 30, yy), ln, 22, gu.SUB[theme], "Regular"); yy += 32
    gu.glass(img, (56, 670, W - 56, 758), 44, theme, tint=1.15)
    d = ImageDraw.Draw(img)
    st.T(d, (W // 2, 714), "Move the mouse or press Esc, and everything stops.  What it learns stays on your computer.", 25, gu.INK[theme], "SemiBold", anchor="mm")
    return img.convert("RGB")


def safety(theme: str) -> Image.Image:
    h = 570
    img = gu.clouds(W, h, theme, seed=41)
    chips = ["Delete", "Send", "Pay", "Submit", "Overwrite"]
    cw, chh, gap = 210, 76, 22
    total = len(chips) * cw + (len(chips) - 1) * gap
    x = (W - total) // 2
    red = (226, 88, 88)
    for c in chips:
        gu.glass(img, (x, 60, x + cw, 60 + chh), chh // 2, theme, tint=1.2)
        d = ImageDraw.Draw(img)
        d.ellipse((x + 30, 60 + chh / 2 - 7, x + 44, 60 + chh / 2 + 7), fill=red)
        st.T(d, (x + 60, 60 + chh / 2), c, 28, gu.INK[theme], "SemiBold", anchor="lm")
        x += cw + gap
    d = ImageDraw.Draw(img)
    st.T(d, (W // 2, 172), "always ask you first, and name the exact button", 24, gu.FAINT[theme], "Regular", anchor="mm")
    items = [("esc", "Esc stops it", "Or move the mouse. Any key unlocks a locked drawing."),
             ("mic", "Your voice stays here", "Turned into text on your computer."),
             ("eye", "No screenshots", "Unless you switch them on."),
             ("chip", "Local model", "With a model on your computer, nothing leaves it.")]
    m, g = 56, 24
    cw = (W - 2 * m - 3 * g) // 4
    for i, (kind, title, body) in enumerate(items):
        x = m + i * (cw + g)
        _card(img, theme, (x, 236, x + cw, h - 56), kind, title, body, title_size=30, body_size=22)
    return img.convert("RGB")


def models(theme: str) -> Image.Image:
    h = 420
    img = gu.clouds(W, h, theme, seed=55)
    row1 = [("OpenAI", "cloud"), ("DeepSeek", "cloud"), ("OpenRouter", "cloud"), ("Ollama", "local")]
    row2 = [("vLLM", "local"), ("llama.cpp", "local"), ("LM Studio", "local")]
    cw, chh, gap = 330, 130, 24
    for r_, row in enumerate((row1, row2)):
        total = len(row) * cw + (len(row) - 1) * gap
        x = (W - total) // 2
        y = 50 + r_ * (chh + gap)
        for name, kind in row:
            gu.glass(img, (x, y, x + cw, y + chh), 34, theme)
            acc = gu.ACCENT[theme] if kind == "cloud" else (40, 168, 120)
            gu.icon_tile(img, (x + 24, y + 29, x + 96, y + 101), 22, theme, accent=acc)
            d = ImageDraw.Draw(img)
            icon(d, "cloud" if kind == "cloud" else "chip", x + 60, y + 65, 52, acc, 4)
            st.T(d, (x + 118, y + 48), name, 30, gu.INK[theme], "SemiBold", anchor="lm")
            st.T(d, (x + 118, y + 88), "Hosted" if kind == "cloud" else "On your computer", 20, gu.SUB[theme], "Regular", anchor="lm")
            x += cw + gap
    return img.convert("RGB")


def rounded(img: Image.Image, r: int = 44) -> Image.Image:
    """Soft rounded corners, so each picture floats on the page like a card instead of sitting in a hard box."""
    img = img.convert("RGBA")
    k = 4
    m = Image.new("L", (img.width * k, img.height * k), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, img.width * k - 1, img.height * k - 1), r * k, fill=255)
    img.putalpha(m.resize(img.size, Image.LANCZOS))
    return img


def main() -> list[Path]:
    out: list[Path] = []
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("light", "dark"):
        for stem, fn in (("hero", hero), ("cards", cards), ("how-it-works", how), ("safety", safety), ("models", models),
                         ("faces", make_faces.sheet)):
            p = OUT / f"{stem}-{name}.png"
            rounded(fn(name)).save(p, optimize=True)
            out.append(p)
    hero_l = gu.clouds(W, 800, "light", seed=3)          # the copies are full bleed: redraw the hero without its rounded corners
    hero_l.alpha_composite(Image.open(OUT / "hero-light.png").convert("RGBA"))
    hero_l = hero_l.convert("RGB")
    for n in ("hero.png", "banner.png"):
        p = OUT / n
        hero_l.save(p, optimize=True); out.append(p)
    p = OUT / "social-preview.png"
    hero_l.resize((1280, 640), Image.LANCZOS).save(p, optimize=True)
    (ms.ROOT / "assets" / "social-preview.png").write_bytes(p.read_bytes())
    out.append(p)
    p = OUT / "thanks.png"
    gp.tight(240, "heart").save(p, optimize=True); out.append(p)
    out.append(make_faces.wake())
    return out


if __name__ == "__main__":
    for p in main():
        print("wrote", p.relative_to(ms.ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
