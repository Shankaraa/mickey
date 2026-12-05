"""Benchmarks:

  grounding   : command → target accuracy of the local scorer on the fake apps, with optional OCR noise
  nextaction  : leave-one-episode-out next-action accuracy, memory kNN against the JEPA world model, plus latency.
                If the world model beats memory for an app, it's marked trusted in world/trust.json.
  e2e         : full agent runs on the scenarios. First run with the teacher, then with learned policies only
                (no LLM), reporting the success rate and the LLM calls saved.

Everything runs on the fake desktop, so results can be reproduced on any machine. Real-app fixtures can be added
under tests/fixtures later (adversarial review #37).
"""

from __future__ import annotations

import json
import statistics
import tempfile
import time
from pathlib import Path


from ..agent.audit import Audit
from ..agent.killswitch import KillSwitch
from ..agent.loop import Agent, Task
from ..agent.planner import Planner
from ..agent.safety import Gate
from ..core.llm import LLMClient
from ..core.scripted_llm import ScriptedLLM
from ..grounding import scorer
from ..memory.baseline import MemoryPolicy
from ..memory.store import Store
from ..perception.ids import literal_name
from ..perception.observer import Observer
from ..platform.fake import FakePlatform
from ..world import planner as wplanner
from .scenarios import scenarios

GROUNDING_CASES = [
    ("main", "click Invoices", "Invoices"), ("main", "open customers", "Customers"), ("main", "exit", "Exit"),
    ("invoices", "open the second invoice", "INV-1002"), ("invoices", "open the third invoice", "INV-1003"),
    ("invoices", "new invoice", "New Invoice"), ("invoices", "go back", "Back"),
    ("invoice_1001", "export pdf", "Export PDF"), ("invoice_1001", "delete", "Delete"),
    ("new_invoice", "click save", "Save"), ("new_invoice", "tick send by email", "Send by email"),
    ("new_invoice", "cancel", "Cancel"), ("exported", "ok", "OK"),
    ("delete_confirm", "no", "No"),
]


def bench_grounding(noise: float = 0.0) -> dict:
    p = FakePlatform()
    p.ocr_noise = noise
    o = Observer(p)
    correct = local = local_correct = 0
    rows = []
    for screen, q, expect in GROUNDING_CASES:
        p.state["acmeerp.exe"] = screen
        obs = o.observe(force=True)
        r = scorer.score(q, obs)
        best = r.best
        # ground truth by geometry: the widget the fake app actually drew (OCR noise may garble the read name)
        truth = p.widget_rect(expect)
        hit = bool(best and truth is not None and (best.rect.contains(*truth.center) or best.rect.intersect(truth).area >= 0.5 * best.rect.area)) or \
            bool(best and expect.lower() in best.name.lower())
        correct += hit
        if r.decision == "local":
            local += 1
            local_correct += hit
        rows.append({"query": q, "decision": r.decision, "picked": best.label() if best else None, "hit": hit})
    n = len(GROUNDING_CASES)
    return {"cases": n, "top1": round(correct / n, 3), "local_rate": round(local / n, 3),
            "local_precision": round(local_correct / local, 3) if local else None, "ocr_noise": noise, "rows": rows}


def _agent(p, store, llm, world=None):
    o = Observer(p)
    ks = KillSwitch(p)
    events = []
    ag = Agent(p, o, Planner(llm), store, Gate(), ks, Audit(Path(tempfile.mkdtemp()) / "audit"), world=world,
               emit=lambda k, d: events.append((k, d)))
    ag.motion_ms = lambda d: 0
    return ag, events


def _auto_answer(ag: Agent, events: list):
    """Approves previews and confirmations automatically (as a benchmark user would)."""
    import threading

    stop = threading.Event()

    def loop():
        seen = 0
        while not stop.is_set():
            while seen < len(events):
                k, _d = events[seen]
                seen += 1
                if k in ("plan", "confirm"):
                    ag.respond(True, _d.get("prompt"))
                elif k == "choices":
                    ag.respond(1, _d.get("prompt"))
                elif k == "state" and _d.get("state") == "asking":
                    ag.respond(None, _d.get("prompt"))   # a benchmark user never clarifies, so the run ends and counts as a miss
            time.sleep(0.01)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return stop


def teach(store: Store, reps: int = 2, verbose: bool = False) -> list[dict]:
    """Runs every scenario `reps` times with the scripted teacher LLM. Each run is marked successful when it succeeds."""
    out = []
    for rep in range(reps):
        for sc in scenarios():
            p = FakePlatform()
            p.focus_app = sc.app
            p.state[sc.app] = sc.start
            llm = ScriptedLLM(sc.rules)
            ag, ev = _agent(p, store, llm)
            ag.settle_s = 0.0               # the fake desktop reacts instantly; waiting only slows the teacher down
            stop = _auto_answer(ag, ev)
            task = sc.task if rep == 0 or not sc.variants else sc.variants[(rep - 1) % len(sc.variants)]
            r = ag.run(Task(task))
            stop.set()
            ok = sc.success(p)
            store.mark(r["episode"], ok)
            out.append({"scenario": sc.name, "rep": rep, "ok": ok, "steps": r["steps"], "llm_calls": llm.calls})
            if verbose:
                print(out[-1])
    return out


def bench_nextaction(store: Store, epochs: int = 200) -> dict:
    """Leave-one-episode-out: for each held-out successful episode, predict each step's action from the other episodes."""
    from ..core.types import Element, Observation, Rect, WindowInfo
    results = {}
    for app, _n in store.apps():
        eps = [e for e in store.episodes(app) if e["success"] == 1]
        if len(eps) < 3:
            continue
        mem = MemoryPolicy(store)
        wp = wplanner.WorldPlanner(store, shadow=False)
        stats = {"memory": [0, 0, []], "world": [0, 0, []], "steps": 0}
        for ep in eps:
            model = wplanner.train_app(store, app, epochs=epochs, exclude_episode=ep["id"], save=False)
            for t in store.episode(ep["id"]):
                els = [Element.from_dict(d) for d in t.elements]
                win_rect = None
                if els:
                    l = min(e.rect.left for e in els) - 10
                    tp = min(e.rect.top for e in els) - 40
                    win_rect = Rect(l, tp, l + 800, tp + 600)
                obs = Observation(window=WindowInfo(app, t.title, app, win_rect or Rect(0, 0, 800, 600)),
                                  elements=els, cursor=(0, 0))
                truth = _truth_key(t.action, t.locator)
                stats["steps"] += 1
                for name, fn in (("memory", lambda: mem.propose(ep["task"], obs, exclude_episode=ep["id"], state=t.state)),
                                 ("world", lambda: wp.propose(ep["task"], obs, exclude_episode=ep["id"], model=model,
                                                              state=t.state) if model else None)):
                    t0 = time.perf_counter()
                    prop = fn()
                    stats[name][2].append((time.perf_counter() - t0) * 1000)
                    if prop is None:
                        continue
                    stats[name][1] += 1
                    el = obs.by_id(prop.action.target) if prop.action.target else None
                    guess = f"{prop.action.type}|{literal_name(el.name) if el else ''}|{prop.action.text if prop.action.type in ('key', 'type') else ''}"
                    stats[name][0] += int(guess == truth)
        n = max(1, stats["steps"])
        res = {"steps": stats["steps"], "episodes": len(eps)}
        for name in ("memory", "world"):
            c, cov, lat = stats[name]
            res[name] = {"accuracy": round(c / n, 3), "coverage": round(cov / n, 3),
                         "precision": round(c / cov, 3) if cov else None,
                         "median_ms": round(statistics.median(lat), 2) if lat else None}
        from ..decide.calibrate import calibrate
        from ..decide.head import loeo_pairs
        t0 = time.perf_counter()
        pairs, hst = loeo_pairs(store, app)
        cal = calibrate(pairs, 0.85, how="bench LOEO", total=hst["steps"])
        res["decide"] = {**hst, "ece_raw": cal.ece_raw, "ece": cal.ece, "coverage_at_thr": round(cal.coverage, 3),
                         "precision_at_thr": cal.precision, "trusted": cal.trusted,
                         "train_s": round(time.perf_counter() - t0, 2)}
        res["world_trusted"] = bool(res["world"]["precision"] is not None and res["memory"]["precision"] is not None
                                    and res["world"]["accuracy"] >= res["memory"]["accuracy"]
                                    and res["world"]["precision"] >= res["memory"]["precision"])
        results[app] = res
    return results


def _truth_key(action: dict, locator) -> str:
    loc = locator or {}
    name = loc.get("literal") or literal_name(loc.get("name", ""))
    t = action.get("type")
    return f"{t}|{name}|{action.get('text', '') if t in ('key', 'type') else ''}"


def bench_e2e(store: Store) -> dict:
    """After teaching, runs every scenario again with NO LLM, using learned policies only (memory and world)."""
    out = []
    wp = wplanner.WorldPlanner(store, shadow=False)
    for app, _ in store.apps():
        m = wplanner.train_app(store, app, epochs=200, save=False)
        wp.grant(app, m, save=False)        # trust bound to this exact model (a retrain would lose it)
    for sc in scenarios():
        p = FakePlatform()
        p.focus_app = sc.app
        p.state[sc.app] = sc.start
        ag, ev = _agent(p, store, LLMClient("", "", ""), world=wp)
        ag.planner = Planner(LLMClient("", "", ""))
        stop = _auto_answer(ag, ev)
        t0 = time.perf_counter()
        r = ag.run(Task(sc.task, auto_approve=True))
        stop.set()
        sources = [d.get("source") for k, d in ev if k == "step"]
        out.append({"scenario": sc.name, "ok": sc.success(p), "steps": r["steps"], "sources": sources,
                    "ms": round((time.perf_counter() - t0) * 1000)})
    ok = sum(o["ok"] for o in out)
    return {"success_rate": round(ok / len(out), 3), "runs": out}


def bench_e2e_decide(store: Store) -> dict:
    """After teaching: runs every scenario with NO LLM and no world model, with memory allowed only to say "done".
    So every click has to come from the fast typed decision layer, which acts only where held-out calibration
    trusts it."""
    from ..decide.calibrate import CalibrationStore
    from ..decide.head import HeadDecider, train_and_calibrate
    from ..decide.layer import DecideLayer
    from ..decide.calibrate import OutcomeLog
    td = Path(tempfile.mkdtemp())
    cal = CalibrationStore(td / "calibration.json")
    head = HeadDecider()
    trusted = {}
    for app, _ in store.apps():
        out = train_and_calibrate(store, app, cal_store=cal, save=False)   # never touches the user's data
        if out is not None:
            trusted[app] = out[0].trusted
            head.set_head(app, out[2])
    out = []
    for sc in scenarios():
        p = FakePlatform()
        p.focus_app = sc.app
        p.state[sc.app] = sc.start
        ag, ev = _agent(p, store, LLMClient("", "", ""))
        ag.decider = DecideLayer([head], 0.85, cal, OutcomeLog(td / "outcomes.jsonl"), store)
        real = ag.memory.propose
        ag.memory.propose = lambda *a, **k: (lambda r: r if r is not None and r.action.type == "done" else None)(real(*a, **k))
        stop = _auto_answer(ag, ev)
        t0 = time.perf_counter()
        r = ag.run(Task(sc.task, auto_approve=True))
        stop.set()
        steps = [d for k, d in ev if k == "step"]
        out.append({"scenario": sc.name, "ok": sc.success(p), "steps": r["steps"],
                    "sources": [d.get("source") for d in steps],
                    "step_ms": [d.get("ms") for d in steps], "ms": round((time.perf_counter() - t0) * 1000)})
    ok = sum(o["ok"] for o in out)
    return {"success_rate": round(ok / len(out), 3), "trusted": trusted, "runs": out}


def main(which: str = "all", reps: int = 3, out_path: str | None = None) -> dict:
    report: dict = {}
    if which in ("all", "grounding"):
        report["grounding"] = bench_grounding(0.0)
        report["grounding_noisy"] = bench_grounding(0.15)
    if which in ("all", "nextaction", "e2e"):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "bench.sqlite3")
            report["teach"] = teach(store, reps)
            if which in ("all", "nextaction"):
                na = bench_nextaction(store)
                report["nextaction"] = na
                trust = wplanner.load_trust()
                for app, r in na.items():
                    trust.setdefault(app, {})["bench"] = {k: r[k] for k in ("memory", "world")}
            if which in ("all", "e2e"):
                report["e2e_no_llm"] = bench_e2e(store)
                report["e2e_decide"] = bench_e2e_decide(store)
            store.close()
    if out_path:
        Path(out_path).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report
