"""Start Mickey when you log in (opt-in: `mickey autostart on`). It only starts the app; the microphone stays off unless
you turned `voice.listen_while_working` on yourself. Windows uses the current user's Run key (no admin, nothing system-wide);
Linux uses ~/.config/autostart. macOS is not supported yet."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "Mickey"


def command() -> list[str]:
    """What to run at login: this Python, running mickey (no console window on Windows when pythonw is there)."""
    exe = sys.executable
    if sys.platform == "win32":
        w = Path(exe).with_name("pythonw.exe")
        exe = str(w) if w.exists() else exe
    return [exe, "-m", "mickey"]


def _quote(parts: list[str]) -> str:
    return " ".join(f'"{p}"' if " " in p else p for p in parts)


def _desktop_file(home: Optional[Path] = None) -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", (home or Path.home()) / ".config"))
    return base / "autostart" / "mickey.desktop"


def status(home: Optional[Path] = None) -> bool:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, VALUE)
            return True
        except OSError:
            return False
    return _desktop_file(home).exists()


def enable(home: Optional[Path] = None) -> str:
    cmd = _quote(command())
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, cmd)
        return f"Mickey will start when you log in ({RUN_KEY}\\{VALUE})."
    if sys.platform == "darwin":
        raise RuntimeError("Start at login is not supported on macOS yet.")
    f = _desktop_file(home)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("[Desktop Entry]\nType=Application\nName=Mickey\nComment=An AI mouse for any app\n"
                 f"Exec={cmd}\nTerminal=false\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")
    return f"Mickey will start when you log in ({f})."


def disable(home: Optional[Path] = None) -> str:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, VALUE)
        except OSError:
            return "Mickey was not set to start at login."
        return "Mickey will no longer start when you log in."
    f = _desktop_file(home)
    if f.exists():
        f.unlink()
        return "Mickey will no longer start when you log in."
    return "Mickey was not set to start at login."
