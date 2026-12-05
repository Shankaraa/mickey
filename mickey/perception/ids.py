"""Element identity: how the same control is recognised again across reads, window resizes and sessions.

An adversarial review showed that a single hash is fragile: names change
("Play"→"Pause"), OCR is noisy, OK/Cancel move with the bottom-right corner, and quantization boundaries flip.
So there are two layers:

* `id`: a short label (`e12`), shown to the LLM and the UI. It's cheap and readable, and it is carried over between
  reads of the same window when the element's identity key matches (assign_stable_ids), so a new box doesn't
  renumber the rest.
* `Locator`: a description that's kept across sessions (automation id, role, normalized name, the names of nearby
  labelled elements, and a position relative to the nearest window edges). `relocate()` finds the best match in a
  new element list with weighted scoring, and returns nothing when no match is confident, rather than guessing.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from ..core.types import Element, Rect

_ws = re.compile(r"\s+")
_digits = re.compile(r"\d+")
_punct = re.compile(r"[^\w\s#]+", re.UNICODE)


def _short_key(name: str) -> str:
    """A label that is only a symbol or a one/two-digit number ("*", "=", "+/-", "7") names a distinct control:
    a keypad key or a page button. Its identity is kept as is instead of being erased or generalised."""
    raw = (name or "").strip().lower()
    if raw and len(raw) <= 3 and (not _punct.sub("", raw).strip() or (raw.isdigit() and len(raw) <= 2)):
        return raw
    return ""


def normalize_name(name: str) -> str:
    k = _short_key(name)
    if k:
        return k
    n = _punct.sub(" ", (name or "").lower())
    n = _digits.sub("0", n)
    return _ws.sub(" ", n).strip()[:64]


def literal_name(name: str) -> str:
    """Like normalize_name, but digits are kept (for matching a specific row such as INV-1003)."""
    return _short_key(name) or _ws.sub(" ", _punct.sub(" ", (name or "").lower())).strip()[:96]


def _bucket(el: Element, win: Optional[Rect]) -> tuple:
    """A coarse position (nearest edges, eighths of the window) so twins in different places get different keys."""
    a = _anchor(el, win)
    return (a[0], int(a[1] * 8), a[2], int(a[3] * 8))


def identity_key(el: Element, win: Optional[Rect] = None) -> str:
    """What makes an element "the same one" across two reads of a window: its role, its automation id (or its
    normalized name when it has none) and a coarse position. Values (typed text) are deliberately not part of it."""
    who = (el.automation_id or "") + "#" + (normalize_name(el.name) if not el.automation_id else "")
    return f"{el.role}|{who}|{_bucket(el, win)}"


def id_number(eid: str) -> int:
    try:
        return int(eid[1:]) if eid and eid[0] == "e" else 0
    except ValueError:
        return 0


def assign_ids(elements: list[Element], prev: Optional[list] = None, win: Optional[Rect] = None) -> list[Element]:
    """Orders the elements in reading order and gives each an id (e1, e2, ...) and the matching Set-of-Mark number.

    Without `prev` the ids are reading-order ranks. With `prev` (the [(identity_key, id), ...] of the previous read of
    the same window, see id_table) an element whose identity key matches keeps its earlier id, so one new box doesn't
    renumber everything; elements with equal keys are matched one-to-one in reading order. New elements get numbers
    above every id used before, so an id that vanished is never reused for a different control. The id format stays
    `e<number>` (the planner, programs and Set-of-Mark rely on it)."""
    ordered = sorted(elements, key=lambda e: (e.rect.top // 10, e.rect.left))
    if not prev:
        for i, el in enumerate(ordered, start=1):
            el.id = f"e{i}"
            el.mark = i
        return ordered
    pool: dict[str, list[int]] = {}
    top = 0
    for k, eid in prev:
        n = id_number(eid)
        if n > 0:
            pool.setdefault(k, []).append(n)
            top = max(top, n)
    if top > 4 * len(ordered) + 200:          # numbers have drifted far up over a long session: start again
        return assign_ids(ordered)
    for v in pool.values():
        v.sort()
    taken: set[int] = set()
    fresh: list[Element] = []
    for el in ordered:
        cand = pool.get(identity_key(el, win))
        n = None
        while cand:
            c = cand.pop(0)
            if c not in taken:
                n = c
                break
        if n is None:
            fresh.append(el)
            continue
        taken.add(n)
        el.id, el.mark = f"e{n}", n
    nxt = top
    for el in fresh:
        nxt += 1
        el.id, el.mark = f"e{nxt}", nxt
    return ordered


def id_table(elements: list[Element], win: Optional[Rect] = None) -> list:
    """[(identity_key, id), ...]: what assign_ids needs to carry these ids into the next read."""
    return [(identity_key(e, win), e.id) for e in elements]


def _anchor(el: Element, win: Optional[Rect]) -> tuple[str, float, str, float]:
    """The position relative to the nearest horizontal and vertical window edges, as fractions."""
    if not win or win.width <= 0 or win.height <= 0:
        return ("l", el.rect.center[0] / 4000.0, "t", el.rect.center[1] / 4000.0)
    cx, cy = el.rect.center
    dl, dr = cx - win.left, win.right - cx
    dt, db = cy - win.top, win.bottom - cy
    hx = ("l", dl / win.width) if dl <= dr else ("r", dr / win.width)
    vy = ("t", dt / win.height) if dt <= db else ("b", db / win.height)
    return (hx[0], round(hx[1], 3), vy[0], round(vy[1], 3))


@dataclass
class Locator:
    role: str
    name: str = ""
    automation_id: str = ""
    anchor: tuple = ("l", 0.0, "t", 0.0)
    neighbors: list = field(default_factory=list)   # normalized names of the 2 nearest labelled elements
    source: str = "a11y"
    size: tuple = (0, 0)
    literal: str = ""       # the name with digits kept (slot transfer needs "1001", not "0")
    contains: str = ""      # set by slot transfer: the element's literal name must contain this (digits kept)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["anchor"] = list(self.anchor)
        d["size"] = list(self.size)
        return d

    @staticmethod
    def from_dict(d: dict) -> "Locator":
        d = dict(d)
        d["anchor"] = tuple(d.get("anchor", ("l", 0.0, "t", 0.0)))
        d["size"] = tuple(d.get("size", (0, 0)))
        known = set(Locator.__dataclass_fields__)
        return Locator(**{k: v for k, v in d.items() if k in known})


def make_locator(el: Element, elements: list[Element], win: Optional[Rect]) -> Locator:
    named = [o for o in elements if o is not el and (o.name or "").strip()]
    cx, cy = el.rect.center
    named.sort(key=lambda o: (o.rect.center[0] - cx) ** 2 + (o.rect.center[1] - cy) ** 2)
    return Locator(role=el.role, name=normalize_name(el.name), automation_id=el.automation_id or "",
                   anchor=_anchor(el, win), neighbors=[normalize_name(o.name) for o in named[:2]],
                   source=el.source, size=(el.rect.width, el.rect.height), literal=literal_name(el.name))


def _sim(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


_COMPATIBLE = {
    frozenset({"button", "icon"}), frozenset({"text", "button"}), frozenset({"listitem", "cell"}),
    frozenset({"listitem", "treeitem"}), frozenset({"menuitem", "button"}), frozenset({"text", "listitem"}),
    frozenset({"text", "menuitem"}), frozenset({"edit", "document"}), frozenset({"edit", "combobox"}),
}


def match_score(loc: Locator, el: Element, elements: list[Element], win: Optional[Rect]) -> float:
    if loc.contains:
        lit = literal_name(el.name)
        if not re.search(rf"(?<![a-z0-9]){re.escape(loc.contains)}(?![a-z0-9])", lit):
            return 0.0
        role = 1.0 if loc.role == el.role else (0.6 if frozenset({loc.role, el.role}) in _COMPATIBLE else 0.0)
        # Tie-break between several elements containing the slot (a list row and a breadcrumb): the one whose whole
        # name looks most like the expected one wins, so relocate's margin check can tell them apart.
        lit_sim = _sim(loc.literal, lit) if loc.literal else 0.5
        return 0.62 + 0.2 * role + 0.18 * lit_sim
    if loc.automation_id and el.automation_id:
        if loc.automation_id == el.automation_id:
            # list items often share one AutomationId: name and position separate them
            return 0.75 + 0.1 * (loc.role == el.role) + 0.15 * _sim(loc.name, normalize_name(el.name))
        return 0.0
    if loc.role == el.role:
        role = 1.0
    elif frozenset({loc.role, el.role}) in _COMPATIBLE:
        role = 0.6     # OCR, detector and a11y sources often disagree on role
    else:
        role = 0.0
    name = _sim(loc.name, normalize_name(el.name))
    a = _anchor(el, win)
    if a[0] == loc.anchor[0] and a[2] == loc.anchor[2]:
        dist = abs(a[1] - loc.anchor[1]) + abs(a[3] - loc.anchor[3])
        pos = max(0.0, 1.0 - dist * 4)
    else:
        pos = 0.2
    nb = 0.5
    if loc.neighbors:
        cand = make_locator(el, elements, win).neighbors
        nb = max((_sim(n, c) for n in loc.neighbors for c in cand), default=0.0)
    if loc.name:
        score = 0.15 * role + 0.5 * name + 0.2 * pos + 0.15 * nb
        if loc.literal and loc.literal != loc.name and literal_name(el.name) != loc.literal:
            # Grid cells and numbered rows ("B2", "Row 12") share a generalised name ("b0"): one whose exact name
            # differs is a sibling, not the target. A changed value in the task goes through slot transfer
            # (`contains`) instead, so this only applies when the same value is wanted again.
            score -= 0.1
        return score
    # unnamed element (an icon, an unlabeled edit): position and neighbours do the work
    return 0.25 * role + 0.45 * pos + 0.3 * nb


def relocate(loc: Locator, elements: list[Element], win: Optional[Rect], min_score: float = 0.62,
             min_margin: float = 0.06) -> tuple[Optional[Element], float]:
    """Returns (element, score). Returns no element when the best match is weak, or not clearly ahead of the second best."""
    scored = sorted(((match_score(loc, e, elements, win), i) for i, e in enumerate(elements)), reverse=True)
    if not scored or scored[0][0] < min_score:
        return None, (scored[0][0] if scored else 0.0)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < min_margin:
        return None, scored[0][0]   # two equally good matches: guessing would click the wrong one
    return elements[scored[0][1]], scored[0][0]
