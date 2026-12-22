"""Local target choice: decides which element a short command refers to, with no model call when the answer is clear.

The score combines:
  * name match: token overlap and fuzzy similarity between the query's object words and the element's name and value,
    with a bonus for an exact match and a penalty for extra tokens ("Save" should beat "Save As..." for "save", review #43)
  * role prior: the verb implies a role ("type"/"enter" → edit, "check"/"tick" → checkbox, "open"/"click" → button/menuitem)
  * pointing: "this/that/here" boosts the element under the cursor or the snapshot's selection
  * ordinals: "the third invoice" picks the 3rd matching element in reading order
  * enabled check: disabled elements are heavily penalised

`resolve()` returns a ranked list and a decision: `local` (confident), `ambiguous` (show numbered choices to the user),
or `llm` (hand off). The thresholds are deliberately conservative. Calibrate them with `python -m mickey bench grounding`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from ..core.types import Element, Observation
from ..perception.ids import normalize_name

STOP = {
    "the", "a", "an", "to", "on", "in", "into", "of", "for", "my", "this", "that", "it", "please", "button", "field",
    "box", "menu", "item", "option", "tab", "link", "icon", "and", "then", "me", "with", "at", "from", "now", "can",
    "you", "i", "want", "go", "find", "show", "where", "is", "how", "do", "here", "there",
}
VERB_ROLES = {
    "click": ("button", "menuitem", "link", "listitem", "tab", "icon", "checkbox", "radio", "text", "treeitem"),
    "press": ("button", "menuitem", "icon"),
    "open": ("menuitem", "button", "listitem", "link", "treeitem", "tab", "text"),
    "select": ("listitem", "radio", "tab", "treeitem", "cell", "combobox", "menuitem"),
    "choose": ("listitem", "radio", "menuitem", "combobox"),
    "check": ("checkbox",), "tick": ("checkbox",), "uncheck": ("checkbox",), "enable": ("checkbox", "radio"),
    "disable": ("checkbox",), "toggle": ("checkbox", "button"),
    "type": ("edit", "document", "combobox", "terminal"), "enter": ("edit", "document", "combobox", "terminal"),
    "fill": ("edit", "combobox"), "write": ("edit", "document", "terminal"), "search": ("edit", "combobox"),
    "set": ("edit", "combobox", "slider", "spin"),
}
VERBS = set(VERB_ROLES) | {"double", "right", "point", "hover", "scroll", "drag", "save", "export", "delete", "close"}
LABEL_VERBS = {"save", "export", "delete", "close", "search", "open", "print", "copy", "paste", "cut", "undo", "redo",
               "send", "submit", "cancel", "apply", "refresh", "new", "next", "back", "finish", "help", "login", "logout"}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "last": -1,
            "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5}
DEICTIC = {"this", "that", "here", "it", "these", "those"}
_tok = re.compile(r"[\w#$.,:/-]+", re.UNICODE)


@dataclass
class Candidate:
    element: Element
    score: float
    why: dict = field(default_factory=dict)


@dataclass
class Resolution:
    decision: str                      # local | ambiguous | llm | none
    candidates: list[Candidate]
    verb: str = ""
    ordinal: int = 0
    deictic: bool = False

    @property
    def best(self) -> Optional[Element]:
        return self.candidates[0].element if self.candidates else None


def parse_query(q: str) -> tuple[str, list[str], int, bool]:
    toks = [t.lower().strip(".,:") for t in _tok.findall(q)]
    verb = next((t for t in toks if t in VERBS), "")
    ordinal = next((ORDINALS[t] for t in toks if t in ORDINALS), 0)
    deictic = any(t in DEICTIC for t in toks)
    # action words that are also control labels ("Export", "Save", "Delete") stay in the object words
    obj = [t for t in toks if t and t not in STOP and t not in ORDINALS and (t not in VERBS or t in LABEL_VERBS)]
    # the leading verb is the command, not part of the label, when other object words follow it ("open invoices")
    if obj and verb in VERB_ROLES and obj[0] == verb and len(obj) > 1:
        obj = obj[1:]
    return verb, obj, ordinal, deictic


def _name_score(obj: list[str], el: Element) -> tuple[float, dict]:
    if not obj:
        return 0.0, {}
    name = normalize_name(f"{el.name} {el.value}" if el.role != "edit" else el.name)
    ntoks = [t for t in name.split() if t not in STOP]
    if not ntoks:
        return 0.0, {}
    qn = [normalize_name(t) for t in obj]
    hits = 0.0
    for q in qn:
        best = 0.0
        for n in ntoks:
            if q == n:
                best = 1.0
                break
            if len(q) >= 3 and (n.startswith(q) or q.startswith(n)) and min(len(q), len(n)) >= 3:
                best = max(best, 0.85)
            else:
                r = SequenceMatcher(None, q, n).ratio()
                if r >= 0.75:   # OCR noise ("Sove" vs "Save")
                    best = max(best, r * 0.9)
        hits += best
    recall = hits / len(qn)
    precision = min(1.0, hits / len(ntoks))
    s = 0.7 * recall + 0.3 * precision
    exact = " ".join(qn) == " ".join(ntoks)
    if exact:
        s = min(1.0, s + 0.15)
    return s, {"recall": round(recall, 2), "precision": round(precision, 2), "exact": exact}


def score(query: str, obs: Observation, context: Optional[dict] = None) -> Resolution:
    verb, obj, ordinal, deictic = parse_query(query)
    context = context or {}
    pointed = obs.pointed
    roles = VERB_ROLES.get(verb, ())
    cands: list[Candidate] = []
    for el in obs.elements:
        if el.role in ("header", "statusbar"):
            continue
        ns, why = _name_score(obj, el)
        rs = 1.0 if (roles and el.role in roles) else (0.5 if not roles and el.interactive else 0.0)
        if el.role == "text" and el.source == "ocr" and roles and "text" not in roles:
            rs = 0.3   # plain OCR text is clickable, but less likely to be the target than a real control
        ps = 0.0
        if deictic and pointed is not None:
            if el is pointed:
                ps = 1.0
            elif pointed.rect.contains_rect(el.rect) or el.rect.contains_rect(pointed.rect):
                ps = 0.5
        if obj:
            s = 0.72 * ns + 0.18 * rs + 0.10 * ps
        else:
            s = 0.25 * rs + 0.75 * ps    # "click this": pointing decides
        if not el.enabled:
            s *= 0.3
        if el.role in ("window", "pane", "toolbar", "statusbar") and el.rect.area > 200_000:
            s *= 0.4
        why.update({"name": round(ns, 2), "role": rs, "point": ps})
        if s > 0.05:
            cands.append(Candidate(el, round(s, 4), why))
    cands.sort(key=lambda c: -c.score)

    ordinal_resolved = False
    if ordinal and cands:
        top = cands[0].score
        rep = _repeated_group(cands)
        group = rep or [c for c in cands if c.score >= top - 0.12]
        group.sort(key=lambda c: (c.element.rect.top // 10, c.element.rect.left))
        idx = ordinal - 1 if ordinal > 0 else len(group) - 1
        if 0 <= idx < len(group):
            chosen = group[idx]
            cands.remove(chosen)
            cands.insert(0, Candidate(chosen.element, min(1.0, chosen.score + 0.2), chosen.why | {"ordinal": ordinal}))
            # Resolved locally only when it's clear *what* is being counted: object words, and either a real list
            # (a repeated group of rows) or a group whose members all match those words reasonably. "Open the third
            # one" or a weak match among unrelated controls goes to the user instead.
            ordinal_resolved = bool(obj) and (len(rep) >= 3 or
                                              (len(group) >= 2 and min(c.score for c in group) >= ORDINAL_MIN))

    if ordinal and cands and cands[0].why.get("ordinal") and not ordinal_resolved:
        decision = "ambiguous" if len(cands) > 1 else "llm"
    else:
        decision = "local" if ordinal_resolved else decide(cands, has_object=bool(obj), deictic=deictic)
    return Resolution(decision, cands[:8], verb, ordinal, deictic)


def _repeated_group(cands: list[Candidate]) -> list[Candidate]:
    """For "the third X": find rows of a list (at least 3 left-aligned elements of similar height that each match X at least
    weakly). List rows rarely repeat the noun the user says ("invoice" against "INV-1003 ..."), so the best single name
    match is often the wrong group."""
    pool = [c for c in cands if c.why.get("name", 0) >= 0.3]
    best: list[Candidate] = []
    for c in pool:
        r = c.element.rect
        grp = [d for d in pool if abs(d.element.rect.left - r.left) <= 8 and abs(d.element.rect.height - r.height) <= 6
               and d.element.role == c.element.role]
        if len(grp) >= 3 and len(grp) > len(best):
            best = grp
    return best


HIGH = 0.78
MARGIN = 0.15
ORDINAL_MIN = 0.5      # without a repeated list, every member of the counted group must match this well


def decide(cands: list[Candidate], has_object: bool, deictic: bool) -> str:
    if not cands:
        return "llm" if has_object else "none"
    top = cands[0].score
    second = cands[1].score if len(cands) > 1 else 0.0
    if top >= HIGH and top - second >= MARGIN:
        return "local"
    if top >= 0.6 and top - second < MARGIN and len(cands) > 1 and second >= 0.6:
        return "ambiguous"
    return "llm"
