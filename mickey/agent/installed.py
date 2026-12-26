"""The apps installed on this computer, by the names people say: "open WhatsApp", "open Telegram", "open the camera".

Windows keeps the list (the same one the Start menu shows); on Linux it is the .desktop files. It is read once in the
background after start (about a second for 180 apps), never leaves this computer, and is only used for the person's own
words: the planner still has just the short list in launch.py. Command prompts, the registry editor and uninstallers are
left out: a misheard word must not bring those up.
"""

from __future__ import annotations

import difflib
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from ..core.log import get_logger

log = get_logger("installed")

PREFIX = "app:"
_NOT = re.compile(r"\b(?:un)?(?:install|register)\w*\b|prompt|power\s*shell|registry|regedit|\bcmd\b|command|\bshell\b|recovery|troubleshoot"
                  r"|system configuration|component services|odbc|iscsi|disk (?:cleanup|management)|\bwsl\b|debug|sandbox"
                  r"|\b(?:readme|manual|documentation|release notes|license|website|help)\b", re.I)
_MAKER = re.compile(r"^(?:microsoft|google|adobe|mozilla|windows)\s+", re.I)
_MIN_PREFIX, _CLOSE = 5, 0.86
_apps: dict[str, tuple[str, str]] = {}          # squeezed name -> (id, the name as shown)
_read_at = 0.0
_lock = threading.Lock()


def _squeeze(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def _windows() -> list:
    import comtypes.client
    comtypes.CoInitialize()                      # this runs on a background thread: each one has to ask for it itself
    try:
        items = comtypes.client.CreateObject("Shell.Application", dynamic=True).NameSpace("shell:AppsFolder").Items()
        rows = [(items.Item(i).Name, items.Item(i).Path) for i in range(items.Count)]
        del items
        return rows
    finally:
        comtypes.CoUninitialize()


def _linux(dirs=None) -> list:
    out = []
    for d in dirs or ("/usr/share/applications", "/usr/local/share/applications", os.path.expanduser("~/.local/share/applications"),
                      "/var/lib/flatpak/exports/share/applications", "/var/lib/snapd/desktop/applications"):
        for f in sorted(Path(d).glob("*.desktop")):
            try:
                head = re.split(r"^\[(?!Desktop Entry\])", f.read_text(encoding="utf-8", errors="replace"), maxsplit=1, flags=re.M)[0]
            except OSError:
                continue
            name = re.search(r"^Name=(.+)$", head, re.M)
            if name and not re.search(r"^(?:NoDisplay|Hidden|Terminal)=true", head, re.M | re.I):
                out.append((name[1].strip(), f.stem))
    return out


def _table(rows) -> dict:
    out: dict[str, tuple[str, str]] = {}
    for name, ident in rows:
        if not name or not ident or _NOT.search(name) or re.search(r"\.(?:url|html?|txt|chm|pdf|msc)$|^https?:", ident, re.I):
            continue
        for n in (name, _MAKER.sub("", name)):
            k = _squeeze(n)
            if len(k) > 1:
                out.setdefault(k, (ident, name))
    return out


def load(rows=None) -> int:
    """Reads the list. Returns how many names it knows."""
    global _apps, _read_at
    with _lock:
        _read_at = time.monotonic()
        try:
            _apps = _table(rows if rows is not None else _windows() if sys.platform == "win32" else _linux())
        except Exception as e:  # noqa: BLE001 -- the short list in launch.py still works
            log.warning("couldn't read the installed apps: %r", e)
        return len(_apps)


def find(said: str) -> Optional[tuple[str, str]]:
    """(id, name) of the one app that is meant, or None: the exact name, the start of only one app's name ("telegram" for
    "Telegram Air"), or a name heard slightly wrong ("what's up" stays a question, "whats app" is WhatsApp)."""
    k = _squeeze(said)
    if len(k) < 2:
        return None
    if k in _apps:
        return _apps[k]
    words = " ".join((said or "").lower().split())
    if len(k) >= _MIN_PREFIX:
        hits = {v for v in _apps.values() if _MAKER.sub("", v[1]).lower().startswith(words + " ")}
        if len(hits) == 1:
            return hits.pop()
        if not hits:
            near = {_apps[m] for m in difflib.get_close_matches(k, _apps, n=3, cutoff=_CLOSE)}
            if len(near) == 1:
                return near.pop()
    if _read_at and time.monotonic() - _read_at > 300:       # perhaps installed since: ready for the next try
        threading.Thread(target=load, daemon=True, name="installed-apps").start()
    return None


def name_of(target: str) -> Optional[str]:
    """The shown name behind "app:<id>", only for an app that is in the list."""
    if not (target or "").startswith(PREFIX):
        return None
    ident = target[len(PREFIX):]
    return next((n for i, n in _apps.values() if i == ident), None)
