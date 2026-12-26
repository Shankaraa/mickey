"""Every picture the README shows, built from the design kit (kit.py) and the black glass pick (glass_pick.py).

    python assets/build/make_readme_art.py            # everything
    python assets/build/make_readme_art.py hero ask   # just those

Writes into assets/readme/, a light and a dark look of each (their backgrounds match GitHub's own page colours, so they blend into
the page): hero, cta, how-it-works, ask, states, practice, safety, models, start; and thanks. Run without arguments it also writes
the social card (assets/web/social-preview.png) and the wake-up animation (assets/animation/wake.png, by make_animations.py).
It does not touch the app's icons."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import glass_pick as gp  # noqa: E402
import kit as k  # noqa: E402
import make_animations  # noqa: E402
import wordmark as wm  # noqa: E402

W = k.W
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "readme"
WEB = ROOT / "assets" / "web"
FACES = [("off", "Off"), ("idle", "Awake"), ("listening", "Listening"), ("thinking", "Thinking"), ("asking", "Asking you"),
         ("done", "Done"), ("error", "Went wrong"), ("stopped", "Stopped"), ("fast", "Fast mode"), ("eye", "Third eye")]
T = k.THEME

# type scale: the README shows a 1600 px picture at about 880 px, so everything is drawn at about 1.8x
H1, LEAD, COL_T, COL_B, BIG = 68, 32, 38, 28, 84


def crop_to(img: Image.Image, bottom: int) -> Image.Image:
    return img.crop((0, 0, W, min(img.height, bottom)))


def mic(img, cx, cy, s, colour):
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((cx - s * 0.18, cy - s * 0.42, cx + s * 0.18, cy + s * 0.12), s * 0.18, outline=colour, width=3)
    d.arc((cx - s * 0.34, cy - s * 0.30, cx + s * 0.34, cy + s * 0.28), 20, 160, fill=colour, width=3)
    d.line((cx, cy + s * 0.28, cx, cy + s * 0.44), fill=colour, width=3)


# ---------------------------------------------------------------------------------------------------------------- hero
def _title(img, theme, base, meet=100, wh=158):
    """'Meet' and the Mickey lettering, centred, in one blue gradient, sitting on `base`."""
    t = T[theme]
    mw = k.width("Meet", meet, "Semibold")
    wmask = wm.word_mask(wh)
    gap = 30
    x0 = (W - (mw + gap + wmask.width)) // 2
    k.gradient_text(img, (x0, base), "Meet", meet, t["g1"], t["g2"], "Semibold", anchor="ls")
    img.alpha_composite(k.gradient_fill(wmask, t["g2"], t["g3"] if theme == "light" else t["g1"]), (int(x0 + mw + gap), int(base - wh * wm.BASELINE)))


TAGLINE = "The open-source AI mouse for your computer"
PLATFORMS = "Windows  ·  Linux  ·  macOS coming soon"


def hero(theme: str) -> Image.Image:
    """The banner: the title, one line on what Mickey is, and where it runs. Nothing else."""
    t = T[theme]
    img = k.canvas(290, theme)
    _title(img, theme, 128, wh=150)
    k.text(img, (W / 2, 170), TAGLINE, 40, t["ink"], "Regular", anchor="mt")
    k.text(img, (W / 2, 234), PLATFORMS, 26, t["faint"], "Regular", anchor="mt")
    return img


def social() -> Image.Image:
    """The repository's social card (1280 x 640): the M pick in a blue glow, the title and the line."""
    t = T["light"]
    img = k.canvas(800, "light")
    k.glow_panel(img, (0, 0, W, 800), "light", r=0, centre=(W / 2, 250), rx=560, ry=260)
    pk = gp.tight(250, "off")    # the logo: the white M on the black glass
    img.alpha_composite(pk, (W // 2 - 125, 60))
    _title(img, "light", 470)
    k.text(img, (W / 2, 520), TAGLINE, 44, t["ink"], "Regular", anchor="mt")
    k.text(img, (W / 2, 600), PLATFORMS, 28, t["faint"], "Regular", anchor="mt")
    return img.convert("RGB").resize((1280, 640), Image.LANCZOS)


def cta(theme: str) -> Image.Image:
    img = Image.new("RGBA", (560, 120), T[theme]["page"] + (255,))
    k.pill(img, (80, 20, 480, 100), theme, "Download now", 30, fill="gradient")
    return img


# ----------------------------------------------------------------------------------------------- the statement panel
def statement(theme: str) -> Image.Image:
    t = T[theme]
    img = k.canvas(600, theme)
    k.panel(img, (60, 30, W - 60, 570), 48, t["panel"])
    lines = [[("Say what you want,", False)], [("and ", False), ("watch", True), (" it happen", False)], [("on your own screen.", False)]]
    y = 300 - int(BIG * 1.18 * 1.5)
    for segs in lines:
        total = sum(k.width(s, BIG, "Regular") for s, _ in segs)
        x = (W - total) // 2
        for s, g in segs:
            if g:
                k.gradient_text(img, (x, y), s, BIG, t["g1"], t["g3"] if theme == "light" else t["g2"], "Regular")
            else:
                k.text(img, (x, y), s, BIG, t["ink"], "Regular")
            x += k.width(s, BIG, "Regular")
        y += int(BIG * 1.18)
    return img


# ------------------------------------------------------------------------------------------------------ sections
def section_head(img, theme, title, lead, y=40, maxw=1380):
    y = k.headline(img, y, title, theme, H1)
    return k.para(img, W // 2, y + 18, lead, theme, LEAD - 4, maxw)


def how(theme: str) -> Image.Image:
    t = T[theme]
    img = k.canvas(900, theme)
    y = k.para(img, W // 2, 143, "Every request goes through the same steps, and every action passes one safety gate before it touches your screen.",
               theme, LEAD - 5, 1520)        # no title: the section opens straight on its sentence
    k.columns(img, y + 50, [("Hearing", "Tap the mic and talk, or type. Your voice becomes text on your computer."),
                            ("Seeing", "It reads the app's controls: accessibility, OCR and a pixel detector."),
                            ("Deciding", "Memory of a run you approved first, then a quick local choice, then your model."),
                            ("Acting", "The real mouse and keyboard, in any app. Then it checks the result.")],
              theme, title_size=COL_T, body_size=COL_B)
    box = (60, 640, W - 60, 880)
    k.glow_panel(img, box, theme, rx=520, ry=100)
    steps = ["Hear", "See", "Decide", "Safety gate", "Act"]
    cw, ch, gap = 236, 84, 56
    x = (W - (len(steps) * cw + (len(steps) - 1) * gap)) // 2
    cy = 760
    for i, s in enumerate(steps):
        k.card(img, (x, cy - ch // 2, x + cw, cy + ch // 2), ch // 2, theme, shadow=0.6)
        if s == "Safety gate":
            ImageDraw.Draw(img).ellipse((x + 28, cy - 7, x + 42, cy + 7), fill=(240, 170, 40))
            k.text(img, (x + cw / 2 + 12, cy), s, 28, t["ink"], "Semibold", anchor="mm")
        else:
            k.text(img, (x + cw / 2, cy), s, 28, t["ink"], "Semibold", anchor="mm")
        if i < len(steps) - 1:
            ax = x + cw + 12
            d = ImageDraw.Draw(img)
            d.line((ax, cy, ax + gap - 24, cy), fill=t["faint"], width=3)
            d.polygon([(ax + gap - 30, cy - 7), (ax + gap - 20, cy), (ax + gap - 30, cy + 7)], fill=t["faint"])
        x += cw + gap
    return img.crop((0, 100, W, 900))


def ask(theme: str) -> Image.Image:
    img = k.canvas(900, theme)
    y = section_head(img, theme, "What you can ask", "Talk to it the way you would ask a colleague sitting next to you.")
    b = k.columns(img, y + 50, [("Do a task", "\u201cExport invoice INV-1003 as PDF.\u201d It plans, shows you the plan, and clicks through it."),
                                ("Repeat it", "Ask for INV-1004 next time and it runs from memory, with zero model calls."),
                                ("Show me how", "\u201cWhere is Export?\u201d It points at the control and says why, and never clicks."),
                                ("Try it first", "A dry run plans on your real screen and shows where it would click, without clicking.")],
                  theme, title_size=COL_T, body_size=COL_B)
    return crop_to(img, b + 40)


def states(theme: str) -> Image.Image:
    t = T[theme]
    img = k.canvas(1100, theme)
    y = section_head(img, theme, "The glow tells you what it is doing",
                     "White while it works, listens and thinks. Orange when it needs you. Green when it is done. Red if something went wrong. Blue when muscle memory makes it fast. Teal when the third eye is on.")
    top = y + 40
    box = (60, top, W - 60, top + 640)
    k.glow_panel(img, box, theme, rx=600, ry=260)
    cw = (W - 120) // 5
    for i, (face, label) in enumerate(FACES):
        cx = 60 + (i % 5) * cw + cw // 2
        ry = top + 40 + (i // 5) * 300
        pk = gp.tight(190, face)
        img.alpha_composite(pk, (cx - 95, ry))
        k.text(img, (cx, ry + 214), label, 26, t["ink"], "Semibold", anchor="mt")
    return crop_to(img, box[3] + 30)


def _two_col(theme, title, lead, extra_fn, panel_fn, h=640):
    t = T[theme]
    img = k.canvas(h, theme)
    lx, lw = 90, 620
    k.text(img, (lx, 120), title, 56, t["ink"], "Semibold")
    y = k.para(img, lx, 210, lead, theme, COL_B + 2, lw, centre=False, lh=1.5)
    extra_fn(img, lx, y + 24)
    box = (780, 30, W - 60, h - 30)
    k.glow_panel(img, box, theme)
    panel_fn(img, box)
    return img


def practice(theme: str) -> Image.Image:
    t = T[theme]

    def extra(img, x, y):
        y = k.bullets(img, x, y, ["About 2.9 s for a careful click", "About 0.67 s once it is a reflex", "Experimental, off by default"], theme, 28)
        k.text(img, (x, y + 10), "Windows Calculator, one laptop. See docs/MUSCLE_MEMORY.md", 20, t["faint"])

    def right(img, box):
        x0, y0, x1, y1 = box
        cx = (x0 + x1) // 2
        pk = gp.tight(170, "fast")
        img.alpha_composite(pk, (cx - 85, y0 + 40))
        c = (x0 + 80, y0 + 260, x1 - 80, y1 - 50)
        k.card(img, c, 28, theme)
        bx0, bx1 = c[0] + 160, c[2] - 130
        for i, (label, frac, val, hot) in enumerate((("Careful", 1.0, "2.9 s", False), ("Reflex", 0.23, "0.67 s", True))):
            yy = c[1] + 80 + i * 90
            k.text(img, (c[0] + 40, yy), label, 26, t["ink"], "Semibold", anchor="lm")
            k.panel(img, (bx0, yy - 12, bx1, yy + 12), 12, t["chip"])
            if hot:
                g = k.gradient_fill(Image.new("L", (int((bx1 - bx0) * frac), 24), 255), t["g1"], t["g2"])
                g.putalpha(k._aa_round(g.size, (0, 0, g.width - 1, 23), 12))
                img.alpha_composite(g, (bx0, yy - 12))
            else:
                k.panel(img, (bx0, yy - 12, bx0 + (bx1 - bx0) * frac, yy + 12), 12, t["faint"])
            k.text(img, (c[2] - 40, yy), val, 26, t["ink"], "Semibold", anchor="rm")

    return _two_col(theme, "Faster with practice",
                    "Controls Mickey clicks again and again become reflexes, and the lens turns blue when one fires.", extra, right)


def safety(theme: str) -> Image.Image:
    t = T[theme]
    img = k.canvas(1000, theme)
    y = section_head(img, theme, "You stay in charge",
                     "Mickey moves a real mouse, so safety comes first. These always ask you first, and name the exact button.")
    chips = ["Delete", "Pay", "Submit", "Overwrite", "Close"]
    cw, ch, gap = 236, 80, 24
    x = (W - (len(chips) * cw + (len(chips) - 1) * gap)) // 2
    cy = y + 80
    for c in chips:
        k.card(img, (x, cy - ch // 2, x + cw, cy + ch // 2), ch // 2, theme, shadow=0.6)
        ImageDraw.Draw(img).ellipse((x + 40, cy - 8, x + 56, cy + 8), fill=t["red"])
        k.text(img, (x + 74, cy), c, 30, t["ink"], "Semibold", anchor="lm")
        x += cw + gap
    k.text(img, (W // 2, cy + 82), "Send asks too, unless your own words asked Mickey to send or reply.", COL_B, t["sub"],
           anchor="mm")
    b = k.columns(img, cy + 150, [("Esc stops it", "Or move the mouse. Any key unlocks a locked drawing."),
                                  ("Your voice stays here", "It is turned into text on your computer."),
                                  ("No screenshots", "Unless you switch them on yourself."),
                                  ("Local model", "With a model on your computer, nothing leaves it.")],
                  theme, title_size=COL_T - 2, body_size=COL_B)
    return crop_to(img, b + 40)


def models(theme: str) -> Image.Image:
    t = T[theme]

    def extra(img, x, y):
        k.para(img, x, y, "None is marked tested until someone sends a report.", theme, 22, 620, centre=False, colour=t["faint"])

    def right(img, box):
        x0, y0, x1, y1 = box
        c = (x0 + 110, y0 + 50, x1 - 110, y1 - 50)
        k.card(img, c, 28, theme)
        rows = [("OpenAI", "Hosted"), ("DeepSeek", "Hosted"), ("OpenRouter", "Hosted"), ("Ollama", "On your computer"),
                ("vLLM", "On your computer"), ("llama.cpp", "On your computer"), ("LM Studio", "On your computer")]
        step = (c[3] - c[1] - 40) / len(rows)
        for i, (name, kind) in enumerate(rows):
            yy = c[1] + 20 + step * (i + 0.5)
            col = t["g2"] if kind == "Hosted" else t["green"]
            ImageDraw.Draw(img).ellipse((c[0] + 40, yy - 7, c[0] + 54, yy + 7), fill=col)
            k.text(img, (c[0] + 76, yy), name, 28, t["ink"], "Regular", anchor="lm")
            k.text(img, (c[2] - 40, yy), kind, 22, t["faint"], "Regular", anchor="rm")

    return _two_col(theme, "Any model",
                    "A hosted model with your own key, or one running on your own computer, which needs no key at all. Anything that speaks the OpenAI-compatible protocol works.",
                    extra, right)


def start(theme: str) -> Image.Image:
    t = T[theme]

    def extra(img, x, y):
        y = k.bullets(img, x, y, ["Windows 10 and 11", "Linux (X11)", "Any OpenAI-compatible model", "Free and open source"], theme, 28)
        k.text(img, (x, y + 10), "Installers for Windows and Linux are on the Releases page.", 22, t["faint"])

    def right(img, box):
        x0, y0, x1, y1 = box
        c = (x0 + 70, y0 + 110, x1 - 70, y1 - 110)
        k.card(img, c, 24, theme)
        d = ImageDraw.Draw(img)
        for i, col in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
            d.ellipse((c[0] + 28 + i * 26, c[1] + 24, c[0] + 44 + i * 26, c[1] + 40), fill=col)
        lines = ["git clone https://github.com/Shankaraa/mickey", "cd mickey && pip install -e .", "python -m mickey demo", "python -m mickey setup"]
        f = k.mono(20)
        for i, ln in enumerate(lines):
            yy = c[1] + 90 + i * 52
            d.text((c[0] + 36, yy), "$", font=f, fill=t["faint"])
            d.text((c[0] + 62, yy), ln, font=f, fill=t["ink"])

    return _two_col(theme, "Try Mickey today", "The demo needs no key and touches nothing on your real screen.", extra, right)


# ---------------------------------------------------------------------------------------------------------- build
BUILD = {"hero": hero, "cta": cta, "how-it-works": how, "ask": ask, "states": states,
         "practice": practice, "safety": safety, "models": models, "start": start}


def main(only=None) -> list[Path]:
    out: list[Path] = []
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("light", "dark"):
        for stem, fn in BUILD.items():
            if only and stem not in only:
                continue
            p = OUT / f"{stem}-{name}.png"
            fn(name).convert("RGB").save(p, optimize=True)
            out.append(p)
    if only:
        return out
    WEB.mkdir(parents=True, exist_ok=True)
    p = WEB / "social-preview.png"
    social().save(p, optimize=True)
    out.append(p)
    p = OUT / "thanks.png"
    gp.tight(240, "heart").save(p, optimize=True)
    out.append(p)
    out += make_animations.wake()
    return out


if __name__ == "__main__":
    only = sys.argv[1:] or None
    for p in main(only):
        print("wrote", p.relative_to(ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
