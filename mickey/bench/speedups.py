"""Speed-ups benchmark: how much faster is each fast path than the careful path, on the SIMULATED desktop?

    mickey bench speedups [--reps N] [--out file.json]

Each case runs the same task two ways on the fake desktop: the careful path (read the screen, ask the scripted model,
gate, act, verify) and the fast path once it has learned (muscle memory / habit / instant). It reports the median wall
time, the number of full screen reads, and the number of model calls.

What this is and isn't:
  * SIMULATED. The fake desktop answers instantly and the scripted model costs nothing, so the numbers are Mickey's
    own overhead plus the saved screen reads and model calls, NOT what a real app or a real model would take. A real
    screen read is ~0.6 s and a real model call is seconds; those are counted, not timed, here.
  * REAL, labelled: measurements taken on real apps are kept apart, in bench/real/*.json (see `load_real`). Nothing in
    this file produces them, and nothing here may be quoted as one.
"""

from __future__ import annotations

import json
import os
import statistics
import tempfile
import time
from pathlib import Path

from ..agent.loop import Task
from ..core.config import SpeedConfig
from ..core.scripted_llm import ScriptedLLM
from ..memory.store import Store
from ..platform.fake import FakePlatform
from . import run as R

APP = "notes"
CHAIN = [(r"open save as", r"^Notes - untitled$", {"type": "click", "name": r"Save As\.\.\.", "reason": "Choose Save As"}),
         (r"open save as", r"^Notes - untitled$", {"type": "click", "name": r"File", "reason": "Open File menu"}),
         (r"open save as", r"^Save As$", {"type": "done", "text": "Opened."})]
KEY = [(r"save as", r"^Notes - untitled$", {"type": "key", "text": "ctrl+s", "reason": "Save As shortcut"}),
       (r"save as", r"^Save As$", {"type": "done", "text": "Opened."})]
REAL_DIR = Path(__file__).with_name("real")


class _Rig:
    def __init__(self, td, rules, task, learn_runs=4):
        self.task = task
        self.store = Store(Path(td) / "s.sqlite3")
        self.p = FakePlatform()
        self.llm = ScriptedLLM(rules)
        self.ag, self.ev = R._agent(self.p, self.store, self.llm)
        self.ag.apply_speed(SpeedConfig(lean=True, adaptive=True))
        self.stop = R._auto_answer(self.ag, self.ev)
        self.reads = 0
        real = self.ag.observer.observe

        def counting(*a, **k):
            self.reads += 1
            return real(*a, **k)
        self.ag.observer.observe = counting
        for _ in range(learn_runs):
            self.once()

    def once(self, text=None):
        self.p.focus_app = APP
        self.p.state[APP] = "doc"
        self.reads, calls = 0, self.llm.calls
        t0 = time.perf_counter()
        r = self.ag.run(Task(text or self.task))
        return (time.perf_counter() - t0) * 1000, self.reads, self.llm.calls - calls, r

    def close(self):
        self.stop.set()
        self.store.close()


def _measure(rig, reps, text=None):
    ms, reads, calls, ok = [], [], [], True
    for _ in range(reps):
        t, rd, c, r = rig.once(text)
        ms.append(t), reads.append(rd), calls.append(c)
        ok = ok and bool(r.get("ok"))
    return {"ms": round(statistics.median(ms), 1), "reads": statistics.median(reads), "model_calls": statistics.median(calls),
            "ok": ok}


def _case(name, rules, task, flag, reps):
    with tempfile.TemporaryDirectory() as td:
        rig = _Rig(td, rules, task)
        try:
            for f in ("habit_enabled", "reflex_enabled", "instant_enabled"):
                setattr(rig.ag, f, False)
            careful = _measure(rig, reps)
            setattr(rig.ag, flag, True)
            fast = _measure(rig, reps)
            return {"case": name, "careful": careful, "fast": fast,
                    "speedup": round(careful["ms"] / fast["ms"], 1) if fast["ms"] else None}
        finally:
            rig.close()


def load_real() -> list[dict]:
    """Real-app measurements people have recorded, as JSON files in bench/real/ (never created by this code):
    {"machine": "...", "app": "...", "task": "...", "path": "careful|fast", "ms": [..]}"""
    out = []
    for f in sorted(REAL_DIR.glob("*.json")) if REAL_DIR.is_dir() else []:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            out += d if isinstance(d, list) else [d]
        except (OSError, ValueError):
            continue
    return out


def run(reps: int = 15) -> dict:
    os.environ.setdefault("MICKEY_PLATFORM", "fake")
    cases = [_case("chain: two clicks as one move", CHAIN, "open save as", "habit_enabled", reps),
             _case("shortcut: one learned key press", KEY, "save as", "habit_enabled", reps)]
    return {"kind": "simulated", "note": "Fake desktop and scripted model: Mickey's own cost only. Not real-app timings.",
            "reps": reps, "cases": cases, "real": load_real()}


def format_report(r: dict) -> str:
    lines = ["SIMULATED (fake desktop, scripted model; not real-app timings)", ""]
    lines.append(f"{'case':<36}{'careful ms':>11}{'fast ms':>9}{'x':>6}   reads  model calls")
    for c in r["cases"]:
        cf, ft = c["careful"], c["fast"]
        lines.append(f"{c['case']:<36}{cf['ms']:>11}{ft['ms']:>9}{c['speedup']:>6}   "
                     f"{cf['reads']:g}->{ft['reads']:g}   {cf['model_calls']:g}->{ft['model_calls']:g}"
                     + ("" if cf["ok"] and ft["ok"] else "   (a run failed!)"))
    lines += ["", "REAL APPS (recorded by people, bench/real/*.json)"]
    if not r["real"]:
        lines.append("  none recorded yet: nothing here may be quoted as a real-app speed-up.")
    for x in r["real"]:
        ms = x.get("ms") or [0]
        lines.append(f"  {x.get('machine', '?')} / {x.get('app', '?')} / {x.get('task', '?')} / {x.get('path', '?')}: "
                     f"median {statistics.median(ms):g} ms over {len(ms)} runs")
    return "\n".join(lines)
