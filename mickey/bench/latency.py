"""Latency benchmark (phase L0): where does the time go in one agent step, and what does mickey itself add?

Total time per action = the app's own reaction time + mickey's overhead. Only the overhead is ours to shrink, so this
reports both separately:

  stages     per-step timings from full agent runs on the fake desktop, in two configurations:
             "shipped"  = the settings a user gets today (cursor animation, 250 ms settle)
             "lean"     = no animation, no settle (what the hot path will look like)
  micro      each hot-path component timed alone, many iterations, with median / p95 / worst
  budget     the hot-path components checked against a budget (default 1 ms)

The fake desktop reacts instantly, so "app time" here is ~0 and these numbers are mickey's own cost. On a real
desktop the accessibility read and the screenshot cost real time; that has to be measured there (phase R1).
"""

from __future__ import annotations

import statistics
import tempfile
import time
from pathlib import Path

from ..agent.audit import Audit
from ..agent.killswitch import KillSwitch
from ..agent.loop import Agent, Task
from ..agent.planner import Planner
from ..agent.safety import Gate, GateContext
from ..core.llm import LLMClient
from ..core.types import Action
from ..grounding import scorer
from ..memory.store import Store
from ..perception.observer import Observer
from ..platform.fake import FakePlatform
from ..world.features import state_vector
from .run import _auto_answer, teach

HOT_BUDGET_MS = 1.0


def _pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))]


def summarize(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "median": round(statistics.median(xs), 4), "p95": round(_pct(xs, 0.95), 4),
            "max": round(max(xs), 4)}


def timeit(fn, n: int = 300, warm: int = 20) -> dict:
    for _ in range(warm):
        fn()
    xs = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        xs.append((time.perf_counter() - t0) * 1000)
    return summarize(xs)


def _agent(p, store, lean, adaptive: bool = False):
    """lean: False = shipped; True = lean with the fixed zero settle; "adaptive" or adaptive=True = lean + watch the window."""
    events: list = []
    o = Observer(p)
    ag = Agent(p, o, Planner(LLMClient("", "", "")), store, Gate(), KillSwitch(p),
               Audit(Path(tempfile.mkdtemp()) / "audit"), emit=lambda k, d: events.append((k, d)))
    if lean == "adaptive" or adaptive:
        from ..core.config import SpeedConfig
        ag.apply_speed(SpeedConfig(lean=True, adaptive=True))
    else:
        ag.set_lean(bool(lean))
    return ag, events


def bench_stages(store: Store, lean, rounds: int = 3) -> dict:
    """Runs single-step commands ("click Invoices") end to end; collects per-stage timings."""
    p = FakePlatform()
    p.focus_app = "acmeerp.exe"
    rows = []
    for task in ("click Invoices", "click Customers", "click Invoices", "click Customers") * rounds:
        p.state["acmeerp.exe"] = "main"
        ag, ev = _agent(p, store, lean)
        stop = _auto_answer(ag, ev)
        t0 = time.perf_counter()
        ag.run(Task(task, auto_approve=True))
        wall = (time.perf_counter() - t0) * 1000
        stop.set()
        for s in ag.step_log:
            rows.append({**s, "wall_run_ms": wall})
    stages: dict[str, list[float]] = {}
    for r in rows:
        for k, v in r["ms"].items():
            stages.setdefault(k, []).append(v)
    name = "adaptive" if lean == "adaptive" else ("lean" if lean else "shipped")
    return {"config": name, "steps": len(rows),
            "stages": {k: summarize(v) for k, v in sorted(stages.items())},
            "step_total": summarize([sum(r["ms"].values()) for r in rows]),
            "run_wall": summarize([r["wall_run_ms"] for r in rows])}


def bench_micro(store: Store) -> dict:
    p = FakePlatform()
    p.hover_s = p.press_s = p.multi_s = 0.0
    p.focus_app = "acmeerp.exe"
    p.state["acmeerp.exe"] = "main"
    o = Observer(p)
    obs = o.observe(force=True)
    inv = next(e for e in obs.elements if "invoices" in e.name.lower())
    act = Action(type="click", target=inv.id)
    gate = Gate()
    ctx = GateContext(task="click Invoices", user_text="click Invoices", app_known=True)
    out = {}
    out["state_vector"] = timeit(lambda: state_vector(obs))
    out["gate.check"] = timeit(lambda: gate.check(act, obs, ctx))
    out["scorer.score"] = timeit(lambda: scorer.score("click Invoices", obs, {}))
    out["observe(cached)"] = timeit(lambda: o.observe(), n=100, warm=5)
    out["observe(force)"] = timeit(lambda: o.observe(force=True), n=100, warm=5)
    out["platform.click(fake)"] = timeit(lambda: p.click(*inv.center, duration_ms=0), n=300)
    return out


def bench_cold_warm(reps: int = 2) -> dict:
    """The first task after start versus the same task once the agent is warmed: ms for the whole first task."""
    from ..agent.warm import warm
    out = {}
    with tempfile.TemporaryDirectory() as td:
        store = Store(Path(td) / "w.sqlite3")
        teach(store, reps)
        store.flush()
        for label in ("cold", "warm"):
            p = FakePlatform()
            p.focus_app = "acmeerp.exe"
            p.state["acmeerp.exe"] = "main"
            ag, _ = _agent(p, store, True)            # a fresh agent each time: nothing is loaded yet
            ag.settle_s = 0.0
            if label == "warm":
                out["warm_up_ms"] = warm(ag, ["acmeerp.exe"])["total_ms"]
            t0 = time.perf_counter()
            ag.run(Task("click Invoices", auto_approve=True))
            out[label + "_first_task_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        store.close()
    return out


def check_budget(micro: dict, budget_ms: float = HOT_BUDGET_MS) -> dict:
    """The hot path is: decide + gate + input. (Observation is separate: it's the thing the L2 work removes.)"""
    parts = ["gate.check", "platform.click(fake)", "scorer.score"]
    total = sum(micro[k]["median"] for k in parts if k in micro)
    return {"budget_ms": budget_ms, "components": parts, "median_total_ms": round(total, 4), "ok": total <= budget_ms}


def run(reps: int = 2) -> dict:
    with tempfile.TemporaryDirectory() as td:
        store = Store(Path(td) / "lat.sqlite3")
        teach(store, reps)
        rep = {"stages_shipped": bench_stages(store, lean=False), "stages_lean": bench_stages(store, lean=True),
               "stages_adaptive": bench_stages(store, lean="adaptive"), "micro": bench_micro(store)}
        rep["budget"] = check_budget(rep["micro"])
        store.close()
    rep["cold_warm"] = bench_cold_warm(reps)
    return rep


def format_report(r: dict) -> str:
    lines = []
    for key in ("stages_shipped", "stages_lean", "stages_adaptive"):
        s = r[key]
        lines.append(f"\n{s['config']} configuration ({s['steps']} steps), ms per step: median / p95 / max")
        for name, v in s["stages"].items():
            lines.append(f"  {name:<10} {v['median']:>9.2f} {v['p95']:>9.2f} {v['max']:>9.2f}")
        t = s["step_total"]
        lines.append(f"  {'TOTAL':<10} {t['median']:>9.2f} {t['p95']:>9.2f} {t['max']:>9.2f}")
    lines.append("\nhot-path components alone, ms: median / p95 / max")
    for name, v in r["micro"].items():
        lines.append(f"  {name:<22} {v['median']:>8.3f} {v['p95']:>8.3f} {v['max']:>8.3f}")
    cw = r.get("cold_warm")
    if cw:
        lines.append(f"\nfirst task after start: cold {cw['cold_first_task_ms']} ms, after a {cw['warm_up_ms']} ms "
                     f"background warm-up {cw['warm_first_task_ms']} ms")
    b = r["budget"]
    lines.append(f"\nbudget {b['budget_ms']} ms for {' + '.join(b['components'])}: {b['median_total_ms']} ms → "
                 f"{'OK' if b['ok'] else 'OVER BUDGET'}")
    return "\n".join(lines)
