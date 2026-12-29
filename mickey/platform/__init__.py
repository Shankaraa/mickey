"""Platform adapters. `get_platform()` picks the right one for this machine.

    windows  ctypes + optional uiautomation             mickey/platform/windows.py
    linux    X11 (XTest/XFixes) or Wayland (AT-SPI)     mickey/platform/linux.py
    fake     a simulated desktop for tests and demos    mickey/platform/fake.py
    noca     input through NVIDIA's NOCA controller     mickey/platform/noca.py   (opt-in; see docs/noca.md)

MICKEY_PLATFORM (or config `platform`) overrides the choice: auto | windows | linux | fake | noca.
"""

from __future__ import annotations

import os
import sys

from .base import Capabilities, Platform, PlatformError  # noqa: F401


def get_platform(kind: str = "auto") -> Platform:
    kind = (os.environ.get("MICKEY_PLATFORM") or kind or "auto").lower()
    if kind == "auto":
        if sys.platform == "win32":
            kind = "windows"
        elif sys.platform.startswith("linux"):
            kind = "linux"
        else:
            raise PlatformError(f"{sys.platform} isn't supported yet. Try `mickey demo` (simulated desktop).")
    if kind == "windows":
        from .windows import WindowsPlatform
        return WindowsPlatform()
    if kind in ("linux", "x11", "wayland"):
        from .linux import LinuxPlatform
        return LinuxPlatform()
    if kind == "noca":
        from .noca import NocaPlatform
        return NocaPlatform()
    if kind == "fake":
        from .fake import FakePlatform, demo_legacy_app, demo_modern_app
        return FakePlatform([demo_legacy_app(), demo_modern_app()])
    raise PlatformError(f"unknown platform {kind!r}")
