"""Adaptive settle (phase L5): wait for the app's reaction instead of for a fixed time.

After an action mickey used to sleep 250 ms and then look. That is too long when the app answers in 20 ms, and too
short when it takes 400 ms (mickey would read half-drawn pixels and report a false failure). This watches the window
instead:

  1. poll the window's pixels (a cheap capture)
  2. once they differ from "before", the app has reacted; keep polling until two frames in a row are identical
     (the redraw is finished), then stop
  3. if nothing changes within `quiet_s`, stop anyway: the action may legitimately have had no visible effect, and
     the verifier reports that. This costs the same as the old fixed wait.
  4. never wait longer than `max_s` (a spinner or an animation never settles)

The last frame is handed to the observer so the window isn't captured twice. The kill switch guard runs on every poll.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from ..perception import live


@dataclass
class Settled:
    shot: object                # the last frame captured (or None when nothing could be captured)
    changed: bool               # the window differed from "before" at some point
    stable: bool                # it then held still for `stable` frames (False: gave up on quiet_s or max_s)
    waited_ms: float
    frames: int
    reason: str                 # why it stopped


def wait_settled(grab: Callable[[], object], before, *, quiet_s: float = 0.25, max_s: float = 2.0, stable: int = 2,
                 interval_s: float = 0.008, min_still_s: float = 0.0, guard: Optional[Callable[[], None]] = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> Settled:
    t0 = clock()
    last = None
    changed = False
    same_run = 0
    frames = 0
    still_since: Optional[float] = None     # when the current run of identical frames began
    while True:
        if guard is not None:
            guard()
        try:
            cur = grab()
        except Exception:  # noqa: BLE001 -- a failed capture ends the wait; the observer will try again itself
            return Settled(last, changed, False, (clock() - t0) * 1000, frames, "capture failed")
        frames += 1
        if cur is None:
            return Settled(None, False, False, (clock() - t0) * 1000, frames, "no screenshot")
        if not changed:
            if before is None or not live.same(before, cur):
                changed = True
                same_run = 0
        else:
            same_run = same_run + 1 if (last is not None and live.same(last, cur)) else 0
        last = cur
        now = clock() - t0
        if changed and same_run == 0:
            still_since = now
        if changed and same_run >= stable - 1 and (now - (still_since or 0.0)) >= min_still_s:
            return Settled(cur, True, True, now * 1000, frames, "settled")
        if not changed and now >= quiet_s:
            return Settled(cur, False, False, now * 1000, frames, "no change")
        if now >= max_s:
            return Settled(cur, changed, False, now * 1000, frames, "still changing")
        sleep(interval_s)
