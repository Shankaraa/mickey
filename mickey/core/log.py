"""Logging and timing. Errors are always logged. Nothing is silently swallowed."""

from __future__ import annotations

import logging
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

_CONFIGURED = False


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = Path(os.environ.get("MICKEY_HOME", base / "mickey"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def setup_logging(level: str = "INFO", to_file: bool = True) -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    root = logging.getLogger("mickey")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S")
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    sh.setLevel(logging.WARNING)
    root.addHandler(sh)
    if to_file:
        try:
            fh = logging.FileHandler(data_dir() / "mickey.log", encoding="utf-8")
            fh.setFormatter(fmt)
            root.addHandler(fh)
        except OSError as e:
            root.warning("file logging disabled: %s", e)
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"mickey.{name}")


class Timings:
    """Collects how long each named stage took. Shown in the HUD, logged, and used by bench."""

    def __init__(self) -> None:
        self.ms: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.ms[name] = round(self.ms.get(name, 0.0) + (time.perf_counter() - t0) * 1000, 2)

    def total(self) -> float:
        return round(sum(self.ms.values()), 2)
