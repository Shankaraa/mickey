"""Typed questions and answers: the shared contract for every fast-decision backend.

A Jev-style decision is one forward pass over a fixed set of typed options, never free text. Mickey asks one question
per step, "which of these is the next thing to do?". The options are:

  * click <element>   one per candidate element on screen (a pointer into the observation, so it can't hallucinate)
  * done              the task is finished
  * other             none of these (typing, a key, a drag...). Picking it means "not me", and the cascade moves on

A backend returns a probability for every option. The answer is the most likely option, and the confidence is its
probability. Raw confidences are only trusted after calibration (calibrate.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from ..core.types import Action, Element, Observation
from ..perception.ids import literal_name

CLICKY = {"button", "menuitem", "listitem", "link", "tab", "checkbox", "radio", "treeitem", "icon", "text", "cell",
          "combobox"}
SKIP_ROLES = {"header", "statusbar", "window", "pane", "toolbar", "dialog", "document"}
MAX_ELEMENTS = 150      # elements kept per stored step (and so seen by anything trained on the store), and the
                        # candidate cap. Share this constant; don't repeat the number.

_num = re.compile(r"\d+")
_word = re.compile(r"\w+")


@dataclass
class Option:
    kind: str                          # click | done | other
    element: Optional[Element] = None
    dups: int = 1                      # elements on screen sharing this key (identical rows): >1 means never act

    def key(self) -> str:
        return option_key(self.kind, self.element)

    def text(self, clean=lambda s: s) -> str:
        """`clean` (redaction) runs before truncation, so a cut can't split a secret into a shape it misses."""
        if self.kind == "click" and self.element is not None:
            el = self.element
            return f'click {el.role} "{clean(el.name or el.value or "(unnamed)")[:60]}"'
        return {"done": "the task is already finished", "other": "something else (type, press a key, scroll...)"}[self.kind]

    def to_action(self, conf: float, backend: str) -> Action:
        if self.kind == "done":
            return Action(type="done", text="Done.", source="decide", confidence=conf)
        el = self.element
        return Action(type="click", target=el.id, reason=f"Click {el.label()}", source="decide", confidence=conf)


@dataclass
class Decision:
    options: list[Option]
    probs: list[float]
    backend: str
    ms: float = 0.0
    detail: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def best(self) -> int:
        return max(range(len(self.probs)), key=lambda i: self.probs[i]) if self.probs else -1

    @property
    def answer(self) -> Optional[Option]:
        i = self.best
        return self.options[i] if i >= 0 else None

    @property
    def confidence(self) -> float:
        i = self.best
        return float(self.probs[i]) if i >= 0 else 0.0

    @property
    def actionable(self) -> bool:
        """Only a click on a unique element can be acted on. "done" is left to memory and the planner (ending a
        task early is a silent failure nothing verifies), and an identical row would be a coin toss."""
        a = self.answer
        return a is not None and a.kind == "click" and a.dups == 1


def option_key(kind: str, el: Optional[Element]) -> str:
    if kind == "click" and el is not None:
        return f"click|{el.role}|{literal_name(el.name or el.value)}"
    return f"{kind}|"


def executed_key(a: Action, obs: Observation) -> str:
    """The option key of an action that was actually taken, so a backend's answer can be scored against it."""
    if a.type == "done":
        return "done|"
    if a.type == "click" and a.target:
        el = obs.by_id(a.target)
        if el is not None:
            return option_key("click", el)
    return "other|"


def is_candidate(el: Element) -> bool:
    """Could a click reasonably target this element? (role set, skipped container roles, enabled, has a name)."""
    if el.role in SKIP_ROLES or not el.enabled:
        return False
    if not (el.role in CLICKY or el.interactive):
        return False
    return bool(el.name or el.value or el.role == "icon")


def candidates(obs: Observation, limit: int = MAX_ELEMENTS) -> list[Element]:
    """Elements a click could reasonably target, in reading order. Shared by the decision head, the logits backend
    and the world planner, so they all consider the same controls."""
    out = []
    for el in obs.elements:
        if is_candidate(el):
            out.append(el)
            if len(out) >= limit:
                break
    return out


def build_options(obs: Observation, limit: int = MAX_ELEMENTS, with_done: bool = True) -> list[Option]:
    """One option per distinct click target. Elements that share a key (same role and literal name) collapse into one
    option that carries the count, so training labels are never ambiguous and acting on them is refused."""
    opts: list[Option] = []
    by_key: dict[str, Option] = {}
    for el in candidates(obs, limit):
        o = Option("click", el)
        k = o.key()
        if k in by_key:
            by_key[k].dups += 1
            continue
        by_key[k] = o
        opts.append(o)
    if with_done:
        opts.append(Option("done"))
    opts.append(Option("other"))
    return opts


def task_tokens(task: str) -> tuple[set[str], set[str]]:
    """(words, numbers) of the task, lower case. Numbers are kept whole ("1002"), since they name specific rows."""
    low = task.lower()
    return {w for w in _word.findall(low) if len(w) > 1 and not w.isdigit()}, set(_num.findall(low))
