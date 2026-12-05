"""The app map: screens are nodes, controls are the edges between them (phase M3).

Button cards say what one control does. The map joins them: from every stored step it takes (screen before, control,
screen after) and builds a graph per app. Two things come out of it:

  * **Goal search.** The runs you confirmed show where work for a task *happened*: the screen where the first typing
    started, or where the run ended. For a new task, the map finds the shortest chain of reliable clicks from the
    current screen to such a screen. It may combine steps from different runs, so it can reach a screen by a route
    nobody took end to end. It only proposes the first step, then looks again (so a changed screen can't carry it off
    course), and the safety gate and the effect check still apply to every step.
  * **Skills.** Confirmed runs of the same kind of task, summarised as the chain of controls they used. The memory
    policy already replays one run; this is the readable index of what mickey can do in an app (`mickey map`).

The map is conservative. An edge is used only when it was seen several times, nearly always led to the same screen,
and its control isn't a destructive one (delete, send, pay...): the map never steers through those on its own. A
screen it doesn't recognise, or two equally good routes, mean it says nothing and the other policies decide.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from typing import Optional

from ..core.log import get_logger
from ..core.types import Action, Element, Observation
from ..perception.ids import literal_name
from .baseline import Proposal, task_sim
from .cards import ctrl_of, key_risk, risk_of, screen_id
from .store import Store

log = get_logger("appmap")

MIN_EDGE_N = 2
MIN_EDGE_SHARE = 0.8        # of the times the control was used here, it led to the same screen at least this often
MIN_TASK_SIM = 0.2
MAX_PATH = 6
GOAL_MARGIN = 0.2         # one goal screen must match the task this much better than another to break a tie
_num = re.compile(r"\d+")
_EDITABLE = {"edit", "combobox", "document", "password", "spinbutton", "entry", "terminal", "spin"}
_POINTER = ("click", "double_click", "right_click")


@dataclass
class Edge:
    src: str
    ctrl: str
    kind: str                     # click | key
    label: str = ""
    role: str = ""
    risk: str = "safe"
    text: str = ""                # the key combo, for key edges
    n: int = 0
    ok: int = 0
    dst: Counter = field(default_factory=Counter)

    @property
    def top(self) -> tuple[str, int]:
        return self.dst.most_common(1)[0] if self.dst else ("", 0)

    @property
    def reliable(self) -> bool:
        if self.risk == "destructive":
            return False
        d, k = self.top
        return bool(d) and self.n >= MIN_EDGE_N and self.ok >= 0.8 * self.n and k >= MIN_EDGE_SHARE * self.ok \
            and self.risk != "destructive"

    @property
    def dest(self) -> str:
        return self.top[0]


_word = re.compile(r"[\w'-]+|[^\w\s]")


def make_template(tasks: list[str]) -> str:
    """One phrasing for several tasks that used the same chain. Words that differ between runs (a customer, an
    amount, an invoice number) become {slot}; words every run shares stay. One task is its own template."""
    import difflib
    base = _word.findall(tasks[0])
    keep = [True] * len(base)
    for t in tasks[1:]:
        other = _word.findall(t)
        sm = difflib.SequenceMatcher(None, [w.lower() for w in base], [w.lower() for w in other], autojunk=False)
        seen = [False] * len(base)
        for a, _b, n in sm.get_matching_blocks():
            for i in range(a, a + n):
                seen[i] = True
        keep = [k and s for k, s in zip(keep, seen)]
    out: list[str] = []
    for w, k in zip(base, keep):
        if k:
            out.append(w)
        elif not out or out[-1] != "{slot}":
            out.append("{slot}")
    return " ".join(out).replace(" ,", ",").replace(" .", ".")


@dataclass
class Skill:
    task: str                     # one example of the task
    steps: list                   # readable control labels, in order
    runs: int = 1
    typed: bool = False           # it includes typing (a value that changes per run)
    tasks: list = field(default_factory=list)       # distinct phrasings seen (capped)

    @property
    def template(self) -> str:
        return make_template(self.tasks or [self.task])

    def slots(self, task: str) -> Optional[dict]:
        """The values `task` puts in the template's slots, or None when the task doesn't fit this skill."""
        tpl = self.template
        if "{slot}" not in tpl:
            return {} if task_sim(task, self.task) >= 0.5 else None
        # The template is the task's tokens joined by spaces (with " ," and " ." folded); match token by token on the
        # task's own tokens, so punctuation ("INV-1001", "Globex, Inc.") lines up the way make_template split it.
        toks = _word.findall(tpl)
        pat, i = [], 0
        while i < len(toks):
            if toks[i] == "{" and toks[i + 1:i + 3] == ["slot", "}"]:
                pat.append(r"(.+?)")
                i += 3
                continue
            pat.append(re.escape(toks[i]))
            i += 1
        m = re.fullmatch(" ".join(pat), " ".join(_word.findall(task)), re.I)
        if not m:
            return None
        return {f"slot{i + 1}": g for i, g in enumerate(m.groups())}

    def line(self) -> str:
        shown = self.template
        return f"“{shown}” ({self.runs} run{'s' if self.runs != 1 else ''}): " + " → ".join(self.steps)


@dataclass
class Route:
    edges: list                   # [Edge], in order
    target: str                   # the screen it leads to
    why: str = ""

    @property
    def first(self) -> Edge:
        return self.edges[0]


class AppMap:
    def __init__(self, app: str):
        self.app = app
        self.edges: dict[tuple[str, str], Edge] = {}
        self.out: dict[str, list[Edge]] = defaultdict(list)
        self.targets: list[tuple[str, str]] = []          # (screen, task) where work for that task happened
        self.names: dict[str, str] = {}                   # screen -> a readable title
        self.skills_: list[Skill] = []

    # --- building ----------------------------------------------------------------------------------------------
    @classmethod
    def build(cls, app: str, transitions, episodes: list[dict], exclude: frozenset = frozenset()) -> "AppMap":
        m = cls(app)
        info = {e["id"]: e for e in episodes}
        by_ep: dict[int, list] = defaultdict(list)
        for t in transitions:
            if t.episode in exclude or t.next_elements is None:
                continue
            by_ep[t.episode].append(t)
        for ep, steps in by_ep.items():
            steps.sort(key=lambda t: t.step)
            good = bool(info.get(ep)) and (info[ep]["success"] == 1 or
                                           (info[ep]["source"] == "demo" and info[ep]["success"] != 0))
            task = info.get(ep, {}).get("task", "")
            first_work: Optional[str] = None
            chain: list[str] = []
            typed = False
            last_dst = ""
            for t in steps:
                els = [Element.from_dict(d) for d in t.elements]
                nels = [Element.from_dict(d) for d in t.next_elements]
                src = screen_id(t.title, els)
                dst = screen_id(t.next_title, nels)
                m.names.setdefault(src, t.title)
                m.names.setdefault(dst, t.next_title)
                kind = t.action.get("type", "")
                if kind in _POINTER:
                    el = _find(t, els)
                    if el is not None:
                        m._edge(src, ctrl_of(el, els), "click", el, "", bool(t.ok), dst)
                        if good and t.ok:
                            chain.append(_safe(el.name or el.role))
                elif kind == "key":
                    combo = (t.action.get("text") or "").lower()
                    m._edge(src, f"key|{combo}|", "key", None, combo, bool(t.ok), dst, label=combo, role="key",
                            risk=key_risk(combo, els))
                    if good and t.ok:
                        chain.append(f"[{combo}]")
                elif kind in ("type", "scroll", "drag") and good and first_work is None:
                    first_work = src                       # the real work starts on this screen
                    typed = typed or kind == "type"
                    if kind == "type":
                        chain.append("(type)")
                last_dst = dst
            if good and task:
                m.targets.append((first_work or last_dst, task))
                if chain:
                    m._skill(_safe(task, 80), chain, typed)
        return m

    def _edge(self, src: str, ctrl: str, kind: str, el: Optional[Element], text: str, ok: bool, dst: str,
              label: str = "", role: str = "", risk: str = "") -> None:
        e = self.edges.get((src, ctrl))
        if e is None:
            lab = (el.name or ("" if el.role in _EDITABLE else el.value)) if el is not None else label
            from ..agent.safety import redact
            r = risk or (risk_of(lab or "") if kind == "click" else "safe")
            e = self.edges[(src, ctrl)] = Edge(src, ctrl, kind, redact(lab or "")[:60], el.role if el else role,
                                               r, text)
            self.out[src].append(e)
        elif risk == "destructive":
            e.risk = "destructive"            # once seen on a risky screen, the edge stays risky
        e.n += 1
        if ok:
            e.ok += 1
            e.dst[dst] += 1

    def _skill(self, task: str, chain: list, typed: bool) -> None:
        for s in self.skills_:
            if s.steps == chain:
                s.runs += 1
                if task not in s.tasks and len(s.tasks) < 12:
                    s.tasks.append(task)
                return
        self.skills_.append(Skill(task, chain, 1, typed, [task]))

    def skill_for(self, task: str) -> Optional[tuple]:
        """The best known skill for a task and the values it puts in the skill's slots: (Skill, {slot: value})."""
        best = None
        for s in self.skills_:
            vals = s.slots(task)
            if vals is None:
                continue
            score = (s.runs, -len(vals))
            if best is None or score > best[0]:
                best = (score, s, vals)
        return (best[1], best[2]) if best else None

    # --- using it ------------------------------------------------------------------------------------------------
    def screen_of(self, obs: Observation) -> str:
        return screen_id(obs.window.title if obs.window else "", obs.elements)

    def known(self, screen: str) -> bool:
        return screen in self.out or any(e.dest == screen for es in self.out.values() for e in es)

    def goals_for(self, task: str) -> dict[str, float]:
        """Screens where work for tasks like this one happened, with how alike the tasks were."""
        out: dict[str, float] = {}
        for screen, t in self.targets:
            s = task_sim(task, t)
            if s >= MIN_TASK_SIM:
                out[screen] = max(out.get(screen, 0.0), s)
        return out

    def route(self, task: str, here: str, banned: frozenset = frozenset()) -> Optional[Route]:
        """The shortest chain of reliable edges from `here` to a goal screen for this task. None when already there,
        when no goal is known, when there is no reliable chain, or when two different first steps tie."""
        goals = self.goals_for(task)
        if not goals or here in goals or here not in self.out:
            return None
        depth = {here: 0}
        firsts: dict[str, dict] = {here: {}}            # screen -> {first edge key: edge} over all shortest routes
        parent: dict[str, tuple] = {}
        q = deque([here])
        found: list[str] = []
        while q:
            s = q.popleft()
            if depth[s] >= MAX_PATH:
                continue
            for e in self.out.get(s, []):
                if not e.reliable or (e.src, e.ctrl) in banned or not e.dest:
                    continue
                d = e.dest
                if d == here:
                    continue
                if d not in depth:
                    depth[d] = depth[s] + 1
                    parent[d] = (s, e)
                    firsts[d] = {}
                    if d in goals:
                        found.append(d)
                    q.append(d)
                if depth[d] == depth[s] + 1:           # another equally short way in: remember where it started
                    firsts[d].update(firsts[s] or {(e.src, e.ctrl): e})
        if not found:
            return None
        best = min(depth[g] for g in found)
        nearest = [g for g in found if depth[g] == best]
        if len(nearest) > 1:
            # "Does this screen reach the goal?" as a yes/no per candidate: how alike the tasks that did their work
            # there were to this one. A clear winner (a margin of 0.2) breaks the tie; otherwise don't guess.
            ranked = sorted(nearest, key=lambda g: -goals[g])
            if goals[ranked[0]] - goals[ranked[1]] >= GOAL_MARGIN:
                nearest = [ranked[0]]
        starts: dict = {}
        for g in nearest:
            starts.update(firsts[g])
        if len(starts) > 1:
            return None                       # equally short routes start differently: don't guess
        g = nearest[0]
        edges, cur = [], g
        while cur != here:
            prev, e = parent[cur]
            edges.append(e)
            cur = prev
        r = Route(edges[::-1], g)
        r.why = f"{len(r.edges)} step{'s' if len(r.edges) != 1 else ''} to {self.names.get(r.target, 'the work screen')!r}"
        return r

    def skills(self) -> list[Skill]:
        return sorted(self.skills_, key=lambda s: (-s.runs, s.task))

    def stats(self) -> dict:
        return {"screens": len(set(self.out) | {e.dest for es in self.out.values() for e in es if e.dest}),
                "edges": len(self.edges), "reliable": sum(e.reliable for e in self.edges.values()),
                "goals": len(self.targets), "skills": len(self.skills_)}


def _safe(text: str, n: int = 40) -> str:
    """Skill text is shown to the user and may be shared, so secrets are removed before it is stored in the map."""
    from ..agent.safety import find_secrets, redact
    return "(hidden)" if find_secrets(text or "") else redact(text or "")[:n]


def _find(t, els: list[Element]) -> Optional[Element]:
    tid = t.action.get("target")
    for e in els:
        if e.id == tid:
            return e
    return None


def materialize_edge(e: Edge, obs: Observation, task: str) -> Optional[Action]:
    """The action for an edge on the live screen, or None when the control can't be identified for certain. Several
    elements can share an edge's control key (rows INV-1001, INV-1002...): then the task's own numbers must pick
    exactly one."""
    if e.risk == "destructive":
        return None                    # the map never steers through a risky control or key on its own
    if e.kind == "key":
        return Action(type="key", text=e.text, reason=f"Press {e.text}", source="map")
    cands = [x for x in obs.elements if x.enabled and ctrl_of(x, obs.elements) == e.ctrl]
    if len(cands) > 1 or "#" in e.ctrl:
        # a numbered control (a row "INV-1001"): the task's own numbers must pick it, even when it's the only one
        nums = set(_num.findall(task))
        cands = [x for x in cands if nums and set(_num.findall(literal_name(x.name or x.value))) & nums]
    if len(cands) != 1:
        return None
    return Action(type="click", target=cands[0].id, reason=f"Click {cands[0].label()}", source="map")


class MapPolicy:
    """Builds each app's map from the store (once per change in what is confirmed) and proposes the next click."""

    def __init__(self, store: Store, min_conf: float = 0.7):
        self.store = store
        self.min_conf = min_conf
        self._maps: dict[str, tuple[tuple, AppMap]] = {}

    def drop(self, app: str) -> None:
        """Forgets the cached map of an app (after `Store.forget`)."""
        self._maps.pop(app, None)

    def map(self, app: str, exclude: frozenset = frozenset()) -> AppMap:
        eps = self.store.episodes(app)
        key = (self.store.state_key(app), exclude)
        hit = self._maps.get(app)
        if hit and hit[0] == key:
            return hit[1]
        m = AppMap.build(app, self.store.history(app), eps, exclude)
        self._maps[app] = (key, m)
        return m

    def hint(self, task: str, obs: Observation) -> str:
        """One line for the planner: a skill that matches this task in this app, with its slot values. Data, not an order."""
        if obs.window is None:
            return ""
        try:
            hit = self.map(obs.window.key()).skill_for(task)
        except Exception as e:  # noqa: BLE001
            log.debug("skill hint failed: %s", e)
            return ""
        if hit is None or hit[0].runs < 2:
            return ""
        sk, vals = hit
        vs = "; ".join(f"{k}={_safe(v, 30)}" for k, v in vals.items())
        return f"{sk.line()}" + (f" [for this task: {vs}]" if vs else "")

    def propose(self, task: str, obs: Observation, exclude_episode: Optional[int] = None) -> Optional[Proposal]:
        if obs.window is None:
            return None
        app = obs.window.key()
        m = self.map(app, frozenset({exclude_episode}) if exclude_episode is not None else frozenset())
        here = m.screen_of(obs)
        banned: set = set()
        for _ in range(4):                          # an edge whose control isn't on this screen is skipped, not fatal
            r = m.route(task, here, frozenset(banned))
            if r is None:
                return None
            a = materialize_edge(r.first, obs, task)
            if a is not None:
                e = r.first
                conf = round(min(0.95, 0.5 + 0.1 * e.ok) * (0.97 ** (len(r.edges) - 1)), 3)
                a.confidence = conf
                if conf < self.min_conf:
                    return None
                return Proposal(a, conf, "map", f"{r.why}; this control led there {e.ok}/{e.n} times")
            banned.add((r.first.src, r.first.ctrl))
        return None
