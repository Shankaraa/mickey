"""The kill switch: the user takes control back the moment they touch the mouse or keyboard.

Signals, strongest first (adversarial review #2, #3, #4, #32):
1. A platform input monitor that reports *physical* events. Windows low-level hooks see the injected flag clear;
   Linux evdev reads the physical devices, where mickey's own uinput/portal events never show up. Any physical
   event while armed stops the agent. Esc is recognised there, only while armed, so it isn't taken from apps.
2. Cursor drift: the real cursor is more than N px from where mickey last put it. This is the fallback when there's
   no monitor. A grace period after each synthetic move absorbs pointer acceleration, and it's ignored on Wayland,
   where the cursor position can't be read.
3. A UI stop button or `mickey stop`.

`guard()` is called between every low-level input step. It raises `Stopped` if a signal fired.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from ..core.log import get_logger

log = get_logger("killswitch")


class Stopped(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class KillSwitch:
    def __init__(self, platform, drift_px: int = 12):
        self.p = platform
        self.drift_px = drift_px
        self._armed = False
        self._tripped: Optional[str] = None
        self._lock = threading.Lock()
        self._monitor_ok = False
        self.mouse_locked = False    # while the platform blocks physical mouse input, mouse events can't stop a run
        self._listeners: list[Callable[[str], None]] = []
        native = getattr(platform, "native", platform)   # a wrapping backend (NOCA) reads the cursor natively
        self.cursor_reliable = platform.capabilities().cursor_shape or native.name in ("windows", "x11", "fake")

    def on_trip(self, fn: Callable[[str], None]) -> None:
        self._listeners.append(fn)

    def start(self) -> bool:
        try:
            self._monitor_ok = bool(self.p.start_input_monitor(self._on_input))
        except Exception as e:  # noqa: BLE001
            log.warning("input monitor unavailable: %s", e)
            self._monitor_ok = False
        return self._monitor_ok

    @property
    def has_physical_monitor(self) -> bool:
        return self._monitor_ok

    def _on_input(self, ev: dict) -> None:
        if not self._armed or ev.get("synthetic"):
            return
        kind = ev.get("kind")
        if kind == "key" and str(ev.get("key", "")).lower() in ("esc", "escape"):
            self.trip("You pressed Esc.")
        elif self.mouse_locked and kind in ("move", "click", "scroll"):
            return                       # blocked by the lock; any key is the way out
        elif kind in ("click", "key", "scroll"):
            self.trip("You took control.")
        elif kind == "move" and ev.get("distance", 99) >= 3:
            self.trip("You moved the mouse.")

    def arm(self) -> None:
        """Starts watching again. It never clears a stop: a Stop that lands between an answer and re-arming must
        still cancel the task. Only `reset()` (start of a new task, or the user clearing it) does that."""
        with self._lock:
            self._armed = True
        # Forget where we last put the cursor: the user may have used the mouse while we were disarmed (answering a
        # question), and that must not count as "you moved the mouse" on the next step.
        forget = getattr(self.p, "forget_synthetic_pos", None)
        if callable(forget):
            forget()

    @property
    def can_stop_raw_input(self) -> bool:
        """True when a person can interrupt coordinate/key input: a physical input monitor, or a readable cursor."""
        return self._monitor_ok or self.cursor_reliable

    def reset(self) -> None:
        """Clears a previous trip. Called at the start of each task."""
        with self._lock:
            self._tripped = None

    def disarm(self) -> None:
        with self._lock:
            self._armed = False

    @property
    def armed(self) -> bool:
        return self._armed

    def trip(self, reason: str) -> None:
        with self._lock:
            if self._tripped:
                return
            self._tripped = reason
        log.info("kill switch: %s", reason)
        for fn in self._listeners:
            try:
                fn(reason)
            except Exception as e:  # noqa: BLE001
                log.warning("kill listener failed: %s", e)

    @property
    def tripped(self) -> Optional[str]:
        return self._tripped

    def guard(self) -> None:
        if self._tripped:
            raise Stopped(self._tripped)
        if not self._armed or self._monitor_ok or not self.cursor_reliable or self.mouse_locked:
            return
        last = self.p.last_synthetic_pos
        if last is None:
            return
        if time.monotonic() - getattr(self.p, "last_synthetic_ts", 0.0) < 0.04:
            return
        x, y = self.p.cursor_pos()
        if abs(x - last[0]) > self.drift_px or abs(y - last[1]) > self.drift_px:
            self.trip("You moved the mouse.")
            raise Stopped(self._tripped or "stopped")
