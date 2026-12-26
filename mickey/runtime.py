"""One place that builds the agent and decides how a request is handled, shared by the app and the CLI.

Before this, `mickey` (app.py) and `mickey do` (cli.py) each wired the observer, planner, store, kill switch, gate,
world planner and decision layer themselves, and only the app applied the guide-only / blocked app lists. Now both
call `build_agent` and `request_mode`, so a safety rule added here holds for every entry point.
"""

from __future__ import annotations

import re
from typing import Callable, Optional

GUIDE_RE = re.compile(r"^\s*(where('s| is)?|how do i|how to|show me|which|find)\b", re.I)

BLOCKED_TEXT = "I don't work in this app. It's on the blocked list (Settings → Safety)."


def build_agent(cfg, platform, emit: Optional[Callable[[str, dict], None]] = None, llm=None, *, store=None,
                world_shadow: bool = False, observer=None):
    """Builds a ready Agent (kill switch started, speed profile applied). Its parts are reachable as attributes:
    agent.observer, agent.store, agent.kill, agent.audit, agent.gate, agent.planner, agent.world, agent.decider."""
    from .agent.audit import Audit
    from .agent.killswitch import KillSwitch
    from .agent.loop import Agent
    from .agent.planner import Planner
    from .agent.safety import Gate
    from .core.llm import build_clients
    from .decide import build_layer
    from .memory.store import Store
    from .perception.observer import Observer
    from .world.planner import WorldPlanner

    main, fast, vision = build_clients(cfg)
    planner = Planner(llm or main, vision, fast, tool_calling=cfg.llm.tool_calling)
    store = store if store is not None else Store()
    observer = observer if observer is not None else Observer(platform, cfg.perception)
    kill = KillSwitch(platform, cfg.safety.kill_on_mouse_move_px)
    kill.start()
    audit = Audit()
    world = None
    if cfg.world.enabled:
        world = WorldPlanner(store, shadow=True) if world_shadow else WorldPlanner(store)
    agent = Agent(platform, observer, planner, store, Gate(cfg.safety), kill, audit, world=world, emit=emit,
                  max_steps=cfg.safety.max_steps_per_task, decide=build_layer(cfg, store, audit))
    agent.apply_speed(cfg.speed)
    agent.lock_mouse = bool(getattr(cfg.safety, "lock_mouse", True))
    agent.auto_approve_programs = bool(getattr(cfg.safety, "auto_approve_programs", False))
    return agent


def _app_of(window) -> str:
    return (getattr(window, "app", "") or "").lower() if window is not None else ""


def _just_do_it(text: str) -> bool:
    """"find the square root of 81" and "show me the wifi settings" start like questions about where something is, but they
    ask for a thing Mickey can simply do."""
    from .agent import arith, instant
    return arith.parse(text) is not None or (instant.parse(text, is_browser=True) is not None
                                             and (text or "").strip(" .!?").lower() != "find")


def request_mode(text: str, window, cfg, mode: Optional[str] = None) -> tuple[Optional[str], str]:
    """How to handle a request in `window`: ("act" | "guide", "") or (None, reason) when it must be refused.

    `mode` forces a mode (the `mickey guide` command); otherwise questions ("where is…", "how do I…") are guided.
    Guide-only apps are never clicked in, and blocked apps are refused outright, whatever the mode."""
    app = _app_of(window)
    if app and any(a.lower() in app for a in cfg.safety.blocked_apps if a):
        return None, BLOCKED_TEXT
    m = mode or ("guide" if GUIDE_RE.match(text or "") and not _just_do_it(text) else "act")
    if m == "act" and app and any(a.lower() in app for a in cfg.safety.guide_only_apps if a):
        m = "guide"
    return m, ""


def find_recording(store, name: str, app: Optional[str] = None) -> Optional[tuple[int, str]]:
    """(episode id, task text) of the newest usable recording called `name`, preferring one taught in `app`.
    Uses Store.recording (skips discarded or empty recordings) when the store has it."""
    rec = getattr(store, "recording", None)
    if callable(rec):
        ep = (rec(name, app) if app else None) or rec(name)
        if ep is None:
            return None
        rows = [e for e in store.episodes(name=name) if e["id"] == ep]
        return (ep, rows[0]["task"] if rows else name)
    eps = store.episodes(name=name)        # newest first
    if not eps:
        return None
    return eps[0]["id"], eps[0]["task"]
