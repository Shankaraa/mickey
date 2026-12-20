"""Linux (X11) mouse lock: while Mickey draws, your own mouse and touchpad are switched off so a bump can't ruin it.

How it works: `xinput disable <id>` on every physical *slave pointer*. It never touches the virtual XTEST pointer
(that is how Mickey itself clicks) or any keyboard, so any key press still reaches Mickey and is the way out.

Safety, because a disabled mouse that stays disabled would be a nasty bug:
  * every id we disable is written to a small state file first, so a crash can be repaired on the next start
    (`recover()`), or by hand with `mickey release` or `xinput enable <id>`;
  * a watchdog timer re-enables everything after `max_s`, and `atexit` does it on a normal exit;
  * if disabling any device fails, the ones already disabled are put back and the lock reports False.

Wayland has no equivalent, so there the lock honestly reports False and Mickey's normal kill-switch rules apply.
"""
from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from ..core.log import data_dir, get_logger

log = get_logger("platform.xinput_lock")

# "⎜   ↳ Logitech USB Optical Mouse        id=10  [slave  pointer  (2)]"
_SLAVE_POINTER = re.compile(r"^[^\w]*(?P<name>.+?)\s+id=(?P<id>\d+)\s+\[slave\s+pointer", re.I)
_SLAVE_KEYBOARD = re.compile(r"id=(?P<id>\d+)\s+\[slave\s+keyboard", re.I)
# A combo receiver lists its mouse collection as its own slave pointer ("... Keyboard Mouse"), and that is a real
# mouse, so it gets locked too. The one device that must never be touched is an id that is also listed as a slave
# keyboard: the keyboard is the only way out of a lock (issue #8).
_NEVER = ("xtest", "virtual core", "power button", "sleep button", "video bus", "lid switch")


def parse_pointers(listing: str) -> list[tuple[int, str]]:
    """Physical slave pointers from `xinput list --short` output, as [(id, name)]."""
    keyboards = {int(m.group("id")) for m in _SLAVE_KEYBOARD.finditer(listing)}
    out = []
    for line in listing.splitlines():
        m = _SLAVE_POINTER.match(line.strip())
        if not m:
            continue
        name, dev_id = m.group("name").strip(), int(m.group("id"))
        if dev_id in keyboards or any(bad in name.lower() for bad in _NEVER):
            continue
        out.append((dev_id, name))
    return out


def _default_run(args: list[str]) -> tuple[int, str]:
    r = subprocess.run(args, capture_output=True, text=True, timeout=4)
    return r.returncode, r.stdout


class XInputLock:
    def __init__(self, run: Optional[Callable[[list[str]], tuple[int, str]]] = None,
                 which: Callable[[str], Optional[str]] = shutil.which, state_file: Optional[Path] = None):
        self._run = run or _default_run
        self._which = which
        self._state_file = state_file
        self._lock = threading.Lock()
        self._ids: list[int] = []
        self._until = 0.0
        self._timer: Optional[threading.Timer] = None
        self._atexit = False

    # ------------------------------------------------------------------------------------------------ state file
    def _state_path(self) -> Path:
        return self._state_file or (data_dir() / "input_lock.json")

    def _save(self, ids: list[int]) -> None:
        try:
            if ids:
                self._state_path().write_text(json.dumps({"ids": ids, "pid": os.getpid(), "at": time.time()}),
                                              encoding="utf-8")
            else:
                self._state_path().unlink(missing_ok=True)
        except OSError as e:
            log.warning("could not update the mouse-lock state file: %s", e)

    # ------------------------------------------------------------------------------------------------ the lock
    def available(self) -> bool:
        return bool(self._which("xinput"))

    def pointers(self) -> list[tuple[int, str]]:
        try:
            rc, out = self._run(["xinput", "list", "--short"])
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("xinput list failed: %s", e)
            return []
        return parse_pointers(out) if rc == 0 else []

    @property
    def locked(self) -> bool:
        return bool(self._ids) and time.monotonic() < self._until

    def lock(self, max_s: float = 1800.0) -> bool:
        """Disables the physical pointers. True only if at least one was disabled and none failed."""
        with self._lock:
            seconds = max(5.0, float(max_s))
            if self._ids:                       # already locked: just extend the deadline
                self._until = time.monotonic() + seconds
                self._arm(seconds)
                return True
            if not self.available():
                return False
            devices = self.pointers()
            if not devices:
                return False
            done: list[int] = []
            self._save([i for i, _ in devices])            # write the state BEFORE touching anything
            for dev_id, name in devices:
                try:
                    rc, _ = self._run(["xinput", "disable", str(dev_id)])
                except (OSError, subprocess.SubprocessError):
                    rc = 1
                if rc != 0:
                    log.warning("could not disable %s (id %s); putting the others back", name, dev_id)
                    for d in done:
                        self._enable(d)
                    self._save([])
                    return False
                done.append(dev_id)
            self._ids = done
            self._until = time.monotonic() + seconds
            self._arm(seconds)
            if not self._atexit:
                atexit.register(self.unlock)
                self._atexit = True
            return True

    def unlock(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            for dev_id in self._ids:
                self._enable(dev_id)
            self._ids = []
            self._until = 0.0
            self._save([])

    def recover(self) -> int:
        """Re-enables devices a crashed run left disabled. Returns how many were re-enabled."""
        p = self._state_path()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        n = 0
        if self.available():
            for dev_id in data.get("ids", []):
                if isinstance(dev_id, int) and self._enable(dev_id):
                    n += 1
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
        if n:
            log.warning("re-enabled %d pointer device(s) left disabled by an earlier run", n)
        return n

    # ------------------------------------------------------------------------------------------------ internals
    def _enable(self, dev_id: int) -> bool:
        try:
            rc, _ = self._run(["xinput", "enable", str(dev_id)])
            return rc == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _arm(self, seconds: float) -> None:
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(seconds, self.unlock)
        self._timer.daemon = True
        self._timer.start()
