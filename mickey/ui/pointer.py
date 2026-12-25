"""While Mickey runs, your pointer is the pick (Windows).

The arrow, the link hand and the "working in the background" arrow become the black glass pick (the website's cursor,
assets/web/cursor.png, the click point at the top centre of the pick). The text I-beam, the resize arrows and the busy
circle stay as they are: they say something the pick can't.

`restore()` puts the user's own pointers back (Windows reloads their scheme). It runs when Mickey quits, and at the next
start in case Mickey was killed. Windows never keeps this swap past a sign-out, so it can't stick for good.
"""
from __future__ import annotations

import io
import struct
import sys
from pathlib import Path
from typing import Optional

from ..core.log import get_logger

log = get_logger("ui.pointer")

ICONS = Path(__file__).resolve().parent / "icons"
OCR_NORMAL, OCR_HAND, OCR_APPSTARTING = 32512, 32649, 32650
HOTSPOT = (16 / 36, 2 / 36)      # the top of the pick, as a fraction of the image (the website: 16 2 on its 36 px cursor)


def cur_bytes(sizes=(36, 48, 72)) -> bytes:
    """A .cur file (PNG inside, which Windows reads since Vista) with the pick at each size and its hotspot."""
    from PIL import Image
    src = Image.open(ICONS / "cursor_72.png").convert("RGBA")
    pngs = []
    for s in sizes:
        b = io.BytesIO()
        src.resize((s, s), Image.LANCZOS).save(b, "PNG")
        pngs.append((s, b.getvalue()))
    head = struct.pack("<HHH", 0, 2, len(pngs))
    off = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for s, png in pngs:
        hx, hy = round(HOTSPOT[0] * s), round(HOTSPOT[1] * s)
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, hx, hy, len(png), off + len(data))
        data += png
    return head + entries + data


def install(dpi_scale: float = 1.0) -> bool:
    """Makes the pointer the pick. False if it can't (not Windows, or Windows refused)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ..core.log import data_dir
        path = data_dir() / "mickey-pointer.cur"
        path.write_bytes(cur_bytes())
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user32.SetSystemCursor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        size = max(32, int(36 * dpi_scale))
        ok = True
        for which in (OCR_NORMAL, OCR_HAND, OCR_APPSTARTING):
            h = user32.LoadImageW(None, str(path), 2, size, size, 0x0010)     # IMAGE_CURSOR, LR_LOADFROMFILE
            ok = bool(h and user32.SetSystemCursor(h, which)) and ok         # SetSystemCursor takes the handle over
        return ok
    except Exception as e:  # noqa: BLE001 -- the pointer is decoration; never stop the app over it
        log.warning("pick pointer unavailable: %s", e)
        return False


def restore() -> None:
    """The user's own pointers back."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.SystemParametersInfoW(0x0057, 0, None, 0)       # SPI_SETCURSORS: reload the scheme
    except Exception as e:  # noqa: BLE001
        log.warning("could not restore the pointer: %s", e)


def available() -> Optional[Path]:
    p = ICONS / "cursor_72.png"
    return p if p.is_file() else None


# ---------------------------------------------------------------------------------------------- the pick that animates
# One pick, not two: while Mickey listens, thinks or is done, the pointer itself changes its face (the bars that follow your
# voice, the turning ring, the tick). The system arrow is swapped for a drawing of that face, a few times a second.
def _hcursor(img, hot: tuple[int, int]):
    """An HCURSOR from an RGBA image with its click point at `hot`. None if Windows says no."""
    import ctypes
    from ctypes import wintypes as w
    gdi, user = ctypes.windll.gdi32, ctypes.windll.user32

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD), ("biBitCount", w.WORD),
                    ("biCompression", w.DWORD), ("biSizeImage", w.DWORD), ("biXPelsPerMeter", w.LONG),
                    ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD), ("biClrImportant", w.DWORD)]

    class ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", w.BOOL), ("xHotspot", w.DWORD), ("yHotspot", w.DWORD), ("hbmMask", ctypes.c_void_p),
                    ("hbmColor", ctypes.c_void_p)]

    W, H = img.size
    raw = img.convert("RGBA").tobytes("raw", "BGRA")
    bits = ctypes.c_void_p()
    gdi.CreateDIBSection.restype = ctypes.c_void_p
    gdi.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
                                     ctypes.c_void_p, w.DWORD]
    gdi.CreateBitmap.restype = ctypes.c_void_p
    gdi.DeleteObject.argtypes = [ctypes.c_void_p]
    user.CreateIconIndirect.restype = ctypes.c_void_p
    user.CreateIconIndirect.argtypes = [ctypes.c_void_p]
    bi = BIH(40, W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
    color = gdi.CreateDIBSection(None, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not color or not bits.value:
        return None
    ctypes.memmove(bits.value, raw, len(raw))
    mask = gdi.CreateBitmap(W, H, 1, 1, None)
    info = ICONINFO(False, int(hot[0]), int(hot[1]), mask, color)
    h = user.CreateIconIndirect(ctypes.byref(info))
    gdi.DeleteObject(color)
    gdi.DeleteObject(mask)
    return h


# The pick never changes. Its rim is an LED, as on the website and in the README ("the glow tells you what it is doing"): it can
# run through colours (blue; or the aurora: purple, blue, pink, green), and it gets brighter and dimmer with the situation: it
# follows your voice while it listens, breathes while it thinks, rests low when Mickey is idle. The lens inside changes (bars,
# ring, tick) exactly as the pick files do; nothing else about the pick is redrawn.
PALETTES = {"blue": ((0x3a, 0x86, 0xff), (0x7c, 0xc4, 0xff), (0xa7, 0x8b, 0xfa), (0x38, 0xbd, 0xf8)),
            "aurora": ((0xa8, 0x55, 0xf7), (0x3b, 0x82, 0xf6), (0xec, 0x48, 0x99), (0x22, 0xc5, 0x5e)),
            "violet": ((0x7c, 0x8c, 0xff), (0xa7, 0x8b, 0xfa), (0x7c, 0xc4, 0xff), (0xa7, 0x8b, 0xfa)),
            "amber": ((0xff, 0x8a, 0x4c), (0xff, 0xa8, 0x6a), (0xff, 0x8a, 0x4c), (0xff, 0xa8, 0x6a)),
            "teal": ((0x2d, 0xd4, 0xbf), (0x5e, 0xea, 0xd4), (0x38, 0xbd, 0xf8), (0x2d, 0xd4, 0xbf))}
# face -> (palette, seconds per turn, resting power, how far the power swings, how much your voice adds, breaths per second)
LED = {"listening": ("blue", 2.6, 0.55, 0.10, 0.45, 0.0),
       "thinking": ("violet", 4.0, 0.30, 0.55, 0.0, 0.62),
       "asking": ("amber", 8.0, 0.55, 0.40, 0.0, 0.45)}
LED["eye"] = LED_EYE = ("teal", 6.0, 0.35, 0.30, 0.0, 0.35)    # the third eye is on: its face is an eye, its rim a slow teal turn
LED_ALWAYS = ("aurora", 9.0, 0.50, 0.10, 0.50, 0.0)       # "keep listening": the aurora, a little slower
FIT = 1.08                                                  # the glass pick's picture has a margin; this makes it as big as the plain cursor
FRAME, PAD, RIM = 144, 20, 3.2                              # pick drawn at 2x the cursor, a margin for the halo, the rim's thickness


def led_power(spec, t: float, level: float) -> float:
    import math
    _, _, rest, swing, voice, hz = spec
    p = rest + voice * max(0.0, min(1.0, level))
    if hz:
        p += swing * (0.5 - 0.5 * math.cos(2 * math.pi * hz * t))
    else:
        p += swing * 0.5 * math.sin(t * 3.1)
    return max(0.0, min(1.0, p))


def led_pick(face: str, t: float = 0.0, level: float = 0.5, always: bool = False, eye: bool = False):
    """The pick showing `face`: unchanged, but its rim is a turning, brightening LED while it listens, thinks or asks."""
    from PIL import Image
    from . import pickface
    img = pickface.render(face, FRAME, t=t, level=level, scale=FIT)
    spec = LED_ALWAYS if (always and face == "listening") else LED.get(face)
    if spec is None and eye and face in ("idle", "acting", "eye"):
        spec = LED_EYE
    out = Image.new("RGBA", (FRAME + 2 * PAD, FRAME + 2 * PAD), (0, 0, 0, 0))
    out.paste(img, (PAD, PAD))
    if spec is None:
        return out
    import numpy as np
    from PIL import ImageFilter
    pal, period, *_ = spec
    power = led_power(spec, t, level)
    alpha = out.getchannel("A")
    inner = alpha.filter(ImageFilter.MinFilter(int(RIM) * 2 + 1))
    rim = np.asarray(alpha, dtype=float) - np.asarray(inner, dtype=float)
    rim = np.clip(rim, 0, 255) / 255.0
    h, w = rim.shape
    yy, xx = np.mgrid[0:h, 0:w]
    turn = (np.arctan2(yy - h * 0.62, xx - w / 2) / (2 * np.pi) - t / period) % 1.0 * 4
    colours = np.array(PALETTES[pal] + (PALETTES[pal][0],), dtype=float)
    i = np.minimum(turn.astype(int), 3)
    f = (turn - i)[..., None]
    rgb = colours[i] * (1 - f) + colours[i + 1] * f
    halo = np.asarray(alpha.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(6.0)), dtype=float) / 255.0
    halo = np.clip(halo - np.asarray(alpha, dtype=float) / 255.0, 0, 1)          # only outside the pick
    glow = np.dstack([rgb, halo * 150.0 * power])                                   # the soft light round it
    out = Image.alpha_composite(Image.fromarray(glow.astype("uint8"), "RGBA"), out)
    led = np.dstack([rgb, rim * 255.0 * min(1.0, 0.25 + power * 0.9)])               # the LED itself, on the rim
    return Image.alpha_composite(out, Image.fromarray(led.astype("uint8"), "RGBA"))


def led_pick_body_box(face: str, t: float, level: float):
    from . import pickface
    return pickface.render(face, FRAME, t=t, level=level, scale=FIT).getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox() or (FRAME // 2, 0, FRAME // 2, FRAME)


def set_face(face: str, t: float = 0.0, level: float = 0.5, dpi_scale: float = 1.0, always: bool = False, eye: bool = False) -> bool:
    """Makes the pointer show `face` right now (the arrow and the link hand). False if it can't."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from PIL import Image
        img = led_pick(face, t, level, always, eye)
        k = 0.25 * max(1.0, dpi_scale)                      # the plain pick is 36 px; this one is drawn 4 times as big, then shrunk
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
        body = led_pick_body_box(face, t, level)           # where the pick itself is (the halo doesn't count): its click point is its top
        hot = ((PAD + (body[0] + body[2]) / 2) * k, (PAD + body[1] + 2) * k)
        user32 = ctypes.windll.user32
        user32.SetSystemCursor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        ok = True
        for which in (OCR_NORMAL, OCR_HAND, OCR_APPSTARTING):
            h = _hcursor(img, hot)                           # SetSystemCursor takes the handle over: one for each
            ok = bool(h and user32.SetSystemCursor(h, which)) and ok
        return ok
    except Exception as e:  # noqa: BLE001
        log.debug("pick face failed: %s", e)
        return False
