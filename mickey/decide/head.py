"""A local decision head: a pointer scorer trained on the user's confirmed runs (the Laya / GLiNER / Strands idea).

Encoder-style classifiers answer "which of these options?" in one pass by scoring every option against the context
and taking a softmax, instead of generating text. This does the same with no model download. Each option (a candidate
element, or "something else") gets a sparse vector of hashed features:

  * task word × element word         ("export" ↔ "Export PDF")
  * screen title word × element word ("Invoices" screen ↔ the row the user picked)
  * slot match: does the element contain a number that the task names? ("INV-1002" vs the INV-1001 row)
  * role, coarse position, and screen flags (an empty field, a dialog)

A linear scorer over these, trained with softmax cross-entropy, picks one option in about a millisecond on a CPU.
It's per app, and is retrained after every 👍. It is only obeyed once calibrate.py says it's earned trust.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import replace as _dc_replace
from pathlib import Path
from typing import Optional

import numpy as np

from ..core.fsutil import replace_file
from ..core.log import data_dir, get_logger
from ..core.types import Element, Observation, Rect, WindowInfo
from ..memory.store import Store, Transition
from ..perception.ids import literal_name, normalize_name
from ..world.features import _h, _tokens
from .options import MAX_ELEMENTS, Decision, Option, build_options, option_key, task_tokens, _num

log = get_logger("decide.head")

DIM = 1 << 15
FAMILIAR = 0.2          # the same bar the memory baseline uses for borrowing a stored step


def head_path(app: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in app)
    return data_dir() / "decide" / f"head_{safe}.npz"


_TRAIN_LOCKS: dict[str, threading.Lock] = {}
_TRAIN_LOCKS_GUARD = threading.Lock()


def train_lock(app: str) -> threading.Lock:
    """One retrain per app at a time (two 👍 in a row must not interleave train → calibrate → save)."""
    with _TRAIN_LOCKS_GUARD:
        return _TRAIN_LOCKS.setdefault(app, threading.Lock())


def serve_obs(obs: Observation) -> Observation:
    """The observation as the store keeps it: only the first MAX_ELEMENTS elements are stored, so the head must see
    the same list at runtime (no train/serve skew in positions, flags or candidates)."""
    if len(obs.elements) <= MAX_ELEMENTS:
        return obs
    return _dc_replace(obs, elements=list(obs.elements[:MAX_ELEMENTS]))


def forget_head(app: str) -> bool:
    """Removes an app's trained decision head (part of `mickey forget`)."""
    p = head_path(app)
    try:
        p.unlink()
        return True
    except FileNotFoundError:
        return False


def _context(task: str, obs: Observation, cards=None) -> dict:
    """`cards` is a CardBook (or anything with `lookup(app, element, title)`): what each control did before."""
    words, nums = task_tokens(task)
    title = obs.window.title if obs.window else ""
    flags = []
    if any(e.role == "dialog" for e in obs.elements):
        flags.append("dialog")
    if any(e.role in ("edit", "combobox") and e.enabled and not (e.value or "").strip() for e in obs.elements):
        flags.append("empty_edit")
    foc = next((e for e in obs.elements if e.focused), None)
    if foc is not None:
        flags.append(f"focus_{foc.role}")
    # Position is relative to the elements' bounding box, not the window: the store keeps elements but not the
    # window rectangle, and the features must be computed the same way in training and at runtime.
    els = obs.elements
    box = Rect(min(e.rect.left for e in els), min(e.rect.top for e in els), max(e.rect.right for e in els),
               max(e.rect.bottom for e in els)) if els else None
    return {"words": sorted(words), "nums": nums, "title": _tokens(title)[:6], "flags": flags, "win": box,
            "cards": cards, "app": obs.window.key() if obs.window else "", "raw_title": title}


def card_features(el: Element, ctx: dict, add) -> None:
    """What the control did the last times it was used, as features. This lets the head pick a control by its effect
    ("opens a form with New Invoice") and not only by its label, which is how it copes with a button called "..." or
    "OK 2". A card needs two observations and 60% agreement to count; a destructive control is flagged so the head
    can learn to be careful, but acting on it is still left to the gate."""
    book = ctx.get("cards")
    if book is None:
        return
    c = book.lookup(ctx["app"], el, ctx.get("raw_title", ""))
    if c is None or c.n < 2 or c.top() is None or c.confidence() < 0.6:
        return
    e = c.top().effect
    words = set(ctx["words"])
    toks: set[str] = set()
    for n in e.appeared:
        role, _, name = n.partition(":")
        if role in ("button", "edit", "tab", "menuitem", "dialog", "checkbox", "combobox", "link", "radio", "list"):
            toks.update(t for t in _tokens(name) if t != "#")
    dest = set(_tokens(e.title)) - {"#"} if e.title_changed else set()
    for w in words:
        for t in sorted(toks)[:12]:
            add(f"fx|{w}|{t}", 0.5)
        for t in sorted(dest)[:6]:
            add(f"fd|{w}|{t}", 0.7)
    if words and (toks or dest):
        add("fx_overlap", len(words & (toks | dest)) / len(words))
    if e.title_changed:
        add("fx_nav")
    elif e.container:
        add("fx_open")
    elif e.empty:
        add("fx_none")
    if c.risk == "destructive":
        add("fx_risky")


def option_features(opt: Option, ctx: dict) -> dict[str, float]:
    f: dict[str, float] = {}

    def add(k: str, v: float = 1.0) -> None:
        f[k] = f.get(k, 0.0) + v

    if opt.kind != "click":
        tag = opt.kind.upper()
        add(tag)
        for t in ctx["title"]:
            add(f"{tag}|ti|{t}")
        for fl in ctx["flags"]:
            add(f"{tag}|fl|{fl}")
        for w in ctx["words"]:
            add(f"{tag}|tw|{w}", 0.5)
        return f
    el = opt.element
    toks = _tokens(el.name or el.value) or ["_"]
    add(f"r|{el.role}")
    n = max(1.0, len(toks) * max(1, len(ctx["words"]))) ** 0.5
    for w in ctx["words"]:
        for t in toks:
            add(f"tx|{w}|{t}", 1.0 / n)
    for ti in ctx["title"]:
        add(f"tr|{ti}|{el.role}")
        for t in toks:
            add(f"ti|{ti}|{t}", 0.7 / len(toks) ** 0.5)
    words = set(ctx["words"])
    etoks = set(normalize_name(el.name or el.value).split())
    if words and etoks:
        add("overlap", len(words & etoks) / len(etoks))
    el_nums = set(_num.findall(literal_name(el.name or el.value)))
    if ctx["nums"] and el_nums:
        add("num_hit" if el_nums & ctx["nums"] else "num_miss")
    for fl in ctx["flags"]:
        add(f"fl|{fl}|{el.role}")
    card_features(el, ctx, add)
    w = ctx["win"]
    if w is not None and w.width and w.height:
        cx, cy = el.center
        add(f"pos|{int(3 * (cx - w.left) / w.width)}|{int(3 * (cy - w.top) / w.height)}", 0.5)
    return f


def _encode(feats: dict[str, float]) -> tuple[np.ndarray, np.ndarray]:
    idx = np.empty(len(feats), np.int64)
    val = np.empty(len(feats), np.float32)
    for i, (k, v) in enumerate(feats.items()):
        j, s = _h(k, DIM)
        idx[i], val[i] = j, s * v
    return idx, val


class Example:
    """One step: all options' sparse features, flattened, plus which option was the right one."""
    __slots__ = ("idx", "val", "seg", "n", "y", "keys")

    def __init__(self, options: list[Option], ctx: dict, y: Optional[int]):
        idxs, vals, segs = [], [], []
        for i, o in enumerate(options):
            a, b = _encode(option_features(o, ctx))
            idxs.append(a)
            vals.append(b)
            segs.append(np.full(len(a), i, np.int64))
        self.idx = np.concatenate(idxs) if idxs else np.zeros(0, np.int64)
        self.val = np.concatenate(vals) if vals else np.zeros(0, np.float32)
        self.seg = np.concatenate(segs) if segs else np.zeros(0, np.int64)
        self.n = len(options)
        self.y = y
        self.keys = [o.key() for o in options]


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max()
    e = np.exp(z)
    return e / e.sum()


class DecisionHead:
    def __init__(self):
        self.w = np.zeros(DIM, np.float32)
        self.n_train = 0
        self.trained_at = 0.0
        self.tasks: list[str] = []      # the tasks it learned from: a task with an unseen intent must not borrow them
        self._digest = ""

    def digest(self) -> str:
        """Identifies these exact weights (and training time): a calibration is only valid for the head it measured."""
        if not self._digest:
            hh = hashlib.blake2s(digest_size=12)
            hh.update(np.ascontiguousarray(self.w + np.float32(0.0)).tobytes())   # +0.0 folds -0.0 (not saved)
            hh.update(repr(round(self.trained_at, 6)).encode())
            self._digest = hh.hexdigest()
        return self._digest

    def logits(self, ex: Example) -> np.ndarray:
        return np.bincount(ex.seg, weights=self.w[ex.idx] * ex.val, minlength=ex.n)

    def probs(self, ex: Example) -> np.ndarray:
        return _softmax(self.logits(ex))

    def fit(self, examples: list[Example], epochs: int = 40, lr: float = 0.5, l2: float = 1e-4, seed: int = 0) -> float:
        """Softmax cross-entropy with AdaGrad on the sparse weights. Returns the final mean training loss."""
        ex = [e for e in examples if e.y is not None and e.n > 1]
        self.w[:] = 0
        self._digest = ""
        if not ex:
            return float("nan")
        g2 = np.full(DIM, 1e-6, np.float32)
        rng = np.random.default_rng(seed)
        loss = 0.0
        for _ in range(epochs):
            loss = 0.0
            for i in rng.permutation(len(ex)):
                e = ex[i]
                p = self.probs(e)
                loss -= float(np.log(p[e.y] + 1e-9))
                d = p.copy()
                d[e.y] -= 1.0
                g = np.zeros(DIM, np.float32)
                np.add.at(g, e.idx, (d[e.seg] * e.val).astype(np.float32))
                touched = np.unique(e.idx)
                g[touched] += l2 * self.w[touched]
                g2[touched] += g[touched] ** 2
                self.w[touched] -= lr * g[touched] / np.sqrt(g2[touched])
            loss /= len(ex)
        self.n_train = len(ex)
        self.trained_at = time.time()
        self._digest = ""
        return loss

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        nz = np.nonzero(self.w)[0]
        # a unique temp name per process and thread: two writers never share (and corrupt) one temp file
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp, "wb") as f:
                np.savez_compressed(f, idx=nz.astype(np.int64), w=self.w[nz],
                                    meta=np.frombuffer(json.dumps({"dim": DIM, "n": self.n_train, "at": self.trained_at,
                                                                   "tasks": self.tasks[:500]}).encode(), np.uint8))
            replace_file(tmp, path)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    @staticmethod
    def load(path: Path) -> "DecisionHead":
        with np.load(path) as d:          # closes the file (an NpzFile left open leaks a handle per load)
            meta = json.loads(bytes(d["meta"]).decode())
            if meta.get("dim") != DIM:
                raise ValueError("decision head was saved with a different feature size")
            h = DecisionHead()
            h.w[d["idx"]] = d["w"]
        h.n_train, h.trained_at = int(meta.get("n", 0)), float(meta.get("at", 0.0))
        h.tasks = list(meta.get("tasks") or [])
        h._digest = ""
        return h

    def familiarity(self, task: str) -> float:
        """How close the task is to one it was trained on (memory's task_sim: 0 when the intent differs, e.g.
        "delete invoice" vs "export invoice"). The head learned screens → clicks *for those intents* only."""
        from ..memory.baseline import task_sim
        return max((task_sim(task, t) for t in self.tasks), default=0.0)


# --- training data from the store ---------------------------------------------------------------------------
def transition_obs(t: Transition) -> Observation:
    """Rebuilds the observation a stored step was decided on (its element list, title and an approximate window)."""
    els = [Element.from_dict(d) for d in t.elements]
    if els:
        l = min(e.rect.left for e in els) - 10
        tp = min(e.rect.top for e in els) - 40
        r = max(e.rect.right for e in els) + 10
        b = max(e.rect.bottom for e in els) + 10
        rect = Rect(l, tp, max(r, l + 200), max(b, tp + 150))
    else:
        rect = Rect(0, 0, 800, 600)
    return Observation(window=WindowInfo(t.app, t.title, t.app, rect), elements=els, cursor=(0, 0))


def truth_index(t: Transition, options: list[Option], obs: Optional[Observation] = None) -> Optional[int]:
    """Which option the user's confirmed step corresponds to: the clicked element's option (matched by key, so a
    click on any of several identical rows maps to their shared option), or "other" for anything else."""
    a = t.action
    if a.get("type") == "click" and a.get("target"):
        el = obs.by_id(a["target"]) if obs is not None else None
        if el is None:
            el = next((o.element for o in options if o.kind == "click" and o.element.id == a["target"]), None)
        if el is None:
            return None
        key = option_key("click", el)
        return next((i for i, o in enumerate(options) if o.key() == key), None)   # None: not a candidate, don't teach
    if a.get("type") == "done":
        return next((i for i, o in enumerate(options) if o.kind == "done"), None)
    return next((i for i, o in enumerate(options) if o.kind == "other"), None)


def step_options(obs: Observation) -> list[Option]:
    # The store has no element list for the screen after the last step, so the head can't learn "done";
    # stopping stays with memory and the planner.
    return build_options(obs, with_done=False)


FOLDS = 4


def task_fold(task: str) -> int:
    """Folds are by task, not by episode: every run of the same task (a repeat, a replay) lands in the same fold, so a
    duplicate can't carry the answer into its twin's features."""
    import hashlib
    norm = " ".join((task or "").lower().split())
    return hashlib.blake2s(norm.encode(), digest_size=2).digest()[0] % FOLDS


def _fold_books(history: list, exclude: frozenset, tasks: Optional[dict] = None) -> dict[int, object]:
    """Button cards as they would have been *without* one fold of tasks. A step's own task is left out of the cards its
    features come from, so a card can't hand the head the answer it's being trained on."""
    from ..memory.cards import CardBook
    tasks = tasks or {}
    eps = {t.episode for t in history}
    return {k: CardBook.build(history, frozenset(exclude) | frozenset(e for e in eps
                                                                       if task_fold(tasks.get(e, str(e))) == k))
            for k in range(FOLDS)}


def examples_for(store: Store, app: str, tasks: dict[int, str], exclude_episodes: frozenset = frozenset()) -> list[Example]:
    out = []
    history = store.history(app)
    books = _fold_books(history, frozenset(exclude_episodes), tasks) if any(t.next_elements is not None for t in history) \
        else {}
    for t in store.training(app):
        if t.episode in exclude_episodes:
            continue
        obs = transition_obs(t)
        opts = step_options(obs)
        y = truth_index(t, opts, obs)
        if y is None:
            continue
        out.append(Example(opts, _context(tasks.get(t.episode, ""), obs,
                                          books.get(task_fold(tasks.get(t.episode, str(t.episode))))), y))
    return out


def train_head(store: Store, app: str, exclude_episodes=frozenset(), save: bool = True,
               epochs: int = 40) -> Optional[DecisionHead]:
    tasks = {e["id"]: e["task"] for e in store.episodes(app)}
    exclude_episodes = frozenset(exclude_episodes)
    ex = examples_for(store, app, tasks, exclude_episodes)
    if len(ex) < 6:
        return None
    h = DecisionHead()
    loss = h.fit(ex, epochs=epochs)
    used = {t.episode for t in store.training(app)} - exclude_episodes
    h.tasks = sorted({tasks[e] for e in used if e in tasks})
    log.info("trained decision head for %s on %d steps (loss %.3f)", app, len(ex), loss)
    if save:
        h.save(head_path(app))
    return h


def loeo_pairs(store: Store, app: str, epochs: int = 40) -> tuple[list[tuple[float, bool]], dict]:
    """Held-out predictions: (confidence of the actionable answer, was it right) for calibration and trust. Each
    episode is predicted by a head trained without it *and without every other run of the exact same task*, so
    repeating one task ten times can't inflate trust. Also returns accuracy and coverage over all held-out steps
    (abstaining counts as no answer)."""
    # newest 30 episodes at most: held-out training is one fit per episode, and this runs after every 👍
    from ..memory.cards import CardBook
    hist = store.history(app)
    eps = [e for e in store.episodes(app) if e["success"] == 1 or (e["source"] == "demo" and e["success"] != 0)][:30]
    tasks = {e["id"]: e["task"] for e in store.episodes(app)}
    pairs: list[tuple[float, bool]] = []
    steps = correct = answered = 0
    lat: list[float] = []
    norm = {e["id"]: " ".join(e["task"].lower().split()) for e in store.episodes(app)}
    for ep in eps:
        same = {i for i, t in norm.items() if t == norm[ep["id"]]}
        h = train_head(store, app, exclude_episodes=same, save=False, epochs=epochs)
        held_cards = CardBook.build(hist, frozenset(same))
        # only verified steps are labels: a failed step's click is not "the right answer"
        held = [t for t in store.episode(ep["id"]) if t.next_state is not None and t.ok]
        for t in held:
            steps += 1
            if h is None:
                continue
            obs = transition_obs(t)
            opts = step_options(obs)
            y = truth_index(t, opts, obs)
            t0 = time.perf_counter()
            p = h.probs(Example(opts, _context(tasks.get(ep["id"], ""), obs, held_cards), None))
            lat.append((time.perf_counter() - t0) * 1000)
            i = int(p.argmax())
            if not (opts[i].kind == "click" and opts[i].dups == 1) or h.familiarity(tasks.get(ep["id"], "")) < FAMILIAR:
                continue
            answered += 1
            ok = y is not None and i == y
            correct += ok
            pairs.append((float(p[i]), bool(ok)))
    stats = {"steps": steps, "accuracy": round(correct / steps, 3) if steps else None,
             "coverage": round(answered / steps, 3) if steps else None,
             "precision": round(correct / answered, 3) if answered else None,
             "median_ms": round(float(np.median(lat)), 2) if lat else None, "episodes": len(eps)}
    return pairs, stats


class HeadDecider:
    """The Decider interface over the per-app decision head."""
    name = "head"
    inline = True       # cheap enough to run on every step, even in shadow mode

    def __init__(self, cards=None):
        self._heads: dict[str, Optional[DecisionHead]] = {}
        self._mtime: dict[str, float] = {}
        self._from_file: set[str] = set()       # heads that came from disk (dropped when the file goes away)
        self._bad: dict[str, float] = {}        # app -> mtime of a file that failed to load (not retried until it changes)
        self._lock = threading.Lock()
        self.cards = cards          # the agent's live CardBook, so the head sees what controls did in this session too

    def attach_cards(self, cards) -> None:
        self.cards = cards

    def set_head(self, app: str, h: Optional[DecisionHead]) -> None:
        """Pins a head in memory (a benchmark, or a retrain that hasn't been saved). It's kept even with no file."""
        with self._lock:
            self._heads[app] = h
            self._mtime[app] = time.time()
            self._from_file.discard(app)
            self._bad.pop(app, None)

    def forget(self, app: str) -> None:
        """Drops everything cached for `app` (part of `mickey forget`)."""
        with self._lock:
            self._heads.pop(app, None)
            self._mtime.pop(app, None)
            self._from_file.discard(app)
            self._bad.pop(app, None)

    def head(self, app: str) -> Optional[DecisionHead]:
        p = head_path(app)
        try:
            mt = p.stat().st_mtime
        except OSError:
            with self._lock:
                if app in self._from_file:          # the file was deleted (forget): its head must go too
                    self._heads.pop(app, None)
                    self._mtime.pop(app, None)
                    self._from_file.discard(app)
                self._bad.pop(app, None)
                return self._heads.get(app)
        with self._lock:
            if self._bad.get(app) == mt:
                return self._heads.get(app)         # the same corrupt file: don't reload it on every step
            stale = app not in self._heads or mt > self._mtime.get(app, 0)
        if stale:
            try:
                h = DecisionHead.load(p)            # slow part, outside the lock
            except Exception as e:  # noqa: BLE001
                log.warning("could not load decision head %s: %s", p, e)
                with self._lock:
                    self._bad[app] = mt
                    if app in self._from_file:      # never keep serving the head this file replaced
                        self._heads.pop(app, None)
                        self._from_file.discard(app)
                    self._heads.setdefault(app, None)
                return self._heads.get(app)
            with self._lock:
                if mt > self._mtime.get(app, 0):    # a newer head set meanwhile (a retrain) is never overwritten
                    self._heads[app] = h
                    self._mtime[app] = mt
                    self._from_file.add(app)
                    self._bad.pop(app, None)
        return self._heads.get(app)

    def available(self, app: str) -> bool:
        return self.head(app) is not None

    def decide(self, task: str, obs: Observation) -> Optional[Decision]:
        if obs.window is None:
            return None
        h = self.head(obs.window.key())
        if h is None:
            return None
        t0 = time.perf_counter()
        obs = serve_obs(obs)
        opts = step_options(obs)
        if len(opts) < 2:
            return None
        p = h.probs(Example(opts, _context(task, obs, self.cards), None))
        fam = h.familiarity(task)
        return Decision(opts, [float(x) for x in p], self.name, (time.perf_counter() - t0) * 1000,
                        f"{len(opts)} options, task familiarity {fam:.2f}",
                        {"familiar": fam >= FAMILIAR, "familiarity": round(fam, 3), "model": h.digest()})


def train_and_calibrate(store: Store, app: str, threshold: float = 0.85, epochs: int = 40, cal_store=None,
                        save: bool = True, outcomes=None):
    """Trains the app's head on everything, and calibrates it on held-out predictions, so trust comes from data the
    head never saw. Returns (Calibration, stats, head), or None if there's too little data.

    Order matters (review H11): train in memory → calibrate → write the calibration (bound to this head's hash) →
    only then save the head. Until the new head is on disk the stored calibration names a head that isn't there yet,
    so the layer refuses to act; the old head never acts under the new head's trust, nor the new under the old.
    A revocation carries over to the new head until live outcomes since the revocation lift it.
    One retrain per app runs at a time."""
    from .calibrate import CalibrationStore, OutcomeLog, calibrate, carry_revocation, episode_sets
    cs = cal_store or CalibrationStore()
    with train_lock(app):
        h = train_head(store, app, epochs=epochs, save=False)
        if h is None:
            return None
        pairs, stats = loeo_pairs(store, app, epochs=epochs)
        c = calibrate(pairs, threshold, how=f"held-out episodes ({stats['episodes']})", total=stats["steps"])
        c.model_hash, c.model_at = h.digest(), h.trained_at
        prev = CalibrationStore(cs.path).get("head", app)
        if prev.revoked:
            ol = outcomes or OutcomeLog(cs.path.parent / "outcomes.jsonl")
            bad, good = episode_sets(store, app)
            c = carry_revocation(c, prev, ol.pairs("head", app, bad, confirmed=good, since=prev.revoked_at))
        cs.put("head", app, c)
        if save:
            h.save(head_path(app))
        return c, stats, h
