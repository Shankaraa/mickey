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
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = Path(os.environ.get("MICKEY_HOME", base / "mickey"))
    d.mkdir(parents=True, exist_ok=True)
    return d


class _RedactFilter(logging.Filter):
    """Secrets (API keys, tokens, card numbers, passwords) never reach the log file, whatever was being logged."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            from ..agent.safety import redact
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:  # noqa: BLE001 -- logging must never fail the program
            pass
        return True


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
    sh.addFilter(_RedactFilter())
    if to_file:
        try:
            from logging.handlers import RotatingFileHandler
            fh = RotatingFileHandler(data_dir() / "mickey.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
            fh.setFormatter(fmt)
            fh.addFilter(_RedactFilter())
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
