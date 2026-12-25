"""Opening a web address or an app in one step, and finding a window to start from.

Why: the slowest and most fragile part of a task is getting to the right place by clicking (new tab, address bar,
typing, Enter, waiting). A power user types the address. `open` does the same: the planner gives a URL or an app name,
and Mickey opens it in the browser the user named, or the one they're already using, or their default.

Only http(s) addresses and a short list of known apps are opened. No file paths, no commands, no other URL schemes:
`open` can never run something the user didn't ask for.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from typing import Optional
from urllib.parse import urlsplit

from ..core.log import get_logger

log = get_logger("launch")

# app name the planner may use -> what to start (Windows name, Linux command)
APPS = {
    "calculator": ("calc.exe", "gnome-calculator"), "calc": ("calc.exe", "gnome-calculator"),
    "notepad": ("notepad.exe", "gedit"), "text editor": ("notepad.exe", "gedit"),
    "paint": ("mspaint.exe", None), "file explorer": ("explorer.exe", "nautilus"), "explorer": ("explorer.exe", "nautilus"),
    "files": ("explorer.exe", "nautilus"), "settings": ("ms-settings:", "gnome-control-center"),
    "chrome": ("chrome.exe", "google-chrome"), "google chrome": ("chrome.exe", "google-chrome"),
    "edge": ("msedge.exe", "microsoft-edge"), "microsoft edge": ("msedge.exe", "microsoft-edge"),
    "firefox": ("firefox.exe", "firefox"), "brave": ("brave.exe", "brave-browser"),
    "word": ("winword.exe", None), "excel": ("excel.exe", None), "powerpoint": ("powerpnt.exe", None),
    "outlook": ("outlook.exe", None), "vs code": ("code", "code"), "vscode": ("code", "code"),
    "terminal": ("wt.exe", "gnome-terminal"), "spotify": ("spotify.exe", "spotify"),
}
BROWSERS = (("chrome", "chrome.exe", "google-chrome"), ("edge", "msedge.exe", "microsoft-edge"),
            ("firefox", "firefox.exe", "firefox"), ("brave", "brave.exe", "brave-browser"))
_BROWSER_PROC = re.compile(r"chrome|msedge|firefox|brave|opera|vivaldi|chromium", re.I)
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(/.*)?$", re.I)


def normalize_url(text: str) -> Optional[str]:
    """An http(s) address, or None. "mail.google.com/..." gets https:// in front."""
    t = (text or "").strip()
    if not t or any(c in t for c in "\r\n\t \"'<>`") or len(t) > 2000:
        return None
    if "://" not in t and _DOMAIN.match(t):
        t = "https://" + t
    try:
        u = urlsplit(t)
    except ValueError:
        return None
    if u.scheme.lower() not in ("http", "https") or not u.hostname:
        return None
    return t


# what a planner writes for an app instead of the friendly name: the program or protocol name
ALIASES = {
    "mspaint": "paint", "ms paint": "paint", "microsoft paint": "paint", "paint app": "paint",
    "ms-settings:": "settings", "ms-settings": "settings", "windows settings": "settings",
    "winword": "word", "microsoft word": "word", "powerpnt": "powerpoint", "microsoft excel": "excel",
    "microsoft powerpoint": "powerpoint", "msedge": "edge", "wt": "terminal", "windows terminal": "terminal",
    "code": "vs code", "visual studio code": "vs code", "calc.exe": "calculator", "windows calculator": "calculator",
    "gnome-calculator": "calculator", "file manager": "file explorer", "windows explorer": "file explorer",
}


def app_key(text: str) -> Optional[str]:
    k = " ".join((text or "").lower().replace(".exe", "").split())
    k = ALIASES.get(k, k)
    return k if k in APPS else None


def check_target(text: str) -> str:
    """'' when `open` may open this, otherwise why not (shown to the planner, which then picks another way)."""
    if normalize_url(text) or app_key(text):
        return ""
    return (f"open only takes an https:// address or one of these apps: {', '.join(sorted(set(APPS)))}. "
            f"{(text or '')[:40]!r} is neither")


def browser_for(task_text: str, cur_win) -> Optional[tuple[str, str]]:
    """(windows exe, linux command) of the browser to use: the one the user named, else the one they are in."""
    t = (task_text or "").lower()
    for name, win_exe, lin in BROWSERS:
        if re.search(rf"\b{name}\b", t):
            return win_exe, lin
    app = (getattr(cur_win, "app", "") or "").lower()
    for name, win_exe, lin in BROWSERS:
        if name in app or (name == "edge" and "msedge" in app):
            return win_exe, lin
    return None


def _start(exe: Optional[str], arg: Optional[str]) -> None:
    if sys.platform == "win32":
        if exe is None:
            os.startfile(arg)                                 # the default browser
        elif arg is None:
            os.startfile(exe)
        else:
            os.startfile(exe, "open", f'"{arg}"')            # ShellExecute finds chrome.exe & co. via App Paths
        return
    cmd = [exe] if exe else ["xdg-open"]
    if arg is not None:
        cmd.append(arg)
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def open_target(p, text: str, task_text: str = "", cur_win=None, wait_s: float = 8.0):
    """Opens a URL or a known app. Returns (the window it brought up or changed, how it went)."""
    url = normalize_url(text)
    key = None if url else app_key(text)
    if url is None and key is None:
        return None, check_target(text)
    before = p.foreground_window()
    before_sig = (before.handle, before.title) if before is not None else None
    try:
        if url:
            b = browser_for(task_text, cur_win)
            _start((b[0] if sys.platform == "win32" else b[1]) if b else None, url)
        else:
            win_exe, lin = APPS[key]
            exe = win_exe if sys.platform == "win32" else lin
            if not exe:
                return None, f"{key} isn't available on this system"
            _start(exe, None)
    except OSError as e:
        return None, f"couldn't open it: {e}"
    deadline = time.monotonic() + wait_s
    seen = None
    while time.monotonic() < deadline:
        time.sleep(0.15)
        w = p.foreground_window()
        if w is None:
            continue
        if before_sig is None or (w.handle, w.title) != before_sig:
            if seen is not None and (w.handle, w.title) == (seen.handle, seen.title):
                return w, "opened"                         # the same new window twice in a row: it has arrived
            seen = w
    w = p.foreground_window()
    if w is not None:
        return w, "opened (the window looked the same as before)"
    return None, "nothing came to the front"


def fallback_window(p):
    """The top real window (z-order) that isn't Mickey's own: where the user was before Mickey's bar took focus."""
    me = os.getpid()
    try:
        wins = p.list_windows()
    except Exception as e:  # noqa: BLE001
        log.debug("window list failed: %s", e)
        return None
    for w in wins:
        title = (w.title or "").strip()
        if getattr(w, "pid", None) == me or not title or title in ("Program Manager", "Windows Input Experience"):
            continue
        if w.rect.width < 200 or w.rect.height < 150:
            continue
        return w
    return None


def is_browser(win) -> bool:
    return bool(win is not None and _BROWSER_PROC.search(getattr(win, "app", "") or ""))
