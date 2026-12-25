"""The shared data types used throughout mickey. They're plain dataclasses that can be serialized to JSON."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)

    @property
    def area(self) -> int:
        return self.width * self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def contains_rect(self, o: "Rect", slack: int = 2) -> bool:
        return (o.left >= self.left - slack and o.top >= self.top - slack
                and o.right <= self.right + slack and o.bottom <= self.bottom + slack)

    def intersect(self, o: "Rect") -> "Rect":
        return Rect(max(self.left, o.left), max(self.top, o.top), min(self.right, o.right), min(self.bottom, o.bottom))

    def iou(self, o: "Rect") -> float:
        i = self.intersect(o).area
        u = self.area + o.area - i
        return i / u if u else 0.0

    def distance_to(self, x: int, y: int) -> float:
        dx = max(self.left - x, 0, x - self.right)
        dy = max(self.top - y, 0, y - self.bottom)
        return (dx * dx + dy * dy) ** 0.5

    def offset(self, dx: int, dy: int) -> "Rect":
        return Rect(self.left + dx, self.top + dy, self.right + dx, self.bottom + dy)

    def to_list(self) -> list[int]:
        return [self.left, self.top, self.right, self.bottom]

    @staticmethod
    def from_list(v) -> "Rect":
        return Rect(int(v[0]), int(v[1]), int(v[2]), int(v[3]))


# Normalized role vocabulary shared by every platform. The adapters map native roles onto these.
ROLES = (
    "button", "edit", "text", "menuitem", "menu", "checkbox", "radio", "combobox", "list", "listitem",
    "tab", "link", "tree", "treeitem", "table", "cell", "slider", "scrollbar", "icon", "image", "toolbar",
    "window", "dialog", "pane", "canvas", "header", "statusbar", "progress", "spin", "document", "other",
)
INTERACTIVE_ROLES = frozenset({
    "button", "edit", "menuitem", "checkbox", "radio", "combobox", "listitem", "tab", "link",
    "treeitem", "cell", "slider", "icon", "spin", "document", "canvas",
})


@dataclass
class Element:
    id: str                      # stable ID (perception/ids.py)
    role: str
    name: str
    rect: Rect
    source: str = "a11y"         # a11y | ocr | detector | vision | fake
    value: str = ""
    enabled: bool = True
    focused: bool = False
    confidence: float = 1.0
    automation_id: str = ""
    native_role: str = ""
    mark: int = 0                # Set-of-Mark number, assigned per observation
    extra: dict = field(default_factory=dict)

    @property
    def center(self) -> tuple[int, int]:
        return self.rect.center

    @property
    def interactive(self) -> bool:
        return self.role in INTERACTIVE_ROLES or self.source in ("detector", "ocr")

    def label(self) -> str:
        n = self.name or self.value or ""
        return f"{self.role} '{n[:60]}'" if n else self.role

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rect"] = self.rect.to_list()
        return d

    @staticmethod
    def from_dict(d: dict) -> "Element":
        d = dict(d)
        d["rect"] = Rect.from_list(d["rect"])
        known = {f for f in Element.__dataclass_fields__}
        return Element(**{k: v for k, v in d.items() if k in known})


@dataclass
class WindowInfo:
    handle: Any
    title: str
    app: str                     # process or executable name, lower case
    rect: Rect
    pid: int = 0
    wclass: str = ""

    def key(self) -> str:
        """An app identity that stays the same between sessions."""
        return (self.app or self.wclass or "unknown").lower()


@dataclass
class Observation:
    window: Optional[WindowInfo]
    elements: list[Element]
    cursor: tuple[int, int]
    cursor_shape: str = "unknown"      # Tier 0 signal, or "unknown" where the platform can't report it (Wayland)
    screenshot: Any = None             # PIL.Image of the window region, or None
    fingerprint: str = ""              # perception/fingerprint.py
    ts: float = field(default_factory=time.time)
    tiers: dict = field(default_factory=dict)      # tier -> ms spent
    pointed: Optional[Element] = None  # the element under the cursor when the command started

    def by_id(self, eid: str) -> Optional[Element]:
        for e in self.elements:
            if e.id == eid:
                return e
        return None

    def by_mark(self, mark: int) -> Optional[Element]:
        for e in self.elements:
            if e.mark == mark:
                return e
        return None


ACTION_TYPES = ("click", "double_click", "right_click", "move", "drag", "scroll", "type", "key", "wait",
                "focus_window", "done", "ask")
# A program is a structured long-running action. Keep it out of ACTION_TYPES so old world-model feature dimensions
# and saved weights do not change when the planner gains this capability.
EXTENDED_ACTION_TYPES = ACTION_TYPES + ("program", "open")   # open: a web address or an app, in one step


@dataclass
class Action:
    type: str
    target: Optional[str] = None           # element id
    point: Optional[tuple[int, int]] = None
    to_target: Optional[str] = None        # end point for a drag
    to_point: Optional[tuple[int, int]] = None
    text: str = ""                         # for type, key combo, ask question, done summary
    dx: int = 0
    dy: int = 0
    ms: int = 0
    reason: str = ""                       # short caption shown to the user
    source: str = ""                       # replay | world | memory | scorer | llm | user
    confidence: float = 0.0
    replace: bool = False                  # type: replace what the field holds instead of adding to it

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: v for k, v in d.items() if v not in (None, "", 0, 0.0)} | {"type": self.type}

    @staticmethod
    def from_dict(d: dict) -> "Action":
        d = dict(d)
        for k in ("point", "to_point"):
            if d.get(k) is not None:
                d[k] = (int(d[k][0]), int(d[k][1]))
        known = {f for f in Action.__dataclass_fields__}
        a = Action(**{k: v for k, v in d.items() if k in known})
        if a.type not in EXTENDED_ACTION_TYPES:
            raise ValueError(f"unknown action type {a.type!r}")
        return a

    def describe(self, obs: Optional[Observation] = None) -> str:
        el = obs.by_id(self.target) if (obs and self.target) else None
        what = el.label() if el else (f"({self.point[0]}, {self.point[1]})" if self.point else "")
        t = self.type
        if t == "program":
            return self.reason or "Run a checked program"
        if t == "type":
            shown = self.text if len(self.text) <= 40 else self.text[:37] + "..."
            return f"Type “{shown}”" + (f" into {what}" if what else "")
        if t == "key":
            return f"Press {self.text}"
        if t == "scroll":
            return f"Scroll {'down' if self.dy > 0 else 'up' if self.dy < 0 else 'sideways'}" + (f" in {what}" if what else "")
        if t == "drag":
            to_el = obs.by_id(self.to_target) if (obs and self.to_target) else None
            return f"Drag {what} to {to_el.label() if to_el else self.to_point}"
        if t == "wait":
            return f"Wait {self.ms} ms"
        if t == "done":
            return self.text or "Done"
        if t == "ask":
            return self.text
        if t == "focus_window":
            return f"Switch to {self.text}"
        if t == "open":
            return f"Open {self.text}"
        verb = {"click": "Click", "double_click": "Double-click", "right_click": "Right-click", "move": "Point at"}[t]
        return f"{verb} {what}".strip()


@dataclass
class StepResult:
    action: Action
    ok: bool
    verified: bool
    detail: str = ""
    ms: float = 0.0
