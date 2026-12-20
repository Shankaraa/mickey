"""Mickey's icons: one small icon per state (the pick, with its gold disc showing the state), looked up by the same names the app uses
(`idle`, `listening`, `thinking`, `acting`, `asking`, `done`, `stopped`, `error`, `locked`).

Every function returns None when an icon can't be shown (Tk can't load PNGs, a file is missing), and the overlay
then falls back to its plain glyph, so a missing icon never breaks the app. To add or replace icons see docs/ICONS.md.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ..core.log import get_logger

log = get_logger("ui.iconset")

DIR = Path(__file__).resolve().parent / "icons"
SIZES = (24, 32, 40, 80)
NAMES = ("idle", "listening", "thinking", "acting", "asking", "done", "stopped", "error", "locked")

# the app's state names (mickey/ui/theme.py STATES) -> icon names
FOR_STATE = {
    "idle": "idle", "listening": "listening", "thinking": "thinking", "previewing": "thinking", "acting": "acting",
    "asking": "asking", "confirm": "asking", "done": "done", "stopped": "stopped", "error": "error",
}

_cache: dict = {}


def path(name: str, px: int = 32) -> Optional[Path]:
    """The PNG for `name` at the size closest to `px`, or None if there is no such icon."""
    if name not in NAMES:
        return None
    size = min(SIZES, key=lambda s: abs(s - px))
    p = DIR / f"{name}_{size}.png"
    return p if p.is_file() else None


# the black glass pick (assets/build/make_animations.py writes these): the overlay's glass surfaces use it
GLASS_SIZES = (28, 40, 48, 64)
GLASS_FOR_STATE = {
    "idle": "awake", "acting": "awake", "listening": "listening", "thinking": "thinking", "previewing": "thinking",
    "asking": "asking", "confirm": "asking", "done": "done", "stopped": "stopped", "error": "error", "locked": "locked",
    "fast": "fast", "off": "off",
}


def glass(state: str, px: int = 28):
    """The black glass pick showing `state`, as a Tk image (cached), or None."""
    name = GLASS_FOR_STATE.get(state, "awake")
    size = min(GLASS_SIZES, key=lambda s: abs(s - px))
    key = (_root_id(), "glass", name, size)
    if key in _cache:
        return _cache[key]
    img = None
    try:
        import tkinter as tk
        p = DIR / "glass" / f"{name}_{size}.png"
        if p.is_file():
            img = tk.PhotoImage(file=str(p))
    except Exception as e:  # noqa: BLE001
        log.debug("glass icon %s unavailable: %s", name, e)
    _cache[key] = img
    return img


def app_icon_ico() -> Optional[Path]:
    p = DIR / "mickey.ico"
    return p if p.is_file() else None


def _root_id() -> int:
    """Images belong to the Tk root that made them, so the cache is per root (a new root starts with a fresh cache)."""
    try:
        import tkinter as tk
        return id(tk._default_root)
    except Exception:  # noqa: BLE001
        return 0


def load(name: str, px: int = 32):
    """A tkinter PhotoImage (cached, so it isn't garbage-collected while on screen), or None."""
    key = (_root_id(), name, px)
    if key in _cache:
        return _cache[key]
    img = None
    try:
        import tkinter as tk
        p = path(name, px)
        if p is not None:
            img = tk.PhotoImage(file=str(p))
    except Exception as e:  # noqa: BLE001 -- the glyph fallback is fine
        log.debug("icon %s/%s unavailable: %s", name, px, e)
        img = None
    _cache[key] = img
    return img


def for_state(state: str, px: int = 32):
    return load(FOR_STATE.get(state, "idle"), px)


def window_icon():
    return load_file("mickey_256.png")


def load_file(filename: str):
    key = (_root_id(), "file", filename)
    if key in _cache:
        return _cache[key]
    img = None
    try:
        import tkinter as tk
        p = DIR / filename
        if p.is_file():
            img = tk.PhotoImage(file=str(p))
    except Exception as e:  # noqa: BLE001
        log.debug("icon file %s unavailable: %s", filename, e)
    _cache[key] = img
    return img
