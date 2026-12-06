"""Muscle memory (experimental, phase 1: learn and list, never act).

Button cards say what a control *does*. A reflex says where a control *is*, so one day a very familiar control could be
used the way a hand finds a TV remote in the dark: without first reading the whole screen. Reading the screen is the
slow part of a step (about 0.6 s per read on a real Windows app); a small patch around one button is far cheaper.

What a reflex stores, for one control in one window context:

    Close (button) on "notepad"
      sits at: top-right, 8 px in from the right, 6 px down   size 46x32   window 1200x800
      look:    a 64-bit fingerprint of the pixels around it (never the pixels themselves)
      seen 9.2x (aged), worked 100%, hot

A reflex becomes **hot** only when the same control, at the same place, with the same look, has worked many times in a
row. If the place or the look changes, the count starts again: a moved or redrawn control loses its reflex at once.
Failures are counted, and every new use shrinks the weight of the older ones (x0.9), like button cards.

Safety, by construction:
  * Controls that delete, send, pay or close for good (anything the safety gate calls destructive) never get a
    reflex, and neither does a control whose name looks like a secret.
  * Editable fields (text boxes, passwords) never get one. Only clicks on plain controls are learned.
  * It stores geometry, a hash, and the control's redacted name. Never typed text, never a screenshot.
  * Phase 1 only *records*. Nothing here moves the mouse. Firing a reflex (a small patch check, then the click, then
    the normal verify) is phase 2 and will still pass the safety gate, the kill switch and the audit log.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Optional

from ..core.log import get_logger
from ..core.types import Element, Observation, Rect
from .cards import _EDITABLE, ctrl_of, risk_of, title_key

log = get_logger("reflex")

DECAY = 0.9            # each new use shrinks the weight of the older ones
HOT_N = 4.0            # weighted uses before a control is "hot" (about five clean uses in a row)
HOT_OK = 0.95          # and this share of them must have worked
MOVE_PX = 6            # a control that moved by more than this is a different place: start counting again
LOOK_BITS = 10         # ... and so is one whose fingerprint differs by more than this many of 64 bits
_POINTER = ("click", "double_click")

SCHEMA = """
CREATE TABLE IF NOT EXISTS reflexes (
  app TEXT NOT NULL, ctrl TEXT NOT NULL, ctx TEXT NOT NULL, data TEXT NOT NULL, updated REAL,
  PRIMARY KEY (app, ctrl, ctx)
);
"""


# --- geometry and look -------------------------------------------------------------------------------------------
def anchor_of(rect: Rect, win: Rect) -> tuple:
    """Where a control sits, measured from the nearest window edges: ('r', 8, 't', 6) is "8 px from the right edge and
    6 px from the top". Measuring from an edge keeps a top-right Close button in the same place when the window is
    resized, which is how people find it too."""
    cx, cy = rect.center
    left, right = rect.left - win.left, win.right - rect.right
    top, bottom = rect.top - win.top, win.bottom - rect.bottom
    h = ("l", left) if cx - win.left <= win.right - cx else ("r", right)
    v = ("t", top) if cy - win.top <= win.bottom - cy else ("b", bottom)
    return (h[0], int(h[1]), v[0], int(v[1]))


def anchor_gap(a: tuple, b: tuple) -> int:
    """Pixels between two anchors; a different edge counts as far away."""
    if not a or not b or a[0] != b[0] or a[2] != b[2]:
        return 10 ** 6
    return max(abs(a[1] - b[1]), abs(a[3] - b[3]))


def fingerprint(shot, rect: Rect, win: Rect) -> str:
    """A 64-bit difference hash (hex) of the control's pixels, or '' when there is no screenshot to take it from.
    It is a hash of brightness differences: it can't be turned back into the picture."""
    if shot is None:
        return ""
    try:
        box = (max(0, rect.left - win.left), max(0, rect.top - win.top),
               min(shot.width, rect.right - win.left), min(shot.height, rect.bottom - win.top))
        if box[2] - box[0] < 4 or box[3] - box[1] < 4:
            return ""
        g = shot.crop(box).convert("L").resize((9, 8))
        px = g.tobytes()
        bits = 0
        for y in range(8):
            for x in range(8):
                bits = (bits << 1) | (1 if px[y * 9 + x] < px[y * 9 + x + 1] else 0)
        return f"{bits:016x}"
    except Exception as e:  # noqa: BLE001 -- a look that can't be taken is just "no look"
        log.debug("no fingerprint: %s", e)
        return ""


def look_gap(a: str, b: str) -> int:
    """How many of the 64 bits differ. Unknown looks count as far apart."""
    if not a or not b:
        return 64
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# --- one reflex --------------------------------------------------------------------------------------------------
@dataclass
class Reflex:
    app: str
    ctrl: str
    ctx: str
    label: str = ""
    role: str = ""
    risk: str = "safe"
    anchor: tuple = ()
    size: tuple = (0, 0)
    win: tuple = (0, 0)
    fp: str = ""
    n: float = 0.0          # aged number of uses at this place and look
    ok: float = 0.0         # aged number of those that worked
    looks: int = 1          # how many times the place or look changed (a moving control is a poor reflex)
    last: float = field(default_factory=time.time)

    @property
    def success(self) -> float:
        return self.ok / self.n if self.n else 0.0

    @property
    def hot(self) -> bool:
        return (self.risk != "destructive" and bool(self.fp) and bool(self.anchor)
                and self.n >= HOT_N and self.success >= HOT_OK)

    def update(self, anchor: tuple, size: tuple, win: tuple, fp: str, ok: bool, now: float) -> bool:
        """Counts one use. Returns True when the control had moved or changed look (the count started again)."""
        changed = bool(self.anchor) and (anchor_gap(self.anchor, anchor) > MOVE_PX
                                         or (self.fp and fp and look_gap(self.fp, fp) > LOOK_BITS))
        if changed:
            self.n = self.ok = 0.0
            self.looks += 1
        self.n = self.n * DECAY + 1.0
        self.ok = self.ok * DECAY + (1.0 if ok else 0.0)
        self.anchor, self.size, self.win, self.last = anchor, size, win, now
        if fp:
            self.fp = fp
        return changed

    def where(self) -> str:
        if not self.anchor:
            return "?"
        h, dx, v, dy = self.anchor
        return f"{'top' if v == 't' else 'bottom'}-{'left' if h == 'l' else 'right'} ({dx},{dy})"

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("anchor", "size", "win"):
            d[k] = list(d[k])
        return d

    @staticmethod
    def from_dict(d: dict) -> "Reflex":
        d = dict(d)
        for k in ("anchor", "size", "win"):
            d[k] = tuple(d.get(k) or ())
        known = set(Reflex.__dataclass_fields__)
        return Reflex(**{k: v for k, v in d.items() if k in known})


# --- the book ----------------------------------------------------------------------------------------------------
class ReflexBook:
    """All reflexes, per app, in memory and backed by the store's database when one is given."""

    def __init__(self, store=None):
        self.store = store
        self._apps: dict[str, dict[tuple, Reflex]] = {}
        self._lock = threading.RLock()
        self._gen: dict[str, int] = {}
        if store is not None:
            with store._lock:
                store.db.executescript(SCHEMA)
                store.db.commit()

    def _app(self, app: str) -> dict[tuple, Reflex]:
        # Loaded on first use, without holding self._lock (a queued write needs it). No store.flush() here: only this
        # book writes reflexes, and what it wrote is already in memory, so waiting for the writer would just add ~10 ms
        # to the first step of every session.
        with self._lock:
            items = self._apps.get(app)
            if items is not None:
                return items
            gen = self._gen.get(app, 0)
        loaded: dict[tuple, Reflex] = {}
        if self.store is not None:
            with self.store._lock:
                rows = self.store.db.execute("SELECT data FROM reflexes WHERE app=?", (app,)).fetchall()
            for (data,) in rows:
                try:
                    r = Reflex.from_dict(json.loads(data))
                    loaded[(r.ctrl, r.ctx)] = r
                except (ValueError, KeyError, TypeError) as e:
                    log.warning("skipping a damaged reflex: %s", e)
        with self._lock:
            items = self._apps.get(app)
            if items is None:
                items = loaded
                if self._gen.get(app, 0) == gen:
                    self._apps[app] = items
            return items

    # --- reading ---------------------------------------------------------------------------------------------
    def reflexes(self, app: str) -> list[Reflex]:
        return sorted(self._app(app).values(), key=lambda r: (-r.hot, -r.n))

    def hot(self, app: str) -> list[Reflex]:
        return [r for r in self.reflexes(app) if r.hot]

    def apps(self) -> list[str]:
        if self.store is None:
            return sorted(self._apps)
        self.store.flush()
        with self.store._lock:
            return [r[0] for r in self.store.db.execute("SELECT DISTINCT app FROM reflexes ORDER BY app")]

    # --- learning --------------------------------------------------------------------------------------------
    def learn_step(self, app: str, action_type: str, el: Optional[Element], before: Observation, ok: bool,
                   now: Optional[float] = None) -> Optional[Reflex]:
        """One executed step. Only a click on a plain, non-destructive control with a known place makes a reflex."""
        if action_type not in _POINTER or el is None or before.window is None:
            return None
        if el.role in _EDITABLE or el.rect.area <= 0:
            return None
        label = el.name or ""
        from ..agent.safety import find_secrets, redact
        ctrl = ctrl_of(el, before.elements)
        if find_secrets(ctrl) or find_secrets(label) or risk_of(label) == "destructive":
            return None                              # never remembered: secrets, and anything destructive
        win = before.window.rect
        if not win.contains_rect(el.rect, slack=4):
            return None
        now = now or time.time()
        anchor = anchor_of(el.rect, win)
        size = (el.rect.width, el.rect.height)
        wsize = (win.width, win.height)
        fp = fingerprint(before.screenshot, el.rect, win)
        ctx = title_key(before.window.app or before.window.title or "")
        items = self._app(app)
        with self._lock:
            items = self._apps.setdefault(app, items)
            r = items.get((ctrl, ctx))
            if r is None:
                r = items[(ctrl, ctx)] = Reflex(app, ctrl, ctx, redact(label)[:60], el.role, "safe")
            moved = r.update(anchor, size, wsize, fp, ok, now)
        if moved:
            log.debug("reflex for %s moved or changed look; counting again", r.label)
        self._persist([r])
        return r

    def _persist(self, items: list[Reflex]) -> None:
        if self.store is None:
            return
        with self._lock:
            rows = [(r.app, r.ctrl, r.ctx, json.dumps(r.to_dict()), r.last) for r in items]
            gens = {r.app: self._gen.get(r.app, 0) for r in items}

        def write() -> None:
            with self._lock:
                live = {a for a, g in gens.items() if self._gen.get(a, 0) == g}
            keep = [r for r in rows if r[0] in live]
            if not keep:
                return
            with self.store._lock:
                self.store.db.executemany(
                    "INSERT OR REPLACE INTO reflexes(app, ctrl, ctx, data, updated) VALUES (?,?,?,?,?)", keep)
                self.store.db.commit()
        self.store.defer(write)

    # --- forgetting ------------------------------------------------------------------------------------------
    def forget(self, app: str) -> int:
        """Wipes one app's reflexes, in memory and in the database. Returns how many were removed."""
        with self._lock:
            n = len(self._apps.get(app, {}))
            self._apps.pop(app, None)
            self._gen[app] = self._gen.get(app, 0) + 1
        if self.store is not None:
            self.store.flush()
            with self.store._lock:
                n = max(n, self.store.db.execute("DELETE FROM reflexes WHERE app=?", (app,)).rowcount)
                self.store.db.commit()
        return n

    def drop(self, app: str) -> None:
        """Forgets an app's reflexes in memory only (after `Store.forget`)."""
        with self._lock:
            self._apps.pop(app, None)
            self._gen[app] = self._gen.get(app, 0) + 1
