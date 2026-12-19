"""Every picture the README needs, from code: soft cloud backgrounds, frosted glass cards and the deep black glass pick.

    python assets/build/make_readme_art.py

Writes into assets/brand/ (light and dark of each): hero, cards (Any app, Any model, You stay in charge), how-it-works, faces (the
ten states), band (the divider between sections), plus logo, social-preview, thanks and wake. It does not touch the website (site/)
or the app's own icons."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import glass_pick as gp  # noqa: E402
import glass_ui as gu  # noqa: E402
import make_faces  # noqa: E402
import make_studio as ms  # noqa: E402
import studio as st  # noqa: E402

W = 1600


def apply_cloud_theme() -> None:
    """Point the studio's hero at the cloud look: a sky background and a frosted panel."""
    for name in ("light", "dark"):
        t = ms.THEMES[name]
        c = gu.CLOUD[name]
        light = name == "light"
        t.update(mesh=c["blobs"], base=c["base"], ink=gu.INK[name], sub=gu.SUB[name], faint=gu.FAINT[name],
                 panel=(255, 255, 255, 208) if light else (22, 27, 38, 214),
                 panel_shadow=(52, 72, 120, 80) if light else (0, 0, 0, 200),
                 panel_line=(255, 255, 255, 230) if light else (70, 80, 108, 255),
                 row_ink=gu.INK[name], row_sub=(70, 80, 96) if light else (176, 186, 202))
    ms._C.clear()


def icon(d, kind, cx, cy, s, col, w=5):
    if kind == "window":
        st.rr(d, (cx - s * 0.42, cy - s * 0.34, cx + s * 0.42, cy + s * 0.34), s * 0.10, outline=col, w=w)
        d.line((cx - s * 0.42, cy - s * 0.14, cx + s * 0.42, cy - s * 0.14), fill=col, width=w)
        d.ellipse((cx - s * 0.32, cy - s * 0.26, cx - s * 0.24, cy - s * 0.18), fill=col)
    else:
        ms.line_icon(d, kind, cx, cy, s, col, w)


def cards(theme: str) -> Image.Image:
    h = 430
    img = gu.clouds(W, h, theme, seed=21)
    items = [("window", "Any app", "It looks, points, clicks and types like a person, so an app does not need an API."),
             ("spark", "Any model", "Hosted, or running on your own computer. You choose, and your key stays yours."),
             ("shield", "You stay in charge", "It asks before it deletes, sends or pays. Move the mouse or press Esc and everything stops.")]
    m, gap = 56, 28
    cw = (W - 2 * m - 2 * gap) // 3
    for i, (kind, title, body) in enumerate(items):
        x = m + i * (cw + gap)
        gu.glass(img, (x, 46, x + cw, h - 46), 40, theme)
        gu.icon_tile(img, (x + 34, 80, x + 130, 176), 28, theme, accent=gu.ACCENT[theme])
        d = ImageDraw.Draw(img)
        icon(d, kind, x + 82, 128, 70, gu.ACCENT[theme], 5)
        st.T(d, (x + 34, 206), title, 38, gu.INK[theme], "SemiBold", -0.01)
        yy = 262
        for ln in ms._wrap(body, 24, cw - 68, "Regular"):
            st.T(d, (x + 34, yy), ln, 24, gu.SUB[theme], "Regular"); yy += 34
    return img.convert("RGB")


def how(theme: str) -> Image.Image:
    h = 900
    img = gu.clouds(W, h, theme, seed=33)
    gu.glass(img, (40, 40, W - 40, h - 40), 48, theme, tint=0.7)
    d = ImageDraw.Draw(img)
    st.T(d, (100, 92), "How Mickey works", 64, gu.INK[theme], "SemiBold", -0.02)
    st.T(d, (102, 176), "It looks at the screen, decides, checks it is safe, then acts. You can stop it at any time.", 27, gu.SUB[theme], "Regular")
    steps = [("mic", "Hear you", "Speak or type. Speech is turned into text on your computer."),
             ("eye", "See the screen", "Accessibility, OCR and a pixel detector. A vision model only if you allow it."),
             ("spark", "Decide", "Memory first, then a quick decision, then your model. What worked once repeats free."),
             ("shield", "Safety gate", "Every action is allowed, asked about or blocked. Delete, send, pay and submit always ask."),
             ("cursor", "Click and type", "The real mouse and keyboard, in any app. Then it checks the result.")]
    cw, gap, x0, y0 = 268, 26, 96, 270
    for i, (kind, title, body) in enumerate(steps):
        x = x0 + i * (cw + gap)
        gate = kind == "shield"
        gu.glass(img, (x, y0, x + cw, y0 + 470), 34, theme, tint=1.15)
        gu.icon_tile(img, (x + 28, y0 + 28, x + 116, y0 + 116), 26, theme, accent=(255, 190, 70) if gate else gu.ACCENT[theme])
        d = ImageDraw.Draw(img)
        icon(d, kind, x + 72, y0 + 72, 66, (196, 128, 20) if gate else gu.ACCENT[theme], 4)
        st.T(d, (x + 28, y0 + 148), f"{i + 1}", 20, gu.FAINT[theme], "SemiBold")
        st.T(d, (x + 28, y0 + 182), title, 33, gu.INK[theme], "SemiBold", -0.01)
        yy = y0 + 240
        for ln in ms._wrap(body, 21, cw - 56, "Regular"):
            st.T(d, (x + 28, yy), ln, 21, gu.SUB[theme], "Regular"); yy += 31
        if i < len(steps) - 1:
            ax = x + cw + 2
            d.line((ax, y0 + 72, ax + gap - 6, y0 + 72), fill=gu.FAINT[theme], width=3)
            d.polygon([(ax + gap - 10, y0 + 66), (ax + gap - 2, y0 + 72), (ax + gap - 10, y0 + 78)], fill=gu.FAINT[theme])
    gu.glass(img, (96, 780, W - 96, 838), 29, theme, tint=1.2, shadow=False)
    d = ImageDraw.Draw(img)
    st.T(d, (130, 809), "You stay in charge.  Move the mouse or press Esc and everything stops. What it learns stays on your computer.", 22, gu.INK[theme], "SemiBold", anchor="lm")
    return img.convert("RGB")


def main() -> list[Path]:
    apply_cloud_theme()
    out: list[Path] = []
    ms.OUT.mkdir(parents=True, exist_ok=True)
    for name in ("light", "dark"):
        ms.use(name)
        p = ms.OUT / f"hero-{name}.png"
        ms.final_scene().save(p, optimize=True); out.append(p)
        p = ms.OUT / f"cards-{name}.png"
        cards(name).save(p, optimize=True); out.append(p)
        p = ms.OUT / f"how-it-works-{name}.png"
        how(name).save(p, optimize=True); out.append(p)
        p = ms.OUT / f"band-{name}.png"
        gu.band(name, pick=gp.tight(120, "idle")).save(p, optimize=True); out.append(p)
        p = ms.OUT / f"logo-{name}.png"
        ms.lockup(name == "dark").save(p); out.append(p)
        p = ms.OUT / f"faces-{name}.png"
        make_faces.sheet(name).save(p, optimize=True); out.append(p)
    hero_l = Image.open(ms.OUT / "hero-light.png")
    for n in ("hero.png", "banner.png"):
        p = ms.OUT / n
        hero_l.save(p, optimize=True); out.append(p)
    p = ms.OUT / "social-preview.png"
    hero_l.resize((1280, 640), Image.LANCZOS).save(p, optimize=True)
    (ms.ROOT / "assets" / "social-preview.png").write_bytes(p.read_bytes())
    out.append(p)
    p = ms.OUT / "thanks.png"
    gp.tight(240, "heart").save(p, optimize=True); out.append(p)
    out.append(make_faces.wake())
    return out


if __name__ == "__main__":
    for p in main():
        print("wrote", p.relative_to(ms.ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
