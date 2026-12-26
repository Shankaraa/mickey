"""Screenshot of one rectangle on Windows, by copying only that rectangle (GDI BitBlt).

PIL's ImageGrab.grab(bbox, all_screens=True) copies the whole virtual desktop and then crops it. For a window that is a
fraction of the screen that wastes most of the time: measured on one 1920x1080 laptop (26 Dec 2026), a 420x640 area took
about 60 ms with PIL and about 17 ms this way, with identical pixels. The settle loop polls the window several times
after every action, and every observation takes one, so this is paid many times per step.

Same source as PIL (the screen DC, SRCCOPY, no layered-window capture), so windows marked WDA_EXCLUDEFROMCAPTURE stay
hidden exactly as before. The caller falls back to PIL on any error. Own WinDLL instances, so these signatures never touch
the ones the rest of the platform declares on the shared user32/gdi32 objects.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

SRCCOPY = 0x00CC0020

_u = ctypes.WinDLL("user32", use_last_error=True)
_g = ctypes.WinDLL("gdi32", use_last_error=True)
_u.GetDC.restype = wintypes.HDC
_u.GetDC.argtypes = [wintypes.HWND]
_u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_g.CreateCompatibleDC.restype = wintypes.HDC
_g.CreateCompatibleDC.argtypes = [wintypes.HDC]
_g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_g.SelectObject.restype = wintypes.HGDIOBJ
_g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_g.BitBlt.restype = wintypes.BOOL
_g.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC, ctypes.c_int,
                      ctypes.c_int, wintypes.DWORD]
_g.GetDIBits.restype = ctypes.c_int
_g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p,
                         wintypes.UINT]
_g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_g.DeleteDC.argtypes = [wintypes.HDC]


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def grab_rect(left: int, top: int, right: int, bottom: int):
    """An RGB PIL image of the screen rectangle (virtual-desktop coordinates). Raises OSError if GDI fails."""
    from PIL import Image
    w, h = int(right - left), int(bottom - top)
    if w <= 0 or h <= 0:
        raise OSError("empty rectangle")
    sdc = _u.GetDC(None)
    if not sdc:
        raise OSError("GetDC failed")
    mdc = bmp = old = None
    try:
        mdc = _g.CreateCompatibleDC(sdc)
        bmp = _g.CreateCompatibleBitmap(sdc, w, h)
        if not mdc or not bmp:
            raise OSError("could not create a bitmap")
        old = _g.SelectObject(mdc, bmp)
        if not _g.BitBlt(mdc, 0, 0, w, h, sdc, int(left), int(top), SRCCOPY):
            raise OSError("BitBlt failed")
        bi = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)     # top-down 32-bit rows
        buf = ctypes.create_string_buffer(w * h * 4)
        if _g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0) != h:
            raise OSError("GetDIBits failed")
        return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
    finally:
        if mdc and old:
            _g.SelectObject(mdc, old)
        if bmp:
            _g.DeleteObject(bmp)
        if mdc:
            _g.DeleteDC(mdc)
        _u.ReleaseDC(None, sdc)
