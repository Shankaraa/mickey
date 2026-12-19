"""Record real-app timings: the same task on the careful path and on the fast paths, on YOUR machine.

    mickey bench record --task "open save as" --app notepad --reset "press escape" --runs 8 --learn 5 --out notepad.json

It drives the real mouse and keyboard, so it asks first (`--yes` skips the question). Put the app in its starting state,
leave it in front, and don't touch the mouse until it's done. For a real run it uses the model you have configured, so
the careful path includes real model time: that is the point.

Steps: (1) `runs` timed runs with every fast path off; (2) `learn` untimed runs so habits and reflexes can form;
(3) `runs` timed runs with the fast paths on. Between runs the optional `--reset` task puts the app back (not timed).
The result is written to a JSON file; copy it into mickey/bench/real/ and `mickey bench speedups` lists it, kept apart
from the simulated numbers. It stores the task text you typed, the app's name, timings, and the OS and CPU count. It does
not store screen contents, typed text, window titles or the computer's name.
"""

from __future__ import annotations

import datetime
import json
import os
import platform as _platform
import statistics
import time
from pathlib import Path
from typing import Callable, Optional

from ..agent.loop import Task

FAST_FLAGS = ("instant_enabled", "reflex_enabled", "habit_enabled")


def _timed(agent, task: str, runs: int, reset: Optional[Callable[[], None]]):
    ms, oks, reads = [], [], []
    count = {"n": 0}
    real = agent.observer.observe

    def counting(*a, **k):
        count["n"] += 1
        return real(*a, **k)
    agent.observer.observe = counting
    try:
        for _ in range(runs):
            if reset:
                reset()
            count["n"] = 0
            t0 = time.perf_counter()
            r = agent.run(Task(task, auto_approve=True))
            ms.append(round((time.perf_counter() - t0) * 1000, 1))
            oks.append(bool(r.get("ok")))
            reads.append(count["n"])
    finally:
        agent.observer.observe = real
    return ms, oks, reads


def record(agent, task: str, app: str, runs: int = 8, learn: int = 5, reset: Optional[Callable[[], None]] = None,
           note: str = "") -> list[dict]:
    """Returns two entries (careful, fast). `agent` is a built Agent on the platform being measured."""
    saved = {f: getattr(agent, f, False) for f in FAST_FLAGS}
    out = []
    try:
        for f in FAST_FLAGS:
            setattr(agent, f, False)
        c_ms, c_ok, c_rd = _timed(agent, task, runs, reset)
        _timed(agent, task, learn, reset)                   # untimed: lets habits and reflexes form
        for f in FAST_FLAGS:
            setattr(agent, f, True)
        f_ms, f_ok, f_rd = _timed(agent, task, runs, reset)
    finally:
        for f, v in saved.items():
            setattr(agent, f, v)
    base = {"app": app, "task": task, "date": datetime.date.today().isoformat(), "note": note[:200],
            "machine": f"{_platform.system()} {_platform.release()}, {os.cpu_count()} cores"}
    for path, ms, oks, reads in (("careful", c_ms, c_ok, c_rd), ("fast", f_ms, f_ok, f_rd)):
        out.append({**base, "path": path, "ms": ms, "ok_runs": sum(oks), "runs": len(oks),
                    "screen_reads_median": statistics.median(reads) if reads else None})
    return out


def save(entries: list[dict], out: str) -> Path:
    p = Path(out)
    p.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    return p
