"""Every animation and still of the Mickey pick, drawn by glass_pick.py, so the README, the website and anything else show one pick.

    python assets/build/make_animations.py            # everything
    python assets/build/make_animations.py wake done  # just those (names below)

Writes into assets/animation/ each clip as an animated PNG (.png, for the README: GitHub plays it) and an animated WebP (.webp,
smaller, for the web), on a transparent background so one file serves light and dark pages:

  wake           the full story, looping: the white M melts into a microphone, the light blooms, the mic flows into listening
                 bars, and the bars melt back into the M (the README's header)
  wake-up        just the wake-up: M, melt to the microphone, bloom; it holds on the lit microphone
  listening      the four bars following a voice, a seamless loop
  thinking       the ring turning, a seamless loop
  sleep          the lit microphone melts back into the M as the light goes out
  to-<state>     from the lit microphone, the symbol melts into the state's symbol and the light changes colour, holds, and
                 melts back: to-asking, to-done, to-error, to-stopped, to-locked, to-fast, to-heart

and into assets/pick/ a still of every state: <state>.png at 720 px and small/<state>.png at 128 px; plus the small glass picks the
app's overlay shows, mickey/ui/icons/glass/<state>_{28,40,48,64}.png."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import glass_pick as gp  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ANIM = ROOT / "assets" / "animation"
PICK = ROOT / "assets" / "pick"
APP = ROOT / "mickey" / "ui" / "icons" / "glass"

# the file name for each face (the app calls the awake face "idle")
STILLS = {"off": "off", "awake": "idle", "listening": "listening", "thinking": "thinking", "asking": "asking", "done": "done",
          "error": "error", "stopped": "stopped", "locked": "locked", "fast": "fast", "heart": "heart"}
STATES = ("asking", "done", "error", "stopped", "locked", "fast", "heart")


def ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def fit(frames: list[Image.Image], px: int) -> list[Image.Image]:
    """Crop each 512 px render round the pick (with room for the shadow) and scale it to px tall, centred on one canvas."""
    left, top, right, bottom = gp._shape().getbbox()
    out = []
    for im in frames:
        im = im.crop((left - 40, top - 30, right + 40, bottom + 70))
        s = px / max(im.width, im.height)
        out.append(im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS))
    w = max(f.width for f in out); h = max(f.height for f in out)
    canv = []
    for f in out:
        c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        c.alpha_composite(f, ((w - f.width) // 2, (h - f.height) // 2))
        canv.append(c)
    return canv


def save(name: str, frames: list[Image.Image], durs: list[int]) -> list[Path]:
    ANIM.mkdir(parents=True, exist_ok=True)
    png, webp = ANIM / f"{name}.png", ANIM / f"{name}.webp"
    frames[0].save(png, save_all=True, append_images=frames[1:], duration=durs, loop=0, format="PNG")
    frames[0].save(webp, save_all=True, append_images=frames[1:], duration=durs, loop=0, format="WEBP", quality=90, method=6)
    return [png, webp]


# the clips -------------------------------------------------------------------------------------------------------------------

def wake(px: int = 360) -> list[Path]:
    w = gp.wake_frames()
    seq = [gp.render("idle", **kw) for kw in w + gp.listen_frames()]
    durs = [55] * len(seq); durs[0] = 900; durs[len(w) - 1] = 500   # the lit microphone holds a moment before it listens
    return save("wake", fit(seq, px), durs)


def wake_up(px: int = 240) -> list[Path]:
    seq = [gp.render("idle", **kw) for kw in gp.wake_frames()]
    durs = [55] * len(seq); durs[0] = 900; durs[-1] = 1600
    return save("wake-up", fit(seq, px), durs)


def listening(px: int = 240) -> list[Path]:
    period = 2 * 3.141592653589793 / 9.0              # the bars' sway repeats every 2*pi/9 s (pickface._glyph)
    n = 14
    seq = [gp.render("idle", mask=gp.bars(i * period / n)) for i in range(n)]
    return save("listening", fit(seq, px), [round(period / n * 1000)] * n)


def thinking(px: int = 240) -> list[Path]:
    period = 360 / 330.0                              # the ring turns 330 degrees a second
    n = 20
    seq = [gp.render("thinking", mask=think_mask(i * period / n)) for i in range(n)]
    return save("thinking", fit(seq, px), [round(period / n * 1000)] * n)


def think_mask(t: float) -> Image.Image:
    from PIL import ImageDraw
    from mickey.ui import pickface
    cx, cy, r = gp.DISC
    k = 4
    lay = Image.new("RGBA", (gp.N * k, gp.N * k), (0, 0, 0, 0))
    pickface._glyph("thinking", ImageDraw.Draw(lay), cx * k, cy * k, r * k, t, 0.8)
    return lay.getchannel("A").resize((gp.N, gp.N), Image.LANCZOS)


def sleep(px: int = 240) -> list[Path]:
    n = 18
    seq = [gp.render("idle")]
    for i in range(n):
        u = ease((i + 1) / n)
        seq.append(gp.render("idle", mask=gp._liquid(gp._mic(), gp._letter(), u), lens=1 - u, edge=max(0.0, 1 - 1.6 * u)))
    durs = [55] * len(seq); durs[0] = 900; durs[-1] = 1600
    return save("sleep", fit(seq, px), durs)


def to_state(face: str, px: int = 240, n: int = 14) -> list[Path]:
    """Lit microphone -> the state (symbol melts, light changes colour) -> hold -> back again."""
    mic, sym = gp._mic(), gp._symbol(face)
    there = []
    for i in range(n):
        u = ease((i + 1) / n)
        m = gp._liquid(mic, sym, u)
        there.append(Image.blend(gp.render("idle", mask=m), gp.render(face, mask=m), u))
    seq = [gp.render("idle")] + there + there[-2::-1] + [gp.render("idle")]
    durs = [55] * len(seq); durs[0] = 700; durs[n] = 1400; durs[-1] = 55
    return save(f"to-{face}", fit(seq, px), durs)


def stills() -> list[Path]:
    (PICK / "small").mkdir(parents=True, exist_ok=True)
    APP.mkdir(parents=True, exist_ok=True)
    out = []
    for name, face in STILLS.items():
        big = gp.tight(720, face)
        p = PICK / f"{name}.png"; big.save(p, optimize=True); out.append(p)
        p = PICK / "small" / f"{name}.png"; gp.tight(128, face).save(p, optimize=True); out.append(p)
        for px in (28, 40, 48, 64):
            p = APP / f"{name}_{px}.png"; big.resize((px, px), Image.LANCZOS).save(p, optimize=True); out.append(p)
    return out


CLIPS = {"wake": wake, "wake-up": wake_up, "listening": listening, "thinking": thinking, "sleep": sleep,
         **{f"to-{s}": (lambda s=s: to_state(s)) for s in STATES}, "stills": stills}


def main(only=None) -> list[Path]:
    out: list[Path] = []
    for name, fn in CLIPS.items():
        if only and name not in only:
            continue
        out += fn()
    return out


if __name__ == "__main__":
    for p in main(sys.argv[1:] or None):
        print("wrote", p.relative_to(ROOT).as_posix(), f"{p.stat().st_size / 1e3:.0f} kB")
