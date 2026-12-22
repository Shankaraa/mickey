"""Installed-font lookup for the UI drawing code, using each OS's own font directories (never a Windows path on Linux)."""

from __future__ import annotations

import functools
import os
import sys
from typing import Optional

from PIL import ImageFont


def font_dirs() -> list[str]:
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        dirs = [os.path.join(windir, "Fonts")]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
        return dirs
    if sys.platform == "darwin":
        return ["/System/Library/Fonts", "/Library/Fonts", os.path.join(home, "Library", "Fonts")]
    return ["/usr/share/fonts", "/usr/local/share/fonts", os.path.join(home, ".local", "share", "fonts"),
            os.path.join(home, ".fonts")]


@functools.lru_cache(maxsize=1)
def _index() -> dict[str, str]:
    """Filename (lower case) -> path. Linux keeps fonts in nested subdirectories, so walk the standard dirs."""
    idx: dict[str, str] = {}
    for directory in font_dirs():
        for root, _dirs, files in os.walk(directory):
            for f in files:
                if f.lower().endswith((".ttf", ".otf", ".ttc")):
                    idx.setdefault(f.lower(), os.path.join(root, f))
    return idx


def find(*names: str) -> Optional[str]:
    """First font file from `names` (a filename or path) that exists for this user."""
    idx = _index()
    for n in names:
        hit = idx.get(os.path.basename(n).lower())
        if hit:
            return hit
    for n in names:
        if os.path.exists(n):
            return n
    return None


def load(names: list[str], size: int):
    """A Pillow font for the first available name, or Pillow's default font."""
    path = find(*names)
    if path is not None:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()
