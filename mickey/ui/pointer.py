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
