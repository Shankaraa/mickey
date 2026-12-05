"""The fast-decision layer: asks every configured backend the same typed question, and only obeys one that has
earned it.

Where it sits in the agent's cascade: after replay, the world model and memory, and before the LLM planner. It
replaces a 1-3 s planner call with a 1 ms (head) or ~100 ms (logits) decision, when that's safe.

  trusted backend, calibrated confidence ≥ threshold, answer is "click X" or "done"  → act on it
  otherwise                                                                            → shadow: log and fall through

Shadow decisions are still scored. Once the step has been executed (by whichever source acted), the backend's answer is
compared with what was done and whether it verified. That outcome goes to outcomes.jsonl, and calibration is refitted
at the end of the episode. Network backends shadow in a background thread, so they never slow a step down.

The safety gate stays the authority: an answer from this layer is an Action like any other and is gated the same way.
"""

from __future__ import annotations

import threading
from dataclasses import replace
from typing import Optional

from ..core.log import get_logger
from ..core.types import Observation
from ..memory.baseline import Proposal
from .calibrate import (MIN_OUTCOMES, Calibration, CalibrationStore, OutcomeLog, calibrate, carry_revocation,
                        episode_sets, live_check)
from .options import Decision

log = get_logger("decide")


class DecideLayer:
    def __init__(self, backends: list, threshold: float = 0.85, calibration: Optional[CalibrationStore] = None,
                 outcomes: Optional[OutcomeLog] = None, store=None, audit=None):
        self.backends = [b for b in backends if b is not None]
        self.threshold = threshold
        self.cal = calibration or CalibrationStore()
        self.outcomes = outcomes or OutcomeLog()
        self.store = store
        self.audit = audit
        self._lock = threading.Lock()
        self._pending: dict[tuple, dict] = {}     # (episode, step, backend) -> {"decision", "executed", "app"}
        self._threads: list[threading.Thread] = []
        self._asked: set[tuple] = set()           # (episode, step, backend) already asked this step
        self._episode: Optional[int] = None

    @property
    def enabled(self) -> bool:
        return bool(self.backends)

    def calibration(self, backend: str, app: str) -> Calibration:
        return self.cal.get(backend, app)

    # --- per step -------------------------------------------------------------------------------------------
    def propose(self, task: str, obs: Observation, episode: int, step: int,
                history: Optional[list[str]] = None, act: bool = True) -> Optional[Proposal]:
        """Asks every backend about this step. With act=False (an earlier source already decided), it only scores
        the backends for calibration and never returns a proposal. Each backend is asked once per step."""
        if obs.window is None or not self.backends:
            return None
        app = obs.window.key()
        best: Optional[Proposal] = None
        for b in self.backends:
            with self._lock:
                if (episode, step, b.name) in self._asked:
                    continue
                self._asked.add((episode, step, b.name))
            try:
                if not b.available(app):
                    continue
            except Exception:  # noqa: BLE001
                continue
            c = self.cal.get(b.name, app)
            if getattr(b, "inline", False) or (c.trusted and act and best is None):
                d = self._ask(b, task, obs, history)
                if d is None:
                    continue
                self._remember(episode, step, b.name, app, d)
                prop = self._to_proposal(d, c) if act else None
                if prop is not None and best is None:
                    best = prop
                elif d.actionable:
                    self._shadow_audit(d, c, app)
            else:
                # A network backend that can't act on this step: score it in the background, off the critical path.
                t = threading.Thread(target=self._shadow_bg, args=(b, task, obs, history, episode, step, app),
                                     daemon=True)
                t.start()
                with self._lock:
                    self._threads = [x for x in self._threads if x.is_alive()] + [t]
        return best

    def _ask(self, b, task: str, obs: Observation, history) -> Optional[Decision]:
        try:
            return b.decide(task, obs, history) if b.name == "logits" else b.decide(task, obs)
        except Exception as e:  # noqa: BLE001 -- a broken backend must never break a run
            log.warning("decision backend %s failed: %s", b.name, e)
            return None

    @staticmethod
    def model_matches(d: Decision, c: Calibration) -> bool:
        """A calibration measured one exact model (its hash). A decision from any other model (a retrained head saved
        before or after its calibration was written) must not act under it. Backends that report no model and
        calibrations that name none (the logits backend) match each other only."""
        return (d.extra.get("model") or "") == (c.model_hash or "")

    def _to_proposal(self, d: Decision, c: Calibration) -> Optional[Proposal]:
        if not d.actionable or not c.trusted or d.extra.get("familiar") is False:
            return None
        if not self.model_matches(d, c):
            log.info("decision backend %s: model differs from the calibrated one; not acting", d.backend)
            return None
        conf = round(c.apply(d.confidence), 3)
        if not c.acts(d.confidence, self.threshold):
            return None
        a = d.answer.to_action(conf, d.backend)
        return Proposal(a, conf, "decide", f"{d.backend}: {d.detail}, raw {d.confidence:.2f}, {d.ms:.0f} ms")

    def _shadow_audit(self, d: Decision, c: Calibration, app: str) -> None:
        if self.audit is not None:
            try:
                self.audit.write("shadow", source=f"decide:{d.backend}", app=app, answer=d.answer.key(),
                                 confidence=round(c.apply(d.confidence), 3), raw=round(d.confidence, 3),
                                 ms=round(d.ms, 1))
            except Exception:  # noqa: BLE001
                pass

    def _shadow_bg(self, b, task, obs, history, episode, step, app) -> None:
        d = self._ask(b, task, obs, history)
        if d is not None:
            self._remember(episode, step, b.name, app, d)
            if d.actionable:
                self._shadow_audit(d, self.cal.get(b.name, app), app)

    def _remember(self, episode: int, step: int, backend: str, app: str, d: Decision) -> None:
        with self._lock:
            if episode != self._episode:
                return       # a late background answer from a run that's already over
            slot = self._pending.setdefault((episode, step, backend), {"app": app})
            slot["decision"] = d
            self._settle(episode, step, backend, slot)

    def begin(self, episode: int) -> None:
        """A new run: anything still pending from an earlier one is dropped."""
        with self._lock:
            self._episode = episode
            self._pending = {k: v for k, v in self._pending.items() if k[0] == episode}
            self._asked = {k for k in self._asked if k[0] == episode}

    def outcome(self, episode: int, step: int, executed: str, verified: bool, source: str = "",
                rejected: bool = False) -> None:
        """Called after a step: `executed` is the option key of what was done (options.executed_key) and `source`
        what decided it. `rejected` means the step never ran because the user declined or stopped it, or the gate
        blocked it."""
        with self._lock:
            for (ep, st, be), slot in list(self._pending.items()):
                if ep == episode and st == step:
                    slot.update(executed=executed, verified=verified, source=source, rejected=rejected)
                    self._settle(ep, st, be, slot)
            # a background decision that never arrives must not leak
            for k in [k for k in self._pending if k[0] != episode or k[1] < step - 5]:
                self._pending.pop(k, None)
            self._asked = {k for k in self._asked if k[0] == episode and k[1] >= step - 5}

    def _settle(self, episode: int, step: int, backend: str, slot: dict) -> None:
        d: Optional[Decision] = slot.get("decision")
        if d is None or "executed" not in slot:
            return
        self._pending.pop((episode, step, backend), None)
        acted = bool(slot.get("acted"))
        if slot.get("rejected"):
            if acted:     # the layer's own choice was declined, blocked or stopped: a mistake, no 👍 needed
                self.outcomes.add(backend, slot["app"], episode, d.confidence, False, True, "decide", True)
            return
        if not d.actionable or d.extra.get("familiar") is False:
            # abstaining, or a task it could never act on: neither right nor wrong, but it is a step the backend
            # didn't cover, so it counts in coverage's denominator
            self.outcomes.add_abstain(backend, slot["app"], episode, slot.get("source", ""))
            return
        exp = d.answer.key()
        correct = exp == slot["executed"] and bool(slot["verified"])
        self.outcomes.add(backend, slot["app"], episode, d.confidence, correct, acted, slot.get("source", ""))

    def mark_acted(self, episode: int, step: int, backend: str) -> None:
        with self._lock:
            slot = self._pending.get((episode, step, backend))
            if slot is not None:
                slot["acted"] = True

    # --- per episode -----------------------------------------------------------------------------------------
    def refit(self, app: str) -> dict[str, Calibration]:
        """Re-checks each backend against live evidence: rejected steps, and outcomes from episodes the user confirmed
        (👍), gathered since its calibration was fitted. Steps decided by replay, memory or the world model are left
        out (they come from the head's own training demonstrations).
          * a backend trusted from held-out data loses trust if live use contradicts it (live_check);
          * a backend with no held-out calibration (the logits backend: there's nothing to train) can earn trust from
            enough confirmed live outcomes.
        Re-reads the store first, so a calibration just written by a retrain isn't overwritten with a stale copy.

        A revocation is never lifted by a refit alone: only REVOKE_CLEAR confident, correct live outcomes gathered
        after it (calibrate.carry_revocation). For backends trusted from live outcomes, the map is fitted on the older
        half of the evidence and trust judged on the newer half (a time split), with abstentions in the coverage
        denominator; live_check always runs first on what was logged since the last fit."""
        self.cal = CalibrationStore(self.cal.path)
        bad, good = episode_sets(self.store, app)
        out = {}
        for b in self.backends:
            prev = self.cal.get(b.name, app)
            if prev.how.startswith(("held-out", "bench")):
                # only evidence about *this* head: outcomes logged since it was trained and calibrated
                pairs = self.outcomes.pairs(b.name, app, bad, confirmed=good, since=prev.fitted_at)
                c = live_check(replace(prev), pairs)
                if c.revoked and not c.trusted:
                    since = self.outcomes.pairs(b.name, app, bad, confirmed=good, since=c.revoked_at)
                    c = carry_revocation(c, c, since)
            else:
                checked = live_check(replace(prev), self.outcomes.pairs(b.name, app, bad, confirmed=good,
                                                                        since=prev.fitted_at))
                ev = self.outcomes.evidence(b.name, app, bad, confirmed=good)[-1000:]
                n_pairs = sum(1 for _t, p, _y in ev if p is not None)
                if n_pairs < MIN_OUTCOMES:
                    if checked != prev:
                        self.cal.put(b.name, app, checked)
                        out[b.name] = checked
                    continue
                cut = len(ev) // 2
                older, newer = ev[:cut], ev[cut:]
                fit_on = [(p, y) for _t, p, y in older if p is not None]
                judge = [(p, y) for _t, p, y in newer if p is not None]
                c = calibrate(judge, prev.threshold or self.threshold, total=len(newer), fit_on=fit_on,
                              how=f"live outcomes ({n_pairs}; fit on older {len(fit_on)}, judged on newer {len(judge)})")
                if checked.revoked:
                    since = self.outcomes.pairs(b.name, app, bad, confirmed=good, since=checked.revoked_at)
                    c = carry_revocation(c, checked, since)
            if c != prev:
                self.cal.put(b.name, app, c)
            if c.trusted != prev.trusted:
                log.info("decision backend %s is now %s for %s (%s)", b.name,
                         "trusted" if c.trusted else "in shadow mode", app, c.revoked or c.how)
            out[b.name] = c
        return out

    def forget(self, app: str) -> None:
        """Drops everything learned about `app`: calibration entries for every backend ("*|app"), logged outcomes,
        cached heads, and anything pending. Part of `mickey forget <app>`."""
        self.cal.forget_app(app)
        self.outcomes.forget_app(app)
        for b in self.backends:
            f = getattr(b, "forget", None)
            if callable(f):
                try:
                    f(app)
                except Exception as e:  # noqa: BLE001
                    log.warning("decision backend %s could not forget %s: %s", b.name, app, e)
        with self._lock:
            self._pending = {k: v for k, v in self._pending.items() if v.get("app") != app}

    def drain(self, timeout: float = 2.0) -> None:
        """Waits briefly for background shadow decisions (used by tests and the benchmark)."""
        with self._lock:
            ts = list(self._threads)
        for t in ts:
            t.join(timeout)


def build_layer(cfg, store=None, audit=None) -> Optional[DecideLayer]:
    """Builds the layer from config: the local head always (when enabled), and the logits backend only when an
    endpoint is explicitly configured for it (screen text is sent there, so it's opt-in)."""
    dc = getattr(cfg, "decide", None)
    if dc is None or not dc.enabled:
        return None
    from .head import HeadDecider
    backends: list = []
    wanted = {x.strip() for x in str(dc.backends).split(",") if x.strip()}
    if "head" in wanted:
        backends.append(HeadDecider())
    if "logits" in wanted and dc.model and dc.base_url:
        from ..core.llm import LLMClient
        key = cfg.api_key(dc.api_key_env) if dc.api_key_env else ""
        from .logits import LogitDecider
        backends.append(LogitDecider(LLMClient(dc.base_url, dc.model, key, dc.timeout_s, 0), dc.max_options))
    if not backends:
        return None
    return DecideLayer(backends, threshold=dc.threshold, store=store, audit=audit)
