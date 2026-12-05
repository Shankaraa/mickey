"""Slot transfer: teach "export invoice INV-1001" once, and it works for "export invoice INV-1003".

A demonstration's task and the current task are aligned word by word (difflib). Where they differ by a same-length
run of words ("1001" ↔ "1003", "Globex 500" ↔ "Initech 300"), the demo's words are slots, and the current
task's words fill them. The stored action is then rewritten: typed text and target names containing a slot value
get the new value. No slot, no change. A slot that would change an action into something not in the current task
is never invented: every inserted string comes verbatim from the user's own request.
"""

from __future__ import annotations

import difflib
import re
from typing import Optional

_TOK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@$/-]*")
_SPLIT = re.compile(r"[-_./]")


def _tokens(s: str) -> list[str]:
    out = []
    for t in _TOK.findall(s or ""):
        out.append(t)
    return out


def _subparts(a: str, b: str) -> list[tuple[str, str]]:
    """'INV-1001' vs 'INV-1003' -> [('INV-1001','INV-1003'), ('1001','1003')] so that both forms can match."""
    pairs = [(a, b)]
    pa, pb = _SPLIT.split(a), _SPLIT.split(b)
    if len(pa) == len(pb) and len(pa) > 1:
        for x, y in zip(pa, pb):
            if x != y and x and y:
                pairs.append((x, y))
    return pairs


def slot_map(demo_task: str, task: str) -> dict[str, str]:
    """Demo value -> current value, for words that differ between the two tasks at aligned positions."""
    a, b = _tokens(demo_task), _tokens(task)
    al, bl = [t.lower() for t in a], [t.lower() for t in b]
    sm = difflib.SequenceMatcher(a=al, b=bl, autojunk=False)
    out: dict[str, str] = {}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace":
            continue
        xs = [x for x in a[i1:i2] if _content(x)]
        ys = [y for y in b[j1:j2] if _content(y)]
        used: set[int] = set()
        for x in xs:
            # pair each content word with the most similar-shaped unused one on the other side
            best, best_s = None, 0.0
            for k, y in enumerate(ys):
                if k in used:
                    continue
                s = _shape_sim(x, y)
                if s > best_s:
                    best, best_s = k, s
            if best is not None and best_s >= 0.5:
                used.add(best)
                for dx, dy in _subparts(x, ys[best]):
                    out.setdefault(dx, dy)
    return out


def _content(w: str) -> bool:
    """Values worth substituting: anything with a digit, or a capitalised name. Plain verbs never are."""
    return len(w) >= 2 and (any(c.isdigit() for c in w) or w[:1].isupper())


def _shape(w: str) -> str:
    return re.sub(r"[a-z]+", "a", re.sub(r"[A-Z]+", "A", re.sub(r"\d+", "9", w)))


def _shape_sim(x: str, y: str) -> float:
    if _shape(x) == _shape(y):
        return 1.0
    if any(c.isdigit() for c in x) != any(c.isdigit() for c in y):
        return 0.0
    return difflib.SequenceMatcher(a=_shape(x), b=_shape(y)).ratio()


def apply(text: str, mapping: dict[str, str]) -> str:
    if not text or not mapping:
        return text
    # One pass, longest key first, case-insensitive, whole-token. Sequential replacement would chain
    # ("1001→1003, 1003→1005" turning 1001 into 1005).
    lut = {k.lower(): v for k, v in mapping.items() if k}
    if not lut:
        return text
    alt = "|".join(re.escape(k) for k in sorted(lut, key=len, reverse=True))
    return re.sub(rf"(?<![A-Za-z0-9])(?:{alt})(?![A-Za-z0-9])", lambda m: lut[m.group(0).lower()], text, flags=re.I)


def transfer(action: dict, locator: Optional[dict], demo_task: str, task: str) -> tuple[dict, Optional[dict], bool]:
    """Returns (action, locator, changed). Never mutates the inputs."""
    m = slot_map(demo_task, task)
    if not m:
        return action, locator, False
    a2 = dict(action)
    changed = False
    for field in ("text", "reason"):     # the reason is what the user reads; it must name the new target
        if a2.get(field):
            t = apply(a2[field], m)
            changed |= field == "text" and t != a2[field]
            a2[field] = t
    l2 = dict(locator) if locator else locator
    if l2 and (l2.get("literal") or l2.get("name")):
        from ..perception.ids import literal_name, normalize_name
        lit = l2.get("literal") or l2["name"]
        hits = [v for k, v in m.items()
                if re.search(rf"(?<![a-z0-9]){re.escape(literal_name(k))}(?![a-z0-9])", lit)]
        if hits:
            changed = True
            new_lit = apply(lit, {literal_name(k): literal_name(v) for k, v in m.items()})
            # the target is "the element whose name contains the new value"; the rest of the old name
            # ("Globex $1,200.00") belongs to the demo's row and must not drag the match back to it
            l2["contains"] = literal_name(max(hits, key=len))
            l2["literal"] = new_lit
            l2["name"] = normalize_name(new_lit)
            l2["automation_id"] = ""     # an id tied to the old row would pull it back to the demo's target
            l2["neighbors"] = []
    return a2, l2, changed
