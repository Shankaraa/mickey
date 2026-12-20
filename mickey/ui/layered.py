"""A window with no background at all: every pixel carries its own transparency (a Windows layered window fed with
UpdateLayeredWindow). What you draw floats on the desktop, soft edges and shadows included; clicks land only where something
is drawn. `available()` is False elsewhere, and callers fall back to an ordinary window."""
from __future__ import annotations

import sys

import numpy as np
from PIL import Image


def available() -> bool:
    return sys.platform == "win32"


class Layered:
    def __init__(self, root, x: int, y: int, w: int, h: int):
        import ctypes
        import tkinter as tk
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.x, self.y, self.w, self.h = x, y, w, h
        self.win.update_idletasks()
        u = ctypes.windll.user32
        u.GetParent.restype = wintypes.HWND
        self.hwnd = u.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TOOLWINDOW = -20, 0x80000, 0x80
        u.GetWindowLongW.restype = ctypes.c_long
        style = u.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        u.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TOOLWINDOW)
        try:
            u.SetWindowDisplayAffinity(wintypes.HWND(self.hwnd), 0x11)   # like the overlay: Mickey never reads its own UI
        except Exception:  # noqa: BLE001
            pass

    def show(self, img: Image.Image) -> None:
        """Puts `img` (RGBA, the window's size) on the screen."""
        ct, wt = self.ct, self.wt
        if img.size != (self.w, self.h):
            img = img.resize((self.w, self.h))
        a = np.asarray(img.convert("RGBA"), dtype=np.uint16)
        pm = np.empty((self.h, self.w, 4), np.uint8)
        alpha = a[..., 3]
        pm[..., 0] = (a[..., 2] * alpha // 255)            # BGRA, premultiplied
        pm[..., 1] = (a[..., 1] * alpha // 255)
        pm[..., 2] = (a[..., 0] * alpha // 255)
        pm[..., 3] = alpha
        data = pm.tobytes()

        class BITMAPINFOHEADER(ct.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]

        class BLEND(ct.Structure):
            _fields_ = [("op", ct.c_byte), ("flags", ct.c_byte), ("alpha", ct.c_ubyte), ("fmt", ct.c_byte)]

        u, g = ct.windll.user32, ct.windll.gdi32
        H = ct.c_void_p                                   # 64-bit handles: never let ctypes guess an int
        g.CreateDIBSection.restype = H
        g.CreateDIBSection.argtypes = [H, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), H, wt.DWORD]
        g.CreateCompatibleDC.restype = H
        g.CreateCompatibleDC.argtypes = [H]
        g.SelectObject.restype = H
        g.SelectObject.argtypes = [H, H]
        g.DeleteObject.argtypes = [H]
        g.DeleteDC.argtypes = [H]
        u.GetDC.restype = H
        u.GetDC.argtypes = [H]
        u.ReleaseDC.argtypes = [H, H]
        u.UpdateLayeredWindow.argtypes = [H, H, ct.c_void_p, ct.c_void_p, H, ct.c_void_p, wt.DWORD, ct.c_void_p, wt.DWORD]
        screen = u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        bmi = BITMAPINFOHEADER(ct.sizeof(BITMAPINFOHEADER), self.w, -self.h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ct.c_void_p()
        hbmp = g.CreateDIBSection(screen, ct.byref(bmi), 0, ct.byref(bits), None, 0)
        try:
            ct.memmove(bits, data, len(data))
            old = g.SelectObject(mem, hbmp)
            pt, size, src = wt.POINT(self.x, self.y), wt.SIZE(self.w, self.h), wt.POINT(0, 0)
            u.UpdateLayeredWindow(self.hwnd, screen, ct.byref(pt), ct.byref(size), mem, ct.byref(src), 0,
                                  ct.byref(BLEND(0, 0, 255, 1)), 2)                     # AC_SRC_OVER, AC_SRC_ALPHA, ULW_ALPHA
            g.SelectObject(mem, old)
        finally:
            g.DeleteObject(hbmp)
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)

    def destroy(self) -> None:
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
