"""Calibration: making "0.9 confident" mean "right about 90% of the time" (the RLCD idea, applied after training).

We can't retrain an open model for calibration, but we can measure it. Every decision whose outcome becomes known is
logged as (raw confidence, was it right). A two-parameter Platt map, sigmoid(a·logit(p) + b), is then fitted per
backend and app. A backend may *act* only when its fitted calibration says it's precise at the acting threshold.
Until then it runs in shadow mode: it's asked, logged, and compared with what actually happened, but never obeyed.

Trust is judged on the *raw* confidences, never on the fitted map: the decisions whose raw confidence clears the
acting threshold must show a precision whose Wilson lower bound (two-sided 95% interval, z = 1.96) is at least
TRUST_PRECISION. The map can't change which points are judged, so fitting it can't buy trust (review H10). Acting uses
the same rule (raw ≥ threshold *and* calibrated ≥ threshold; see Calibration.acts), so every decision the backend may
act on belongs to the set that trust was measured on. With no mistakes at all this needs about 73 confident decisions.

The Platt map is fitted on smoothed targets ((N+ + 1)/(N+ + 2) and 1/(N- + 2), as Platt proposed), and stays the
identity until there are at least MIN_NEGATIVES wrong answers, so all-correct data can't push the intercept up until
a raw 0.3 reads as 0.99.

Metrics: ECE (expected calibration error, 10 equal-width bins) and Brier score.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Optional

from ..core.fsutil import replace_file
from ..core.log import data_dir, get_logger

log = get_logger("decide")

MIN_OUTCOMES = 20          # fewer than this and a fitted map is noise
TRUST_PRECISION = 0.95     # precision the backend needs on decisions above the acting threshold
TRUST_COVERAGE = 0.25      # ...on at least this share of decisions (otherwise it never helps)
TRUST_Z = 1.96             # Wilson score bound: the lower end of the two-sided 95% interval
MIN_NEGATIVES = 3          # fewer wrong answers than this and the map stays the identity
REVOKE_CLEAR = 10          # confident live outcomes in a row, all right, needed to lift a revocation


def _logit(p: float) -> float:
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def _sig(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-40.0, min(40.0, x))))


def wilson_lower(k: int, n: int, z: float = TRUST_Z) -> float:
    """Lower end of the Wilson score interval for k successes out of n."""
    if n <= 0:
        return 0.0
    p = k / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def fit_platt(pairs: list[tuple[float, bool]], iters: int = 100, l2: float = 1e-2) -> tuple[float, float]:
    """Damped Newton's method on the logistic loss, with a small pull towards the identity map (a=1, b=0).
    A backtracking line search keeps each step from overshooting (raw confidences near 1 have huge logits).
    Targets are Platt's smoothed ones, (N+ + 1)/(N+ + 2) for right answers and 1/(N- + 2) for wrong ones, so a run
    of all-correct answers can't drive the map to "everything is certain"."""
    a, b = 1.0, 0.0
    if not pairs:
        return a, b
    xs = [_logit(p) for p, _ in pairs]
    n_pos = sum(1 for _, y in pairs if y)
    n_neg = len(pairs) - n_pos
    t_pos, t_neg = (n_pos + 1) / (n_pos + 2), 1.0 / (n_neg + 2)
    ys = [t_pos if y else t_neg for _, y in pairs]

    def loss(a: float, b: float) -> float:
        tot = 0.5 * l2 * ((a - 1.0) ** 2 + b * b)
        for x, y in zip(xs, ys):
            z = a * x + b
            # log(1 + e^z) − y·z, computed stably
            tot += (z if z > 0 else 0.0) + math.log1p(math.exp(-abs(z))) - y * z
        return tot

    cur = loss(a, b)
    for _ in range(iters):
        ga, gb = l2 * (a - 1.0), l2 * b
        haa, hab, hbb = l2, 0.0, l2
        for x, y in zip(xs, ys):
            p = _sig(a * x + b)
            r, w = p - y, p * (1 - p)
            ga += r * x
            gb += r
            haa += w * x * x
            hab += w * x
            hbb += w
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        step = 1.0
        while step > 1e-4:
            na, nb = a - step * da, b - step * db
            nl = loss(na, nb)
            if nl <= cur:
                break
            step *= 0.5
        else:
            break
        moved = abs(na - a) + abs(nb - b)
        a, b, cur = na, nb, nl
        if moved < 1e-7:
            break
    return a, b


def apply_platt(p: float, a: float, b: float) -> float:
    return _sig(a * _logit(p) + b)


def ece(pairs: Iterable[tuple[float, bool]], bins: int = 10) -> Optional[float]:
    pairs = list(pairs)
    if not pairs:
        return None
    tot = 0.0
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        b = [(p, y) for p, y in pairs if lo <= p < hi or (i == bins - 1 and p == 1.0)]
        if b:
            conf = sum(p for p, _ in b) / len(b)
            acc = sum(1 for _, y in b if y) / len(b)
            tot += len(b) / len(pairs) * abs(conf - acc)
    return round(tot, 4)


def brier(pairs: Iterable[tuple[float, bool]]) -> Optional[float]:
    pairs = list(pairs)
    if not pairs:
        return None
    return round(sum((p - (1.0 if y else 0.0)) ** 2 for p, y in pairs) / len(pairs), 4)


def at_threshold(pairs: list[tuple[float, bool]], thr: float, total: Optional[int] = None) -> tuple[float, Optional[float]]:
    """(coverage, precision) of the decisions whose confidence is at least thr. Coverage is over `total` steps when
    given (all steps, including ones where the backend abstained), otherwise over the answered ones."""
    above = [y for p, y in pairs if p >= thr]
    denom = total if total else len(pairs)
    if not denom:
        return 0.0, None
    return len(above) / denom, (sum(above) / len(above) if above else None)


@dataclass
class Calibration:
    a: float = 1.0
    b: float = 0.0
    n: int = 0
    ece_raw: Optional[float] = None
    ece: Optional[float] = None
    coverage: float = 0.0
    precision: Optional[float] = None
    threshold: float = 0.85
    trusted: bool = False
    fitted_at: float = 0.0
    how: str = ""
    revoked: str = ""          # set when live outcomes contradict a held-out trust decision
    revoked_at: float = 0.0    # when it was revoked: only evidence gathered after this can lift it
    earned: bool = False       # what the data fit alone said (before any revocation)
    precision_lb: Optional[float] = None   # Wilson lower bound of `precision`
    model_hash: str = ""       # the exact model this was measured on (the head's weights); empty for none
    model_at: float = 0.0      # ...and when that model was trained

    def apply(self, p: float) -> float:
        return apply_platt(p, self.a, self.b) if self.n >= MIN_OUTCOMES else p

    def acts(self, p: float, threshold: Optional[float] = None) -> bool:
        """Would a raw confidence p be in the acting band? Both the raw and the calibrated value must clear the
        threshold, so acting stays inside the set of decisions trust was judged on."""
        thr = max(self.threshold, threshold or 0.0)
        return p >= thr and self.apply(p) >= thr


def calibrate(pairs: list[tuple[float, bool]], threshold: float, how: str = "", total: Optional[int] = None,
              fit_on: Optional[list[tuple[float, bool]]] = None) -> Calibration:
    """Fits the map and decides trust. `pairs` must be out-of-sample predictions (held-out episodes or live outcomes).
    `total` is the number of steps they came from, abstentions included, so coverage means "share of all steps".
    With `fit_on`, the map is fitted on those pairs (e.g. older outcomes) and `pairs` are only judged.
    Trust is decided on raw-threshold decisions: Wilson lower bound of their precision ≥ TRUST_PRECISION, and
    coverage ≥ TRUST_COVERAGE."""
    fit = pairs if fit_on is None else fit_on
    c = Calibration(n=len(fit), threshold=threshold, fitted_at=time.time(), how=how, ece_raw=ece(pairs))
    if len(pairs) < MIN_OUTCOMES:
        return c
    if len(fit) >= MIN_OUTCOMES and sum(1 for _, y in fit if not y) >= MIN_NEGATIVES:
        c.a, c.b = fit_platt(fit)
    cal = [(c.apply(p), y) for p, y in pairs]
    c.ece = ece(cal)
    above = [y for p, y in pairs if c.acts(p)]
    c.coverage = len(above) / max(total or 0, len(pairs))
    c.precision = sum(above) / len(above) if above else None
    c.precision_lb = round(wilson_lower(sum(above), len(above)), 4) if above else None
    c.trusted = bool(c.precision_lb is not None and c.precision_lb >= TRUST_PRECISION and c.coverage >= TRUST_COVERAGE)
    c.earned = c.trusted
    return c


def revocation_cleared(c: Calibration, pairs: list[tuple[float, bool]]) -> bool:
    """Live evidence gathered since a revocation (shadow outcomes count: the backend is still asked) lifts it only when
    the last REVOKE_CLEAR decisions in the acting band were all right."""
    above = [y for p, y in pairs if c.acts(p)]
    return len(above) >= REVOKE_CLEAR and all(above[-REVOKE_CLEAR:])


def carry_revocation(new: Calibration, prev: Calibration, pairs_since_revoked: list[tuple[float, bool]]) -> Calibration:
    """A refit or a retrain never wipes a revocation by itself (review: a revoked head regained trust on retrain).
    `new` stays untrusted, with the old reason, until revocation_cleared() on evidence since `prev.revoked_at`."""
    if not prev.revoked:
        return new
    if new.earned and revocation_cleared(new, pairs_since_revoked):
        new.revoked, new.revoked_at, new.trusted = "", 0.0, True
        new.fitted_at = time.time()   # live_check starts afresh: the mistakes that caused the revocation are spent
        new.how = (new.how + " · revocation lifted by live outcomes").strip(" ·")
        return new
    new.revoked, new.revoked_at, new.trusted = prev.revoked, prev.revoked_at or time.time(), False
    return new


_FILE_LOCK = threading.RLock()
_FIELDS = set(Calibration.__dataclass_fields__)


def _parse(raw) -> dict[str, Calibration]:
    """Each entry on its own: one bad or older-format entry is dropped, never the whole file. Unknown keys (written
    by a newer version) are ignored."""
    out: dict[str, Calibration] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        try:
            out[k] = _coerce(Calibration(**{f: x for f, x in v.items() if f in _FIELDS}))
        except (TypeError, ValueError):
            continue
    return out


def _coerce(c: Calibration) -> Calibration:
    """Raises on a field of the wrong type (a dataclass doesn't check), so a malformed entry is dropped alone."""
    for f in ("a", "b", "coverage", "threshold", "fitted_at", "revoked_at", "model_at"):
        setattr(c, f, float(getattr(c, f)))
    for f in ("ece_raw", "ece", "precision", "precision_lb"):
        v = getattr(c, f)
        setattr(c, f, None if v is None else float(v))
    if isinstance(c.n, bool) or not isinstance(c.n, (int, float)):
        raise TypeError("n")
    c.n = int(c.n)
    for f in ("trusted", "earned"):
        if not isinstance(getattr(c, f), bool):
            raise TypeError(f)
    for f in ("how", "revoked", "model_hash"):
        if not isinstance(getattr(c, f), str):
            raise TypeError(f)
    return c


class CalibrationStore:
    """calibration.json: {"<backend>|<app>": Calibration}. Thread-safe, rewritten on every update."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or (data_dir() / "decide" / "calibration.json")
        self._lock = threading.Lock()
        self._d: dict[str, Calibration] = self._read()

    def get(self, backend: str, app: str) -> Calibration:
        return self._d.get(f"{backend}|{app}") or Calibration()

    def _read(self) -> dict[str, Calibration]:
        try:
            return _parse(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return {}

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({k: asdict(v) for k, v in self._d.items()}, indent=1), encoding="utf-8")
        replace_file(tmp, self.path)

    def put(self, backend: str, app: str, c: Calibration) -> None:
        """Merges with what's on disk first, so two writers (a retrain and an end-of-run refit) only ever replace
        their own entry."""
        with _FILE_LOCK:
            self._d = {**self._d, **self._read()}
            self._d[f"{backend}|{app}"] = c
            self._write()

    def forget_app(self, app: str) -> int:
        """Drops every backend's entry for `app` ("*|app"), in memory and on disk. Returns how many were removed."""
        with _FILE_LOCK:
            disk = self._read()
            self._d = {**self._d, **disk}
            gone = [k for k in self._d if k.split("|", 1)[-1] == app]
            for k in gone:
                self._d.pop(k, None)
            if gone or disk:
                self._write()
            return len(gone)

    def all(self) -> dict[str, Calibration]:
        return dict(self._d)


class OutcomeLog:
    """outcomes.jsonl: one line per decision whose outcome is known: did the backend's choice match what was done,
    and did that step verify. Shadow-mode decisions count too, so a backend earns trust without ever acting."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or (data_dir() / "decide" / "outcomes.jsonl")
        self._lock = threading.Lock()

    def add(self, backend: str, app: str, episode: int, conf: float, correct: bool, acted: bool,
            source: str = "", rejected: bool = False) -> None:
        """`source` is what decided the step (llm, memory, replay, world, decide). `rejected` marks a step the layer
        chose that the user declined or stopped, or the gate blocked: evidence that needs no confirmation."""
        rec = {"backend": backend, "app": app, "episode": episode, "conf": round(float(conf), 4),
               "correct": bool(correct), "acted": bool(acted), "source": source, "rejected": bool(rejected),
               "ts": round(time.time(), 1)}
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
            except OSError as e:
                log.warning("could not log a decision outcome: %s", e)

    def add_abstain(self, backend: str, app: str, episode: int, source: str = "") -> None:
        """A step the backend was asked about and declined to answer actionably: it counts towards coverage's
        denominator (the share of all steps it could act on), never as right or wrong."""
        rec = {"backend": backend, "app": app, "episode": episode, "abstain": True, "source": source,
               "ts": round(time.time(), 1)}
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
            except OSError as e:
                log.warning("could not log a decision outcome: %s", e)

    def forget_app(self, app: str) -> int:
        """Removes every outcome line for `app`. Returns how many were removed."""
        with self._lock:
            try:
                lines = self.path.read_text(encoding="utf-8").splitlines()
            except OSError:
                return 0
            keep, gone = [], 0
            for line in lines:
                try:
                    r = json.loads(line)
                except ValueError:
                    keep.append(line)
                    continue
                if isinstance(r, dict) and r.get("app") == app:
                    gone += 1
                else:
                    keep.append(line)
            if gone:
                tmp = self.path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
                tmp.write_text("".join(x + "\n" for x in keep), encoding="utf-8")
                replace_file(tmp, self.path)
            return gone

    def records(self, backend: str, app: str) -> list[dict]:
        out = []
        try:
            with self.path.open(encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("backend") == backend and r.get("app") == app:
                        out.append(r)
        except OSError:
            pass
        return out

    def evidence(self, backend: str, app: str, bad_episodes: set[int] = frozenset(),
                 confirmed: Optional[set[int]] = None, since: float = 0.0) -> list[tuple[float, Optional[float], bool]]:
        """Outcomes usable as evidence, oldest first, as (ts, conf or None for an abstention, correct):
          * rejections always count (as wrong);
          * other outcomes count only from episodes the user confirmed (👍) when `confirmed` is given (a step that
            merely "verified" may still have clicked the wrong row), never from 👎 episodes;
          * steps decided by replay, memory or the world model are skipped: those come from the same demonstrations
            the head was trained on, so agreeing with them proves nothing.
        Abstentions follow the same rules; they only count towards coverage's denominator."""
        out: list[tuple[float, Optional[float], bool]] = []
        for r in self.records(backend, app):
            ts = float(r.get("ts", 0) or 0)
            if ts < since:
                continue
            ep = r.get("episode")
            if r.get("rejected") and not r.get("abstain"):
                out.append((ts, float(r["conf"]), False))
                continue
            if ep in bad_episodes or r.get("source") in LEAKY_SOURCES:
                continue
            if confirmed is not None and ep not in confirmed:
                continue
            if r.get("abstain"):
                out.append((ts, None, False))
            else:
                try:
                    out.append((ts, float(r["conf"]), bool(r["correct"])))
                except (KeyError, TypeError, ValueError):
                    continue
        return out

    def pairs(self, backend: str, app: str, bad_episodes: set[int] = frozenset(),
              confirmed: Optional[set[int]] = None, since: float = 0.0) -> list[tuple[float, bool]]:
        """(conf, correct) of the evidence (see evidence()), oldest first, abstentions left out."""
        return [(c, y) for _ts, c, y in self.evidence(backend, app, bad_episodes, confirmed, since) if c is not None]

    def total(self, backend: str, app: str, bad_episodes: set[int] = frozenset(),
              confirmed: Optional[set[int]] = None, since: float = 0.0) -> int:
        """Steps the backend was scored on under the same rules as pairs(), abstentions included: the real
        denominator for coverage."""
        return len(self.evidence(backend, app, bad_episodes, confirmed, since))


LEAKY_SOURCES = {"replay", "memory", "world"}
LIVE_REVOKE_MIN = 10        # live outcomes needed before they can overrule held-out trust


def live_check(c: Calibration, pairs: list[tuple[float, bool]]) -> Calibration:
    """Live outcomes can take held-out trust away, never grant it. `pairs` should be the evidence gathered since this
    calibration was fitted (so a retrained head starts with a clean slate). Two confident mistakes, or precision
    below the bar over 10+ confident decisions, sends the backend back to shadow mode."""
    if not c.trusted:
        return c
    above = [y for p, y in pairs if c.acts(p)]
    wrong = sum(1 for y in above if not y)
    if wrong >= 2:
        c.trusted, c.revoked = False, f"{wrong} confident mistakes in live use"
    elif len(above) >= LIVE_REVOKE_MIN and (len(above) - wrong) / len(above) < TRUST_PRECISION:
        c.trusted, c.revoked = False, f"live precision {(len(above) - wrong) / len(above):.2f} on {len(above)} decisions"
    if c.revoked and not c.revoked_at:
        c.revoked_at = time.time()
    return c


def episode_sets(store, app: str) -> tuple[set[int], set[int]]:
    """(👎 episodes, 👍 episodes) of an app: which live outcomes count as evidence."""
    bad: set[int] = set()
    good: set[int] = set()
    if store is not None:
        for e in store.episodes(app):
            if e["success"] == 0:
                bad.add(e["id"])
            elif e["success"] == 1:
                good.add(e["id"])
    return bad, good


def forget_app(app: str, cal_path: Optional[Path] = None, outcomes_path: Optional[Path] = None) -> int:
    """Part of `mickey forget <app>`: drops the app's calibration entries for every backend and its logged
    outcomes, so nothing earned (or revoked) before survives. Returns the number of calibration entries removed."""
    n = CalibrationStore(cal_path).forget_app(app)
    OutcomeLog(outcomes_path).forget_app(app)
    return n
