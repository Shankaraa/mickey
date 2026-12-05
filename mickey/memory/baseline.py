"""The memory baseline policy: "on a screen like this, for a task like this, the user did X."

It finds the k nearest stored states (cosine similarity of the frozen state features) in the same app, weighted by
how similar the stored episode's task is to the current one. It then proposes the stored action, with its target
found again in the current screen through its Locator. The world model has to beat this on held-out episodes
before it's trusted (`python -m mickey bench nextaction`).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..core.types import Action, Observation
from ..perception.ids import Locator, relocate
from ..world.features import state_vector
from . import slots
from .store import Store, Transition

_w = re.compile(r"\w+")


# Words that carry *what to do*. Two tasks with different intent words are different tasks, however many nouns
# they share ("delete invoice INV-1002" must never borrow steps from "export invoice INV-1001").
_INTENT_GROUPS = [
    {"export", "pdf", "print", "download"}, {"delete", "remove", "erase", "discard", "trash", "purge", "drop"},
    {"create", "new", "add", "make", "insert"}, {"save", "store"}, {"send", "email", "mail", "submit", "post"},
    {"open", "show", "view", "go"}, {"close", "exit", "quit"}, {"edit", "change", "update", "modify", "rename"},
    {"pay", "payment", "transfer", "approve"}, {"copy", "duplicate", "clone"}, {"search", "find", "lookup"},
    {"cancel", "void", "reverse", "refund"},
]


def _intents(words: set[str]) -> set[int]:
    return {i for i, g in enumerate(_INTENT_GROUPS) if words & g}


def task_sim(a: str, b: str) -> float:
    ta = {w for w in _w.findall(a.lower()) if len(w) > 2 or w.isdigit()}
    tb = {w for w in _w.findall(b.lower()) if len(w) > 2 or w.isdigit()}
    if not ta or not tb:
        return 0.0
    ia, ib = _intents(ta), _intents(tb)
    if (ia or ib) and not (ia & ib):
        return 0.0
    if ia != ib and (ia ^ ib) & {1, 4, 8, 11}:     # one side mentions delete/send/pay/cancel and the other doesn't
        return 0.0
    return len(ta & tb) / len(ta | tb)


@dataclass
class Proposal:
    action: Action
    confidence: float
    source: str
    detail: str = ""


def materialize(tr_action: dict, locator: Optional[dict], obs: Observation, source: str,
                to_locator: Optional[dict] = None, demo_task: str = "", task: str = "") -> Optional[Action]:
    """Turns a stored action into one for the current screen by finding its target again. Returns None if that fails.
    With both tasks given, values that differ between them (an invoice number, a customer) are carried over."""
    if demo_task and task:
        tr_action, locator, _changed = slots.transfer(tr_action, locator, demo_task, task)
    a = Action.from_dict({k: v for k, v in tr_action.items() if k in Action.__dataclass_fields__})
    a.source = source
    win = obs.window.rect if obs.window else None
    if locator:
        el, _s = relocate(Locator.from_dict(locator), obs.elements, win)
        if el is None:
            return None
        a.target = el.id
        a.point = None
    elif a.target:
        return None
    if to_locator:
        el2, _ = relocate(Locator.from_dict(to_locator), obs.elements, win)
        if el2 is None:
            return None
        a.to_target = el2.id
    return a


class MemoryPolicy:
    def __init__(self, store: Store, k: int = 7):
        self.store = store
        self.k = k
        self._cache: dict[str, tuple[tuple, np.ndarray, list[Transition], dict]] = {}

    def drop(self, app: Optional[str] = None) -> None:
        """Forgets cached indexes (one app's, or all). Called after `Store.forget`; `mark` is caught by the key."""
        if app is None:
            self._cache.clear()
            return
        for k in [k for k in self._cache if k.split("|", 1)[0] == app]:
            del self._cache[k]

    invalidate = drop

    def _index(self, app: str, exclude_episode: Optional[int] = None):
        key = f"{app}|{exclude_episode}"
        # steps, confirmed and rejected runs, and the newest ids: a run marked 👍/👎 after its steps were stored
        # changes what is training data without changing the step count
        n = self.store.state_key(app)
        hit = self._cache.get(key)
        if hit and hit[0] == n:
            return hit[1], hit[2], hit[3]
        trs = self.store.training(app, exclude_episode)
        if not trs:
            return None, [], {}
        # Each successful episode's final screen is a "done" example: when the current screen looks like where a
        # matching demonstration ended, the task is finished (without this, a learned run never knows to stop).
        last: dict[int, Transition] = {}
        for t in trs:
            if t.next_state is not None and (t.episode not in last or t.step > last[t.episode].step):
                last[t.episode] = t
        for t in last.values():
            trs = trs + [Transition(id=-t.id, episode=t.episode, step=t.step + 1, app=t.app, title="",
                                    state=t.next_state, next_state=None, action_vec=t.action_vec,
                                    action={"type": "done"}, locator=None, elements=[], fingerprint=t.next_fingerprint,
                                    next_fingerprint="")]
        X = np.stack([t.state for t in trs])
        X = X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-8)
        tasks = {ep["id"]: ep["task"] for ep in self.store.episodes(app)}
        self._cache[key] = (n, X, trs, tasks)
        return X, trs, tasks

    def propose(self, task: str, obs: Observation, exclude_episode: Optional[int] = None,
                state: Optional[np.ndarray] = None, step: Optional[int] = None) -> Optional[Proposal]:
        if obs.window is None:
            return None
        X, trs, tasks = self._index(obs.window.key(), exclude_episode)
        if X is None:
            return None
        s = state if state is not None else state_vector(obs)
        s = s / (np.linalg.norm(s) + 1e-8)
        sims = X @ s
        order = np.argsort(-sims)[: self.k * 3]
        votes: dict[str, float] = defaultdict(float)
        best_sim: dict[str, float] = defaultdict(float)     # the closest stored state among each option's voters
        examples: dict[str, Transition] = {}
        for i in order:
            t = trs[int(i)]
            ts = task_sim(task, tasks.get(t.episode, ""))
            w = float(sims[i]) * (0.3 + 0.7 * ts)
            if sims[i] < 0.75 or ts < 0.2:
                continue
            if step is not None and t.step != step:
                # Screens that barely change between steps (a calculator, a form) look alike at every step, so
                # where the run is in the task breaks the tie: the same step of a past run of the task counts most.
                w *= 0.15
            key = _action_key(t)
            votes[key] += w
            best_sim[key] = max(best_sim[key], float(sims[i]))
            examples.setdefault(key, t)
        if not votes:
            return None
        ranked = sorted(votes.items(), key=lambda kv: -kv[1])
        total = sum(votes.values())
        for key, v in ranked[:3]:
            t = examples[key]
            if key.startswith("done|"):
                a = Action(type="done", text="Done. Same as last time.", source="memory")
                conf = round(min(0.99, v / total * best_sim[key]), 3)
                a.confidence = conf
                return Proposal(a, conf, "memory", "the demonstration ended at this screen")
            a = materialize(t.action, t.locator, obs, "memory",
                            (t.action.get("_to_locator") if isinstance(t.action, dict) else None),
                            demo_task=tasks.get(t.episode, ""), task=task)
            if a is None:
                continue
            share = v / total
            top_sim = best_sim[key]       # not the global nearest neighbour, which may have been filtered out
            conf = round(min(0.99, share * top_sim), 3)
            a.confidence = conf
            return Proposal(a, conf, "memory", f"{len(votes)} options, share {share:.2f}, similarity {top_sim:.2f}")
        return None


def _action_key(t: Transition) -> str:
    loc = t.locator or {}
    return f"{t.action.get('type')}|{loc.get('role')}|{loc.get('name')}|{loc.get('automation_id')}|{t.action.get('text', '')}"
