"""Mickey's pick by the clock (the Windows notification area).

Click it to call Mickey. Right-click it for the menu: Ask Mickey, Voice on/off, Settings, Show me around again, Quit.
Windows only (plain ctypes, no extra package); elsewhere `start` returns None and nothing changes.
Every menu action is handed to a callback on a fresh thread, so the tray never waits on the app.
"""
from __future__ import annotations

import sys
import threading
from typing import Callable, Optional

from ..core.log import get_logger

log = get_logger("ui.tray")

ASK, VOICE, TOUR, QUIT, SETTINGS = 1, 2, 3, 4, 5
WM_NOTE = 0x8002                       # our own message: show the note that is waiting


class Tray:
    def __init__(self, on_ask: Callable[[], None], on_quit: Callable[[], None],
                 on_voice: Optional[Callable[[bool], None]] = None, voice_on: Callable[[], bool] = lambda: False,
                 on_tour: Optional[Callable[[], None]] = None, on_settings: Optional[Callable[[], None]] = None):
        self.on_ask, self.on_quit, self.on_voice, self.voice_on, self.on_tour = on_ask, on_quit, on_voice, voice_on, on_tour
        self.on_settings = on_settings
        self._tid = 0
        self._note: Optional[tuple] = None
        self._thread: Optional[threading.Thread] = None

    def menu_items(self) -> list[tuple[int, str]]:
        """The right-click menu, top to bottom (0 is a separator)."""
        items = [(ASK, "Ask Mickey\tCtrl, Ctrl")]
        if self.on_voice is not None:
            items.append((VOICE, "Stop listening for “Mickey”" if self.voice_on() else "Listen for “Mickey”"))
        if self.on_settings is not None:
            items.append((SETTINGS, "Home and settings"))
        if self.on_tour is not None:
            items.append((TOUR, "Show me around again"))
        items += [(0, ""), (QUIT, "Quit Mickey")]
        return items

    def choose(self, item: int) -> None:
        fn = {ASK: self.on_ask, QUIT: self.on_quit, TOUR: self.on_tour, SETTINGS: self.on_settings,
              VOICE: (lambda: self.on_voice(not self.voice_on())) if self.on_voice else None}.get(item)
        if fn is not None:
            threading.Thread(target=fn, daemon=True).start()

    def start(self) -> bool:
        if sys.platform != "win32":
            return False
        ready = threading.Event()
        res: dict = {}
        self._thread = threading.Thread(target=self._run, args=(ready, res), daemon=True, name="tray")
        self._thread.start()
        ready.wait(3)
        return bool(res.get("ok"))

    def notify(self, title: str, text: str) -> bool:
        """A Windows notification from the pick by the clock. Clicking it opens Home and settings."""
        if not self._tid:
            return False
        import ctypes
        self._note = (title[:63], text[:255])
        return bool(ctypes.windll.user32.PostThreadMessageW(self._tid, WM_NOTE, 0, 0))

    def stop(self) -> None:
        if self._tid:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)   # WM_QUIT

    # ------------------------------------------------------------------------------------------- the Win32 part
    def _run(self, ready: threading.Event, res: dict) -> None:
        import ctypes
        from ctypes import wintypes

        from . import iconset

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                          wintypes.HWND, ctypes.c_void_p]

        WM_APP_TRAY, WM_DESTROY, WM_COMMAND = 0x8001, 0x0002, 0x0111
        WM_LBUTTONUP, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0205, 0x007B
        NIM_ADD, NIM_DELETE, NIF_MESSAGE, NIF_ICON, NIF_TIP = 0, 2, 1, 2, 4
        TPM_RETURNCMD, TPM_RIGHTBUTTON = 0x0100, 0x0002

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                        ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                        ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                        ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        def menu(hwnd):
            m = user32.CreatePopupMenu()
            for ident, label in self.menu_items():
                user32.AppendMenuW(m, 0x0800 if ident == 0 else 0, ident, None if ident == 0 else label)
            user32.SetMenuDefaultItem(m, ASK, False)
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)            # or the menu won't close when you click elsewhere
            item = user32.TrackPopupMenu(m, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, None)
            user32.DestroyMenu(m)
            if item:
                self.choose(item)

        def proc(hwnd, msg, w, l):
            try:
                if msg == WM_APP_TRAY:
                    if l == WM_LBUTTONUP:
                        self.choose(ASK)
                    elif l == 0x0405:                   # NIN_BALLOONUSERCLICK: the notification was clicked
                        self.choose(SETTINGS)
                    elif l in (WM_RBUTTONUP, WM_CONTEXTMENU):
                        menu(hwnd)
                    return 0
                if msg == WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
            except Exception as e:  # noqa: BLE001
                log.warning("tray: %s", e)
            return user32.DefWindowProcW(hwnd, msg, w, l)

        self._proc = WNDPROC(proc)                      # held, or it is collected while Windows still calls it
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName="MickeyTray")
        user32.RegisterClassW(ctypes.byref(wc))
        hwnd = user32.CreateWindowExW(0, "MickeyTray", "Mickey", 0, 0, 0, 0, 0, None, None, hinst, None)
        ico = iconset.app_icon_ico()
        hicon = user32.LoadImageW(None, str(ico), 1, 0, 0, 0x0010 | 0x0040) if ico else None   # IMAGE_ICON, LR_LOADFROMFILE|LR_DEFAULTSIZE
        nid = NOTIFYICONDATAW(cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=hwnd, uID=1,
                              uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP, uCallbackMessage=WM_APP_TRAY, hIcon=hicon)
        nid.szTip = "Mickey · tap Ctrl twice to ask"
        ok = bool(hwnd) and bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        self._tid = kernel32.GetCurrentThreadId()
        res["ok"] = ok
        ready.set()
        if not ok:
            log.warning("tray icon unavailable")
            return
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_NOTE and not msg.hWnd and self._note:
                    nid.szInfoTitle, nid.szInfo = self._note
                    nid.uFlags, nid.dwInfoFlags, nid.hBalloonIcon = 0x10, 0x04 | 0x20, hicon     # NIF_INFO; our own large icon
                    shell32.Shell_NotifyIconW(1, ctypes.byref(nid))                              # NIM_MODIFY
                    nid.uFlags, self._note = NIF_MESSAGE | NIF_ICON | NIF_TIP, None
                    continue
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            user32.DestroyWindow(hwnd)
