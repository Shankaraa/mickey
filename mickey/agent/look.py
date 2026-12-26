"""Scrolling goes to what is under the mouse, like a real wheel, whichever window was clicked last.

The mouse pointer (with Mickey's own things on top of it) is the first layer; the app behind it is the second, and that is
the one that scrolls. No window is brought forward and nothing is clicked. If the pointer rests on Mickey's bar or on the
taskbar, the app just beside it scrolls and the pointer is put back.

"Scroll to the top / bottom" and "keep scrolling" run on their own thread, so Mickey goes on listening: "stop", a click, a
key or the wheel ends them. They end by themselves when nothing moves any more.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Action, Observation, Rect
from .killswitch import Stopped
from .safety import ALLOW, GateContext

log = get_logger("look")

_SHELL = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW"}      # the taskbar and the bare desktop
_TERMINALS = re.compile(r"terminal|conhost|cmd\.exe|powershell|pwsh|alacritty|kitty|konsole|xterm|wezterm|mintty", re.I)
_KEYS = {"pageup": 8, "pagedown": -8, "ctrl+home": "top", "ctrl+end": "bottom"}  # what a key means as a wheel
PAUSE = {"slow": 0.9, "normal": 0.4, "fast": 0.15}      # seconds between notches while it keeps scrolling
KEEP_MAX_S, EDGE_MAX_S = 300.0, 10.0
STILL_S = {"keep": 2.5, "edge": 0.5}                    # nothing moved for this long: the end (a feed gets time to load more)

_STOP = re.compile(r"^(?:(?:ok|okay|yes|please|now|and|just)\s+)*(?:stop(?:\s+(?:it|now|here|there|scrolling|please|that))*|stop,?\s*stop.*|enough|"
                   r"that'?s\s+(?:enough|it)|wait|hold\s+on|pause|halt|cancel|right\s+there)$", re.I)


def _mine(p, w) -> bool:
    return w.handle in p.excluded_windows or (bool(w.pid) and w.pid == os.getpid())


def _usable(p, w) -> bool:
    return w is not None and not _mine(p, w) and w.wclass not in _SHELL


def under_pointer(p):
    """(window, point) that a scroll belongs to, or (None, None)."""
    x, y = p.cursor_pos()
    w = p.window_at(x, y)
    if _usable(p, w):
        return w, (x, y)
    if w is not None:                                   # the bar or the taskbar: the app right next to it
        r, scr = w.rect, p.screen_rect()
        for d in (20, 60, 120, 240):
            for q in ((x, r.top - d), (x, r.bottom + d), (r.left - d, y), (r.right + d, y)):
                if scr.contains(*q) and _usable(p, p.window_at(*q)):
                    return p.window_at(*q), q
    from .launch import fallback_window
    for w in (p.foreground_window(), fallback_window(p)):
        if _usable(p, w):
            return w, w.rect.center
    return None, None


def _frame(p, win, pt):
    """A look at the part of the window round the pointer, or None when this can't be told."""
    if not getattr(p, "shows_scroll", True):
        return None
    try:
        import numpy as np
        s, r, (x, y) = p.screen_rect(), win.rect, pt
        box = Rect(max(s.left, r.left, x - 450), max(s.top, r.top, y - 350), min(s.right, r.right, x + 450), min(s.bottom, r.bottom, y + 350))
        return np.asarray(p.capture(box).convert("L"), dtype="int16")
    except Exception as e:  # noqa: BLE001
        log.debug("can't tell whether it moved: %s", e)
        return None


def _moved(a, b) -> bool:
    """Did the picture change by more than a blinking caret? Unknown counts as yes."""
    if a is None or b is None or a.shape != b.shape:
        return True
    return float((abs(a - b) > 20).mean()) > 0.002


def means_stop(text: str, spoken: bool = False) -> bool:
    """Does this end the scrolling? A `spoken` "stop" is so short that it is often written down as another word ("done",
    "no", "don't"), so while it scrolls any single word that is no command and no noise counts: stopping costs nothing."""
    t = " ".join(re.sub(r"[^\w\s']", " ", (text or "").lower()).split())
    if _STOP.match(t):
        return True
    if not spoken or len(t.split()) != 1 or t in ("faster", "slower", "lower"):
        return False
    if t in ("no", "nope", "don't"):
        return True
    from ..voice import is_noise
    from .instant import parse
    return not is_noise(t) and parse(t, is_browser=True, last_scroll=-3) is None


class Glide:
    """Scrolling that goes on: to one end ("edge"), or steadily until told to stop ("keep")."""

    def __init__(self, p, on_end: Optional[Callable[[str], None]] = None):
        self.p, self.on_end = p, on_end
        self._halt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.mode, self.up, self.speed = "keep", False, "normal"
        self.reason = ""

    @property
    def active(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive() and not self._halt.is_set()

    def start(self, mode: str, up: bool, speed: str = "normal") -> None:
        self.stop()
        self.mode, self.up, self.speed, self.reason = mode, up, speed, ""
        self._halt = threading.Event()
        self._thread = threading.Thread(target=self._go, args=(self._halt,), daemon=True, name="glide")
        self._thread.start()

    def stop(self, reason: str = "") -> bool:
        """True if it was scrolling."""
        was = self.active
        if was:
            self.reason = reason
        self._halt.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(1.0)
        return was

    def tell(self, text: str, spoken: bool = False) -> bool:
        """What you say while it scrolls. True when it was about the scrolling."""
        if not self.active:
            return False
        if means_stop(text, spoken):
            return self.stop("Stopped.")
        t = " ".join(re.sub(r"[^\w\s']", " ", (text or "").lower()).split())
        m = re.match(r"^(?:(?:a\s+(?:bit|little)|much|go|scroll)\s+)*(faster|slower|lower|slow\s+(?:down|it)|speed\s+up)$", t)
        if m and self.mode == "keep":
            order = ["slow", "normal", "fast"]
            i = order.index(self.speed) + (1 if m[1] in ("faster", "speed up") else -1)
            self.speed = order[max(0, min(2, i))]
            return True
        return False

    def _input(self, ev: dict) -> None:
        if not ev.get("synthetic") and ev.get("kind") in ("click", "key", "scroll"):
            self.reason = self.reason or "You took over."
            self._halt.set()                            # never waits here: this is the input hook's own thread

    def _go(self, halt: threading.Event) -> None:
        p, d = self.p, 1 if self.up else -1
        back = p.cursor_pos()
        edge = self.mode == "edge"
        end = "the top" if self.up else "the end"
        try:
            p.start_input_monitor(self._input)
            win, pt = under_pointer(p)
            if win is not None and pt != back:
                p.move_to(*pt)
            t0 = still = time.monotonic()
            before = _frame(p, win, pt) if win is not None else None
            ever, burst = False, 40.0
            while not halt.is_set():
                now = time.monotonic()
                if edge and now - t0 > 3 and win is not None and _TERMINALS.search(win.app or ""):
                    self.reason = f"That should be {end}."          # a program in a terminal keeps redrawing: it never looks still
                    break
                if now - t0 > (EDGE_MAX_S if edge else KEEP_MAX_S):
                    self.reason = f"Stopped after {int(now - t0)} seconds. Say it again to go on."
                    break
                pos = p.cursor_pos()                    # you may move the mouse: it scrolls what is under it now
                w = p.window_at(*pos)
                if _usable(p, w):
                    p._wheel(0, d * (int(burst) if edge else 1))
                    burst = min(250.0, burst * 1.4)     # a long page: faster and faster (one wheel message holds 273 notches)
                    if halt.wait(0.1 if edge else PAUSE[self.speed]):
                        break
                    after = _frame(p, w, pos)
                    if _moved(before, after):
                        still, ever = time.monotonic(), True
                    before = after
                else:                                   # over Mickey's own bar: wait there
                    still = time.monotonic()
                    halt.wait(0.1)
                if time.monotonic() - still > STILL_S[self.mode]:
                    self.reason = f"That's {end}." if ever else f"Nothing moved. Already at {end}?"
                    break
        except Exception as e:  # noqa: BLE001
            log.warning("scrolling stopped: %s", e)
            self.reason = "I couldn't scroll here."
        finally:
            p.stop_input_monitor(self._input)
            took_over = halt.is_set()
            halt.set()
            try:
                if not took_over and pt is not None and pt != back and p.cursor_pos() == pt:
                    p.move_to(*back)
            except Exception:  # noqa: BLE001
                pass
            log.info("scrolling ended: %s", self.reason or "a new command")
            if self.on_end is not None and self.reason:
                self.on_end(self.reason)


def try_look(agent, task, t_start: float) -> Optional[dict]:
    """Runs a request that only scrolls, on the window under the pointer. None: it is something else."""
    from . import instant
    if task.mode != "act" or task.replay_episode is not None:
        return None
    last = getattr(agent, "_instant_last", None)
    last_scroll = last[1] if last and time.monotonic() - last[0] <= instant.REPEAT_WINDOW_S else None
    parsed = instant.parse(task.text, is_browser=True, last_scroll=last_scroll)
    if parsed is None or parsed.code or not all(k in ("scroll", "glide") or (k == "key" and v in _KEYS) for k, v in parsed.steps):
        return None
    p = agent.p
    win, pt = under_pointer(p)
    if win is None:
        if any(k == "glide" for k, _ in parsed.steps):
            return {"ok": False, "summary": "There is nothing to scroll under the mouse."}
        return None
    fg = p.foreground_window()
    if fg is not None and fg.handle == win.handle and any(k == "key" for k, _ in parsed.steps) and not _TERMINALS.search(win.app or ""):
        from .direct import is_sheet
        if is_sheet(win) or not re.search(r"\bscroll|^\W*(?:top|bottom)\W*$", task.text, re.I):
            return None                                 # you are working in it: "go to the top" also moves the caret there

    t0 = time.perf_counter()
    app = win.key()
    obs = Observation(window=win, elements=[], cursor=pt)
    ctx = GateContext(task=task.text, user_text=task.text, app_known=agent.store.known_app(app))
    first = Action("scroll", point=pt, dy=-3, reason=parsed.caption, source="instant", confidence=1.0)
    if agent.gate.check(first, obs, ctx).decision != ALLOW:
        agent.instant_stats["gate"] += 1
        return None
    steps: list = []                                    # notches, then maybe one scroll that goes on
    onward = None
    for kind, v in parsed.steps:
        v = _KEYS[v] if kind == "key" else v
        if kind == "glide":
            way, speed = v
            onward = ("keep", way == "up" if way else (last_scroll or -1) > 0, speed)
        elif v in ("top", "bottom"):
            onward = ("edge", v == "top", "fast")
        else:
            steps.append(v)

    episode = agent.store.begin_episode(app, task.text, source="agent")
    agent._open_episode = episode
    back = p.cursor_pos()
    try:
        agent.kill.arm()
        agent._stop_if_tripped()
        agent.audit.write("decide", task=task.text, app=app, step=0, action=first.to_dict(), desc=parsed.caption, source="instant",
                          confidence=1.0, gate=ALLOW, count=len(steps) + (onward is not None), under_pointer=True)
        agent.emit("step", {"index": 0, "desc": parsed.caption, "source": "instant", "ms": round((time.perf_counter() - t0) * 1000),
                            "target_rect": None, "confidence": 1.0})
        ok, note = True, ""
        if steps:
            before = _frame(p, win, pt)
            for i, dy in enumerate(steps):
                agent._stop_if_tripped()
                p.scroll(*pt, 0, dy, guard=agent.kill.guard)
                if i + 1 < len(steps):
                    time.sleep(instant.CHAIN_GAP_S)
            net = sum(steps)
            if before is not None and net and onward is None:
                for _ in range(8):                      # a page that scrolls has moved by the first or second look
                    time.sleep(0.05)
                    if _moved(before, _frame(p, win, pt)):
                        break
                else:
                    ok, note = False, f"Nothing moved. Already at the {'top' if net > 0 else 'end'}?"
        agent._instant_last = (time.monotonic(), (3 if onward[1] else -3) if onward else parsed.scroll or steps[-1])
        agent._instant_menu = None
        agent.observer.invalidate(win)
        if onward is not None:
            agent.glide.start(*onward)
            note = f"{parsed.caption}. Say “stop” or click to stop."
        elif pt != back:
            time.sleep(0.1)
            p.move_to(*back)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        agent.audit.write("result", step=0, ok=ok, how=note or "instant", path="instant")
        agent.emit("result", {"ok": ok, "desc": parsed.caption, "how": "instant"})
        agent.instant_stats["ran"] += 1
        return agent._finish(episode, ok, note or f"Done: {parsed.caption.lower()}. (instant, {ms:g} ms)", len(parsed.steps), t_start)
    except Stopped as s:
        summary = f"Stopped. {s.reason}"
        agent.emit("state", {"state": "stopped", "text": summary})
        return agent._finish(episode, None, summary, 0, t_start)
