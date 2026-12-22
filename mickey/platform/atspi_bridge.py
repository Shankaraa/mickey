"""AT-SPI (Linux accessibility) access. It works in-process, or as a tiny stdio JSON server.

Why a bridge: the AT-SPI Python bindings come from the distro (`python3-gi`) and live only in the *system* Python.
mickey often runs in a venv or conda Python that can't import `gi`. Rather than make anyone install anything, the
Linux adapter starts this file under a Python that does have `gi` (usually /usr/bin/python3) and talks JSON lines
over stdin/stdout. This file must stay stdlib + gi only: no numpy, no Pillow, no mickey imports.

Ops (one JSON object per line in, one per line out):
  {"op": "windows"}                                   -> {"ok": true, "windows": [...]}
  {"op": "active"}                                    -> {"ok": true, "window": {...} | null}
  {"op": "tree", "window": ref, "max": N, "visits": M, "timeout_ms": T}
                                                      -> {"ok": true, "elements": [...]}
  {"op": "at", "x": X, "y": Y}                        -> {"ok": true, "element": {...} | null}
  {"op": "act", "ref": ref, "kind": "click"|"focus"|"set_text"|"insert_text", "text": "..."}
                                                      -> {"ok": true, "done": bool, "how": "..."}
  {"op": "selection"}                                 -> {"ok": true, "text": "..."}
  {"op": "ping"}                                      -> {"ok": true}

Refs are integers that stay valid until the next "tree" or "windows" call replaces them. They're kept per
window so that acting on an element from the latest observation of a window still works. Each ref carries the
process's random epoch (ref = epoch * 2**32 + n, epoch reported in the hello), so a ref from a bridge that was
restarted is rejected instead of naming whatever the new process numbered the same.
"""

from __future__ import annotations

import json
import os
import random
import sys
import threading
import collections
import time
from typing import Optional

try:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
    AVAILABLE = True
except Exception:  # noqa: BLE001 -- the caller falls back to the subprocess bridge, or to no Tier 1
    Atspi = None
    AVAILABLE = False

# AT-SPI role name -> mickey role (core/types.py ROLES)
_ROLE = {
    "push button": "button", "toggle button": "button", "button": "button", "split button": "button",
    "text": "edit", "entry": "edit", "password text": "edit", "editbar": "edit", "spin button": "spin",
    "label": "text", "static": "text", "heading": "header", "paragraph": "text", "caption": "text",
    "menu item": "menuitem", "check menu item": "menuitem", "radio menu item": "menuitem", "tearoff menu item": "menuitem",
    "menu": "menu", "menu bar": "menu", "popup menu": "menu",
    "check box": "checkbox", "radio button": "radio", "combo box": "combobox",
    "list": "list", "list box": "list", "list item": "listitem",
    "page tab": "tab", "link": "link",
    "tree": "tree", "tree table": "tree", "tree item": "treeitem",
    "table": "table", "table cell": "cell", "table row": "listitem", "column header": "header", "row header": "header",
    "slider": "slider", "scroll bar": "scrollbar", "icon": "icon", "image": "image", "tool bar": "toolbar",
    "frame": "window", "window": "window", "dialog": "dialog", "alert": "dialog", "file chooser": "dialog",
    "panel": "pane", "filler": "pane", "scroll pane": "pane", "viewport": "pane", "section": "pane",
    "canvas": "canvas", "drawing area": "canvas", "status bar": "statusbar", "progress bar": "progress",
    "document frame": "document", "document web": "document", "document text": "document",
    "terminal": "terminal", "page tab list": "list",
}
_SKIP_CONTAINER = {"pane", "other", "window"}
_CLICK_ACTIONS = ("click", "press", "activate", "jump", "toggle", "open", "select")
REF_EPOCH_SCALE = 1 << 32   # ref = epoch * REF_EPOCH_SCALE + counter


_MENU_ROLES = {"menu", "menu item", "check menu item", "radio menu item", "tearoff menu item", "separator"}


def _menu_role(acc) -> bool:
    try:
        return acc.get_role_name() in _MENU_ROLES
    except Exception:  # noqa: BLE001
        return False


def new_epoch() -> int:
    """A per-process epoch, 1..2**20 (keeps refs well inside JSON's exact-integer range)."""
    return (random.SystemRandom().randrange(1, 1 << 20) ^ (os.getpid() & 0xFFFFF)) or 1


def text_range(role: str, count: int, limit: int = 200) -> tuple[int, int]:
    """Which slice of an accessible text to keep. Fields show their start; a terminal's live prompt and typed command
    are at the end of a long scrollback, so its last characters are the useful ones."""
    if count <= 0:
        return 0, 0
    if role == "terminal":
        return max(0, count - limit), count
    return 0, min(count, limit)


class AtspiTree:
    def __init__(self, epoch: Optional[int] = None):
        if not AVAILABLE and epoch is None:
            raise RuntimeError("AT-SPI (python3-gi) is not available in this Python")
        self._refs: dict[int, object] = {}
        self._win_refs: dict[int, object] = {}
        self.epoch = int(epoch) if epoch is not None else new_epoch()
        self._next = 1
        self._lock = threading.Lock()

    # --- refs ---------------------------------------------------------------
    def _ref(self, acc) -> int:
        r = self.epoch * REF_EPOCH_SCALE + self._next
        self._next += 1
        self._refs[r] = acc
        return r

    def ref_ok(self, ref) -> bool:
        """True if the ref was minted by this process (same epoch). Refs from a previous bridge are rejected."""
        try:
            return int(ref) // REF_EPOCH_SCALE == self.epoch
        except (TypeError, ValueError):
            return False

    # --- helpers --------------------------------------------------------------
    @staticmethod
    def _extents(acc):
        try:
            e = acc.get_extents(Atspi.CoordType.SCREEN)
            return [e.x, e.y, e.x + e.width, e.y + e.height]
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _states(acc) -> set:
        try:
            ss = acc.get_state_set()
            return {s.value_nick for s in ss.get_states()} if hasattr(ss, "get_states") else set()
        except Exception:  # noqa: BLE001
            return set()

    @staticmethod
    def _state_names(acc) -> set:
        out = set()
        try:
            ss = acc.get_state_set()
            for name in ("active", "focused", "enabled", "sensitive", "showing", "visible", "checked", "pressed",
                         "selected", "editable", "focusable", "expanded"):
                st = getattr(Atspi.StateType, name.upper(), None)
                if st is not None and ss.contains(st):
                    out.add(name)
        except Exception:  # noqa: BLE001
            pass
        return out

    def _window_info(self, app, frame) -> dict:
        try:
            pid = app.get_process_id()
        except Exception:  # noqa: BLE001
            pid = 0
        r = self._ref(frame)
        self._win_refs[r] = frame
        return {"ref": r, "title": frame.get_name() or "", "app": app.get_name() or "", "pid": pid,
                "rect": self._extents(frame), "active": "active" in self._state_names(frame)}

    def _frames(self):
        desk = Atspi.get_desktop(0)
        for i in range(desk.get_child_count()):
            try:
                app = desk.get_child_at_index(i)
            except Exception:  # noqa: BLE001
                continue
            if app is None:
                continue
            try:
                n = app.get_child_count()
            except Exception:  # noqa: BLE001
                continue
            for j in range(min(n, 50)):
                try:
                    fr = app.get_child_at_index(j)
                except Exception:  # noqa: BLE001
                    continue
                if fr is not None:
                    yield app, fr

    # --- ops -------------------------------------------------------------------
    def windows(self) -> list[dict]:
        with self._lock:
            self._refs.clear()
            self._win_refs.clear()
            out = []
            for app, fr in self._frames():
                try:
                    role = fr.get_role_name()
                except Exception:  # noqa: BLE001
                    continue
                if role not in ("frame", "window", "dialog", "alert", "file chooser"):
                    continue
                info = self._window_info(app, fr)
                if info["rect"] and info["rect"][2] - info["rect"][0] > 1:
                    out.append(info)
            return out

    def active(self):
        for w in self.windows():
            if w["active"]:
                return w
        return None

    def tree(self, window_ref: int, max_elements=300, max_visits=1500, timeout_ms=1500) -> list[dict]:
        with self._lock:
            root = self._win_refs.get(window_ref)
            if root is None:
                return []
            # keep window refs, drop old element refs
            self._refs = {k: v for k, v in self._refs.items() if k in self._win_refs}
            deadline = time.monotonic() + timeout_ms / 1000.0
            out: list[dict] = []
            # Breadth first: toolbars, the formula bar and dialogs' buttons sit shallow, while a spreadsheet's cells or
            # a long list sit deep, so a capped walk keeps the controls. Hidden subtrees (closed menus can hold
            # thousands of items) are not entered: every child read is a D-Bus round trip.
            queue = collections.deque([(root, 0)])
            visits = 0
            while queue and len(out) < max_elements and visits < max_visits and time.monotonic() < deadline:
                acc, depth = queue.popleft()
                visits += 1
                if acc is not root:
                    states = self._state_names(acc)
                    if "showing" not in states:
                        if "visible" not in states or _menu_role(acc):
                            continue            # hidden, or an entry of a closed menu: not on screen
                        expand = False          # visible but not showing: inside a closed popup
                    else:
                        expand = True
                else:
                    expand = True
                try:
                    n = acc.get_child_count() if expand else 0
                except Exception:  # noqa: BLE001
                    n = 0
                if depth < 40 and n > 400 and self._grid(acc, depth + 1, queue):
                    pass
                elif depth < 40 and n:
                    for i in range(min(n, 400)):
                        try:
                            c = acc.get_child_at_index(i)
                        except Exception:  # noqa: BLE001
                            c = None
                        if c is not None:
                            queue.append((c, depth + 1))
                if acc is root:
                    continue
                d = self._describe(acc)
                if d is not None:
                    out.append(d)
            return out

    @staticmethod
    def _grid(acc, depth: int, queue, rows: int = 10, cols: int = 8) -> bool:
        """A huge table (a spreadsheet has millions of cells, listed row by row) is read as a grid of its first rows
        and columns through the Table interface, so cell B2 is found, not only A1..ZZ1. Rows and columns stop
        where cells are no longer on screen. False when the table interface isn't there."""
        try:
            nr = Atspi.Table.get_n_rows(acc)
            nc = Atspi.Table.get_n_columns(acc)
        except Exception:  # noqa: BLE001
            return False
        if nr <= 0 or nc <= 0:
            return False
        added = 0
        for r in range(min(nr, rows)):
            row_cells = 0
            for c in range(min(nc, cols)):
                try:
                    cell = Atspi.Table.get_accessible_at(acc, r, c)
                    showing = cell is not None and cell.get_state_set().contains(Atspi.StateType.SHOWING)
                except Exception:  # noqa: BLE001
                    showing = False
                if not showing:
                    break
                queue.append((cell, depth))
                row_cells += 1
            if row_cells == 0:
                break
            added += row_cells
        return added > 0

    def _describe(self, acc):
        try:
            rname = acc.get_role_name()
        except Exception:  # noqa: BLE001
            return None
        role = _ROLE.get(rname, "other")
        states = self._state_names(acc)
        if "showing" not in states and "visible" not in states:
            return None
        rect = self._extents(acc)
        if not rect or rect[2] - rect[0] <= 0 or rect[3] - rect[1] <= 0:
            return None
        try:
            name = acc.get_name() or ""
        except Exception:  # noqa: BLE001
            name = ""
        is_pw = rname == "password text"
        value = ""
        # Text is read from fields, table cells (a spreadsheet's values), terminals and whatever is being edited right
        # now: an in-place cell editor is often a nameless "paragraph" that only holds the typed text while focused.
        editing = "focused" in states and "editable" in states
        if (role in ("edit", "combobox", "spin", "document", "cell", "terminal") or editing) and not is_pw:
            try:
                t = acc.get_text_iface() if hasattr(acc, "get_text_iface") else acc
                cnt = Atspi.Text.get_character_count(t)
                start, end = text_range(role, cnt)
                value = Atspi.Text.get_text(t, start, end) or ""
            except Exception:  # noqa: BLE001
                value = ""
        if role in ("checkbox", "radio"):
            value = "on" if "checked" in states else ""
        if not name and role in _SKIP_CONTAINER and not value:
            return None
        if not name and role == "text" and not value:
            return None
        try:
            aid = acc.get_accessible_id() or ""
        except Exception:  # noqa: BLE001
            aid = ""
        return {"ref": self._ref(acc), "role": role, "native_role": rname, "name": name[:200], "value": value[:200],
                "rect": rect, "enabled": ("enabled" in states or "sensitive" in states),
                "focused": "focused" in states, "automation_id": aid, "password": is_pw}

    def at(self, x: int, y: int):
        win = None
        for w in self.windows():
            r = w["rect"]
            if r and r[0] <= x < r[2] and r[1] <= y < r[3] and (win is None or w["active"]):
                win = w
        if win is None:
            return None
        best = None
        for e in self.tree(win["ref"], 400, 2000, 800):
            r = e["rect"]
            if r[0] <= x < r[2] and r[1] <= y < r[3]:
                area = (r[2] - r[0]) * (r[3] - r[1])
                if best is None or area < best[0]:
                    best = (area, e)
        return best[1] if best else None

    def act(self, ref: int, kind: str, text: str = "") -> dict:
        with self._lock:
            acc = self._refs.get(ref)
        if acc is None:
            return {"done": False, "how": "stale element (observe again)"}
        try:
            if kind in ("click", "activate"):
                try:
                    act = acc.get_action_iface() if hasattr(acc, "get_action_iface") else acc
                    n = Atspi.Action.get_n_actions(act)
                    names = [(Atspi.Action.get_action_name(act, i) or "").lower() for i in range(n)]
                except Exception:  # noqa: BLE001
                    names, act = [], None
                for want in _CLICK_ACTIONS:
                    if want in names:
                        ok = Atspi.Action.do_action(act, names.index(want))
                        return {"done": bool(ok), "how": f"a11y action '{want}'"}
                try:
                    comp = acc.get_component_iface() if hasattr(acc, "get_component_iface") else acc
                    if Atspi.Component.grab_focus(comp):
                        return {"done": False, "how": "focused only (no click action)"}
                except Exception:  # noqa: BLE001
                    pass
                return {"done": False, "how": "no a11y action"}
            if kind == "focus":
                comp = acc.get_component_iface() if hasattr(acc, "get_component_iface") else acc
                return {"done": bool(Atspi.Component.grab_focus(comp)), "how": "grab_focus"}
            if kind in ("set_text", "insert_text"):
                et = acc.get_editable_text_iface() if hasattr(acc, "get_editable_text_iface") else None
                if et is None:
                    return {"done": False, "how": "not editable"}
                if kind == "set_text":
                    ok = Atspi.EditableText.set_text_contents(et, text)
                else:
                    try:
                        t = acc.get_text_iface()
                        pos = Atspi.Text.get_caret_offset(t)
                    except Exception:  # noqa: BLE001
                        pos = -1
                    if pos < 0:
                        try:
                            pos = Atspi.Text.get_character_count(acc.get_text_iface())
                        except Exception:  # noqa: BLE001
                            pos = 0
                    ok = Atspi.EditableText.insert_text(et, pos, text, len(text.encode("utf-8")))
                return {"done": bool(ok), "how": f"a11y {kind}"}
        except Exception as e:  # noqa: BLE001
            return {"done": False, "how": f"a11y error: {e}"}
        return {"done": False, "how": f"unknown kind {kind}"}

    def selection(self) -> str:
        w = self.active()
        if not w:
            return ""
        for e in self.tree(w["ref"], 300, 1500, 600):
            if not e["focused"]:
                continue
            acc = self._refs.get(e["ref"])
            try:
                t = acc.get_text_iface()
                if Atspi.Text.get_n_selections(t) > 0:
                    rng = Atspi.Text.get_selection(t, 0)
                    return Atspi.Text.get_text(t, rng.start_offset, rng.end_offset) or ""
            except Exception:  # noqa: BLE001
                return ""
        return ""

    def handle(self, req: dict) -> dict:
        op = req.get("op")
        if op == "ping":
            return {"ok": True}
        if op == "windows":
            return {"ok": True, "windows": self.windows()}
        if op == "active":
            return {"ok": True, "window": self.active()}
        if op == "tree":
            if not self.ref_ok(req.get("window")) or int(req["window"]) not in self._win_refs:
                return {"ok": False, "error": "stale window ref"}   # the caller re-resolves and retries
            return {"ok": True, "elements": self.tree(int(req["window"]), int(req.get("max", 300)),
                                                      int(req.get("visits", 1500)), int(req.get("timeout_ms", 1500)))}
        if op == "at":
            return {"ok": True, "element": self.at(int(req["x"]), int(req["y"]))}
        if op == "act":
            if not self.ref_ok(req.get("ref")):
                return {"ok": True, "done": False, "how": "stale element from an earlier bridge (observe again)"}
            return {"ok": True, **self.act(int(req["ref"]), str(req.get("kind", "click")), str(req.get("text", "")))}
        if op == "selection":
            return {"ok": True, "text": self.selection()}
        return {"ok": False, "error": f"unknown op {op!r}"}


def main() -> int:
    if not AVAILABLE:
        sys.stdout.write(json.dumps({"ok": False, "error": "gi/Atspi not importable"}) + "\n")
        sys.stdout.flush()
        return 2
    tree = AtspiTree()
    sys.stdout.write(json.dumps({"ok": True, "hello": "mickey-atspi", "version": 2, "epoch": tree.epoch}) + "\n")
    sys.stdout.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = tree.handle(json.loads(line))
        except Exception as e:  # noqa: BLE001 -- one bad request must not kill the bridge
            resp = {"ok": False, "error": str(e)}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
