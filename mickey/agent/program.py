"""Programs: how one generic agent handles work that is thousands of mouse moves long.

Clicking through menus takes a handful of decisions. Painting a portrait, sculpting in Blender, laying out a diagram, or
filling 400 spreadsheet rows takes thousands of moves. Asking a model for each move would take hours, and building a
special "mode" for every kind of work doesn't scale. So the planner can answer a step with a **program**: a short JSON
script built from generic operations, which mickey checks and then runs locally at mouse speed.

The model supplies the understanding and the plan: which tools the app has, what the user's style means, which order
to work in. The operations supply the speed and precision. None of them knows about Paint, Blender or any other app:

  read      capture   take pixels from an element, or from another window (e.g. the picture in an image viewer)
  compute   palette, quantize, edges, fill, merge   turn pixels into colours, regions and strokes (perception/strokes.py)
            compare   how close the result looks to a reference (0..1)
  act       click, double_click, right_click, type, key, drag, scroll, draw, wait
  control   for_each (over a list, or a count), observe (re-read the screen), say (progress shown to the user)

Targets are named the way the model sees them: "e7" from the current screen, a visible name ("Edit colors", "Red"), or
{"name": ..., "role": ...}. Names are looked up again on every use, so a dialog that opens halfway through still works.
Coordinates are always fractions inside an element, never free screen positions.

Safety stays the same as for single steps:
  * The program is validated before anything runs: known operations only, variables defined before use, limited
    nesting, size and loop limits.
  * A dry run computes every stroke and estimates the time. That estimate is shown before the user gives control.
  * Every click, key and typed text goes through the same safety gate as a normal step, one by one. Destructive labels
    ask, denied keys block. Strokes are clamped inside their target element.
  * The kill switch is checked between every mouse point, so Esc or moving the mouse stops it immediately.
  * Budgets: at most 20,000 operations, 600,000 points and 120 minutes per program.
"""

from __future__ import annotations

from .safety import find_secrets

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import numpy as np

from ..core.log import get_logger
from ..core.types import Action, Element, Observation, Rect
from ..perception import strokes as sk
from ..perception.ids import Locator, make_locator, normalize_name, relocate

log = get_logger("program")

MAX_JSON = 24_000
MAX_DEPTH = 4
MAX_LOOP = 64
MAX_OPS_RUN = 20_000
MAX_POINTS = 600_000
MAX_MINUTES = 120

INPUT_OPS = {"click", "double_click", "right_click", "type", "key", "drag", "scroll", "draw", "sketch", "pick_color"}
COMPUTE_OPS = {"capture", "palette", "quantize", "edges", "fill", "merge"}
OTHER_OPS = {"for_each", "observe", "say", "wait", "compare"}
OPS = INPUT_OPS | COMPUTE_OPS | OTHER_OPS

# per op: required keys, and keys that name a variable which must already exist
SPEC: dict[str, tuple[set, set]] = {
    "capture": ({"as"}, set()),
    "palette": ({"image", "as"}, {"image"}),
    "quantize": ({"image", "palette", "as"}, {"image", "palette"}),
    "edges": ({"image", "as"}, {"image"}),
    "fill": ({"labels", "index", "as"}, {"labels"}),
    "merge": ({"paths", "as"}, set()),
    "compare": ({"a", "on", "as"}, {"a"}),
    "click": ({"on"}, set()), "double_click": ({"on"}, set()), "right_click": ({"on"}, set()),
    "type": ({"on", "text"}, set()),
    "key": ({"text"}, set()),
    "drag": ({"on", "from", "to"}, set()),
    "scroll": ({"on"}, set()),
    "draw": ({"paths", "on"}, {"paths"}),
    "sketch": ({"shapes", "on"}, set()),
    "pick_color": ({"color"}, set()),
    "wait": (set(), set()), "observe": (set(), set()), "say": ({"text"}, set()),
    "for_each": ({"as", "do"}, set()),
}

_TPL_FULL = re.compile(r"^\{(\w+)(?:\.(\w+))?\}$")
_TPL = re.compile(r"\{(\w+)(?:\.(\w+))?\}")
_EID = re.compile(r"^e\d+$")
_HEX = re.compile(r"^#?[0-9a-fA-F]{6}$")
_SAFE_TYPED = re.compile(r"^[#\d\s.,%-]{1,12}$")


# Common colour names that colour pickers (Paint, GIMP, LibreOffice, ...) put on their swatches, with a typical RGB.
COLOUR_NAMES = {
    "black": (0, 0, 0), "white": (255, 255, 255), "gray": (127, 127, 127), "grey": (127, 127, 127),
    "dark gray": (64, 64, 64), "light gray": (195, 195, 195), "light grey": (195, 195, 195),
    "red": (237, 28, 36), "dark red": (136, 0, 21), "light red": (255, 128, 128), "rose": (255, 174, 201),
    "pink": (255, 174, 201), "orange": (255, 127, 39), "gold": (255, 201, 14), "yellow": (255, 242, 0),
    "light yellow": (239, 228, 176), "lime": (181, 230, 29), "green": (34, 177, 76), "dark green": (0, 100, 0),
    "light green": (144, 238, 144), "turquoise": (0, 162, 232), "cyan": (0, 255, 255),
    "light turquoise": (153, 217, 234), "blue": (0, 0, 255), "light blue": (173, 216, 230), "dark blue": (0, 0, 139),
    "blue-gray": (112, 146, 190), "indigo": (63, 72, 204), "navy": (0, 0, 128), "purple": (163, 73, 164),
    "violet": (148, 0, 211), "lavender": (200, 191, 231), "magenta": (255, 0, 255), "brown": (185, 122, 87),
    "tan": (210, 180, 140), "beige": (245, 245, 220),
}


def _parse_hex(v: str) -> tuple[int, int, int]:
    v = v.strip().lstrip("#")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def nearest_swatch(rgb: tuple[int, int, int], elements) -> Optional[Element]:
    """The on-screen element whose name is a known colour name and whose colour is closest to `rgb`."""
    best, best_d = None, None
    for e in elements:
        ref = COLOUR_NAMES.get((e.name or "").strip().lower())
        if ref is None or not e.enabled:
            continue
        d = sum((a - b) ** 2 for a, b in zip(rgb, ref))
        if best_d is None or d < best_d:
            best, best_d = e, d
    return best


class ProgramError(Exception):
    pass


# ----------------------------------------------------------------------------------------------- validation
def sketch_paths(shapes: Any) -> list:
    """Strokes for a hand-made picture: lines, rectangles and circles given as fractions of the canvas. A circle comes back
    as [("c", x, y, r)] and a square as [("q", x, y, side)]: they need the canvas's proportions to come out even."""
    if not isinstance(shapes, list) or not 1 <= len(shapes) <= 80:
        raise ProgramError("sketch needs 1 to 80 shapes")
    out = []
    try:
        for s in shapes:
            if "line" in s:
                pts = [(float(x), float(y)) for x, y in s["line"]]
            elif "rect" in s:
                a, b, c, d = map(float, s["rect"])
                pts = [(a, b), (c, b), (c, d), (a, d), (a, b)]
            elif "square" in s:
                pts = [("q", *map(float, s["square"]))]
            else:
                pts = [("c", *map(float, s["circle"]))]
            if (len(pts[0]) != 4) if pts[0][0] in ("c", "q") else not 2 <= len(pts) <= 200:
                raise ValueError("wrong number of points")
            out.append(pts)
    except (TypeError, ValueError, KeyError, IndexError) as e:
        raise ProgramError('sketch shapes are {"line":[[x,y],...]}, {"rect":[x0,y0,x1,y1]} or {"circle":[x,y,r]}') from e
    return out


def validate_program(prog: Any, obs: Optional[Observation] = None) -> dict:
    """Checks a program's structure before anything runs. Returns the normalised program, or raises ProgramError."""
    if isinstance(prog, list):
        prog = {"steps": prog}
    if not isinstance(prog, dict) or not isinstance(prog.get("steps"), list) or not prog["steps"]:
        raise ProgramError("a program needs a non-empty list of steps")
    if len(json.dumps(prog)) > MAX_JSON:
        raise ProgramError("the program is too long")

    def check(steps: list, depth: int, scope: set[str]) -> None:
        if depth > MAX_DEPTH:
            raise ProgramError("loops are nested too deeply")
        for i, op in enumerate(steps):
            if not isinstance(op, dict) or op.get("op") not in OPS:
                raise ProgramError(f"step {i + 1}: unknown operation {op.get('op') if isinstance(op, dict) else op!r}")
            name = op["op"]
            req, refs = SPEC[name]
            miss = [k for k in req if k not in op]
            if miss:
                raise ProgramError(f"step {i + 1} ({name}) is missing {', '.join(sorted(miss))}")
            for k in refs:
                v = op[k]
                if not isinstance(v, str) or v not in scope:
                    raise ProgramError(f"step {i + 1} ({name}): {k} uses {v!r} before it's defined")
            if name == "merge":
                ps = op["paths"]
                if not isinstance(ps, list) or not all(isinstance(p, str) and p in scope for p in ps):
                    raise ProgramError(f"step {i + 1} (merge): paths must list variables defined earlier")
            if name == "for_each":
                if "limit" in op and not (isinstance(op["limit"], int) and 1 <= op["limit"] <= MAX_LOOP):
                    raise ProgramError(f"for_each limit must be 1..{MAX_LOOP}")
                if not isinstance(op["as"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,23}", op["as"]):
                    raise ProgramError("for_each needs a short loop variable name")
                src = op.get("in")
                if src is None and "count" not in op:
                    raise ProgramError(f"step {i + 1} (for_each) needs 'in' (a list variable) or 'count'")
                if src is not None and (not isinstance(src, str) or src not in scope):
                    raise ProgramError(f"step {i + 1} (for_each): 'in' uses {src!r} before it's defined")
                if "count" in op and not (isinstance(op["count"], int) and 0 < op["count"] <= MAX_LOOP):
                    raise ProgramError(f"step {i + 1} (for_each): count must be 1..{MAX_LOOP}")
                if not isinstance(op["do"], list) or not op["do"]:
                    raise ProgramError(f"step {i + 1} (for_each): 'do' must be a list of steps")
                check(op["do"], depth + 1, set(scope) | {op["as"]})
            on = op.get("on")
            if isinstance(on, str) and _EID.match(on) and obs is not None and obs.by_id(on) is None:
                raise ProgramError(f"step {i + 1} ({name}): {on} isn't on the screen")
            if name == "key":
                from ..platform.base import parse_combo
                if not isinstance(op["text"], str) or len(op["text"]) > 30:
                    raise ProgramError(f"step {i + 1}: key needs a short combo like 'ctrl+z'")
                # A program may not spell arbitrary text with a series of individual key ops; use `type` so
                # provenance, secret checks and the target field are enforced by Gate.
                try:
                    combo = parse_combo(op["text"])
                except ValueError as e:
                    raise ProgramError("invalid key combo") from e
                if len(combo) == 1 and len(combo[0]) == 1:
                    raise ProgramError("single-character key strokes must use type on an editable element")
                if any(k in ("super", "alt") for k in combo):
                    raise ProgramError("programs cannot send system or menu shortcuts; use a single approved action")
                if any(k in ("ctrl", "shift") for k in combo) and any(len(k) == 1 for k in combo):
                    raise ProgramError("programs cannot send modified character shortcuts")
                if len(combo) > 1 and "ctrl" not in combo:
                    raise ProgramError("only unmodified navigation keys and ctrl+navigation keys are allowed")
            if name == "pick_color" and isinstance(op["color"], str) and "{" not in op["color"]                     and not _HEX.match(op["color"]):
                raise ProgramError(f"step {i + 1} (pick_color): color must look like #rrggbb")
            if name == "sketch":
                sketch_paths(op["shapes"])
            if name == "draw" and "point_delay" in op and not 0.001 <= float(op["point_delay"]) <= 0.1:
                raise ProgramError("point_delay must be 0.001..0.1 seconds")
            if name == "draw" and "region" in op:
                r = op["region"]
                if not (isinstance(r, list) and len(r) == 4 and all(isinstance(x, (int, float)) for x in r)
                        and 0 <= r[0] < r[2] <= 1 and 0 <= r[1] < r[3] <= 1):
                    raise ProgramError("region must be [left, top, right, bottom] fractions in increasing order")
            if name == "fill":
                if op.get("style", "hatch") not in ("hatch", "crosshatch", "scribble", "stipple", "contour"):
                    raise ProgramError("unknown fill style")
                if not 1 <= float(op.get("spacing", 3)) <= 50:
                    raise ProgramError("spacing must be 1..50 pixels")
            if name == "edges" and not 0.5 <= float(op.get("smooth", 1.0)) <= 6:
                raise ProgramError("edges smooth must be 0.5..6")
            if name == "palette" and not 1 <= int(op.get("k", 8)) <= 32:
                raise ProgramError("palette must have 1..32 colours")
            if "as" in op and name != "for_each":
                if not isinstance(op["as"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,23}", op["as"]):
                    raise ProgramError(f"step {i + 1}: 'as' must be a short variable name")
                scope.add(op["as"])

    check(prog["steps"], 0, set())

    def names(steps) -> set:
        out = set()
        for op in steps:
            out.add(op.get("op"))
            if op.get("op") == "for_each":
                out |= names(op.get("do") or [])
        return out
    used = names(prog["steps"])
    if used & {"edges", "fill", "merge"} and "draw" not in used:
        raise ProgramError("the program computes lines but never draws them: add a draw step "
                           "{\"op\":\"draw\",\"paths\":<variable>,\"on\":<canvas element id from SCREEN>}")
    return prog


def portable(prog: dict, obs: Observation) -> dict:
    """A copy with per-screen ids ("e7") replaced by the element's name and role. It can be shown as a future
    suggestion, but a program is never replayed without a fresh dry run and explicit approval."""
    def conv(v):
        if isinstance(v, dict):
            out = {k: conv(x) for k, x in v.items()}
            on = out.get("on")
            if isinstance(on, str) and _EID.match(on):
                el = obs.by_id(on)
                if el is not None and (el.name or "").strip():
                    out["on"] = {"name": el.name, "role": el.role}
            return out
        if isinstance(v, list):
            return [conv(x) for x in v]
        return v
    return conv(prog)


def refs(prog: dict) -> list[str]:
    out: list[str] = []

    def walk(v):
        if isinstance(v, dict):
            on = v.get("on")
            if isinstance(on, str) and _EID.match(on):
                out.append(on)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(prog)
    return out


# ----------------------------------------------------------------------------------------------- runtime
@dataclass
class Runtime:
    platform: Any
    observer: Any
    window: Any
    obs: Observation
    guard: Callable[[], None] = lambda: None
    gate: Callable[[Action, Observation], None] = lambda a, o: None     # raises ProgramError to refuse
    emit: Callable[[str], None] = lambda text: None
    point_delay: float = 0.004       # seconds per interpolated mouse point while drawing (Paint keeps up at ~4 ms)
    motion_ms: int = 120
    # Asks the user before an input the preview couldn't name (raises ProgramError when declined). None: refuse.
    confirm: Optional[Callable[[Action, Observation, str], None]] = None
    # Windows mickey must never read (the gate's blocked apps). None: the default blocked list.
    blocked: Optional[Callable[[Any], bool]] = None
    reobserve_every: int = 50        # strokes between fresh looks while drawing (a dialog may have opened)


@dataclass
class Report:
    ops: int = 0
    strokes: int = 0
    points: int = 0
    clicks: int = 0
    keys: int = 0
    typed: int = 0
    observes: int = 0
    est_ms: float = 0.0
    ms: float = 0.0
    scores: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    targets: list = field(default_factory=list)     # names of the controls the preview resolved (shown on consent)
    pending: list = field(default_factory=list)     # names asked for that should appear after earlier steps
    regions: list = field(default_factory=list)     # places clicked at a point with no named control there

    def targets_line(self, limit: int = 12) -> str:
        """The consent card's list of what the program will touch (review #11)."""
        names = list(dict.fromkeys(self.targets + self.pending))
        bits = []
        if names:
            more = f" (+{len(names) - limit} more)" if len(names) > limit else ""
            bits.append("on: " + ", ".join(f"“{n[:30]}”" for n in names[:limit]) + more)
        if self.regions:
            bits.append("points in: " + ", ".join(self.regions[:4]))
        return " · ".join(bits)

    def summary(self) -> str:
        bits = [f"{self.strokes:,} strokes" if self.strokes else "", f"{self.clicks} clicks" if self.clicks else "",
                f"{self.keys + self.typed} key/type steps" if self.keys + self.typed else ""]
        s = ", ".join(b for b in bits if b) or f"{self.ops} steps"
        if self.scores:
            s += " · " + ", ".join(f"{k} {v:.2f}" for k, v in self.scores.items())
        return s


def fmt_duration(ms: float) -> str:
    s = ms / 1000.0
    if s < 60:
        return f"about {max(1, round(s))} s"
    return f"about {s / 60:.0f} min" if s >= 600 else f"about {s / 60:.1f} min"


class Program:
    """A validated program bound to the screen it was planned on. dry_run() first (estimate, and every computation
    done once), then run()."""

    def __init__(self, prog: dict, rt: Runtime):
        self.prog = validate_program(prog, rt.obs)
        self.rt = rt
        self.locs: dict[str, Locator] = {}
        win = rt.obs.window.rect if rt.obs.window else None
        for eid in refs(self.prog):
            el = rt.obs.by_id(eid)
            if el is not None:
                self.locs[eid] = make_locator(el, rt.obs.elements, win)
        self.dry = False
        self.report = Report()
        self._dirty = False
        self._obs = rt.obs
        self._deadline = 0.0
        self._last_say = 0.0
        self._frozen_source: dict[str, Any] = {}
        self._gate_counts: dict[str, int] = {}
        self._typing_context: dict[str, str] = {}
        self._replace_next = False
        self._preflight_ok = False
        self._env: dict = {}
        # what the user saw on the consent card: clean name -> shown name
        self._pv_names: dict[str, str] = {}
        self._pv_pending: dict[str, str] = {}
        self._pv_regions: dict[str, bool] = {}     # region key -> True when the screen was already changed there
        self._pv_containers: set = set()           # dialogs on the preview screen

    # --- public ---------------------------------------------------------------------------------------------
    def dry_run(self) -> Report:
        self._preflight_ok = False
        self.dry, self.report = True, Report()
        self._env: dict = {}
        self._frozen_source = {}
        self._obs, self._dirty = self.rt.obs, False
        self._pv_names, self._pv_pending, self._pv_regions = {}, {}, {}
        self._pv_containers = {(e.role, _clean(e.name)) for e in self.rt.obs.elements if e.role in _DIALOG_ROLES}
        try:
            self._exec(self.prog["steps"], {}, ())
            if self.report.points > MAX_POINTS:
                raise ProgramError("the program would draw too many points")
            self.report.targets = list(self._pv_names.values())
            self.report.pending = [v for k, v in self._pv_pending.items() if k not in self._pv_names]
            self.report.regions = list(self._pv_regions)
            self._preflight_ok = True
            return self.report
        finally:
            self.dry = False

    def run(self) -> Report:
        if self.dry or not self._preflight_ok:
            raise ProgramError("run requires a successful dry run")
        self._preflight_ok = False
        est = self.report.est_ms
        self.dry, self.report = False, Report(est_ms=est)
        self._obs, self._dirty = self.rt.obs, False
        self._gate_counts = {}
        self._typing_context = {}
        self._replace_next = False
        minutes = min(MAX_MINUTES, float(self.prog.get("max_minutes", MAX_MINUTES)))
        self._deadline = time.monotonic() + minutes * 60
        t0 = time.perf_counter()
        self._env = {}
        try:
            self._exec(self.prog["steps"], {}, ())
        finally:
            self.report.ms = (time.perf_counter() - t0) * 1000
        return self.report

    def max_seconds(self) -> float:
        return min(MAX_MINUTES, float(self.prog.get("max_minutes", MAX_MINUTES))) * 60

    # --- interpreter ----------------------------------------------------------------------------------------
    def _budget(self) -> None:
        self.report.ops += 1
        if self.report.ops > MAX_OPS_RUN:
            raise ProgramError(f"the program ran more than {MAX_OPS_RUN} operations")
        if self.report.points > MAX_POINTS:
            raise ProgramError("the program drew more points than allowed")
        if not self.dry:
            self.rt.guard()
            if time.monotonic() > self._deadline:
                raise ProgramError("the program ran past its time limit")

    def _exec(self, steps: list, loop: dict, sig: tuple) -> None:
        for i, op in enumerate(steps):
            self._budget()
            name = op["op"]
            env = {**self._env, **loop}
            if name == "for_each":
                items = self._items(op, env)
                for j, item in enumerate(items):
                    self._exec(op["do"], {**loop, op["as"]: item}, sig + (j,))
                continue
            if name in COMPUTE_OPS:
                # Every computation is evaluated against its current inputs. Caching across preview and execution
                # (or across an observe/draw) would silently use stale pixels and paint the wrong image.
                value = getattr(self, f"_op_{name}")(self._resolve(op, env), env)
                self._bind(op, loop, value)
                continue
            getattr(self, f"_op_{name}")(self._resolve(op, env), env, loop)
            if self.dry and name in INPUT_OPS:
                self._dirty = True

    def _bind(self, op: dict, loop: dict, value) -> None:
        # a variable made inside a loop lives in that iteration; one made at the top level is global
        if loop:
            loop[op["as"]] = value
        else:
            self._env[op["as"]] = value

    def _items(self, op: dict, env: dict) -> list:
        if "count" in op:
            return [{"index": i, "n": op["count"]} for i in range(int(op["count"]))]
        items = env.get(op["in"])
        if not isinstance(items, list):
            raise ProgramError(f"for_each: {op['in']!r} isn't a list")
        if len(items) > MAX_LOOP and "limit" not in op:
            raise ProgramError(f"for_each has {len(items)} items; set an explicit limit (max {MAX_LOOP})")
        w = op.get("where")
        if isinstance(w, dict) and "field" in w:
            f = w["field"]
            items = [x for x in items if isinstance(x, dict) and (
                ("gt" not in w or float(x.get(f, 0)) > float(w["gt"])) and
                ("lt" not in w or float(x.get(f, 0)) < float(w["lt"])))]
        return items[:min(MAX_LOOP, int(op.get("limit", MAX_LOOP)))]

    def _resolve(self, v, env: dict):
        """Fills {var} and {var.field} templates. A string that is exactly one template keeps the value's type."""
        if isinstance(v, dict):
            return {k: (x if k in ("do", "op") else self._resolve(x, env)) for k, x in v.items()}
        if isinstance(v, list):
            return [self._resolve(x, env) for x in v]
        if not isinstance(v, str) or "{" not in v:
            return v
        m = _TPL_FULL.match(v)
        if m:
            return self._lookup(m.group(1), m.group(2), env)
        return _TPL.sub(lambda mm: str(self._lookup(mm.group(1), mm.group(2), env)), v)

    @staticmethod
    def _lookup(var: str, fld: Optional[str], env: dict):
        if var not in env:
            raise ProgramError(f"{{{var}}} isn't defined here")
        val = env[var]
        if fld is None:
            return val
        if isinstance(val, dict) and fld in val:
            return val[fld]
        raise ProgramError(f"{{{var}.{fld}}}: no field {fld!r}")

    # --- screen access --------------------------------------------------------------------------------------
    def _observe(self) -> Observation:
        if self.dry:
            return self._obs
        self.rt.observer.invalidate(self.rt.window)
        self._obs = self.rt.observer.observe(self.rt.window, force=True)
        self._dirty = False
        self.report.observes += 1
        return self._obs

    def _current(self) -> Observation:
        if self._dirty and not self.dry:
            self._observe()
        return self._obs

    def _element(self, on, required: bool = True) -> Optional[Element]:
        obs = self._current()
        if isinstance(on, str) and on == "window":
            w = obs.window
            return Element("window", "window", w.title if w else "", w.rect if w else Rect(0, 0, 0, 0)) if w else None
        el = self._find(on, obs)
        if el is None and not self.dry:
            el = self._find(on, self._observe())
        if el is None and self.dry and self._may_appear(on):
            return None
        if el is None and required:
            raise ProgramError(f"I couldn't find {self._label(on)} on screen")
        return el

    def _may_appear(self, on) -> bool:
        """A dialog's controls don't exist during the preview. Permit them in dry-run only after a structural
        input (click/key), then require them at runtime before any input is sent."""
        return bool(self._dirty and not (isinstance(on, str) and _EID.match(on)))

    @staticmethod
    def _label(on) -> str:
        if isinstance(on, dict):
            return f"“{on.get('name', '?')}”"
        return f"“{on}”"

    def _find(self, on, obs: Observation) -> Optional[Element]:
        if isinstance(on, str) and _EID.match(on):
            if obs is self.rt.obs:
                return obs.by_id(on)
            loc = self.locs.get(on)
            if loc is None:
                return None
            el, _s = relocate(loc, obs.elements, obs.window.rect if obs.window else None)
            return el
        name, role = (on.get("name", ""), on.get("role")) if isinstance(on, dict) else (str(on), None)
        want = _clean(name)
        if not want:
            return None
        best, best_s, ties = None, 0.0, 0
        for e in obs.elements:
            if role and e.role != role:
                continue
            got = _clean(e.name or e.value)
            if not got:
                continue
            if got == want:
                s = 1.0
            elif got.startswith(want) or want.startswith(got) and len(got) >= 3:
                s = 0.85
            elif len(want) >= 3 and (want in got or got in want):
                s = 0.7
            else:
                continue
            if role:
                s += 0.1
            if not e.enabled:
                s -= 0.3
            if s > best_s:
                best, best_s, ties = e, s, 1
            elif s == best_s:
                ties += 1
        # Ambiguous names must not silently pick the first row or button.
        return best if best_s >= 0.7 and ties == 1 else None

    @staticmethod
    def _point(el: Element, at) -> tuple[int, int]:
        r = el.rect
        fx, fy = (0.5, 0.5) if not at else (float(at[0]), float(at[1]))
        fx, fy = min(1.0, max(0.0, fx)), min(1.0, max(0.0, fy))
        return (int(round(r.left + 1 + fx * max(0, r.width - 3))), int(round(r.top + 1 + fy * max(0, r.height - 3))))

    def _gate(self, a: Action, why: Optional[str] = None) -> None:
        """Every input passes the safety gate. `why` means the preview couldn't name this input: the user is asked
        (the gate can still block), and without a way to ask it's refused."""
        if not self.dry:
            # Keyboard and typed input must land in the very window whose contents were gated. Pointer actions
            # also require it, since a modal or another app can take focus between program operations.
            fg = self.rt.platform.foreground_window()
            if fg is None or self.rt.window is None or fg.handle != self.rt.window.handle:
                raise ProgramError("the target window lost focus; program stopped before sending input")
            if a.type == "type":
                from .safety import find_secrets
                key = a.target or "(unknown)"
                self._gate_counts[key] = self._gate_counts.get(key, 0) + 1
                if self._gate_counts[key] > 128:
                    raise ProgramError("too many typed chunks in the same field")
                previous = self._typing_context.get(key, "")
                full = a.text if self._replace_next else (previous + a.text)
                if find_secrets(full) and not find_secrets(a.text):
                    raise ProgramError("the combined text looks like a secret; type it yourself")
                self._typing_context[key] = full[-512:]
            if why:
                if self.rt.confirm is None:
                    raise ProgramError(f"{why}; not approved")
                self.rt.confirm(a, self._current(), why)
            else:
                self.rt.gate(a, self._current())

    def _say(self, text: str, force: bool = False) -> None:
        now = time.monotonic()
        if not self.dry and (force or now - self._last_say > 0.5):
            self._last_say = now
            self.rt.emit(text)

    # --- what the user approved (reviews #1, #11) ------------------------------------------------------------
    @staticmethod
    def _requested(on) -> str:
        if isinstance(on, dict):
            return _clean(str(on.get("name", "")))
        if isinstance(on, str) and on != "window" and not _EID.match(on):
            return _clean(on)
        return ""

    def _region_key(self, on, el: Optional[Element]) -> str:
        if isinstance(on, str) and on == "window":
            return "the window"
        if el is not None:
            return f"“{(el.name or el.role)[:30]}”"
        return self._label(on)

    def _remember(self, el: Optional[Element]) -> None:
        if el is None:
            return
        key = _clean(el.name or el.value)
        if key:
            self._pv_names.setdefault(key, (el.name or el.value).strip()[:60])

    def _preview(self, op: dict, el: Optional[Element], lookup: bool = False) -> None:
        """Dry run: records what an input op will touch, for the consent card and the run-time check."""
        on = op.get("on")
        if lookup and on is not None:
            if isinstance(on, str) and on == "window":
                el = self._element(on, required=False)
            elif not self._dirty or (isinstance(on, str) and _EID.match(on)):
                el = self._find(on, self.rt.obs)
            else:
                el = None
        if el is None:
            want = self._requested(on)
            if want:
                shown = on.get("name") if isinstance(on, dict) else on
                self._pv_pending.setdefault(want, str(shown).strip()[:60])
            return
        pointy = el.id == "window" or "at" in op or "from" in op
        if not pointy:
            self._remember(el)
            if self._dirty:
                want = self._requested(on)
                if want:
                    self._pv_pending.setdefault(want, str(on.get("name") if isinstance(on, dict) else on)[:60])
            return
        region = self._region_key(on, el)
        if self._dirty:
            self._pv_regions[region] = True        # what's there after earlier steps isn't known yet
            return
        pts = [op[k] for k in ("at", "from", "to") if k in op] or [None]
        for at in pts:
            hit = self._at(el, {**op, "at": at}, self._point(el, at), self.rt.obs)
            if hit is None:
                self._pv_regions.setdefault(region, False)
            else:
                self._remember(hit)

    def _at(self, el: Element, op: dict, pt, obs: Optional[Observation] = None) -> Optional[Element]:
        """The control a pointer action really lands on: the target itself for a plain click on a control, else the
        smallest element under the point."""
        obs = obs or self._current()
        if el.id != "window" and not op.get("at") and "from" not in op:
            return el
        hits = [e for e in obs.elements if e.rect.area > 0 and e.rect.contains(*pt) and e.role != "window"]
        if not hits:
            return el if el.id != "window" else None
        return min(hits, key=lambda e: e.rect.area)

    def _new_dialog_around(self, el: Element, obs: Observation) -> bool:
        for d in obs.elements:
            if d.role in _DIALOG_ROLES and (d.role, _clean(d.name)) not in self._pv_containers \
                    and d.rect.contains_rect(el.rect):
                return True
        return False

    def _vet(self, op: dict, el: Optional[Element], hit: Optional[Element]) -> Optional[str]:
        """Run time: is this input something the consent card showed? Returns a reason to ask the user first, None
        when it was shown, and raises when it plainly wasn't (review #11)."""
        obs = self._current()
        on = op.get("on")
        region = self._region_key(on, el)
        if hit is None:
            if region in self._pv_regions:
                return None
            return "this clicks at a point with no named control under it"
        key = _clean(hit.name or hit.value)
        if key and (key in self._pv_names or key in self._pv_pending):
            return None
        if hit is el:
            want = self._requested(on)
            if want and (want in self._pv_names or want in self._pv_pending):
                return None
            if isinstance(on, str) and _EID.match(on) and on in self.locs:
                return None            # the very element the user saw, found again by its locator
        if self._new_dialog_around(hit, obs):
            return f"{hit.label()} is in a dialog that wasn't there when you approved the program"
        if not key:
            if region in self._pv_regions:
                return "this clicks an unnamed control"
            return "this clicks an unnamed control the preview didn't show"
        if self._pv_regions.get(region):
            return f"{hit.label()} wasn't listed when you approved the program"
        raise ProgramError(f"{hit.label()} wasn't in the program you approved")

    def _still_there(self, el: Element, base: Observation) -> Element:
        obs = self._observe()
        before = {(e.role, _clean(e.name)) for e in base.elements if e.role in _DIALOG_ROLES}
        if any(e.role in _DIALOG_ROLES and (e.role, _clean(e.name)) not in before for e in obs.elements):
            raise ProgramError("a dialog opened while drawing; stopped")
        if obs.window is None or (base.window is not None and obs.window.rect != base.window.rect):
            raise ProgramError("the window moved while drawing; stopped")
        same = [e for e in obs.elements if e.role == el.role and _clean(e.name) == _clean(el.name) and
                e.rect == el.rect]
        if len(same) != 1:
            raise ProgramError(f"{el.label()} moved or disappeared while drawing; stopped")
        return same[0]

    def _blocked(self, w) -> bool:
        fn = self.rt.blocked
        if fn is None:
            from ..core.config import SafetyConfig
            names = [b.lower() for b in SafetyConfig().blocked_apps if b]
            hay = f"{getattr(w, 'app', '')} {getattr(w, 'wclass', '')} {getattr(w, 'title', '')}".lower()
            return any(b in hay for b in names)
        return bool(fn(w))

    # --- operations: compute ---------------------------------------------------------------------------------
    def _op_capture(self, op: dict, env: dict):
        """Pixels of an element of this window, or of the picture in another window (op.window = part of its title)."""
        p = self.rt.platform
        if op.get("window"):
            want = str(op["window"]).lower()
            wins = [w for w in p.list_windows() if want in (w.title + " " + w.app).lower()
                    and (self.rt.window is None or w.handle != self.rt.window.handle)]
            if not wins:
                raise ProgramError(f"no open window matches “{op['window']}”")
            if len(wins) > 1:
                raise ProgramError(f"more than one window matches “{op['window']}”; please be more specific")
            w = wins[0]
            if self._blocked(w):
                raise ProgramError(f"mickey never reads {w.app}, because it's on the blocked list")
            # Capture must be read-only, including during the preview. Normal screenshots show the *visible*
            # desktop, so refuse a source window covered by the target (and other windows): never silently analyse
            # the wrong pixels. The user can arrange them side by side before approving the program.
            if getattr(p, "name", "") != "fake" and _visible_fraction(p, w) < 0.8:   # a browser tab strip may be partly covered; the picture must not be
                raise ProgramError("the source window is covered by another window; put the windows side by side "
                                   "and retry")
            o = self.rt.observer.observe(w, force=True)
            if o.screenshot is None:
                raise ProgramError("I can't take screenshots on this desktop")
            el = self._find(op["on"], o) if op.get("on") else _picture(o)
            if op.get("on") and el is None:
                raise ProgramError(f"source picture {self._label(op['on'])} isn't visible")
            img = _crop(o, el) if el is not None else o.screenshot.crop(
                (0, min(40, o.screenshot.height // 8), o.screenshot.width, o.screenshot.height))
            img = sk.autocrop(img) if op.get("crop", "auto") == "auto" else img
            import hashlib
            digest = hashlib.sha256(img.convert("RGB").tobytes()).digest()
            signature = (w.rect, digest)
            if self.dry:
                self._frozen_source[str(op["window"])] = signature
            elif self._frozen_source.get(str(op["window"])) != signature:
                raise ProgramError("the reference image changed during preview; please try again")
            return img
        el = self._element(op.get("on", "window"))
        o = self._current()
        if el is None or o.screenshot is None:
            raise ProgramError("nothing to capture")
        img = _crop(o, el)
        return sk.autocrop(img) if op.get("crop", "auto") == "auto" else img

    def _op_palette(self, op: dict, env: dict):
        return sk.palette(sk.to_array(env[op["image"]]), int(op.get("k", 8)), float(op.get("lighten", 0.0)),
                          float(op.get("saturate", 1.0)))

    def _op_quantize(self, op: dict, env: dict):
        return sk.quantize(sk.to_array(env[op["image"]]), env[op["palette"]], int(op.get("smooth", 3)))

    def _op_edges(self, op: dict, env: dict):
        return sk.order(sk.edges(sk.to_array(env[op["image"]]), float(op.get("detail", 0.5)),
                                 int(op.get("min_length", 5)), float(op.get("smooth", 1.0))))

    def _op_fill(self, op: dict, env: dict):
        idx = op["index"]
        if isinstance(idx, dict):
            idx = idx.get("index")
        if not isinstance(idx, (int, list, tuple)):
            raise ProgramError("fill needs a palette index or a list of indices")
        return sk.order(sk.fill(env[op["labels"]], idx, str(op.get("style", "hatch")), float(op.get("spacing", 3)),
                                float(op.get("angle", 45)), int(op.get("seed", 0)), float(op.get("jitter", 0))))

    def _op_merge(self, op: dict, env: dict):
        out = sk.Paths([], 1.0)
        for name in op["paths"]:
            p = env.get(name)
            if isinstance(p, sk.Paths):
                out = sk.Paths(out.lines + p.lines, p.aspect)
        return sk.order(out)

    # --- operations: act --------------------------------------------------------------------------------------
    def _clicky(self, op: dict, env: dict, loop: dict, kind: str) -> None:
        el = self._element(op["on"], required=not op.get("optional"))
        self.report.clicks += 1
        self.report.est_ms += 350
        if self.dry:
            self._preview(op, el)
            self._dirty = True
            return
        if el is None:
            return
        pt = self._point(el, op.get("at"))
        hit = self._at(el, op, pt)
        # The gate judges what is actually under the point (review #1): a click "in the window" at a spot that holds
        # a Delete button is a click on Delete. With no control there it's an unnamed point click.
        a = Action(type=kind, target=hit.id if hit is not None else None, point=None if hit is not None else pt,
                   source="program", reason=f"{kind.replace('_', ' ')} {self._label(op['on'])}")
        self._gate(a, self._vet(op, el, hit))
        count = 2 if kind == "double_click" else 1
        self.rt.platform.click(*pt, button="right" if kind == "right_click" else "left", count=count,
                               duration_ms=self.rt.motion_ms, guard=self.rt.guard)
        self._dirty = True
        time.sleep(0.05)

    def _op_pick_color(self, op: dict, env: dict, loop: dict) -> None:
        """Clicks the colour swatch nearest to `color` (#rrggbb), matched by the swatch's name (Red, Lavender, ...)."""
        color = str(op["color"])
        if not _HEX.match(color):
            raise ProgramError(f"pick_color needs #rrggbb, got {color!r}")
        sw = nearest_swatch(_parse_hex(color), self._observe().elements)
        if sw is None:
            raise ProgramError("I can't see any named colour swatches; widen the window or open the colour palette")
        # The preview records the swatch it will click, so the run is checked against what the person approved.
        self._clicky({"on": {"name": sw.name, "role": sw.role}}, env, loop, "click")

    def _op_click(self, op, env, loop):
        self._clicky(op, env, loop, "click")

    def _op_double_click(self, op, env, loop):
        self._clicky(op, env, loop, "double_click")

    def _op_right_click(self, op, env, loop):
        self._clicky(op, env, loop, "right_click")

    def _op_type(self, op: dict, env: dict, loop: dict) -> None:
        text = str(op["text"])
        self.report.typed += 1
        self.report.est_ms += 400 + 15 * len(text)
        if self.dry:
            self._preview(op, None, lookup=True)
            self._dirty = True
            return
        el = self._element(op["on"], required=not op.get("optional"))
        if el is None:
            return
        if el.id == "window":
            raise ProgramError("type needs a named text field, not the whole window")
        a = Action(type="type", target=el.id, text=text, source="program",
                   reason=f"type into {self._label(op['on'])}")
        if el.role not in ("edit", "combobox", "document", "text"):
            raise ProgramError("type needs an editable text control, not a button")
        why = self._vet(op, el, el)
        # Unlike a single planner action, a program can loop thousands of times. Gate on the *entire* stream of
        # typed text, not just one short template expansion, so an OTP/secret cannot be split into harmless chunks.
        self._replace_next = bool(op.get("replace", True))
        self._gate(a, why)
        self._replace_next = False
        if op.get("replace", True):
            self._gate(Action(type="key", text="ctrl+a", source="program"))
        if not el.focused:
            self._gate(Action(type="click", target=el.id, source="program"))
            self.rt.platform.click(*self._point(el, None), duration_ms=self.rt.motion_ms, guard=self.rt.guard)
            time.sleep(0.06)
        if op.get("replace", True):
            self.rt.platform.key("ctrl+a", guard=self.rt.guard)
        secret = bool((el.extra or {}).get("password")) or bool(find_secrets(text))
        try:                       # secret text never goes through the clipboard
            self.rt.platform.type_text(text, guard=self.rt.guard, secret=secret)
        except TypeError:
            self.rt.platform.type_text(text, guard=self.rt.guard)
        self._dirty = True

    def _op_key(self, op: dict, env: dict, loop: dict) -> None:
        from ..platform.base import parse_combo
        combo = parse_combo(str(op["text"]))
        if len(combo) == 1 and len(combo[0]) == 1:
            raise ProgramError("single-character keys must use type on an editable element")
        if any(k in ("super", "alt") for k in combo):
            raise ProgramError("programs cannot send system or menu shortcuts")
        if any(k in ("ctrl", "shift") for k in combo) and any(len(k) == 1 for k in combo):
            raise ProgramError("programs cannot send modified character shortcuts")
        if len(combo) > 1 and "ctrl" not in combo:
            raise ProgramError("only unmodified navigation keys and ctrl+navigation keys are allowed")
        self.report.keys += 1
        self.report.est_ms += 150
        if self.dry:
            self._dirty = True
            return
        self._gate(Action(type="key", text=str(op["text"]), source="program"))
        self.rt.platform.key(str(op["text"]), guard=self.rt.guard)
        self._dirty = True
        time.sleep(0.05)

    def _op_scroll(self, op: dict, env: dict, loop: dict) -> None:
        self.report.est_ms += 200
        if self.dry:
            self._preview(op, None, lookup=True)
            self._dirty = True
            return
        el = self._element(op["on"])
        x, y = self._point(el, op.get("at"))
        hit = self._at(el, op, (x, y))
        self._gate(Action(type="scroll", target=hit.id if hit is not None else None,
                          point=None if hit is not None else (x, y), dy=int(op.get("dy", 3)), source="program"),
                   self._vet(op, el, hit))
        self.rt.platform.scroll(x, y, int(op.get("dx", 0)), int(op.get("dy", 3)), guard=self.rt.guard)
        self._dirty = True

    def _op_drag(self, op: dict, env: dict, loop: dict) -> None:
        self.report.strokes += 1
        self.report.est_ms += 600
        if self.dry:
            self._preview(op, None, lookup=True)
            self._dirty = True
            return
        el = self._element(op["on"])
        (x1, y1), (x2, y2) = self._point(el, op["from"]), self._point(el, op["to"])
        h1 = self._at(el, {**op, "at": op["from"]}, (x1, y1))
        h2 = self._at(el, {**op, "at": op["to"]}, (x2, y2))
        why = self._vet(op, el, h1) or self._vet(op, el, h2)
        self._gate(Action(type="drag", target=h1.id if h1 is not None else None,
                          point=None if h1 is not None else (x1, y1),
                          to_target=h2.id if h2 is not None else None, to_point=None if h2 is not None else (x2, y2),
                          source="program"), why)
        self.rt.platform.drag(x1, y1, x2, y2, guard=self.rt.guard)
        self._dirty = True

    def _op_draw(self, op: dict, env: dict, loop: dict) -> None:
        paths = env[op["paths"]] if isinstance(op["paths"], str) else op["paths"]
        if not isinstance(paths, sk.Paths):
            raise ProgramError("draw needs paths made by edges, fill or merge")
        el = self._element(op["on"])
        if el is None and self.dry and self._may_appear(op["on"]):
            raise ProgramError("draw target must be visible for the size and time preview")
        if el is None:
            raise ProgramError(f"I couldn't find {self._label(op['on'])} on screen")
        if el.id == "window":
            raise ProgramError("draw needs a named on-screen target, not the whole window")
        if self.dry and not self._dirty:
            self._remember(el)
        elif self.dry:
            self._preview(op, el)
        rect = el.rect
        lines = _fit(paths, rect, float(op.get("margin", 0.04)), str(op.get("fit", "contain")),
                     op.get("region"))
        step = max(0.0, float(op.get("point_delay", self.rt.point_delay)))
        n_pts = sum(_interp_count(ln) for ln in lines)
        self.report.strokes += len(lines)
        self.report.points += n_pts
        self.report.est_ms += len(lines) * 330 + n_pts * (step * 1000 + 0.3)
        if self.dry:
            self._dirty = True
            return
        if self.report.points > MAX_POINTS:
            raise ProgramError("the program would draw too many points")
        label = op.get("label") or "Drawing"
        why = self._vet(op, el, el)
        base = self._current()
        every = max(1, int(self.rt.reobserve_every or 50))
        for k, ln in enumerate(lines):
            if k and k % every == 0:
                # Strokes are gated one by one, but against a screen read before the first one: look again now and
                # then, and stop if a dialog opened or the target moved (review #10).
                el = self._still_there(el, base)
            self._gate(Action(type="drag", target=el.id, source="program",
                              reason=f"draw stroke {k + 1}/{len(lines)}"), why if k == 0 else None)
            self.rt.guard()
            if time.monotonic() > self._deadline:
                raise ProgramError("the program ran past its time limit")
            self.rt.platform.path([tuple(p) for p in ln], step_delay=step, guard=self.rt.guard)
            self._say(f"{label} · stroke {k + 1:,} of {len(lines):,}")
        if lines:
            self._dirty = True

    def _op_sketch(self, op: dict, env: dict, loop: dict) -> None:
        el = self._element(op["on"])
        asp = (el.rect.width / max(1, el.rect.height)) if el is not None else 1.0
        lines = []
        for pts in sketch_paths(op["shapes"]):
            if pts[0][0] in ("c", "q"):                 # even on the screen, whatever the canvas's proportions
                kind, cx, cy, r = pts[0]
                t = np.linspace(0, 2 * np.pi, 40) if kind == "c" else np.pi / 4 + np.arange(5) * np.pi / 2
                r = r if kind == "c" else r / 2 * 2 ** 0.5
                ln = np.column_stack([cx + r * np.cos(t) / max(1.0, asp), cy + r * np.sin(t) * min(1.0, asp)])
            else:
                ln = np.array(pts, dtype=float)
            lines.append(np.clip(ln, 0.0, 1.0))
        self._op_draw({"op": "draw", "on": op["on"], "paths": sk.Paths(lines, asp), "margin": 0.02, "fit": "fill",
                       "label": op.get("label") or "Drawing"}, env, loop)

    def _op_wait(self, op: dict, env: dict, loop: dict) -> None:
        ms = max(0, min(5000, int(op.get("ms", 300))))
        self.report.est_ms += ms
        if self.dry:
            return
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            self.rt.guard()
            time.sleep(0.03)

    def _op_observe(self, op: dict, env: dict, loop: dict) -> None:
        self.report.est_ms += 400
        if not self.dry:
            self._observe()

    def _op_say(self, op: dict, env: dict, loop: dict) -> None:
        self._say(str(op["text"])[:120], force=True)

    def _op_compare(self, op: dict, env: dict, loop: dict) -> None:
        if self.dry:
            self._bind(op, loop, 0.0)
            return
        self._observe()
        el = self._element(op["on"])
        if el is None or self._obs.screenshot is None:
            raise ProgramError("cannot compare without the target screenshot")
        cur = _crop(self._obs, el)
        reference = env[op["a"]]
        # Compare the *planned result*, not a full-colour photo against line art: project reference edges into
        # monochrome before measuring if requested. This metric is a progress hint, not a correctness proof.
        if op.get("metric") == "edges":
            from PIL import Image, ImageDraw
            paths = sk.edges(sk.to_array(reference), detail=float(op.get("detail", 0.55)))
            w, h = reference.size
            projected = Image.new("RGB", (w, h), (255, 255, 255))
            pen = ImageDraw.Draw(projected)
            for ln in paths.lines:
                pen.line([(round(x * (w - 1)), round(y * (h - 1))) for x, y in ln], fill=(0, 0, 0))
            reference = projected
        score = sk.similarity(reference, cur)
        self.report.scores[op["as"]] = score
        self._bind(op, loop, score)


# ----------------------------------------------------------------------------------------------- helpers
def _clean(s: str) -> str:
    return normalize_name((s or "").replace("&", "")).rstrip(".: ").strip()


_DIALOG_ROLES = ("dialog", "alert")
_PICTURE_ROLES = ("image", "graphic", "picture", "canvas", "document", "pane")


def _visible_fraction(p, w) -> float:
    """Share of a window's area that is really showing: a grid of points is hit-tested, so a window that is merely
    in front by size (a maximized one that is actually behind, or minimised) doesn't count as covering it."""
    r = w.rect
    if r.width <= 0 or r.height <= 0:
        return 0.0
    own = set(getattr(p, "excluded_windows", ()) or ())      # mickey's own overlay never counts as a cover
    pts = [(r.left + int(r.width * (i + 0.5) / 8), r.top + int(r.height * (j + 0.5) / 8))
           for i in range(8) for j in range(8)]
    seen = hit = 0
    for x, y in pts:
        try:
            top = p.window_at(x, y)
        except Exception:  # noqa: BLE001 -- unknown means "can't tell": treat as covered, the safe answer
            top = None
        if top is not None and top.handle in own:
            continue
        seen += 1
        hit += bool(top is not None and top.handle == w.handle)
    return hit / seen if seen else 0.0


def _picture(o: Observation) -> Optional[Element]:
    """The main picture in a window: its largest image-like element, if it covers a fair part of the window."""
    if o.window is None:
        return None
    area = max(1, o.window.rect.area)
    cands = [e for e in o.elements if e.role in _PICTURE_ROLES and e.rect.area >= 0.08 * area]
    if not cands:
        return None
    return max(cands, key=lambda e: (e.role in ("image", "graphic", "picture"), e.rect.area))


def _crop(o: Observation, el: Element):
    w = o.window.rect
    r = el.rect
    box = (max(0, r.left - w.left), max(0, r.top - w.top), min(o.screenshot.width, r.right - w.left),
           min(o.screenshot.height, r.bottom - w.top))
    if box[2] - box[0] < 4 or box[3] - box[1] < 4:
        raise ProgramError("the capture area is empty")
    return o.screenshot.crop(box)


def _fit(paths: sk.Paths, rect: Rect, margin: float, mode: str, region=None) -> list[np.ndarray]:
    """Maps normalised strokes into the target rectangle, keeping the aspect ratio ("contain"), and clamps every point
    inside it. `region` [x0, y0, x1, y1] (fractions) draws into part of the element only."""
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    if region and len(region) == 4:
        x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in region)
        l, t, r, b = l + x0 * rect.width, t + y0 * rect.height, l + x1 * rect.width, t + y1 * rect.height
    m = max(0.0, min(0.4, margin))
    W, H = (r - l) * (1 - 2 * m), (b - t) * (1 - 2 * m)
    if W < 4 or H < 4:
        return []
    if mode == "fill":
        sw, sh = W, H
    else:
        asp = paths.aspect or 1.0
        sw, sh = (W, W / asp) if W / H < asp else (H * asp, H)
    ox, oy = l + (r - l - sw) / 2, t + (b - t - sh) / 2
    out = []
    lo = np.array([rect.left + 1, rect.top + 1])
    hi = np.array([rect.right - 2, rect.bottom - 2])
    for ln in paths.lines:
        pts = np.column_stack([ox + ln[:, 0] * sw, oy + ln[:, 1] * sh])
        pts = np.clip(np.round(pts), lo, hi).astype(int)
        keep = np.ones(len(pts), bool)
        keep[1:] = np.any(pts[1:] != pts[:-1], axis=1)
        pts = pts[keep]
        if len(pts) == 1:
            pts = np.vstack([pts, pts + [1, 0]])
        out.append(pts)
    return out


def _interp_count(pts: np.ndarray) -> int:
    """How many mouse points Platform.path will send for this stroke (it interpolates every 6 px)."""
    if len(pts) < 2:
        return 1
    d = np.hypot(*np.diff(pts, axis=0).T)
    return int(np.maximum(2, (d / 6).astype(int)).sum())
