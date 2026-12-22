"""A translucent "glass" lock box: soft shadow, see-through panel, very light thin icon and words.

Drawn with PIL at 2x and shown through a layered window with per-pixel alpha (Windows `UpdateLayeredWindow`), so the
shadow fades out for real and the panel lets the desktop show through. Pure drawing code is separate from the
Windows call so it can be previewed anywhere.
"""

from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw, ImageFilter

from . import fonts

W, H = 330, 104            # the visible panel, in pixels
MARGIN = 28                # room around it for the shadow
SCALE = 2                  # supersampling


_FONT_TITLE = ["segoeuisl.ttf", "segoeuil.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf",
               "LiberationSans-Regular.ttf", "FreeSans.ttf", "Cantarell-Regular.ttf", "NotoSans-Regular.ttf",
               "Ubuntu-R.ttf", "Helvetica.ttc"]
_FONT_SUB = ["segoeuil.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf",
             "FreeSans.ttf", "Cantarell-Regular.ttf", "NotoSans-Regular.ttf", "Ubuntu-R.ttf", "Helvetica.ttc"]


def _font(names: list[str], size: int):
    return fonts.load(names, size * SCALE)


def _lock_icon(d: ImageDraw.ImageDraw, cx: float, cy: float, locked: bool, alpha: int) -> None:
    """A thin outlined padlock, light and slightly see-through. Locked = closed shackle, unlocked = open one."""
    s = SCALE
    col = (255, 255, 255, alpha)
    lw = int(2.2 * s)
    bw, bh = 26 * s, 20 * s                       # body
    x0, y0 = cx * s - bw / 2, cy * s - bh / 2 + 7 * s
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=5 * s, outline=col, width=lw)
    d.ellipse([cx * s - 2 * s, y0 + 7 * s, cx * s + 2 * s, y0 + 11 * s], fill=col)     # keyhole
    sw = 16 * s                                    # shackle width
    top = y0 - 16 * s
    sx0 = cx * s - sw / 2
    if locked:
        d.arc([sx0, top, sx0 + sw, top + sw], 180, 360, fill=col, width=lw)
        d.line([sx0, top + sw / 2, sx0, y0], fill=col, width=lw)
        d.line([sx0 + sw, top + sw / 2, sx0 + sw, y0], fill=col, width=lw)
    else:                                          # open: the shackle lifts and swings to the right
        sx0 += 7 * s
        top -= 3 * s
        d.arc([sx0, top, sx0 + sw, top + sw], 180, 360, fill=col, width=lw)
        d.line([sx0, top + sw / 2, sx0, y0 - 3 * s], fill=col, width=lw)
        d.line([sx0 + sw, top + sw / 2, sx0 + sw, top + sw / 2 + 5 * s], fill=col, width=lw)


def _paste_icon(base: Image.Image, cx: float, cy: float, locked: bool) -> bool:
    """The pick with a padlock (locked) or a tick (unlocked), centred on (cx, cy). False if the icon isn't there."""
    try:
        from . import iconset
        p = iconset.path("locked" if locked else "done", 80)
        if p is None:
            return False
        s = SCALE
        ico = Image.open(p).convert("RGBA")
        side = 68 * s
        ico = ico.resize((side, side), Image.LANCZOS)
        base.alpha_composite(ico, (int(cx * s - side / 2), int(cy * s - side / 2)))
        return True
    except Exception:  # noqa: BLE001 -- the drawn padlock is the fallback
        return False


def render_lockbox(locked: bool) -> Image.Image:
    """RGBA image (premultiplied is applied later) of the box including its shadow margin."""
    s = SCALE
    full = (W + 2 * MARGIN) * s, (H + 2 * MARGIN) * s
    base = Image.new("RGBA", full, (0, 0, 0, 0))
    box = [MARGIN * s, MARGIN * s, (MARGIN + W) * s, (MARGIN + H) * s]
    r = 22 * s
    # soft shadow: a dark rounded rectangle, offset down a little and blurred
    sh = Image.new("RGBA", full, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([box[0], box[1] + 8 * s, box[2], box[3] + 8 * s], radius=r,
                                         fill=(0, 0, 0, 120))
    sh = sh.filter(ImageFilter.GaussianBlur(11 * s))
    base = Image.alpha_composite(base, sh)
    # glass panel: dark, mostly see-through, with a faint light rim
    panel = Image.new("RGBA", full, (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle(box, radius=r, fill=(24, 26, 32, 96))
    pd.rounded_rectangle(box, radius=r, outline=(255, 255, 255, 46), width=s)
    base = Image.alpha_composite(base, panel)
    # a hint of top-light on the glass
    gl = Image.new("RGBA", full, (0, 0, 0, 0))
    ImageDraw.Draw(gl).rounded_rectangle([box[0] + 2 * s, box[1] + 2 * s, box[2] - 2 * s, box[1] + (H // 2) * s],
                                         radius=r - 2 * s, fill=(255, 255, 255, 12))
    base = Image.alpha_composite(base, gl)
    d = ImageDraw.Draw(base)
    cy = MARGIN + H / 2
    if not _paste_icon(base, MARGIN + 44, cy - 3, locked):
        _lock_icon(d, MARGIN + 44, cy - 3, locked, 205)
    title = "Mouse locked" if locked else "Unlocked"
    sub = "Press any key to unlock" if locked else "The mouse is yours"
    ft = _font(_FONT_TITLE, 20)
    fs = _font(_FONT_SUB, 13)
    tx = (MARGIN + 86) * s
    d.text((tx + 1, (cy - 25) * s + 2), title, font=ft, fill=(0, 0, 0, 70))          # tiny text shadow
    d.text((tx, (cy - 25) * s), title, font=ft, fill=(255, 255, 255, 235))
    d.text((tx, (cy + 6) * s), sub, font=fs, fill=(255, 255, 255, 150))
    return base.resize((full[0] // s, full[1] // s), Image.LANCZOS)


# ------------------------------------------------------------------------------------------ Windows layered window
def show_layered(hwnd: int, img: Image.Image, x: int, y: int) -> bool:
    """Puts `img` (RGBA) on the window `hwnd` with per-pixel alpha; the window is click-through and never takes focus."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32, gdi32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                       wintypes.HANDLE, wintypes.DWORD]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p, wintypes.HDC,
                                           ctypes.c_void_p, wintypes.COLORREF, ctypes.c_void_p, wintypes.DWORD]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.UINT]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte),
                    ("AlphaFormat", ctypes.c_ubyte)]

    w, h = img.size
    # premultiplied BGRA, top-down (UpdateLayeredWindow wants colour already multiplied by alpha)
    import numpy as np
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32)
    alpha = arr[..., 3:4] / 255.0
    pre = np.concatenate([arr[..., 2::-1] * alpha, arr[..., 3:4]], axis=2)       # B, G, R premultiplied + A
    bgra = np.clip(pre + 0.5, 0, 255).astype(np.uint8).tobytes()

    GWL_EXSTYLE = -20
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
    ex |= 0x80000 | 0x20 | 0x80 | 0x8 | 0x08000000     # LAYERED | TRANSPARENT | TOOLWINDOW | TOPMOST | NOACTIVATE
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ctypes.c_long(ex - (1 << 32) if ex >= 1 << 31 else ex).value)

    hdc_screen = user32.GetDC(None)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    ok = False
    try:
        if hbmp and bits:
            ctypes.memmove(bits, bgra, len(bgra))
            old = gdi32.SelectObject(hdc_mem, hbmp)
            size = (ctypes.c_long * 2)(w, h)
            src = (ctypes.c_long * 2)(0, 0)
            dst = (ctypes.c_long * 2)(x, y)
            blend = BLENDFUNCTION(0, 0, 255, 1)        # AC_SRC_OVER, AC_SRC_ALPHA
            ok = bool(user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(dst), ctypes.byref(size), hdc_mem,
                                                 ctypes.byref(src), 0, ctypes.byref(blend), 2))   # ULW_ALPHA
            gdi32.SelectObject(hdc_mem, old)
            user32.SetWindowPos(hwnd, wintypes.HWND(-1), x, y, w, h, 0x0010 | 0x0040)   # topmost, no activate, show
    finally:
        if hbmp:
            gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)
    return ok
