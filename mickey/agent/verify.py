"""Verification: did the action actually do what it was supposed to? (adversarial review #7)

Each action type has an expected effect. The checks run in order of reliability:
  1. Semantic (from the element lists): the target's value changed, a checkbox toggled, focus moved, the set of
     visible names changed (a menu or dialog appeared), the window title changed
  2. Region pixels: change inside the target's rectangle (with its neighbourhood), with a caret-sized area ignored
  3. Global: the whole-window change ratio, used only for focus_window and key presses with nothing better available
"Something changed somewhere" isn't enough for a click: the change has to be semantic, or near the target.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..core.types import Action, Element, Observation, Rect
from ..perception import fingerprint as fp
from ..perception.ids import normalize_name


@dataclass
class Check:
    ok: bool
    how: str


_DIGITS = re.compile(r"\d+")


def _names(obs: Observation) -> set[str]:
    """Names that identify the screen. Digits are masked, so a ticking clock, a counter or OCR jitter on numbers
    doesn't count as "the click did something". Plain text elements that are only numbers are skipped entirely."""
    out = set()
    for e in obs.elements:
        n = normalize_name(e.name)
        if not n.strip():
            continue
        masked = _DIGITS.sub("#", n)
        if e.role == "text" and not re.search(r"[a-z]", masked):
            continue
        out.add(f"{e.role}:{masked}")
    return out


def _struct(before: Observation, after: Observation) -> int:
    """How many identifying names appeared or disappeared. One flickering label isn't enough for a pointer action."""
    return len(_names(before) ^ _names(after))


def _find_same(el: Element, obs: Observation):
    for e in obs.elements:
        if e.role == el.role and normalize_name(e.name) == normalize_name(el.name) and e.rect.iou(el.rect) > 0.5:
            return e
    return None


def _same_field(el: Element, obs: Observation) -> Optional[Element]:
    """Find the same field after an edit even when a search/overlay animation moved or resized it."""
    same = _find_same(el, obs)
    if same is not None:
        return same
    matches = [e for e in obs.elements if e.role == el.role and normalize_name(e.name) == normalize_name(el.name)]
    if el.automation_id:
        exact = [e for e in matches if e.automation_id == el.automation_id]
        if len(exact) == 1:
            return exact[0]
    return matches[0] if len(matches) == 1 else None


def verify(action: Action, before: Observation, after: Observation) -> Check:
    if action.type in ("wait", "done", "ask", "move"):
        return Check(True, "no effect expected")
    tb = before.window.title if before.window else ""
    ta = after.window.title if after.window else ""
    if before.window and after.window and before.window.app != after.window.app:
        return Check(True, "window changed")
    if _title_key(tb) != _title_key(ta):
        # a title that only differs in digits (a clock, a counter, "(3) Inbox") is not evidence (review #8)
        return Check(True, "window changed")

    struct = _struct(before, after)
    el = before.by_id(action.target) if action.target else None

    if action.type == "type":
        # Typing only counts when a field's value changed: the target's, or the focused field's, or (for apps with no
        # accessibility values) the typed text itself became visible. Other movement on screen isn't enough.
        if el is not None:
            same = _same_field(el, after)
            if same is not None and same.value != el.value:
                return Check(True, "field value changed")
        if _focused_value_changed(before, after):
            return Check(True, "the focused field's value changed")
        if _text_appeared(action.text, before, after):
            return Check(True, "the typed text appeared")
        return Check(False, "nothing was typed into the field")

    if action.type in ("click", "double_click", "right_click"):
        if el is not None:
            same = _find_same(el, after)
            if same is not None and (same.value != el.value or same.focused != el.focused):
                return Check(True, "control state changed")
            if el.role in ("edit", "document") and same is not None and same.focused:
                return Check(True, "the text field has focus")
            # an edit that didn't take focus or change isn't evidence by itself (review #8): fall through
        if struct >= 2 or (struct == 1 and _new_container(before, after)):
            return Check(True, f"{struct} elements changed")
        if _region_changed(action, before, after, el):
            return Check(True, "the target changed visually")
        return Check(False, "the click had no visible effect")

    if action.type == "key":
        if struct:
            return Check(True, "screen content changed")
        if fp.change_ratio(before.screenshot, after.screenshot) > 0.02:
            return Check(True, "window changed")
        return Check(False, "the key press had no visible effect")

    if action.type in ("scroll", "drag"):
        if struct or fp.change_ratio(before.screenshot, after.screenshot) > 0.01:
            return Check(True, "content moved")
        return Check(False, "nothing moved")

    if action.type == "focus_window":
        return Check(bool(after.window and action.text.lower() in (after.window.title + after.window.app).lower()),
                     "window focus")
    return Check(True, "unchecked")


def _title_key(title: str) -> str:
    return _DIGITS.sub("#", (title or "").strip().lower())


def _focused_value_changed(before: Observation, after: Observation) -> bool:
    for e in after.elements:
        if not e.focused or e.role not in ("edit", "document", "combobox", "text", "spin"):
            continue
        prev = _find_same(e, before)
        if prev is not None and prev.value != e.value:
            return True
    return False


def _visible_text(obs: Observation) -> str:
    return "\n".join(f"{e.name}\n{e.value}" for e in obs.elements).lower()


def _text_appeared(text: str, before: Observation, after: Observation) -> bool:
    want = " ".join((text or "").split()).lower()[:24]
    if not want:
        return False
    b, a = _visible_text(before), _visible_text(after)
    if a.count(want) > b.count(want):
        return True
    # OCR often splits or truncates a line ("Hi from" + "ickey"); accept a clear new prefix of what was typed.
    for n in (12, 8, 6):
        if n >= len(want):
            continue
        prefix = want[:n].rstrip()
        if len(prefix) >= 4 and a.count(prefix) > b.count(prefix):
            return True
    return False


def _new_container(before: Observation, after: Observation) -> bool:
    """A menu, dialog, list or tab appeared: a strong sign that a click worked even if only one name changed."""
    rb = {e.role for e in before.elements}
    return bool({"dialog", "menu", "menuitem", "list", "listitem", "tab", "window"} & ({e.role for e in after.elements} - rb))


def _region_changed(action: Action, before: Observation, after: Observation, el) -> bool:
    if before.screenshot is None or after.screenshot is None or before.window is None:
        return False
    if el is not None:
        r = el.rect
    elif action.point:
        r = Rect(action.point[0] - 40, action.point[1] - 20, action.point[0] + 40, action.point[1] + 20)
    else:
        return False
    w = before.window.rect
    pad = 30
    rel = (r.left - w.left - pad, r.top - w.top - pad, r.right - w.left + pad, r.bottom - w.top + pad)
    return fp.region_changed(before.screenshot, after.screenshot, rel)
