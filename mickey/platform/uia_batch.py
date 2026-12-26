"""The batched accessibility read (Windows UI Automation): the whole window in one cross-process call.

Why: walking the tree element by element costs 8-10 calls into the target app for every node (name, type, rectangle,
offscreen, enabled, focus, id, value...). Each call is a round trip to another process, so a plain window took
0.4-1.3 s to read. A UIA *cache request* asks the app for all of those properties for every node at once
(FindAllBuildCache), and the reads that follow come from this process's own memory.

Measured on one Windows 11 laptop (22 Dec 2026), same windows, same filters, warm (the first read of a window is
slower for both):

    Calculator      walk  385 ms   batched 124 ms
    File Explorer   walk 1194 ms   batched 515 ms
    Chrome          walk  833 ms   batched 348 ms

In all three the two reads returned the very same elements (role, name, rectangle, value, enabled, automation id).

Turning the cached values into Elements is a pure function (`element_from_values`), so it is tested on every OS.
`read_batched` needs Windows and the `uiautomation` package (it uses that package's COM client); any failure there
makes the caller fall back to the walk.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from ..core.types import Element, Rect

# UIA property ids (UIAutomationClient.h)
NAME = 30005
CONTROL_TYPE = 30003
BOUNDING_RECT = 30001
IS_OFFSCREEN = 30022
IS_PASSWORD = 30019
IS_ENABLED = 30010
HAS_FOCUS = 30008
AUTOMATION_ID = 30011
VALUE = 30045                # Value pattern: ValueValue
TOGGLE_STATE = 30086         # Toggle pattern: ToggleToggleState (1 = on)

PROPS = (NAME, CONTROL_TYPE, BOUNDING_RECT, IS_OFFSCREEN, IS_PASSWORD, IS_ENABLED, HAS_FOCUS, AUTOMATION_ID, VALUE,
         TOGGLE_STATE)
TREE_SCOPE_SUBTREE = 4       # the element and all its descendants
TREE_SCOPE_ELEMENT = 1       # what each found element caches about itself
ELEMENT_MODE_NONE = 0        # cached values only: no live references are kept (cheaper, nothing to release later)

_VALUE_ROLES = ("edit", "combobox", "document")


def _s(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _b(v: Any, default: bool = False) -> bool:
    return bool(v) if isinstance(v, (bool, int)) else default


def element_from_values(vals: dict, type_names: dict, roles: dict) -> Optional[Element]:
    """One node's cached values -> an Element, with exactly the filters of the walk in windows.read_tree: nothing
    with no size or off screen, no value read from a password field, and unnamed empty containers left out.

    `vals` maps property id -> value as UIA returns it (an unsupported property comes back as a non-str, non-number
    sentinel and is treated as missing). `type_names` maps control type id -> "ButtonControl" etc.; `roles` maps the
    lowercased short name -> mickey's role."""
    r = vals.get(BOUNDING_RECT)
    try:
        left, top, w, h = (float(x) for x in r)            # cached rectangles are (left, top, width, height)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0 or _b(vals.get(IS_OFFSCREEN)):
        return None
    ct_name = type_names.get(vals.get(CONTROL_TYPE), "")
    ct = ct_name.replace("Control", "").lower()
    role = roles.get(ct, "other")
    name = _s(vals.get(NAME))
    is_pw = _b(vals.get(IS_PASSWORD))
    value = ""
    if role in _VALUE_ROLES and not is_pw:
        value = _s(vals.get(VALUE))
    if role == "checkbox":
        value = "on" if vals.get(TOGGLE_STATE) == 1 else ""
    if not name and role in ("pane", "other", "group") and not value:
        return None
    return Element(id="", role=role, name=name, value=value[:200],
                   rect=Rect(int(left), int(top), int(left + w), int(top + h)), source="a11y",
                   enabled=_b(vals.get(IS_ENABLED), True), focused=_b(vals.get(HAS_FOCUS)),
                   automation_id=_s(vals.get(AUTOMATION_ID)), native_role=ct,
                   extra={"password": True} if is_pw else {})


def read_batched(auto, hwnd: int, roles: dict, max_elements: int,
                 sink: Optional[Callable[[Element], None]] = None) -> list[Element]:
    """Reads the window `hwnd` in one FindAllBuildCache call. Must run on a thread that has COM set up (the caller
    wraps it in uiautomation's UIAutomationInitializerInThread). Raises on any COM problem; the caller then walks.
    Each element is also handed to `sink` as it is built, so a caller that times out keeps what was done."""
    from uiautomation import uiautomation as U           # the package's module: its COM client and type names
    ia = U._AutomationClient.instance().IUIAutomation
    type_names = getattr(U, "ControlTypeNames", None) or getattr(auto, "ControlTypeNames", {})
    req = ia.CreateCacheRequest()
    for pid in PROPS:
        req.AddProperty(pid)
    req.TreeScope = TREE_SCOPE_ELEMENT
    req.TreeFilter = ia.RawViewCondition                   # the same nodes the walk visits
    req.AutomationElementMode = ELEMENT_MODE_NONE
    root = ia.ElementFromHandle(hwnd)
    # Offscreen nodes are dropped by the app itself, so they never cross the process boundary.
    cond = ia.CreatePropertyCondition(IS_OFFSCREEN, False)
    found = root.FindAllBuildCache(TREE_SCOPE_SUBTREE, cond, req)
    out: list[Element] = []
    for k in range(found.Length):
        if len(out) >= max_elements:
            break
        node = found.GetElement(k)
        if k == 0 and _same_node(ia, node, root):
            continue                                       # the walk never included the window itself
        vals = {}
        for pid in PROPS:
            try:
                vals[pid] = node.GetCachedPropertyValue(pid)
            except Exception:  # noqa: BLE001 -- one property the app can't give is just missing
                vals[pid] = None
        el = element_from_values(vals, type_names, roles)
        if el is not None:
            out.append(el)
            if sink is not None:
                sink(el)
    return out


def _same_node(ia, a, b) -> bool:
    try:
        return bool(ia.CompareElements(a, b))
    except Exception:  # noqa: BLE001
        return False
