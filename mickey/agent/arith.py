"""Sums said out loud, done on the computer's own Calculator without a language model.

"add 25 and 17", "what is 100 divided by 8", "add 18 percent tax to 1250", "divide this by 5". The sum is turned into the
keys a person would type ("25+17="), typed in one go, and the display is read back and compared with the answer worked
out here. Clicking digit buttons one by one through a model took 20 to 90 seconds and often lost its place.

Anything that is not clearly one sum returns None, and the normal path handles it.
"""
from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass
from typing import Optional

from ..core.log import get_logger
from ..core.types import Action, Observation
from .killswitch import Stopped
from .safety import ALLOW, GateContext

log = get_logger("arith")

_W = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                      "fifteen sixteen seventeen eighteen nineteen twenty".split())}
_W.update({"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
           "hundred": "100", "a hundred": "100", "thousand": "1000", "a thousand": "1000"})
_N = r"(-?\d+(?:\.\d+)?)"
_THAT = r"(?:that|this|it|the result|the answer|the total)"
_OPS = {"plus": "+", "+": "+", "minus": "-", "-": "-", "times": "*", "x": "*", "×": "*", "*": "*", "multiplied by": "*",
        "into": "*", "divided by": "/", "over": "/", "/": "/", "÷": "/"}
_OP = r"(plus|\+|minus|-|times|x|×|\*|multiplied by|into|divided by|over|/|÷)"
_LEAD = re.compile(r"^(?:please |can you |could you )*(?:(?:what is|what's|whats|how much is|calculate|compute|work out|find|"
                   r"tell me|get|do|give me)\s+)?(?:the\s+)?(?:sum\s+)?")
_TAX = r"(?: (?:tax|gst|vat|tip|interest))?"


@dataclass
class Sum:
    keys: str                    # what is typed into the calculator
    value: Optional[float]       # the answer, or None when it depends on what the display shows now
    fresh: bool = True           # start from an empty calculator (False: carry on from the number shown)


def _norm(text: str) -> str:
    t = " ".join((text or "").lower().replace("%", " percent").split()).strip(" .?!")
    t = re.sub(r"\b\d{1,3}(?:,\d{2,3})+\b", lambda m: m[0].replace(",", ""), t)            # 1,250 and 1,20,000
    t = re.sub(r"\b(\w+) point (\w+)\b", lambda m: f"{_W.get(m[1], m[1])}.{_W.get(m[2], m[2])}", t)
    t = re.sub(r"\b(a hundred|a thousand|" + "|".join(k for k in _W if " " not in k) + r")\b", lambda m: _W[m[1]], t)
    t = re.sub(r"\b(times|plus|minus|by|and) (?:for|fore)$", r"\1 4", t)                   # sound-alikes, only where a number must be
    return re.sub(r"\b(times|plus|minus|by) (?:to|too)$", r"\1 2", t)


def _num(v: float) -> str:
    return f"{v:.10f}".rstrip("0").rstrip(".")


def _percent(t: str) -> Optional[Sum]:
    m = re.fullmatch(rf"add {_N} percent{_TAX} (?:to|on) {_N}", t) or re.fullmatch(rf"{_N} percent{_TAX} (?:added to|on top of) {_N}", t)
    up = (m[2], m[1]) if m else None
    m = re.fullmatch(rf"{_N} plus {_N} percent{_TAX}", t)
    up = (m[1], m[2]) if m else up
    if up:
        return Sum(f"{up[0]}*{_num(100 + float(up[1]))}/100=", float(up[0]) * (100 + float(up[1])) / 100)
    m = re.fullmatch(rf"{_N} minus {_N} percent(?: discount)?", t)
    off = (m[1], m[2]) if m else None
    m = re.fullmatch(rf"(?:take )?{_N} percent (?:off|discount on|less than) {_N}", t)
    off = (m[2], m[1]) if m else off
    if off:
        return Sum(f"{off[0]}*{_num(100 - float(off[1]))}/100=", float(off[0]) * (100 - float(off[1])) / 100)
    m = re.fullmatch(rf"{_N} percent of {_N}", t)
    return Sum(f"{m[2]}*{m[1]}/100=", float(m[1]) * float(m[2]) / 100) if m else None


def _chain(t: str) -> Optional[Sum]:
    if not re.fullmatch(rf"{_N}(?: ?{_OP} ?{_N})+", t):
        return None
    toks = re.findall(rf"{_OP}|(\d+(?:\.\d+)?)", t)
    ops, nums = [_OPS[a] for a, _ in toks if a], [b for _, b in toks if b]
    if len(nums) != len(ops) + 1 or not (set(ops) <= {"+", "-"} or set(ops) <= {"*", "/"}):
        return None                                         # mixed kinds: 2+3*4 depends on the calculator's mode
    v = float(nums[0])
    for o, n in zip(ops, nums[1:]):
        f = float(n)
        if o == "/" and f == 0:
            return None
        v = v + f if o == "+" else v - f if o == "-" else v * f if o == "*" else v / f
    return Sum(nums[0] + "".join(o + n for o, n in zip(ops, nums[1:])) + "=", v)


def parse(text: str) -> Optional[Sum]:
    t = _LEAD.sub("", _norm(text), count=1)
    if not t or len(t) > 80:
        return None

    def full(p):
        return re.fullmatch(p, t)

    s = _percent(t)
    if s:
        return s
    m = full(rf"square root of {_N}") or full(rf"root of {_N}")
    if m and float(m[1]) >= 0:
        return Sum(f"{m[1]}@", float(m[1]) ** 0.5)
    m = full(rf"{_N} squared") or full(rf"square of {_N}")
    if m:
        return Sum(f"{m[1]}*{m[1]}=", float(m[1]) ** 2)
    m = full(rf"{_N} cubed") or full(rf"cube of {_N}")
    if m:
        return Sum(f"{m[1]}*{m[1]}*{m[1]}=", float(m[1]) ** 3)
    m = full(rf"(?:split|divide|share) (?:a |the )?(?:bill |total |amount )?(?:of )?{_N}(?: rupees| dollars)? "
             rf"(?:between|among|by|with) {_N}(?: people| persons| friends| ways)?")
    if m and float(m[2]):
        return Sum(f"{m[1]}/{m[2]}=", float(m[1]) / float(m[2]))
    m = full(rf"multiply {_N} (?:by|and|with|into) {_N}")
    if m:
        return Sum(f"{m[1]}*{m[2]}=", float(m[1]) * float(m[2]))
    m = full(rf"(?:subtract|take|take away) {_N} (?:away )?from {_N}")
    if m:
        return Sum(f"{m[2]}-{m[1]}=", float(m[2]) - float(m[1]))
    # carrying on from the number on the display
    for p, op in ((rf"add {_N} (?:to|with) {_THAT}", "+"), (rf"(?:subtract|take|take away) {_N} (?:away )?from {_THAT}", "-"),
                  (rf"multiply {_THAT} (?:by|with|into) {_N}", "*"), (rf"divide {_THAT} (?:by|into) {_N}", "/")):
        m = full(p)
        if m:
            return Sum(f"{op}{m[1]}=", None, fresh=False)
    # numbers called out one by one: "add 45", "plus 12", "minus 5"
    m = full(rf"(add|plus|and|subtract|minus|times|multiply by|divide by|divided by) {_N}")
    if m:
        op = {"add": "+", "plus": "+", "and": "+", "subtract": "-", "minus": "-", "times": "*", "multiply by": "*"}.get(m[1], "/")
        return Sum(f"{op}{m[2]}=", None, fresh=False) if not m[2].startswith("-") else None
    m = full(rf"{_THAT} {_OP} {_N}")
    if m:
        return Sum(f"{_OPS[m[1]]}{m[2]}=", None, fresh=False)
    m = re.match(r"add (.+)$", t)
    if m:
        parts = [p for p in re.split(r"\s*(?:,|\band\b|\bplus\b|\bto\b|\bwith\b)\s*", m[1]) if p]
        if len(parts) >= 2 and all(re.fullmatch(_N, p) for p in parts):
            return Sum("+".join(parts) + "=", sum(map(float, parts)))
    return _chain(t)


def is_calculator(win) -> bool:
    return bool(win is not None and sys.platform == "win32" and (win.title or "").strip().lower() == "calculator")


_SHOWN = re.compile(r"-?[\d,]*\.?\d+(?:e[+-]?\d+)?", re.I)


def shown(agent, win) -> Optional[float]:
    """The number on the Calculator's display."""
    for e in agent.p.read_tree(win, max_elements=120, max_visits=400, timeout_ms=1200):
        if e.automation_id == "CalculatorResults":
            m = _SHOWN.search(e.name or "")
            return float(m[0].replace(",", "")) if m else None
    return None


def _same(a: Optional[float], b: float) -> bool:
    return a is not None and abs(a - b) <= max(1e-6, abs(b) * 1e-9)


def try_arith(agent, task, win, t_start: float) -> Optional[dict]:
    """Runs the sum in the Calculator in front. None (nothing was typed) hands back to the normal path."""
    if task.mode != "act" or task.replay_episode is not None or not is_calculator(win):
        return None
    s = parse(task.text)
    if s is None:
        return None
    before = shown(agent, win)
    if before is None:
        return None                                         # not a mode with a plain display: let the careful path look
    want = s.value
    if want is None:
        n = float(s.keys[1:-1])
        if s.keys[0] == "/" and n == 0:
            return None
        want = {"+": before + n, "-": before - n, "*": before * n, "/": before / n if n else 0.0}[s.keys[0]]
    app = win.key()
    obs = Observation(window=win, elements=[], cursor=agent.p.cursor_pos())
    ctx = GateContext(task=task.text, user_text=f"{task.text} {s.keys}", app_known=agent.store.known_app(app))
    caption = f"Work out {s.keys.rstrip('=').replace('@', ' square root')}"
    acts = [Action("key", text="esc", reason="Clear", source="instant", confidence=1.0)] if s.fresh else []
    acts.append(Action("type", text=s.keys, reason=caption, source="instant", confidence=1.0))
    if any(agent.gate.check(a, obs, ctx).decision != ALLOW for a in acts):
        return None
    fg = agent.p.foreground_window()
    if fg is None or fg.handle != win.handle:
        return None                                         # the keys would go somewhere else
    episode = agent.store.begin_episode(app, task.text, source="agent")
    agent._open_episode = episode
    try:
        agent.kill.arm()
        agent._stop_if_tripped()
        agent.audit.write("decide", task=task.text, app=app, step=0, action=acts[-1].to_dict(), desc=caption,
                          source="instant", confidence=1.0, gate=ALLOW)
        agent.emit("step", {"index": 0, "desc": caption, "source": "instant", "ms": 0, "target_rect": None, "confidence": 1.0})
        for a in acts:
            agent._stop_if_tripped()
            now = agent.p.foreground_window()
            if now is None or now.handle != win.handle:
                return agent._finish(episode, False, "Stopped: another window came to the front.", 0, t_start)
            agent._execute(a, obs)
            time.sleep(0.05)
        got = None
        for _ in range(10):                                 # the display can lag the keys a little
            time.sleep(0.08)
            got = shown(agent, win)
            if _same(got, want):
                break
        agent.observer.invalidate(win)
        ok = _same(got, want)
        agent.audit.write("result", step=0, ok=ok, how=f"display reads {got}", path="instant")
        agent.emit("result", {"ok": ok, "desc": caption, "how": f"the display reads {got}"})
        say = f"That's {_num(got)}." if ok else f"The calculator shows {got}, but I expected {_num(want)}. Please check it."
        return agent._finish(episode, ok, say, 1, t_start)
    except Stopped as st:
        agent.emit("state", {"state": "stopped", "text": f"Stopped. {st.reason}"})
        return agent._finish(episode, None, f"Stopped. {st.reason}", 0, t_start)
    except Exception as e:  # noqa: BLE001
        log.exception("calculator path failed")
        agent.emit("error", {"text": f"Something went wrong: {e}"})
        return agent._finish(episode, False, f"Something went wrong ({e}). Please check the calculator.", 0, t_start)
