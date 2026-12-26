"""Resident warm-up (phase L1): do the first-use work once, in the background, so the first real step isn't slower
than the hundredth.

What is slow the first time: loading each app's decision head from disk, building its button cards and app map from
the store, importing numpy-heavy modules, starting the accessibility bridge, and the OCR / detector engines. None of
it is needed to *show* the bar, so it runs on a daemon thread after the UI is up. Every step is optional and
isolated: a failure is recorded and skipped, never raised, and warming never acts on the desktop (no clicks, no
keys, no screenshots of other windows).
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Element, Observation, Rect, WindowInfo

log = get_logger("warm")


def _timed(report: dict, name: str, fn: Callable[[], object]) -> None:
    t0 = time.perf_counter()
    try:
        fn()
        report[name] = round((time.perf_counter() - t0) * 1000, 2)
    except Exception as e:  # noqa: BLE001 -- warming is best-effort
        report[name] = f"skipped: {type(e).__name__}"
        log.debug("warm %s failed: %s", name, e)


def _dummy_obs() -> Observation:
    els = [Element(id=f"w{i}", role="button", name=n, rect=Rect(10 + 90 * i, 10, 90 + 90 * i, 40))
           for i, n in enumerate(["Open", "Save", "Close", "Help"])]
    return Observation(WindowInfo("warm", "Warm", "warm", Rect(0, 0, 500, 300)), els, (0, 0))


def warm(agent, apps: Optional[list[str]] = None, stop: Optional[threading.Event] = None) -> dict:
    """Warms `agent` and returns {step: milliseconds | "skipped: ..."}. `apps` defaults to the apps in the store.
    `stop` lets a user action cut it short."""
    rep: dict = {}
    t_all = time.perf_counter()
    alive = lambda: stop is None or not stop.is_set()   # noqa: E731

    def numerics() -> None:
        from ..core.types import Action
        from ..grounding import scorer
        from ..world.features import state_vector
        from .safety import GateContext
        o = _dummy_obs()
        state_vector(o)
        scorer.score("open the file", o, {})
        agent.gate.check(Action(type="click", target="w0"), o, GateContext(task="open the file"))

    _timed(rep, "numerics", numerics)

    def apps_by_name() -> None:
        from ..platform.fake import FakePlatform
        if not isinstance(agent.p, FakePlatform):
            from . import installed
            log.info("%d names of installed apps", installed.load())
    if alive():
        _timed(rep, "installed apps", apps_by_name)

    def bridge() -> None:
        a11y = getattr(agent.p, "a11y", None)
        if a11y is not None and getattr(a11y, "available", False):
            a11y.call({"op": "ping"})
        else:
            caps = getattr(agent.p, "capabilities", None)
            if callable(caps):
                caps()
    if alive():
        _timed(rep, "bridge", bridge)

    def engines() -> None:
        from PIL import Image
        img = Image.new("RGB", (160, 90), (240, 240, 240))
        ocr = getattr(agent.observer, "ocr", None)
        det = getattr(agent.observer, "detector", None)
        lock = getattr(agent.observer, "pixel_lock", None)
        if lock is not None and not lock.acquire(timeout=0.05):
            return                         # a task is reading the screen right now: skip, never compete with it
        try:
            if det is not None:
                det.detect(img)
            if ocr is not None:
                ocr.read(img)
        finally:
            if lock is not None:
                lock.release()
    if alive():
        _timed(rep, "engines", engines)

    if alive():
        _timed(rep, "retention", lambda: agent.store.prune())      # old failed runs are dropped; confirmed ones stay

    try:
        names = apps if apps is not None else [a for a, _ in agent.store.apps()]
    except Exception:  # noqa: BLE001
        names = []
    for app in names[:12]:
        if not alive():
            rep["stopped"] = True
            break
        def one(app=app) -> None:
            agent._ensure_cards(app)                       # card book from the store (rebuilds old rows once)
            agent.map.map(app)                             # app map, cached until runs change
            dec = agent.decider
            for b in getattr(dec, "backends", []) or []:
                if hasattr(b, "head"):
                    b.head(app)                            # load the decision head from disk
        _timed(rep, f"app:{app}", one)
    rep["total_ms"] = round((time.perf_counter() - t_all) * 1000, 2)
    return rep


def warm_in_background(agent, apps: Optional[list[str]] = None, on_done: Optional[Callable[[dict], None]] = None
                       ) -> tuple[threading.Thread, threading.Event]:
    stop = threading.Event()

    def run() -> None:
        rep = warm(agent, apps, stop)
        agent.warm_report = rep
        log.info("warm-up finished in %s ms", rep.get("total_ms"))
        if on_done is not None:
            try:
                on_done(rep)
            except Exception:  # noqa: BLE001
                pass
    agent.warm_stop = stop                 # the agent sets it when a task starts
    t = threading.Thread(target=run, daemon=True, name="warm")
    t.start()
    return t, stop
