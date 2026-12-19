"""Muscle memory, bigger: shortcuts and short chains that have worked every time.

`reflex.py` remembers where one button is. Two more things people do without thinking:

  * a **shortcut habit**: "save as" has always been answered with ctrl+s in this app, so next time Mickey presses it
    without reading the screen.
  * a **chain habit**: "open save as" has always been two clicks (File, then Save As...), so next time they run as
    one move, each click checked against what that button looked like last time.

Both are learned only from tasks that finished with a verified result, only for a task phrase that was repeated many
times the same way, and both stop counting from zero if anything about them changes. They never store typed text or
screenshots: a task phrase (digits masked, secrets removed), a key combo or control names, places and 64-bit looks.
Nothing destructive is ever remembered, and every use still goes through the safety gate (agent/habit_path.py).
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Optional

from ..core.log import get_logger
from .cards import risk_of, title_key
from .reflex import LOOK_BITS, MOVE_PX, FIRE_ROLES, anchor_gap, detail, look_gap, MIN_DETAIL


class _Blind:
    """Keys and button names a habit must never press without seeing the screen (Enter, Delete, "Yes", "Continue"...).
    Looked up lazily: the gate lives in agent/, which imports this module."""

    @staticmethod
    def word(label: str) -> str:
        from ..agent.safety import answer_word
        return answer_word(label)

    def __contains__(self, item) -> bool:
        from ..agent.safety import DIALOG_ANSWERS, RISKY_KEYS
        return item in RISKY_KEYS or item in DIALOG_ANSWERS


_NEVER_BLIND = _Blind()

log = get_logger("habits")

DECAY = 0.9
HOT_N = 2.5            # three clean repeats in a row (1 + .9 + .81)
HOT_OK = 0.95
MAX_TITLES = 6
MAX_CHAIN = 4          # a chain is 2 to 4 clicks; longer is a program, not a reflex
MAX_PHRASE = 60

_DIGITS = re.compile(r"\d+")
_FILLER = re.compile(r"\b(please|kindly|can you|could you|would you|will you|hey mickey|mickey|just|now|for me)\b")
_NONWORD = re.compile(r"[^a-z0-9#+ ]+")

SCHEMA = """
CREATE TABLE IF NOT EXISTS habits (
  app TEXT NOT NULL, kind TEXT NOT NULL, phrase TEXT NOT NULL, data TEXT NOT NULL, updated REAL,
  PRIMARY KEY (app, kind, phrase)
);
"""


def phrase_of(text: str) -> str:
    """The task as a short, plain phrase to match on again ("Please save as report 3" -> "save as report #").
    Returns '' for anything that must never be remembered: secrets, destructive wording, or too long to be a habit."""
    from ..agent.safety import find_secrets
    t = _FILLER.sub(" ", (text or "").lower())
    t = _DIGITS.sub("#", _NONWORD.sub(" ", t))
    t = " ".join(t.split())
    if not t or len(t) > MAX_PHRASE or find_secrets(text or "") or risk_of(text or "") == "destructive":
        return ""
    return t


def _fresh(prev, same: bool, now: float) -> None:
    if not same:
        prev.n = prev.ok = 0.0
        prev.looks += 1


# --- shortcut habit --------------------------------------------------------------------------------------------
@dataclass
class Shortcut:
    app: str
    phrase: str
    combo: str
    n: float = 0.0
    ok: float = 0.0
    looks: int = 1
    titles: list = field(default_factory=list)
    last: float = field(default_factory=time.time)

    @property
    def success(self) -> float:
        return self.ok / self.n if self.n else 0.0

    @property
    def hot(self) -> bool:
        return bool(self.combo) and self.n >= HOT_N and self.success >= HOT_OK

    def update(self, combo: str, ok: bool, title: str, now: float) -> None:
        if combo != self.combo:                      # a different answer to the same words: start counting again
            self.combo = combo
            _fresh(self, False, now)
        self.n = self.n * DECAY + 1.0
        self.ok = self.ok * DECAY + (1.0 if ok else 0.0)
        self.last = now
        if title and title not in self.titles:
            self.titles = (self.titles + [title])[-MAX_TITLES:]


# --- chain habit -----------------------------------------------------------------------------------------------
@dataclass
class Link:
    """One click of a chain: where the control sits and what it looked like just before the click."""
    label: str
    role: str
    anchor: tuple
    size: tuple
    fp: str

    def same_as(self, other: "Link") -> bool:
        return (self.label == other.label and self.role == other.role
                and anchor_gap(self.anchor, other.anchor) <= MOVE_PX
                and (not self.fp or not other.fp or look_gap(self.fp, other.fp) <= LOOK_BITS))

    @property
    def fireable(self) -> bool:
        return self.role in FIRE_ROLES and bool(self.anchor) and detail(self.fp) >= MIN_DETAIL


@dataclass
class Chain:
    app: str
    phrase: str
    links: list = field(default_factory=list)       # list[Link]
    n: float = 0.0
    ok: float = 0.0
    looks: int = 1
    titles: list = field(default_factory=list)      # window titles the first click was learned under
    last: float = field(default_factory=time.time)

    @property
    def success(self) -> float:
        return self.ok / self.n if self.n else 0.0

    @property
    def hot(self) -> bool:
        return (2 <= len(self.links) <= MAX_CHAIN and all(l.fireable for l in self.links)
                and self.n >= HOT_N and self.success >= HOT_OK)

    def update(self, links: list, ok: bool, title: str, now: float) -> None:
        same = len(links) == len(self.links) and all(a.same_as(b) for a, b in zip(self.links, links))
        if not same:
            _fresh(self, False, now)
        self.links = links
        self.n = self.n * DECAY + 1.0
        self.ok = self.ok * DECAY + (1.0 if ok else 0.0)
        self.last = now
        if title and title not in self.titles:
            self.titles = (self.titles + [title])[-MAX_TITLES:]


# --- the book --------------------------------------------------------------------------------------------------
class HabitBook:
    def __init__(self, store=None):
        self.store = store
        self._items: dict[tuple, object] = {}        # (app, kind, phrase) -> Shortcut | Chain
        self._loaded: set[str] = set()
        self._lock = threading.RLock()
        if store is not None:
            with store._lock:
                store.db.executescript(SCHEMA)
                store.db.commit()

    # -- loading / saving --
    def _load(self, app: str) -> None:
        with self._lock:
            if app in self._loaded:
                return
        rows = []
        if self.store is not None:
            with self.store._lock:
                rows = self.store.db.execute("SELECT kind, phrase, data FROM habits WHERE app=?", (app,)).fetchall()
        with self._lock:
            if app in self._loaded:
                return
            for kind, phrase, data in rows:
                try:
                    d = json.loads(data)
                    if kind == "key":
                        self._items.setdefault((app, kind, phrase), Shortcut(**d))
                    else:
                        d["links"] = [Link(**{**l, "anchor": tuple(l["anchor"]), "size": tuple(l["size"])})
                                      for l in d.get("links", [])]
                        self._items.setdefault((app, kind, phrase), Chain(**d))
                except (ValueError, TypeError, KeyError) as e:
                    log.warning("skipping a damaged habit: %s", e)
            self._loaded.add(app)

    def _persist(self, key: tuple, item) -> None:
        if self.store is None:
            return
        data = json.dumps(asdict(item))
        row = (key[0], key[1], key[2], data, item.last)

        def write() -> None:
            with self.store._lock:
                self.store.db.execute(
                    "INSERT OR REPLACE INTO habits(app, kind, phrase, data, updated) VALUES (?,?,?,?,?)", row)
                self.store.db.commit()
        self.store.defer(write)

    # -- learning --
    def learn_shortcut(self, app: str, text: str, combo: str, title: str, ok: bool,
                       now: Optional[float] = None) -> Optional[Shortcut]:
        phrase = phrase_of(text)
        if not phrase or not combo or not ok or combo in _NEVER_BLIND:
            return None
        self._load(app)
        now = now or time.time()
        with self._lock:
            s = self._items.get((app, "key", phrase))
            if s is None:
                s = self._items[(app, "key", phrase)] = Shortcut(app, phrase, combo)
            s.update(combo, ok, title_key(title), now)
        self._persist((app, "key", phrase), s)
        return s

    def learn_chain(self, app: str, text: str, links: list, title: str, ok: bool,
                    now: Optional[float] = None) -> Optional[Chain]:
        phrase = phrase_of(text)
        if not phrase or not ok or not (2 <= len(links) <= MAX_CHAIN):
            return None
        if any(risk_of(l.label) == "destructive" or _Blind.word(l.label) in _NEVER_BLIND for l in links):
            return None
        self._load(app)
        now = now or time.time()
        with self._lock:
            c = self._items.get((app, "chain", phrase))
            if c is None:
                c = self._items[(app, "chain", phrase)] = Chain(app, phrase)
            c.update(list(links), ok, title_key(title), now)
        self._persist((app, "chain", phrase), c)
        return c

    # -- using --
    def shortcut_for(self, app: str, text: str, title: str) -> Optional[Shortcut]:
        phrase = phrase_of(text)
        if not phrase:
            return None
        self._load(app)
        with self._lock:
            s = self._items.get((app, "key", phrase))
        return s if s is not None and s.hot and title_key(title) in s.titles else None

    def chain_for(self, app: str, text: str, title: str) -> Optional[Chain]:
        phrase = phrase_of(text)
        if not phrase:
            return None
        self._load(app)
        with self._lock:
            c = self._items.get((app, "chain", phrase))
        return c if c is not None and c.hot and title_key(title) in c.titles else None

    def record_use(self, item, ok: bool, now: Optional[float] = None) -> None:
        """A use that came from the habit itself: same answer by construction, so it never resets the count."""
        with self._lock:
            item.n = item.n * DECAY + 1.0
            item.ok = item.ok * DECAY + (1.0 if ok else 0.0)
            item.last = now or time.time()
        kind = "key" if isinstance(item, Shortcut) else "chain"
        self._persist((item.app, kind, item.phrase), item)

    def forget(self, app: str) -> int:
        with self._lock:
            keys = [k for k in self._items if k[0] == app]
            for k in keys:
                self._items.pop(k, None)
            self._loaded.discard(app)
        if self.store is not None:
            self.store.flush()
            with self.store._lock:
                n = self.store.db.execute("DELETE FROM habits WHERE app=?", (app,)).rowcount
                self.store.db.commit()
            return max(n, len(keys))
        return len(keys)

    def drop(self, app: str) -> None:
        """Forgets an app's habits in memory only (after `Store.forget`)."""
        with self._lock:
            for k in [k for k in self._items if k[0] == app]:
                self._items.pop(k, None)
            self._loaded.discard(app)
