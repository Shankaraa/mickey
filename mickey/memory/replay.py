"""Record and replay: show mickey a task once, and it repeats the task later.

Recorder: while recording, every *human* click or key press (from the platform input monitor) is captured with the
screen state before and after it. It's stored as a `demo` episode with a Locator for the clicked element, so replay
finds the element by meaning, not by coordinates. On platforms without an input monitor (Wayland without evdev),
recording falls back to a "narrated demo": the user does each step through mickey ("click Save"), and each step is
recorded the same way.

Replay policy: follows a named recording step by step. Each step's target is found again in the current screen.
If that fails, or the screen no longer looks like the recorded one, it returns None, and the agent falls through to
the world model, memory or the LLM for that step, then resumes the recording if the screens line up again.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

import numpy as np

from ..core.log import get_logger
from ..core.types import Action, Observation
from ..perception.ids import make_locator
from ..world.features import action_vector, state_vector
from .baseline import Proposal, materialize
from .store import Store, Transition

log = get_logger("replay")

_KEY_SPECIAL = {"enter", "tab", "esc", "escape", "backspace", "delete", "up", "down", "left", "right", "home",
                "end", "pageup", "pagedown", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"}
_MODIFIER_KEYS = {"ctrl", "shift", "alt", "super", "capslock", "fn"}


class Recorder:
    def __init__(self, platform, observer, store: Store, on_step: Optional[Callable[[str], None]] = None):
        self.p = platform
        self.obs = observer
        self.store = store
        self.on_step = on_step
        self.episode: Optional[int] = None
        self.step = 0
        self._before: Optional[Observation] = None
        self._typed: list[str] = []
        self._lock = threading.Lock()
        self._monitor = False
        self._settle_s = 0.35

    @property
    def active(self) -> bool:
        return self.episode is not None

    def start(self, name: str, task: str) -> bool:
        win = self.p.foreground_window()
        if win is None:
            raise RuntimeError("No window to record.")
        self.episode = self.store.begin_episode(win.key(), task, source="demo", name=name)
        self.step = 0
        self._before = self.obs.observe(win, force=True)
        self._monitor = bool(self.p.start_input_monitor(self._on_event))
        return self._monitor

    def _on_event(self, ev: dict) -> None:
        if not self.active or ev.get("synthetic"):
            return
        kind = ev.get("kind")
        if kind == "click":
            self._flush_typing()
            if "x" not in ev or "y" not in ev:   # evdev clicks carry no position: use the pointer
                try:
                    ev = dict(ev, x=self.p.cursor_pos()[0], y=self.p.cursor_pos()[1])
                except Exception:  # noqa: BLE001
                    return
            self._record_click(int(ev["x"]), int(ev["y"]), ev.get("button", "left"), int(ev.get("count", 1)))
        elif kind == "key":
            k = str(ev.get("key", ""))
            if k.lower() in _MODIFIER_KEYS:
                return                      # a modifier alone is not a recorded step
            mods = ev.get("mods") or []
            if mods or k.lower() in _KEY_SPECIAL:
                self._flush_typing()
                combo = "+".join(list(mods) + [k.lower()])
                self._record(Action(type="key", text=combo, source="user"), None)
            elif len(k) == 1:
                self._typed.append(k)

    def _flush_typing(self) -> None:
        if not self._typed:
            return
        text = "".join(self._typed)
        self._typed = []
        before = self._before
        focus = next((e for e in before.elements if e.focused), None) if before else None
        self._record(Action(type="type", text=text, target=focus.id if focus else None, source="user"), focus)

    def _record_click(self, x: int, y: int, button: str, count: int) -> None:
        before = self._before
        if before is None:
            return
        hits = [e for e in before.elements if e.rect.contains(x, y)]
        el = min(hits, key=lambda e: e.rect.area) if hits else None
        t = "right_click" if button == "right" else ("double_click" if count >= 2 else "click")
        a = Action(type=t, target=el.id if el else None, point=None if el else (x, y), source="user")
        self._record(a, el)

    def record_action(self, action: Action, before: Observation) -> None:
        """Used by the agent loop and narrated demos: record an action mickey just did on the user's behalf."""
        self._before = before
        el = before.by_id(action.target) if action.target else None
        self._record(action, el)

    def _record(self, action: Action, el) -> None:
        with self._lock:
            before = self._before
            if before is None or self.episode is None:
                return
            time.sleep(self._settle_s)
            after = self.obs.observe(before.window, force=True)
            loc = make_locator(el, before.elements, before.window.rect).to_dict() if el is not None else None
            ad = action.to_dict()
            if action.to_target:
                el2 = before.by_id(action.to_target)
                if el2 is not None:
                    ad["_to_locator"] = make_locator(el2, before.elements, before.window.rect).to_dict()
            self.store.add(self.episode, self.step, before.window.key(), before.window.title, state_vector(before),
                           state_vector(after), action_vector(action, before), ad, loc,
                           [e.to_dict() for e in before.elements[:150]], before.fingerprint, after.fingerprint,
                           next_elements=[e.to_dict() for e in after.elements[:150]],
                           next_title=after.window.title if after.window else "")
            self.step += 1
            self._before = after
            if self.on_step:
                self.on_step(action.describe(before))

    def stop(self, keep: bool = True) -> Optional[int]:
        self._flush_typing()
        self.p.stop_input_monitor(self._on_event)
        ep = self.episode
        if ep is not None:
            ok = bool(keep and self.step)
            self.store.end_episode(ep, ok)
            if not ok:
                self.store.unname(ep)   # a discarded or empty recording must never be found by `replay <name>`
        self.episode = None
        return ep


class ReplayPolicy:
    """Follows a recorded episode. A cursor tracks progress; misalignment re-syncs it by state similarity."""

    def __init__(self, store: Store, episode_id: int):
        self.store = store
        self.steps: list[Transition] = store.episode(episode_id)
        self.cursor = 0
        self.episode_id = episode_id

    @property
    def finished(self) -> bool:
        return self.cursor >= len(self.steps)

    MIN_SIM = 0.8                # the screen must look at least this much like the recorded one
    BLIND_SIM = 0.95             # for a step with no target to find (a point click, a key) when fingerprints are absent

    @staticmethod
    def _sim(v: Optional[np.ndarray], s: np.ndarray) -> float:
        if v is None or v.shape != s.shape:
            return -1.0
        return float(np.dot(v, s) / (np.linalg.norm(v) + 1e-8))

    def _sync(self, obs: Observation) -> None:
        if not self.steps:
            return
        s = state_vector(obs)
        s = s / (np.linalg.norm(s) + 1e-8)
        best, best_i = -1.0, self.cursor
        for i in range(self.cursor, min(len(self.steps), self.cursor + 4)):
            sim = self._sim(self.steps[i].state, s)
            if sim > best:
                best, best_i = sim, i
        if best > 0.8:
            self.cursor = best_i

    def propose(self, obs: Observation) -> Optional[Proposal]:
        if self.finished:
            return None
        self._sync(obs)
        if self.finished:
            return None
        if obs.window is None or obs.window.key() != self.steps[0].app:
            return None                        # recorded in another app: never replay it here
        t = self.steps[self.cursor]
        s = state_vector(obs)
        s = s / (np.linalg.norm(s) + 1e-8)
        sim = self._sim(t.state, s)
        if sim < self.MIN_SIM:
            return None                        # this isn't the screen the step was recorded on
        if not t.locator and not t.action.get("target"):
            # Nothing to find again (a click at a point, a key or typing without a field): only on the same screen
            if t.fingerprint and obs.fingerprint:
                if t.fingerprint != obs.fingerprint:
                    return None
            elif sim < self.BLIND_SIM:
                return None
        a = materialize(t.action, t.locator, obs, "replay", t.action.get("_to_locator"))
        if a is None:
            return None
        a.confidence = 0.95
        a.reason = a.reason or f"Step {self.cursor + 1} of {len(self.steps)}"
        return Proposal(a, 0.95, "replay", f"step {self.cursor + 1}/{len(self.steps)}")

    def advance(self) -> None:
        self.cursor += 1
