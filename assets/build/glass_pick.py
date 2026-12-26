"""The Mickey pick as deep black glass, drawn from code.

Off, it is black glass with a white M (the default). Awake, the lens turns white and the M goes dark. Every other state lights the lens
and a thin edge glow in the state's own colour, strongest at the corners, so the glow tells you Mickey is live and the colour tells you
what he is doing. The wake-up is one smooth move: the light blooms from the middle of the lens, then an edge light runs from the tip
down round the pick. It never flickers.

    python assets/build/glass_pick.py       writes a contact sheet of the states to _archive/_glass_preview.png

Needs Pillow and numpy (build time only). The shape is assets/source/pick_shape.png, the M is assets/source/pick_m.png.
"""
from __future__ import annotations

import functools
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from mickey.ui import pickface  # noqa: E402  (only for the symbols drawn on the lens and the state colours)

N = 512
DISC = (232.1, 305.5968, 87.319)          # centre x, centre y, radius of the lens, in a 512 px render
M_RATIO = 1.1809
WHITE = (255, 255, 255)
HAIR, HAIR_A = 5, 0.62                    # the white outline: about 2 px wide in a 512 px render, 62 % white
STATE_COLOUR = dict(pickface.TINT)        # asking, done, error, locked, fast keep their colours; the rest are white light
STATE_COLOUR["heart"] = (239, 91, 122)   # the thank-you pick for contributors
STATE_COLOUR["eye"] = (45, 212, 191)     # the third eye: the teal of its rim on the pointer
NEUTRAL = ("off", "idle", "acting", "listening", "thinking", "stopped")
LETTER = ("off", "idle", "acting")

_yy, _xx = np.mgrid[0:N, 0:N]


def _L(a) -> Image.Image:
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


def _grad(top, bot) -> Image.Image:
    g = Image.linear_gradient("L").resize((N, N))
    return Image.composite(Image.new("RGBA", (N, N), bot), Image.new("RGBA", (N, N), top), g)


def _flat(colour, mask: Image.Image) -> Image.Image:
    layer = Image.new("RGBA", (N, N), tuple(colour) + (255,))
    layer.putalpha(mask)
    return layer


@functools.lru_cache(maxsize=1)
def _shape() -> Image.Image:
    return Image.open(HERE.parent / "source" / "pick_shape.png").convert("L")


@functools.lru_cache(maxsize=1)
def _m_mask() -> Image.Image:
    return Image.open(HERE.parent / "source" / "pick_m.png").convert("L")


def _disc_mask(k: float = 1.0) -> Image.Image:
    cx, cy, r = DISC
    m = Image.new("L", (N * 4, N * 4), 0)
    ImageDraw.Draw(m).ellipse([(cx - r * k) * 4, (cy - r * k) * 4, (cx + r * k) * 4, (cy + r * k) * 4], fill=255)
    return m.resize((N, N), Image.LANCZOS)


@functools.lru_cache(maxsize=1)
def _letter() -> Image.Image:
    """The M, white = ink, centred on the lens."""
    cx, cy, r = DISC
    mw = int(2 * r * M_RATIO)
    src = _m_mask()
    mm = src.resize((mw, max(1, int(mw * src.height / src.width))), Image.LANCZOS)
    m = Image.new("L", (N, N), 0)
    m.paste(mm, (int(cx - mm.width / 2), int(cy + 0.035 * r - mm.height / 2)))
    return m


@functools.lru_cache(maxsize=1)
def _mic() -> Image.Image:
    """A microphone, white = ink, centred on the lens: the awake face (Mickey is listening for you)."""
    cx, cy, r = DISC
    k = 4
    m = Image.new("L", (N * k, N * k), 0)
    d = ImageDraw.Draw(m)
    s_ = lambda v: v * k
    r = r * 1.2                      # sized to sit in the lens like the M does
    d.rounded_rectangle((s_(cx - 0.21 * r), s_(cy - 0.62 * r), s_(cx + 0.21 * r), s_(cy + 0.10 * r)), s_(0.21 * r), fill=255)
    d.arc((s_(cx - 0.40 * r), s_(cy - 0.42 * r), s_(cx + 0.40 * r), s_(cy + 0.32 * r)), 8, 172, fill=255, width=int(s_(0.12 * r)))
    d.rectangle((s_(cx - 0.06 * r), s_(cy + 0.30 * r), s_(cx + 0.06 * r), s_(cy + 0.56 * r)), fill=255)
    d.rounded_rectangle((s_(cx - 0.27 * r), s_(cy + 0.52 * r), s_(cx + 0.27 * r), s_(cy + 0.65 * r)), s_(0.06 * r), fill=255)
    return m.resize((N, N), Image.LANCZOS)


def _liquid(a: Image.Image, b: Image.Image, t: float) -> Image.Image:
    """A liquid morph from mask a to mask b: both are blurred (more in the middle of the move), blended, and cut back to a sharp
    edge, so the strokes melt into one another instead of cross-fading."""
    if t <= 0:
        return a
    if t >= 1:
        return b
    import math
    e = t * t * (3 - 2 * t)
    sigma = 2 + 15 * math.sin(math.pi * t)
    A = np.asarray(a.filter(ImageFilter.GaussianBlur(sigma)), dtype=float) / 255
    B = np.asarray(b.filter(ImageFilter.GaussianBlur(sigma)), dtype=float) / 255
    m = A * (1 - e) + B * e
    thr = 0.5 * m.max()
    return _L(np.clip((m - thr) / 0.06 + 0.5, 0, 1) * 255)


def _symbol(face: str, liquid: float | None = None) -> Image.Image:
    """The symbol for a face as an L mask (white = ink), drawn by the same code as the on-screen pointer."""
    cx, cy, r = DISC
    if face == "off":
        return _letter()
    if face in ("idle", "acting"):
        return _mic() if liquid is None else _liquid(_letter(), _mic(), liquid)
    k = 4
    lay = Image.new("RGBA", (N * k, N * k), (0, 0, 0, 0))
    if face == "heart":
        import math
        pts = []
        for i in range(361):
            t = math.radians(i)
            x = 16 * math.sin(t) ** 3
            y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append(((cx + x / 17 * r * 0.55) * k, (cy + (y + 1.5) / 17 * r * 0.55) * k))
        ImageDraw.Draw(lay).polygon(pts, fill=(255, 255, 255, 255))
        return lay.getchannel("A").resize((N, N), Image.LANCZOS)
    pickface._glyph(face, ImageDraw.Draw(lay), cx * k, cy * k, r * k, 0.3, 0.8)
    return lay.getchannel("A").resize((N, N), Image.LANCZOS)


def render(face: str = "idle", power: float = 1.0, lens: float | None = None, edge: float | None = None, bloom: float = 1.0,
           sweep: float | None = None, shadow: bool = True, liquid: float | None = None, symbol: bool = True,
           mask: Image.Image | None = None) -> Image.Image:
    """The pick showing `face`, 512 px square, transparent. `power` 0 is switched off, 1 fully lit. `lens` and `edge` set those two
    separately, `bloom` (0..1) is how far the light has spread from the middle of the lens and `sweep` (0..1) how far the edge
    light has run from the tip down the pick (None = all of it). The wake-up animation is these four moving together."""
    if face == "off":
        power = 0.0
    lp = power if lens is None else lens
    ep = power if edge is None else edge
    col = STATE_COLOUR.get(face, WHITE)
    cx, cy, r = DISC
    outer = _shape()
    ob = np.asarray(outer, dtype=float) / 255
    out = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", (N, N), (0, 0, 0, 0))
        sh.paste((0, 0, 0, 130), (0, 0), outer.filter(ImageFilter.GaussianBlur(18)))
        out.alpha_composite(sh, (0, 16))
    if ep > 0.02:                                                           # a faint halo outside the edge
        halo = outer.filter(ImageFilter.MaxFilter(11)).filter(ImageFilter.GaussianBlur(14)).point(lambda p: int(p * 0.18 * ep))
        out.paste(Image.new("RGBA", (N, N), col + (255,)), (0, 0), halo)
    out.paste(_grad((20, 20, 23, 255), (5, 5, 6, 255)), (0, 0), outer)      # deep black glass
    sheen = Image.new("L", (N, N), 0)
    ImageDraw.Draw(sheen).ellipse([N * .18, N * .08, N * .52, N * .46], fill=34)
    out.paste(Image.new("RGBA", (N, N), (255, 255, 255, 255)), (0, 0), ImageChops.multiply(sheen.filter(ImageFilter.GaussianBlur(34)), outer))
    rim = ImageChops.subtract(outer, outer.filter(ImageFilter.MinFilter(11)))                    # the thin edge
    d = np.sqrt((_xx - cx) ** 2 + (_yy - cy) ** 2)
    w = np.clip((d / d[ob > 0.5].max()) ** 3.2 * 1.5, 0.12, 1)                                    # corners glow, sides stay faint
    if sweep is not None:
        ys = np.where(ob > 0.5)[0]
        ny = (_yy - ys.min()) / (ys.max() - ys.min())
        w = w * np.clip((sweep * 1.7 - ny) / 0.35, 0, 1)
    out.paste(Image.new("RGBA", (N, N), (150, 156, 170, 255)), (0, 0), ImageChops.multiply(rim, _L(np.full((N, N), 255 * 0.22))))
    hair = ImageChops.subtract(outer, outer.filter(ImageFilter.MinFilter(HAIR)))                # a very thin white line round the
    out.paste(Image.new("RGBA", (N, N), WHITE + (255,)), (0, 0), hair.point(lambda p: int(p * HAIR_A)))  # pick, so black glass shows on black
    if ep > 0.02:
        e = ImageChops.multiply(rim, _L(w * 255)).point(lambda p: int(p * ep))
        bl = e.filter(ImageFilter.GaussianBlur(9)).point(lambda p: min(255, int(p * 1.6)))
        out.paste(Image.new("RGBA", (N, N), col + (255,)), (0, 0), ImageChops.multiply(bl, outer))
        out.paste(Image.new("RGBA", (N, N), col + (255,)), (0, 0), e)
    # the lens
    dm = np.asarray(_disc_mask(1.0), dtype=float) / 255
    dd = np.sqrt(((_xx - cx) / r) ** 2 + ((_yy - cy) / r) ** 2)
    dark = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    dark.paste(_grad((10, 10, 12, 255), (2, 2, 3, 255)), (0, 0), _disc_mask(1.0))
    out = Image.alpha_composite(out, dark)
    if lp > 0.02:
        glow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
        glow.paste(Image.new("RGBA", (N, N), col + (255,)), (0, 0),
                   _disc_mask(1.35).filter(ImageFilter.GaussianBlur(26)).point(lambda p: int(p * 0.45 * lp)))
        out = Image.alpha_composite(out, glow)
        a = (0.5 + 0.5 * np.clip(1 - dd, 0, 1) ** 0.8) * dm * 255 * lp * np.clip((bloom * 1.15 - dd) / 0.25, 0, 1)
        lit = np.zeros((N, N, 4))
        lit[..., :3] = np.array(col)
        lit[..., 3] = a
        out = Image.alpha_composite(out, Image.fromarray(lit.astype("uint8"), "RGBA"))
    ring = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    rc = tuple(int(c * lp + (110 if i < 2 else 120) * (1 - lp)) for i, c in enumerate(col))
    ImageDraw.Draw(ring).ellipse([cx - r, cy - r, cx + r, cy + r], outline=rc + (int(200 * lp + 90 * (1 - lp)),), width=4)
    out = Image.alpha_composite(out, ring)
    spec = Image.new("L", (N, N), 0)
    ImageDraw.Draw(spec).ellipse([cx - r * 0.7, cy - r * 0.92, cx + r * 0.5, cy - r * 0.25], fill=int(40 + 30 * (1 - lp)))
    out.paste(Image.new("RGBA", (N, N), (255, 255, 255, 255)), (0, 0), ImageChops.multiply(spec.filter(ImageFilter.GaussianBlur(6)), _disc_mask(0.97)))
    # the symbol: white on tinted glass; dark on the white lens; the M goes from white to dark as the lens turns white
    if not symbol:
        return out
    sym = mask if mask is not None else _symbol(face, liquid)
    if face in LETTER:
        t = float(np.clip((lp - 0.4) / 0.3, 0, 1))
        out = Image.alpha_composite(out, _flat((246, 246, 250), sym.point(lambda p: int(p * 0.92 * (1 - t)))))
        out = Image.alpha_composite(out, _flat((24, 22, 21), sym.point(lambda p: int(p * t))))
    elif face in NEUTRAL:
        out = Image.alpha_composite(out, _flat((24, 22, 21), sym))
    else:
        out = Image.alpha_composite(out, _flat(WHITE, sym))
    return out


def bars(t: float, level: float = 0.85) -> Image.Image:
    """The listening bars at time t (seconds), white = ink, the same drawing as the on-screen pointer."""
    cx, cy, r = DISC
    k = 4
    lay = Image.new("RGBA", (N * k, N * k), (0, 0, 0, 0))
    pickface._glyph("listening", ImageDraw.Draw(lay), cx * k, cy * k, r * k, t, level)
    return lay.getchannel("A").resize((N, N), Image.LANCZOS)


def listen_frames(n_morph: int = 12, n_listen: int = 40, n_sleep: int = 16, fps: float = 18.0) -> list[dict]:
    """After the wake-up: the microphone melts into the listening bars, the bars follow a voice, then the bars melt back into the M
    as the lens goes dark, so the loop returns to where it started. Keyword arguments for render("idle")."""
    def ease(t):
        return t * t * (3 - 2 * t)
    out = []
    t0 = 0.0
    for i in range(n_morph):
        u = ease((i + 1) / n_morph)
        out.append(dict(mask=_liquid(_mic(), bars(t0, 0.25 + 0.6 * u), u)))
    for i in range(n_listen):
        tt = t0 + i / fps
        out.append(dict(mask=bars(tt)))
    tl = t0 + n_listen / fps
    for i in range(n_sleep):
        u = ease((i + 1) / n_sleep)
        out.append(dict(mask=_liquid(bars(tl, 0.85 * (1 - u)), _letter(), u), lens=1 - u, edge=max(0.0, 1 - 1.6 * u)))
    return out


def wake_frames(n: int = 66) -> list[dict]:
    """Keyword arguments for render("idle"), one per frame of the wake-up. First the white M melts like liquid into a microphone on
    the dark lens; then the light blooms from the middle of the lens and an edge light runs from the tip round the pick."""
    def ease(t):
        return t * t * (3 - 2 * t)
    split = 0.42
    out = []
    for i in range(n):
        t = i / (n - 1)
        if t < split:
            out.append(dict(lens=0.0, edge=0.0, liquid=ease(t / split)))
            continue
        u = (t - split) / (1 - split)
        sw = ease(min(1, max(0, (u - 0.25) / 0.55)))
        out.append(dict(lens=ease(min(1, u / 0.45)), edge=1.0 if u > 0.25 else 0.0, bloom=1 - (1 - min(1, u / 0.45)) ** 3,
                        sweep=sw if sw < 0.999 else None, liquid=None))
    return out


def tight(size: int, face: str = "idle", **kw) -> Image.Image:
    """The pick fitted to a `size` px square, centred, with a little room for its shadow (for logos and marks)."""
    src = render(face, **kw)
    left, top, right, bottom = _shape().getbbox()
    box = (left - 30, top - 24, right + 30, bottom + 46)
    crop = src.crop(box)
    s = size / max(crop.width, crop.height)
    wh = (max(1, int(crop.width * s)), max(1, int(crop.height * s)))
    crop = crop.resize(wh, Image.LANCZOS)
    if size <= 256:          # small: the 512 px outline shrinks below a pixel, so draw a crisp 1 px one at this size
        sh = _shape().crop(box).resize(wh, Image.LANCZOS)
        edge = ImageChops.subtract(sh, sh.filter(ImageFilter.MinFilter(3)))
        crop.alpha_composite(_flat_at(WHITE, edge.point(lambda p: int(p * 0.7))))
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.alpha_composite(crop, ((size - crop.width) // 2, (size - crop.height) // 2))
    return out


def _flat_at(colour, mask: Image.Image) -> Image.Image:
    layer = Image.new("RGBA", mask.size, tuple(colour) + (255,))
    layer.putalpha(mask)
    return layer


def studio_pick(px: int = 250, face: str = "idle"):
    """(image, margin) for make_studio.put_pick: the awake pick scaled to px, its tip at (0.42 px, 0.06 px) from the pick's corner."""
    src = render(face)
    left, top, right, bottom = _shape().getbbox()
    tip_x = float(np.where(np.asarray(_shape())[top + 2] > 127)[0].mean())
    s = 0.93 * px / (bottom - top)
    m = int(px * 0.30)
    pad = 60
    crop = src.crop((left - pad, top - pad, right + pad, bottom + 90))
    crop = crop.resize((max(1, int(crop.width * s)), max(1, int(crop.height * s))), Image.LANCZOS)
    canvas = Image.new("RGBA", (px + 2 * m, px + 2 * m), (0, 0, 0, 0))
    ox = int(0.42 * px + m - (tip_x - (left - pad)) * s)
    oy = int(0.06 * px + m - pad * s)
    canvas.alpha_composite(crop, (max(0, ox), max(0, oy)))
    return canvas, m


if __name__ == "__main__":
    faces = ["off", "idle", "listening", "thinking", "asking", "done", "error", "stopped", "locked", "fast"]
    cell = 200
    sheet = Image.new("RGB", (5 * cell, 2 * cell), "#ffffff")
    for i, f in enumerate(faces):
        im = render(f).resize((cell, cell), Image.LANCZOS)
        sheet.paste(im, ((i % 5) * cell, (i // 5) * cell), im)
    out = HERE.parents[1] / "_archive" / "_glass_preview.png"
    out.parent.mkdir(exist_ok=True)
    sheet.save(out)
    print("wrote", out)
