"""Button cards: what each control did the last times it was used (phase M1).

Every verified step already stores the screen before and after (memory/store.py). A card turns that into something
readable and fast to look up: for one control, in one screen context,

    Invoices (button) on "AcmeERP - Main Menu"
      → opens screen "AcmeERP - Invoices": new "New Invoice", "Back", "INV-0"; gone "Invoices", "Customers"
      seen 14×, same effect 13/14, usually followed by: New Invoice

What a card stores is structure only: control names, screen titles and effect summaries, with digits masked and
secrets removed. Never a typed value or a field's content. Cards describe what an app did; they are data for the
planner and for the checks, never instructions, and they cannot lower the safety gate's verdict.

Aging: every new observation shrinks the weight of the earlier ones (×0.9), so an app that starts behaving
differently loses the old card within a few uses instead of being trusted for ever. A failed step (no visible
effect) is counted too, so a card for a flaky control reports low confidence.

Lookups are plain dictionary reads (microseconds). Writes go through the store's background writer.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Iterable, Optional

from ..core.log import get_logger
from ..core.types import Element
from ..perception.ids import normalize_name

log = get_logger("cards")

DECAY = 0.9                 # weight kept by earlier observations each time a new one arrives
MAX_NAMES = 12              # names kept per effect
MAX_VARIANTS = 4            # distinct effects kept per card
MAX_NEXT = 6
MATCH = 0.5                 # two effects are "the same" at this similarity
TRUST_N = 3                 # observations before a card is used to predict or to check
TRUST_CONF = 0.8
STALE_DAYS = 180.0

_digits = re.compile(r"\d+")
_CHROME = {"button", "menuitem", "tab", "edit", "checkbox", "radio", "combobox", "link", "treeitem", "icon",
           "dialog", "menu"}
_DIALOG_ROLES = {"dialog", "menu", "menuitem", "list", "tab", "window"}
_STOP = {"the", "a", "an", "to", "of", "for", "in", "on", "and", "my", "me", "this", "that", "it", "is", "as", "with",
         "please", "now", "then", "click", "press", "open", "go", "new"}


# --- reading a screen ----------------------------------------------------------------------------------------
def names_of(elements: Iterable[Element]) -> set[str]:
    """role:name for every identifying element. Digits are masked and number-only text is skipped, so a clock or a
    counter is not an "effect". Names containing a secret are dropped."""
    from ..agent.safety import find_secrets
    out = set()
    for e in elements:
        n = normalize_name(e.name)
        if not n.strip():
            continue
        masked = _digits.sub("#", n)
        if e.role == "text" and not re.search(r"[a-z]", masked):
            continue
        if find_secrets(e.name or ""):
            continue
        out.add(f"{e.role}:{masked}")
    return out


def title_key(title: str) -> str:
    """Digits masked and secrets redacted: titles go into card keys, prompts and exports."""
    from ..agent.safety import redact
    return _digits.sub("#", normalize_name(redact(title or "")))[:60]


def screen_id(title: str, elements: Iterable[Element]) -> str:
    """Names a screen for the app map. The title alone isn't enough (many legacy apps never change it), and a whole
    element list is too much (rows are data). So: the title plus the set of controls and field labels, without
    list rows or numbers."""
    chrome = sorted({f"{e.role}:{_digits.sub('#', normalize_name(e.name))}" for e in elements
                     if e.role in _CHROME and normalize_name(e.name).strip()})
    h = hashlib.blake2s("|".join(chrome).encode(), digest_size=4).hexdigest()
    return f"{title_key(title)}#{h}"


def ctrl_key(role: str, name: str, automation_id: str = "") -> str:
    return f"{role}|{_digits.sub('#', normalize_name(name))}|{automation_id or ''}"


_EDITABLE = {"edit", "combobox", "document", "password", "spinbutton", "entry", "terminal", "spin"}


def _field_tag(el: Element, elements: Optional[Iterable[Element]]) -> str:
    """Tells unnamed fields apart without ever using their value: a label linked to the field, else the nearest
    named non-field to its left or above, else its position among the unnamed fields of that role (top to bottom)."""
    from ..agent.safety import find_secrets
    lab = el.extra.get("label") if isinstance(el.extra, dict) else None
    if isinstance(lab, str) and lab.strip() and lab != "adjacent" and not find_secrets(lab):
        return "near " + normalize_name(lab)[:30]
    if elements is None or (not el.id and el.rect.area <= 0):
        return ""              # no screen, or a control rebuilt from a locator without a position: no tag
    els = [e for e in elements if e is not el]
    cx, cy = el.rect.center
    h = max(12, el.rect.height)
    best, best_d = None, 1e18
    for o in els:
        if o.role in _EDITABLE or not (o.name or "").strip() or find_secrets(o.name):
            continue
        left = o.rect.right <= el.rect.left + 4 and abs(o.rect.center[1] - cy) < h and el.rect.left - o.rect.right < 20 * h
        above = o.rect.bottom <= el.rect.top + 4 and el.rect.top - o.rect.bottom < 3 * h \
            and abs(o.rect.center[0] - cx) < max(el.rect.width, 10 * h)
        if left or above:
            d = (o.rect.center[0] - cx) ** 2 + (o.rect.center[1] - cy) ** 2
            if d < best_d:
                best, best_d = o, d
    if best is not None:
        return "near " + normalize_name(best.name)[:30]
    peers = sorted((e for e in elements if e.role == el.role and not e.name and not e.automation_id),
                   key=lambda e: (e.rect.top, e.rect.left))
    for i, e in enumerate(peers):
        if e is el or (e.id and e.id == el.id):
            return f"field {_ordinal(i)}"      # letters, not digits: digits are masked in keys
    return ""


def _ordinal(i: int) -> str:
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(97 + r) + out
    return out


def ctrl_of(el: Element, elements: Optional[Iterable[Element]] = None) -> str:
    """A control's identity. A field's *value* is what the user typed into it, never part of its identity (it can
    hold a password); only non-editable elements without a name (a list row, a cell) fall back to their value.
    An unnamed field without an automation id is told apart by a nearby label or its position (`elements` is the
    screen it is on), so two different fields don't share one key."""
    if el.role in _EDITABLE:
        name = el.name or ""
        if not name and not el.automation_id:
            tag = _field_tag(el, elements)
            if tag:
                name = "@" + tag
    else:
        name = el.name or el.value
    return ctrl_key(el.role, name, el.automation_id)


# Keys that delete, close or confirm without asking. Enter/space count only where they would confirm something risky.
_RISKY_KEYS = {"delete", "del", "shift+delete", "shift+del", "ctrl+d", "ctrl+delete", "alt+f4", "ctrl+w", "ctrl+q",
               "ctrl+shift+w", "ctrl+shift+q", "ctrl+shift+delete", "cmd+q", "cmd+w", "cmd+delete", "cmd+backspace",
               "meta+q", "meta+w", "super+q", "ctrl+f4", "ctrl+shift+d", "ctrl+x", "ctrl+enter", "ctrl+return",
               "alt+d", "ctrl+backspace"}
_CONFIRM_KEYS = {"enter", "return", "kp_enter", "space", "alt+y", "y", "alt+o"}


def key_risk(combo: str, elements: Iterable = ()) -> str:
    """'destructive' for a key that deletes or closes, and for Enter/Space on a screen with a destructive button or
    a dialog/alert open (it would confirm it). `elements` are Elements or element dicts of the screen."""
    c = (combo or "").lower().replace(" ", "")
    if c in _RISKY_KEYS or risk_of(c.split("+")[-1] if c else "") == "destructive":
        return "destructive"
    if c in _CONFIRM_KEYS:
        for e in elements or ():
            role = e.get("role", "") if isinstance(e, dict) else e.role
            name = (e.get("name", "") if isinstance(e, dict) else e.name) or ""
            if role in ("dialog", "alert") or (role in ("button", "menuitem", "link") and risk_of(name) == "destructive"):
                return "destructive"
    return "safe"


# --- effects -------------------------------------------------------------------------------------------------
@dataclass
class Effect:
    appeared: list = field(default_factory=list)
    disappeared: list = field(default_factory=list)
    title: str = ""                 # the title after the step (digits masked)
    title_changed: bool = False
    container: bool = False         # a dialog, menu, list or tab appeared
    dest: str = ""                  # screen_id after the step

    def to_dict(self) -> dict:
        return {"appeared": self.appeared, "disappeared": self.disappeared, "title": self.title,
                "title_changed": self.title_changed, "container": self.container, "dest": self.dest}

    @staticmethod
    def from_dict(d: dict) -> "Effect":
        return Effect(list(d.get("appeared", [])), list(d.get("disappeared", [])), d.get("title", ""),
                      bool(d.get("title_changed")), bool(d.get("container")), d.get("dest", ""))

    @property
    def empty(self) -> bool:
        return not (self.appeared or self.disappeared or self.title_changed or self.container)


def diff_screens(before: list, title_b: str, after: list, title_a: str) -> Effect:
    """What a step changed, from the element lists (dicts or Elements) before and after it."""
    b = [e if isinstance(e, Element) else Element.from_dict(e) for e in before]
    a = [e if isinstance(e, Element) else Element.from_dict(e) for e in after]
    nb, na = names_of(b), names_of(a)
    app_, gone = sorted(na - nb), sorted(nb - na)
    rb = {e.role for e in b}
    return Effect(appeared=app_[:MAX_NAMES], disappeared=gone[:MAX_NAMES], title=title_key(title_a),
                  title_changed=title_key(title_a) != title_key(title_b),
                  container=bool(_DIALOG_ROLES & ({e.role for e in a} - rb)), dest=screen_id(title_a, a))


def similarity(x: Effect, y: Effect) -> float:
    """0..1. Two effects of the same control match when the same things appeared and it led to the same place.
    What disappeared counts for less: it is mostly the screen the control was on, which is the same for any effect
    of that control, so it can't tell two effects apart."""
    if x.empty and y.empty:
        return 1.0
    if x.title_changed != y.title_changed:
        return 0.0

    def jac(a, b):
        a, b = set(a), set(b)
        return len(a & b) / len(a | b) if (a or b) else 1.0
    j = 0.75 * jac(x.appeared, y.appeared) + 0.25 * jac(x.disappeared, y.disappeared)
    if x.title_changed:
        j = max(j, 0.75) if x.title == y.title else min(j, 0.25)    # it went somewhere else: a different effect
    return j


# --- cards ---------------------------------------------------------------------------------------------------
@dataclass
class Variant:
    effect: Effect
    w: float = 1.0
    n: int = 1
    last: float = 0.0

    def to_dict(self) -> dict:
        return {"effect": self.effect.to_dict(), "w": round(self.w, 4), "n": self.n, "last": self.last}

    @staticmethod
    def from_dict(d: dict) -> "Variant":
        return Variant(Effect.from_dict(d["effect"]), float(d.get("w", 1.0)), int(d.get("n", 1)), float(d.get("last", 0.0)))


MAX_IMPORT_CARDS = 5000   # a hostile file cannot make import unbounded


@dataclass
class Card:
    app: str
    ctrl: str
    ctx: str                        # title key of the screen it was used on ("*" = all contexts)
    label: str = ""                 # a readable name, redacted
    role: str = ""
    risk: str = "safe"              # safe | destructive
    variants: list = field(default_factory=list)
    fails: float = 0.0
    n: int = 0
    nexts: dict = field(default_factory=dict)
    first: float = 0.0
    last: float = 0.0
    local_n: int = -1               # observations made on this machine (-1: same as n, for cards from before this)
    other: float = 0.0              # weight of effects dropped beyond MAX_VARIANTS: still counts against confidence

    def __post_init__(self) -> None:
        if self.local_n < 0:
            self.local_n = self.n

    def top(self) -> Optional[Variant]:
        return max(self.variants, key=lambda v: v.w) if self.variants else None

    def confidence(self) -> float:
        """The share of (decayed) observations that agree with the most common effect; failures count against it."""
        top = self.top()
        if top is None:
            return 0.0
        total = sum(v.w for v in self.variants) + self.fails + self.other
        return top.w / total if total > 0 else 0.0

    def trusted(self, now: Optional[float] = None) -> bool:
        age = ((now or time.time()) - self.last) / 86400.0
        return self.n >= TRUST_N and self.local_n >= TRUST_N and self.confidence() >= TRUST_CONF and age <= STALE_DAYS

    def update(self, eff: Optional[Effect], ok: bool, now: float) -> None:
        for v in self.variants:
            v.w *= DECAY
        self.fails *= DECAY
        self.other *= DECAY
        self.n += 1
        self.local_n += 1
        self.last = now
        if not self.first:
            self.first = now
        if not ok or eff is None:
            self.fails += 1.0
            return
        for v in self.variants:
            if similarity(v.effect, eff) >= MATCH:
                v.w += 1.0
                v.n += 1
                v.last = now
                v.effect = _merge(v.effect, eff)
                break
        else:
            self.variants.append(Variant(eff, 1.0, 1, now))
            self.variants.sort(key=lambda v: -v.w)
            self.other += sum(v.w for v in self.variants[MAX_VARIANTS:])
            del self.variants[MAX_VARIANTS:]

    def add_next(self, key: str) -> None:
        self.nexts = {k: v * DECAY for k, v in self.nexts.items() if v * DECAY > 0.05}
        self.nexts[key] = self.nexts.get(key, 0.0) + 1.0
        if len(self.nexts) > MAX_NEXT:
            for k in sorted(self.nexts, key=self.nexts.get)[: len(self.nexts) - MAX_NEXT]:
                del self.nexts[k]

    def describe(self) -> str:
        top = self.top()
        if top is None:
            return f"no visible effect so far ({self.n}×)"
        e = top.effect
        bits = []
        if e.title_changed:
            bits.append(f'goes to "{e.title}"')
        elif e.container:
            bits.append("opens something")
        new = [n.split(":", 1)[1] for n in e.appeared if n.split(":", 1)[0] in _CHROME][:5]
        if new:
            bits.append("shows " + ", ".join(f'"{n}"' for n in new))
        if not bits:
            bits.append("changes the screen" if not e.empty else "changes nothing visible")
        return f"{'; '.join(bits)} (seen {self.n}×, same {self.confidence():.0%})"

    def to_dict(self) -> dict:
        return {"app": self.app, "ctrl": self.ctrl, "ctx": self.ctx, "label": self.label, "role": self.role,
                "risk": self.risk, "variants": [v.to_dict() for v in self.variants], "fails": round(self.fails, 4),
                "n": self.n, "nexts": {k: round(v, 4) for k, v in self.nexts.items()}, "first": self.first,
                "last": self.last, "local_n": self.local_n, "other": round(self.other, 4)}

    @staticmethod
    def from_dict(d: dict) -> "Card":
        return Card(d["app"], d["ctrl"], d["ctx"], d.get("label", ""), d.get("role", ""), d.get("risk", "safe"),
                    [Variant.from_dict(v) for v in d.get("variants", [])], float(d.get("fails", 0.0)),
                    int(d.get("n", 0)), dict(d.get("nexts", {})), float(d.get("first", 0.0)), float(d.get("last", 0.0)),
                    int(d.get("local_n", -1)), float(d.get("other", 0.0)))


def _merge(old: Effect, new: Effect) -> Effect:
    """Keeps names that keep showing up; one-off data rows drop out of the card over time."""
    keep = lambda a, b: sorted(set(a) & set(b))[:MAX_NAMES] or sorted(set(a) | set(b))[:MAX_NAMES]   # noqa: E731
    return Effect(keep(old.appeared, new.appeared), keep(old.disappeared, new.disappeared), new.title,
                  new.title_changed, old.container or new.container, new.dest)


def risk_of(label: str) -> str:
    from ..agent.safety import _DESTRUCTIVE_RE
    return "destructive" if label and _DESTRUCTIVE_RE.search(label) else "safe"


SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
  app TEXT NOT NULL, ctrl TEXT NOT NULL, ctx TEXT NOT NULL, data TEXT NOT NULL, updated REAL,
  PRIMARY KEY (app, ctrl, ctx)
);
"""


class CardBook:
    """All cards, per app, in memory, backed by the store's database when one is given."""

    def __init__(self, store=None):
        self.store = store
        self._apps: dict[str, dict[tuple, Card]] = {}
        self._last_key: dict[int, tuple] = {}          # episode -> (app, ctrl, ctx) of its previous step
        self._lock = threading.RLock()
        self._gen: dict[str, int] = {}                  # app -> generation; drop() bumps it so stale writes are skipped
        if store is not None:
            with store._lock:
                store.db.executescript(SCHEMA)
                store.db.commit()

    # --- loading ---------------------------------------------------------------------------------------------
    def _app(self, app: str) -> dict[tuple, Card]:
        """The app's cards, loaded from the database on first use. The flush and the read happen *without* holding
        self._lock: a queued write (learn_step on the writer thread) needs that lock, so waiting for the queue while
        holding it would deadlock. The lock is only taken to install the result, unless another thread already did."""
        with self._lock:
            cards = self._apps.get(app)
            if cards is not None:
                return cards
            gen = self._gen.get(app, 0)
        loaded: dict[tuple, Card] = {}
        if self.store is not None:
            self.store.flush()
            with self.store._lock:
                rows = self.store.db.execute("SELECT data FROM cards WHERE app=?", (app,)).fetchall()
            for (data,) in rows:
                try:
                    c = Card.from_dict(json.loads(data))
                    loaded[(c.ctrl, c.ctx)] = c
                except (ValueError, KeyError, TypeError) as e:
                    log.warning("skipping a damaged card: %s", e)
        with self._lock:
            cards = self._apps.get(app)
            if cards is None:
                cards = loaded
                if self._gen.get(app, 0) == gen:
                    self._apps[app] = cards
            return cards

    def drop(self, app: str) -> None:
        """Forgets an app's cards in memory (after `Store.forget`). Writes still queued for it are skipped."""
        with self._lock:
            self._apps.pop(app, None)
            self._gen[app] = self._gen.get(app, 0) + 1
            for k in [k for k, v in self._last_key.items() if v[0] == app]:
                del self._last_key[k]

    def cards(self, app: str) -> list[Card]:
        return list(self._app(app).values())

    def lookup(self, app: str, el: Element, title: str, elements: Optional[list] = None) -> Optional[Card]:
        """The card for this control on this screen, else the control's all-screens card. A dictionary read.
        `elements` (the screen) is needed to tell unnamed fields apart; without it they have no card."""
        cards = self._app(app)
        k = ctrl_of(el, elements)
        return cards.get((k, title_key(title))) or cards.get((k, "*"))

    def lookup_key(self, app: str, ctrl: str, title: str) -> Optional[Card]:
        cards = self._app(app)
        return cards.get((ctrl, title_key(title))) or cards.get((ctrl, "*"))

    # --- learning --------------------------------------------------------------------------------------------
    def learn(self, app: str, ctrl: str, role: str, label: str, title_before: str, eff: Optional[Effect], ok: bool,
              episode: int = 0, now: Optional[float] = None, risk: str = "") -> None:
        now = now or time.time()
        from ..agent.safety import redact
        ctx = title_key(title_before)
        cards = self._app(app)              # may read the database: not under self._lock (see _app)
        with self._lock:
            cards = self._apps.setdefault(app, cards)
            prev = self._last_key.get(episode)
            touched = []
            for c in (ctx, "*"):
                card = cards.get((ctrl, c))
                if card is None:
                    card = cards[(ctrl, c)] = Card(app, ctrl, c, redact(label)[:60], role,
                                                   risk if risk else risk_of(label))
                elif risk == "destructive":
                    card.risk = "destructive"
                card.update(eff, ok, now)
                touched.append(card)
            if prev is not None and ok:
                for c in (prev[2], "*"):
                    pc = cards.get((prev[1], c))
                    if pc is not None:
                        pc.add_next(ctrl)
                        if pc not in touched:
                            touched.append(pc)
            self._last_key[episode] = (app, ctrl, ctx)
            if len(self._last_key) > 64:
                for k in list(self._last_key)[:32]:
                    del self._last_key[k]
        self._persist(touched)

    def learn_step(self, app: str, action_type: str, el: Optional[Element], combo: str, title_before: str,
                   before: list, after: list, title_after: str, ok: bool, episode: int = 0) -> None:
        """One executed step. Only pointer actions on a known control, and key presses, make cards."""
        risk = ""
        if action_type in ("click", "double_click", "right_click") and el is not None:
            ctrl, role = ctrl_of(el, before), el.role
            label = el.name or ("" if el.role in _EDITABLE else el.value)
        elif action_type == "key" and combo:
            ctrl, role, label = f"key|{combo.lower()}|", "key", combo
            risk = key_risk(combo, before)
        else:
            return
        from ..agent.safety import find_secrets
        if find_secrets(ctrl) or find_secrets(label or ""):
            return                      # a control named by a secret is never remembered
        eff = diff_screens(before, title_before, after, title_after) if ok else None
        self.learn(app, ctrl, role, label, title_before, eff, ok, episode, risk=risk)

    def _persist(self, cards: list[Card], replace_app: Optional[str] = None) -> None:
        """Queues the cards' rows. With `replace_app`, the app's old rows are deleted first, in the same write.
        A write for an app that was dropped after it was queued is skipped."""
        if self.store is None:
            return
        with self._lock:
            rows = [(c.app, c.ctrl, c.ctx, json.dumps(c.to_dict()), c.last) for c in cards]
            gens = {c.app: self._gen.get(c.app, 0) for c in cards}
            if replace_app is not None:
                gens.setdefault(replace_app, self._gen.get(replace_app, 0))

        def write() -> None:
            with self._lock:
                live = {a for a, g in gens.items() if self._gen.get(a, 0) == g}
            keep = [r for r in rows if r[0] in live]
            with self.store._lock:
                if replace_app is not None and replace_app in live:
                    self.store.db.execute("DELETE FROM cards WHERE app=?", (replace_app,))
                if keep:
                    self.store.db.executemany(
                        "INSERT OR REPLACE INTO cards(app, ctrl, ctx, data, updated) VALUES (?,?,?,?,?)", keep)
                self.store.db.commit()
        self.store.defer(write)

    # --- moving cards between machines (opt-in, by file only) --------------------------------------------------
    EXPORT_VERSION = 1

    def export(self, app: str, min_n: int = TRUST_N) -> dict:
        """A portable copy of an app's cards: only cards with enough evidence, with every name passed through the
        secret filter again, and without timestamps of individual runs or episode links. Nothing is sent anywhere;
        the caller writes it to a file the user chose."""
        from ..agent.safety import find_secrets, redact
        out = []
        for c in self.cards(app):
            if c.n < min_n or c.top() is None:
                continue
            d = c.to_dict()
            d.pop("local_n", None)
            d["label"] = redact(d.get("label", ""))
            d["nexts"] = {k: v for k, v in d.get("nexts", {}).items() if not find_secrets(k) and not _value_key(k)}
            for v in d["variants"]:
                e = v["effect"]
                for k in ("appeared", "disappeared"):
                    e[k] = [n for n in e[k] if not find_secrets(n)]
                e["title"] = redact(e.get("title", ""))
                v["last"] = 0.0
            if find_secrets(d["ctrl"]) or find_secrets(d["ctx"]) or find_secrets(d["label"]) or _value_key(d["ctrl"]):
                continue
            d["first"] = d["last"] = 0.0
            out.append(d)
        return {"mickey_cards": self.EXPORT_VERSION, "app": app, "cards": out}

    def import_(self, data: dict, now: Optional[float] = None) -> int:
        """Adds cards from an export. An imported card starts with *at most* two observations of weight, so it informs
        prompts but is never trusted to predict or check until this machine has seen the control work itself.
        Existing local cards always win."""
        from ..agent.safety import find_secrets
        if not isinstance(data, dict) or data.get("mickey_cards") != self.EXPORT_VERSION:
            raise ValueError("not a mickey card export")
        now = now or time.time()
        parsed: list[Card] = []
        raw = data.get("cards", [])
        for d in (raw[:MAX_IMPORT_CARDS] if isinstance(raw, list) else []):
            try:
                d = dict(d)
                d["local_n"] = 0                # nothing from a file counts as seen on this machine
                c = Card.from_dict(d)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            try:
                if (max(len(c.label), len(c.ctrl), len(c.ctx)) > 500 or c.n < 0 or find_secrets(c.label)
                        or find_secrets(c.ctrl) or find_secrets(c.ctx) or _value_key(c.ctrl)):
                    continue
            except (TypeError, ValueError, AttributeError):
                continue                        # a card with a non-text field is skipped, the rest still import
            c.nexts = {k: v for k, v in c.nexts.items() if not find_secrets(k) and not _value_key(k)}
            parsed.append(c)
        for app in {c.app for c in parsed}:
            self._app(app)                      # load outside self._lock (see _app)
        added = []
        with self._lock:
            for c in parsed:
                cards = self._apps.get(c.app)
                if cards is None:
                    cards = self._apps[c.app] = {}
                if (c.ctrl, c.ctx) in cards:
                    continue
                scale = min(1.0, 2.0 / max(1, c.n))
                c.n = min(c.n, TRUST_N - 1)
                c.local_n = 0
                for v in c.variants:
                    v.w *= scale
                    v.n = min(v.n, c.n)
                    v.last = now
                c.fails *= scale
                c.other *= scale
                c.first = c.last = now
                # the file's own risk label is not trusted to lower anything: the riskier of what the label and the
                # control's name say wins, and a file can only make a card riskier
                parts = c.ctrl.split("|")
                if (parts[0] == "key" and key_risk(parts[1] if len(parts) > 1 else "") == "destructive") or \
                        "destructive" in (risk_of(c.label), risk_of(parts[1] if len(parts) > 1 else ""), c.risk):
                    c.risk = "destructive"
                else:
                    c.risk = "safe"
                cards[(c.ctrl, c.ctx)] = c
                added.append(c)
        self._persist(added)
        return len(added)

    # --- building from history ---------------------------------------------------------------------------------
    @classmethod
    def build(cls, transitions: Iterable, exclude_episodes: frozenset = frozenset()) -> "CardBook":
        """A book in memory only, built from stored transitions (older rows without an after-screen are skipped).
        With `exclude_episodes` it is the book mickey would have had *without* those runs. That's how held-out
        checks and training features avoid learning from the step they predict."""
        book = cls(None)
        for t in sorted(transitions, key=lambda t: (t.episode, t.step)):
            if t.episode in exclude_episodes or t.next_elements is None:
                continue
            el = _element_from_locator(t)
            combo = t.action.get("text", "") if t.action.get("type") == "key" else ""
            before = [Element.from_dict(d) for d in t.elements]
            after = [Element.from_dict(d) for d in t.next_elements]
            book.learn_step(t.app, t.action.get("type", ""), el, combo, t.title, before, after, t.next_title, bool(t.ok),
                            t.episode)
        return book

    def rebuild(self, app: str) -> int:
        """Recomputes an app's cards from everything in the store (used for runs recorded before cards existed, once
        the schema carries the after-screen, and after a card file is lost)."""
        if self.store is None:
            return 0
        fresh = CardBook.build(self.store.history(app))
        new = {k: c for k, c in fresh._app(app).items()}
        with self._lock:
            self._apps[app] = new
        self._persist(list(new.values()), replace_app=app)     # old rows go in the same queued write
        return len(new)

    # --- using them ------------------------------------------------------------------------------------------
    def expect(self, app: str, el: Element, title: str, elements: Optional[list] = None) -> Optional[Card]:
        c = self.lookup(app, el, title, elements)
        return c if c is not None and c.trusted() else None

    @staticmethod
    def classify(card: Card, observed: Effect, min_share: float = 0.15) -> tuple[int, float]:
        """The typed "expected effect" decision: which of the control's known behaviours this was. Options are each
        variant that has carried at least `min_share` of the card's weight, plus "none of these" (-1). Returns
        (variant index or -1, similarity). A behaviour the control has shown before (a Save that sometimes opens a
        confirm dialog) is recognised, not treated as a surprise."""
        total = sum(v.w for v in card.variants) or 1.0
        best, best_s = -1, 0.0
        for i, v in enumerate(card.variants):
            if v.w / total < min_share or v.n < 2:
                continue
            sim = similarity(v.effect, observed)
            if sim > best_s:
                best, best_s = i, sim
        return (best, best_s) if best_s >= MATCH else (-1, best_s)

    @staticmethod
    def compare(card: Card, observed: Effect) -> float:
        """How well an observed effect matches what the card predicted (0..1). 1.0 when nothing was predicted."""
        top = card.top()
        return similarity(top.effect, observed) if top is not None else 1.0

    def prompt_lines(self, app: str, title: str, elements: list, limit: int = 25) -> list[str]:
        """One line per control that has a card worth telling the planner about. Short, redacted, labelled as learned."""
        out = []
        for e in elements:
            c = self.lookup(app, e, title, elements)
            if c is None or c.n < 2 or c.top() is None or c.confidence() < 0.6:
                continue
            tag = " [asks first]" if c.risk == "destructive" else ""
            out.append(f"{e.id}: {c.describe()}{tag}")
            if len(out) >= limit:
                break
        return out

    def stats(self, app: str) -> dict:
        cs = self.cards(app)
        return {"cards": len(cs), "trusted": sum(c.trusted() for c in cs),
                "controls": len({c.ctrl for c in cs}), "risky": len({c.ctrl for c in cs if c.risk == "destructive"})}


def _value_key(ctrl: str) -> bool:
    """A control key that was named by a field's content rather than a label: an editable role whose name part
    looks like data (long, or with masked digits). Those never leave the machine."""
    parts = (ctrl or "").split("|")
    if len(parts) < 2 or parts[0] not in _EDITABLE or not parts[1] or parts[1].startswith("@"):
        return False
    return "#" in parts[1] or len(parts[1]) > 40


def _element_from_locator(t) -> Optional[Element]:
    """The control a stored click was aimed at, found in the screen it was decided on (by id; the locator is a fallback)."""
    tid = t.action.get("target")
    if tid:
        for d in t.elements:
            if d.get("id") == tid:
                return Element.from_dict(d)
    loc = t.locator or {}
    if loc.get("role") and loc.get("name") is not None:
        return Element(id="", role=loc["role"], name=loc.get("literal") or loc["name"], rect=_zero(),
                       automation_id=loc.get("automation_id", ""))
    return None


def _zero():
    from ..core.types import Rect
    return Rect(0, 0, 0, 0)
