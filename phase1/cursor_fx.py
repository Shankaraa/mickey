"""
Swaps the visible system cursor to signal "AI mode on". A known rough edge
(flagged in the Phase 1 plan): if the process dies without calling
restore_cursor(), the user's cursor scheme stays swapped until they log off
or reset it manually. app.py wraps the whole run in try/finally, and also
calls restore_cursor() unconditionally at startup as a defensive baseline
 -- neither fully "solves" a hard kill, but between
the two it's a reasonable Phase 1 answer.

The cursor itself is a real custom-drawn glossy bubble/dot (built at call
time via raw GDI calls -- CreateDIBSection + CreateIconIndirect), not a
borrowed system cursor. History: IDC_CROSS -> IDC_HELP (v0.0.11, a quick
semantic-fit swap of borrowed system cursors) -> a flat solid dot (v0.0.14,
first real custom bitmap, matched to mickey.ai branding) -> this glossier,
supersampled/anti-aliased version (v0.0.16), after the user clarified what
"cute and professional" actually meant: the cursor shape itself, not a
separate decorative element following it (a "magic ball" overlay window was
built and then removed at the user's request -- see the project log/16).
"""

import ctypes
from ctypes import wintypes

import win32gui

from PIL import Image, ImageDraw

OCR_NORMAL = 32512
SPI_SETCURSORS = 0x0057

_CURSOR_SIZE = 32
_CURSOR_COLOR = (60, 170, 255, 255)  # matches tray.py's "AI mode on" blue


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HANDLE),
        ("hbmColor", wintypes.HANDLE),
    ]


def _draw_bubble(size, color):
    """
    A glossy bubble/gem look, not a flat circle: a soft drop shadow, a
    radial-gradient fill built from concentric rings (PIL has no built-in
    continuous radial gradient), a bright highlight ellipse for a glassy
    reflection, and a thin rim for definition. Drawn at 4x and downsampled
    with LANCZOS for anti-aliased edges -- PIL's native ellipse drawing at
    a real cursor's small size looks visibly jagged otherwise.
    """
    scale = 4
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = big * 0.14
    shadow_offset = big * 0.05
    r = (big - 2 * margin) / 2
    cx, cy = big / 2, big / 2 + shadow_offset * 0.3

    # soft drop shadow
    draw.ellipse((cx - r, cy - r + shadow_offset, cx + r, cy + r + shadow_offset), fill=(0, 0, 0, 70))

    # radial gradient fill: light center fading to the base color at the rim
    light = tuple(min(255, c + 90) for c in color[:3])
    steps = 28
    for i in range(steps, 0, -1):
        t = i / steps
        rr = r * t
        blend = tuple(int(light[c] * (1 - t) + color[c] * t) for c in range(3))
        draw.ellipse((cx - rr, cy - shadow_offset * 0.7 - rr, cx + rr, cy - shadow_offset * 0.7 + rr), fill=blend + (255,))

    # thin bright rim for definition
    draw.ellipse(
        (cx - r, cy - shadow_offset * 0.7 - r, cx + r, cy - shadow_offset * 0.7 + r),
        outline=(255, 255, 255, 200), width=max(1, int(big * 0.02)),
    )

    # glossy highlight, upper-left
    hl_r = r * 0.35
    hl_cx, hl_cy = cx - r * 0.38, cy - shadow_offset * 0.7 - r * 0.4
    draw.ellipse((hl_cx - hl_r, hl_cy - hl_r * 0.7, hl_cx + hl_r, hl_cy + hl_r * 0.7), fill=(255, 255, 255, 175))

    return img.resize((size, size), Image.LANCZOS)


def _build_dot_cursor(size=_CURSOR_SIZE, color=_CURSOR_COLOR):
    """
    Builds the bubble cursor image, then converts it to a real Win32
    HCURSOR: a 32bpp premultiplied-alpha DIB section for the color bitmap
    (proper alpha blending, not a 1-bit mask silhouette) plus an all-opaque
    1bpp mask, wrapped via CreateIconIndirect. Returns None on any failure
    so the caller can fall back to a plain system cursor rather than crash
    over a cosmetic feature.
    """
    try:
        img = _draw_bubble(size, color)

        bgra = bytearray(size * size * 4)
        px = img.load()
        for y in range(size):
            for x in range(size):
                r, g, b, a = px[x, y]
                r, g, b = r * a // 255, g * a // 255, b * a // 255  # premultiply
                idx = (y * size + x) * 4
                bgra[idx:idx + 4] = bytes((b, g, r, a))

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = size
        bmi.bmiHeader.biHeight = -size  # negative = top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32

        hdc = user32.GetDC(None)
        bits_ptr = ctypes.c_void_p()
        hbm_color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits_ptr), None, 0)
        user32.ReleaseDC(None, hdc)
        if not hbm_color or not bits_ptr:
            return None

        ctypes.memmove(bits_ptr, bytes(bgra), len(bgra))

        hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, None)
        if not hbm_mask:
            gdi32.DeleteObject(hbm_color)
            return None

        icon_info = _ICONINFO(False, size // 2, size // 2, hbm_mask, hbm_color)
        hcursor = user32.CreateIconIndirect(ctypes.byref(icon_info))

        gdi32.DeleteObject(hbm_color)
        gdi32.DeleteObject(hbm_mask)

        return hcursor if hcursor else None
    except Exception:
        return None


def enable_ai_cursor():
    # Real bug found while building this (v0.0.14): win32api.SetSystemCursor
    # does not exist in this pywin32 build (nor does win32gui's) -- every
    # call since v0.0.2 raised AttributeError, silently swallowed by this
    # function's own try/except, meaning the cursor swap has been a no-op
    # this entire session regardless of which system cursor it was set to.
    # ctypes.windll.user32.SetSystemCursor is the real, working entry point
    # (verified: returns nonzero / success against a freshly built cursor).
    try:
        hcursor = _build_dot_cursor()
        if hcursor is None:
            # Fall back to a borrowed system cursor rather than leave AI
            # mode with no visual cue at all if the custom build failed.
            hcursor = win32gui.CopyIcon(win32gui.LoadCursor(0, 32651))  # IDC_HELP
        ctypes.windll.user32.SetSystemCursor(hcursor, OCR_NORMAL)
    except Exception:
        pass


def restore_cursor():
    """Reloads the user's configured cursor scheme, undoing any SetSystemCursor swap."""
    try:
        ctypes.windll.user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0)
    except Exception:
        pass
