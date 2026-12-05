"""Choosing the next action with the world model, by following a demonstration (adversarial review #11).

1. Retrieve: find the stored episodes in this app whose task matches the current one best.
2. Align: find the step k whose stored state is closest to the current state in latent space.
3. Goal: z_goal = the latent of that demonstration's state after step k (that is, step k+1's state).
4. Candidates: the top-N elements on screen × the action types that apply to them, plus the demonstration's own
   action found again through its locator.
5. Score: d(g(z, a), z_goal) for each candidate. The best one wins if it's clearly ahead of the second (by a margin)
   and the current state is in-distribution. Otherwise there's no proposal and the cascade falls through.

`trusted` per app is set by the benchmark: the world model is only consulted for an app after it has beaten the memory
baseline on held-out episodes (stored in world/trust.json). Until then it runs in shadow mode, logging but not acting.
A trust entry names the exact model it was earned by (hash and training time): a retrained model starts untrusted.
Live failures revoke it: REVOKE_AFTER world-decided steps in a row that fail verification (record_outcome).

Acting is limited to the demonstration's own step found again on this screen, or a click on a control the user's
confirmed runs in this app actually used. Every other candidate (any other control, a raw untargeted key) only
competes for the margin; it can never be the answer.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

from ..core.fsutil import replace_file
from ..core.log import data_dir, get_logger
from ..core.types import Action, Observation
from ..memory.baseline import Proposal, materialize, task_sim
from ..memory.store import Store, Transition
from ..decide.options import candidates as click_candidates
from .features import ACTION_DIM, STATE_DIM, action_vector, element_key, state_vector
from .model import WorldModel

log = get_logger("world.planner")

REVOKE_AFTER = 2        # world-decided steps in a row that fail verification before trust is revoked

_TRAIN_LOCKS: dict[str, threading.Lock] = {}
_TRAIN_GUARD = threading.Lock()
_TRUST_LOCK = threading.RLock()


def _train_lock(app: str) -> threading.Lock:
    with _TRAIN_GUARD:
        return _TRAIN_LOCKS.setdefault(app, threading.Lock())


def model_path(app: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in app)
    return data_dir() / "world" / f"{safe}.npz"


def forget_app_files(app: str) -> bool:
    """Deletes an app's world model file and its trust entry (part of `mickey forget`). True if anything went."""
    gone = False
    try:
        model_path(app).unlink()
        gone = True
    except FileNotFoundError:
        pass
    with _TRUST_LOCK:
        t = load_trust()
        if app in t:
            t.pop(app)
            save_trust(t)
            gone = True
    return gone


def trust_path() -> Path:
    return data_dir() / "world" / "trust.json"


def load_trust() -> dict:
    try:
        return json.loads(trust_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_trust(t: dict) -> None:
    p = trust_path()
    with _TRUST_LOCK:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(t, indent=2), encoding="utf-8")
        replace_file(tmp, p)


def train_app(store: Store, app: str, epochs: int = 300, latent: int = 48, hidden: int = 128,
              exclude_episode: Optional[int] = None, save: bool = True) -> Optional[WorldModel]:
    """One saving retrain per app at a time. A saved model has a new hash, so any trust the old one had lapses."""
    lock = _train_lock(app) if save else None
    if lock is not None:
        lock.acquire()
    try:
        trs = store.training(app, exclude_episode)
        if len(trs) < 8:
            return None
        S = np.stack([t.state for t in trs])
        S2 = np.stack([t.next_state for t in trs])
        A = np.stack([t.action_vec for t in trs])
        groups = np.array([t.episode for t in trs])
        m = WorldModel(STATE_DIM, ACTION_DIM, latent, hidden)
        rep = m.train(S, A, S2, epochs=epochs, groups=groups)
        log.info("trained world model for %s: %s", app, rep.to_dict())
        if save:
            m.save(model_path(app))
        return m
    finally:
        if lock is not None:
            lock.release()


class WorldPlanner:
    def __init__(self, store: Store, margin: float = 0.15, shadow: bool = True):
        self.store = store
        self.margin = margin
        self.shadow_default = shadow
        self._models: dict[str, Optional[WorldModel]] = {}
        self._used: dict[str, tuple[object, set[str]]] = {}     # app -> (store count, element keys acted on)
        self.trust = load_trust()

    def model(self, app: str) -> Optional[WorldModel]:
        if app not in self._models:
            p = model_path(app)
            try:
                self._models[app] = WorldModel.load(p) if p.exists() else None
            except Exception as e:  # noqa: BLE001
                log.warning("could not load world model %s: %s", p, e)
                self._models[app] = None
        return self._models[app]

    def set_model(self, app: str, m: Optional[WorldModel]) -> None:
        self._models[app] = m

    def drop(self, app: str) -> None:
        """Forgets what this planner holds in memory for `app` (its model and trust entry)."""
        self._models.pop(app, None)
        self.trust.pop(app, None)

    def trusted(self, app: str) -> bool:
        """Trusted only for the exact model that earned it, and only while not revoked. An entry without a model hash
        (written by an older version) is untrusted."""
        e = self.trust.get(app) or {}
        if not e.get("trusted") or e.get("revoked") or not e.get("model_hash"):
            return False
        m = self.model(app)
        return m is not None and m.digest() == e["model_hash"] and \
            abs(float(e.get("model_at", 0.0)) - float(m.trained_at)) < 1e-3

    def grant(self, app: str, model: Optional[WorldModel] = None, save: bool = True, **extra) -> bool:
        """Marks `app` trusted for this exact model (the benchmark calls this after the model beat memory)."""
        m = model or self.model(app)
        if m is None:
            return False
        if model is not None:
            self.set_model(app, model)
        with _TRUST_LOCK:
            if save:
                self.trust = {**load_trust(), **{k: v for k, v in self.trust.items() if k == app}}
            self.trust[app] = {**(self.trust.get(app) or {}), **extra, "trusted": True, "model_hash": m.digest(),
                               "model_at": m.trained_at, "granted_at": round(time.time(), 1), "fails": 0,
                               "revoked": ""}
            if save:
                save_trust(self.trust)
        return True

    def record_outcome(self, app: str, ok: bool) -> None:
        """The loop calls this after every step the world model *decided* (source "world"), with whether that step
        verified. REVOKE_AFTER failures in a row revoke trust (persisted); the next grant clears it."""
        with _TRUST_LOCK:
            disk = load_trust()
            on_disk = app in disk     # an in-memory grant (a benchmark) is updated in memory only
            e = dict(disk.get(app) or self.trust.get(app) or {})
            if not e:
                return
            if ok:
                if not e.get("fails"):
                    return
                e["fails"] = 0
            else:
                e["fails"] = int(e.get("fails", 0)) + 1
                if e["fails"] >= REVOKE_AFTER and e.get("trusted"):
                    e["trusted"] = False
                    e["revoked"] = f"{e['fails']} world-model steps in a row failed to verify"
                    e["revoked_at"] = round(time.time(), 1)
                    log.info("world model for %s is back in shadow mode: %s", app, e["revoked"])
            self.trust = {**self.trust, app: e}
            if not on_disk:
                return
            disk[app] = e
            try:
                save_trust(disk)
            except OSError as ex:
                log.warning("could not save world trust: %s", ex)

    def _used_keys(self, app: str) -> set[str]:
        """Element keys (role|normalized name) that confirmed runs in this app clicked or typed into."""
        sk = getattr(self.store, "state_key", None)
        n = sk(app) if callable(sk) else self.store.count(app)    # state_key also changes on 👍/👎
        hit = self._used.get(app)
        if hit is not None and hit[0] == n:
            return hit[1]
        keys: set[str] = set()
        for t in self.store.training(app):
            loc = t.locator or {}
            if t.action.get("target") and loc.get("role"):
                keys.add(f"{loc['role']}|{loc.get('name', '')}")
        self._used[app] = (n, keys)
        return keys

    def _demos(self, app: str, task: str, exclude_episode: Optional[int]) -> list[list[Transition]]:
        eps = [e for e in self.store.episodes(app)
               if (e["success"] == 1 or (e["source"] == "demo" and e["success"] != 0)) and e["id"] != exclude_episode]
        eps.sort(key=lambda e: -task_sim(task, e["task"]))
        out = []
        for e in eps[:5]:
            if task_sim(task, e["task"]) < 0.2:
                break
            steps = self.store.episode(e["id"])
            if steps:
                out.append(steps)
        return out

    def propose(self, task: str, obs: Observation, exclude_episode: Optional[int] = None,
                model: Optional[WorldModel] = None, state: Optional[np.ndarray] = None) -> Optional[Proposal]:
        if obs.window is None:
            return None
        app = obs.window.key()
        m = model or self.model(app)
        if m is None:
            return None
        s = state if state is not None else state_vector(obs)
        z = m.encode(s)[0]
        ok, dist = m.in_distribution(z)
        if not ok:
            return None
        demos = self._demos(app, task, exclude_episode)
        if not demos:
            return None
        # align: the closest stored state across the retrieved demonstrations
        best = None
        for steps in demos:
            Zs = m.encode(np.stack([t.state for t in steps]))
            d = np.sqrt(((Zs - z) ** 2).sum(1))
            k = int(d.argmin())
            if best is None or d[k] < best[0]:
                best = (float(d[k]), steps, k)
        _d, steps, k = best
        tr = steps[k]
        if tr.next_state is None:
            return None
        z_goal = m.encode(tr.next_state)[0]

        cands: list[Action] = []
        demo_task = next((e["task"] for e in self.store.episodes(app) if e["id"] == tr.episode), "")
        demo_a = materialize(tr.action, tr.locator, obs, "world", demo_task=demo_task, task=task)
        raw_a = materialize(tr.action, tr.locator, obs, "world")
        slot_changed = demo_a is not None and (raw_a is None or raw_a.target != demo_a.target or raw_a.text != demo_a.text)
        if demo_a is not None:
            cands.append(demo_a)
        for el in click_candidates(obs):       # the same candidate filter as the decision layer
            cands.append(Action(type="click", target=el.id, source="world"))
        if tr.action.get("type") in ("key", "type") and demo_a is None and not tr.locator:
            cands.append(Action.from_dict({**{k2: v for k2, v in tr.action.items() if k2 in Action.__dataclass_fields__},
                                           "source": "world"}))
        if not cands:
            return None
        # de-duplicate
        seen, uniq = set(), []
        for a in cands:
            key = (a.type, a.target, a.text)
            if key not in seen:
                seen.add(key)
                uniq.append(a)
        A = np.stack([action_vector(a, obs) for a in uniq])
        pred = m.predict(z, A)
        dists = np.sqrt(((pred - z_goal) ** 2).sum(1))
        order = np.argsort(dists)
        top = uniq[int(order[0])]
        d0 = float(dists[order[0]])
        d1 = float(dists[order[1]]) if len(order) > 1 else d0 + 1.0
        rel_margin = (d1 - d0) / (d1 + 1e-6)
        if slot_changed:
            # The goal latent is the demo's literal next screen (INV-1001's page), so it can't tell sibling rows
            # apart: rows whose names differ only in digits have the same features. Those siblings are left out of
            # the comparison (the user's words pick among them); every other candidate must still be beaten by the
            # margin, exactly as in the normal path.
            if demo_a.target is None:
                return None
            demo_el = obs.by_id(demo_a.target)
            sib = element_key(demo_el) if demo_el is not None else None
            i_demo = next((int(i) for i in order if (uniq[int(i)].type, uniq[int(i)].target) == (demo_a.type, demo_a.target)), None)
            if i_demo is None:
                return None
            others = [float(dists[int(i)]) for i in order
                      if int(i) != i_demo and not (uniq[int(i)].target is not None and sib is not None
                                                   and obs.by_id(uniq[int(i)].target) is not None
                                                   and element_key(obs.by_id(uniq[int(i)].target)) == sib)]
            dd = float(dists[i_demo])
            dc = min(others) if others else dd + 1.0
            sm = (dc - dd) / (dc + 1e-6)
            if sm < self.margin:
                return None
            demo_a.confidence = round(min(0.99, sm + 0.5), 3)
            demo_a.source = "world"
            return Proposal(demo_a, demo_a.confidence, "world",
                            f"demo step {k + 1}/{len(steps)}, slot-transferred, margin {sm:.2f} over non-siblings")
        if rel_margin < self.margin:
            return None
        if tr.action.get("type") == "type" and top.target and top.type == "click":
            # the demonstration typed into this field: keep the text, and pick the type action instead of a bare click
            if demo_a is not None and demo_a.target == top.target:
                top = demo_a
        if not self._actable(top, demo_a, obs, app):
            return None
        top.confidence = round(min(0.99, rel_margin + 0.5), 3)
        top.source = "world"
        return Proposal(top, top.confidence, "world",
                        f"demo step {k + 1}/{len(steps)}, margin {rel_margin:.2f}, distance from data {dist:.2f}")

    def _actable(self, a: Action, demo_a: Optional[Action], obs: Observation, app: str) -> bool:
        """Only a targeted action can be the answer: the demonstration's own step found again on this screen, or a
        click on a control that confirmed runs in this app used. Everything else is a competitor only."""
        if a.target is None:
            return False           # raw untargeted keys and typing never act from here
        if demo_a is not None and (a.type, a.target, a.text) == (demo_a.type, demo_a.target, demo_a.text):
            return True
        el = obs.by_id(a.target)
        return el is not None and a.type == "click" and element_key(el) in self._used_keys(app)
