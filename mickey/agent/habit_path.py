"""Muscle memory, bigger: use a shortcut or a short chain of clicks that has worked every time (memory/habits.py).

Opt-in: MICKEY_HABITS=1. Without it nothing here runs.

  * Shortcut habit: the task phrase has always been answered by one key combo in this window. The combo goes through
    the safety gate, is pressed, and the window is checked for any visible change.
  * Chain habit: the task phrase has always been the same 2 to 4 clicks. Before each click, a small patch around where
    the button should be is compared with how it looked last time; only a match clicks. After each click the patch is
    checked for an effect before the next one.

Like the single-button reflex, it is built to give up before acting and never to retry after acting:
  * before the first action it hands back (returns None) on any doubt: window not in front, patch looks different,
    gate says anything but "allow"
  * once something has been pressed, a doubt ends the run with a plain account of what was done and what wasn't. The
    careful path is never started on top of a half-done chain.
"""

from __future__ import annotations

import os
import time
from typing import Optional

from ..core.log import get_logger
from ..core.types import Action, Element, Observation, Rect
from ..memory.cards import title_key
from ..memory.reflex import FIRE_BITS, MIN_DETAIL, detail, fingerprint, look_gap, rect_from_anchor
from ..perception import fingerprint as fp
from .killswitch import Stopped
from .reflex_path import _patch, _settled, _verify
from .safety import ALLOW, DIALOG_ANSWERS, RISKY_KEYS, GateContext, answer_word

log = get_logger("habits")


def enabled() -> bool:
    return (os.environ.get("MICKEY_HABITS") or "").strip().lower() in ("1", "true", "yes", "on")


def try_habit(agent, task, win, t_start: float) -> Optional[dict]:
    if task.mode != "act" or task.replay_episode is not None:
        return None
    fg = agent.p.foreground_window()
    if fg is None or fg.handle != win.handle:
        return None
    app = win.key()
    s = agent.habits.shortcut_for(app, task.text, win.title)
    if s is not None:
        return _fire_shortcut(agent, task, win, t_start, s)
    c = agent.habits.chain_for(app, task.text, win.title)
    if c is not None:
        return _fire_chain(agent, task, win, t_start, c)
    return None


# --- shortcut ----------------------------------------------------------------------------------------------------
def _fire_shortcut(agent, task, win, t_start, s) -> Optional[dict]:
    stats = agent.habit_stats
    app = win.key()
    t0 = time.perf_counter()
    if s.combo in RISKY_KEYS:
        stats["gate"] += 1                                # Enter, Delete, Space... may answer a dialog nobody has read
        return None
    obs = Observation(window=win, elements=[], cursor=agent.p.cursor_pos())
    a = Action("key", text=s.combo, reason=f"Press {s.combo} (habit: {s.phrase})", source="habit", confidence=0.9)
    ctx = GateContext(task=task.text, user_text=task.text, app_known=agent.store.known_app(app))
    if agent.gate.check(a, obs, ctx).decision != ALLOW:
        stats["gate"] += 1
        return None
    before = agent.observer._capture(win.rect)
    if before is None:
        return None
    episode = agent.store.begin_episode(app, task.text, source="agent")
    agent._open_episode = episode
    acted = False
    try:
        agent.kill.arm()
        agent._stop_if_tripped()
        agent.audit.write("decide", task=task.text, app=app, step=0, action=a.to_dict(), desc=a.reason, source="habit",
                          confidence=0.9, gate=ALLOW, check_ms=round((time.perf_counter() - t0) * 1000, 1))
        agent.emit("step", {"index": 0, "desc": a.reason, "source": "habit",
                            "ms": round((time.perf_counter() - t0) * 1000), "target_rect": None, "confidence": 0.9})
        agent._stop_if_tripped()
        agent._refocus(win)
        acted = True
        agent._execute(a, obs)
        agent.observer.invalidate(win)
        after = _settled(agent, win.rect, before)
        ok, how = _verify_window(agent, win, before, after)
        agent.audit.write("result", step=0, ok=ok, how=how, path="habit")
        agent.emit("result", {"ok": ok, "desc": a.reason, "how": how})
        agent.habits.record_use(s, ok)
        ms = round((time.perf_counter() - t0) * 1000)
        if ok:
            stats["shortcut"] += 1
            return agent._finish(episode, True, f"Done: {s.phrase}. (habit, {s.combo}, {ms} ms)", 1, t_start)
        stats["unconfirmed"] += 1
        return agent._finish(episode, False, f"I pressed {s.combo} from habit but couldn't confirm that it worked. "
                             "Please check the screen; I won't press it again on my own.", 1, t_start)
    except Stopped as e:
        summary = f"Stopped. {e.reason}"
        agent.emit("state", {"state": "stopped", "text": summary})
        return agent._finish(episode, None, summary, 0, t_start)
    except Exception as e:  # noqa: BLE001
        if not acted:
            agent.store.end_episode(episode, None)
            agent._open_episode = None
            raise
        log.exception("habit failed after pressing")
        agent.emit("error", {"text": f"Something went wrong after I pressed {s.combo}: {e}"})
        return agent._finish(episode, False, f"Something went wrong after pressing {s.combo} ({e}). Please check "
                             "the screen.", 1, t_start)


def _verify_window(agent, win, before, after) -> tuple[bool, str]:
    now = agent.p.foreground_window()
    if now is None or now.handle != win.handle:
        return True, "another window came to the front"
    if title_key(now.title) != title_key(win.title):
        return True, "the window title changed"
    if after is not None and fp.change_ratio(before, after) > 0.02:
        return True, "the window changed"
    return False, "no visible effect"


# --- chain -------------------------------------------------------------------------------------------------------
def _fire_chain(agent, task, win, t_start, chain) -> Optional[dict]:
    stats = agent.habit_stats
    app = win.key()
    t0 = time.perf_counter()
    ctx = GateContext(task=task.text, user_text=task.text, app_known=agent.store.known_app(app))
    win_rect = win.rect

    def look_at(link):
        rect = rect_from_anchor(link.anchor, link.size, win_rect)
        if not win_rect.contains_rect(rect, slack=2) or rect.area <= 0:
            return None
        outer, inner = _patch(agent, rect, win_rect)
        shot = agent.observer._capture(outer)
        if shot is None:
            return None
        gap = look_gap(fingerprint(shot, Rect(*[int(v) for v in inner]), Rect(0, 0, shot.width, shot.height)), link.fp)
        return rect, outer, inner, shot, gap

    def action_for(link, rect):
        el = Element(id="habit1", role=link.role, name=link.label, rect=rect, source="habit", confidence=0.9)
        obs = Observation(window=win, elements=[el], cursor=agent.p.cursor_pos())
        return obs, Action("click", target="habit1", reason=f"Click “{link.label}” (habit: {chain.phrase})",
                           source="habit", confidence=0.9)

    if any(answer_word(l.label) in DIALOG_ANSWERS for l in chain.links):
        stats["gate"] += 1
        return None
    # before touching anything: the first link must look right and be allowed
    first = look_at(chain.links[0])
    if first is None or first[4] > FIRE_BITS:
        stats["mismatch"] += 1
        return None
    obs0, a0 = action_for(chain.links[0], first[0])
    if agent.gate.check(a0, obs0, ctx).decision != ALLOW:
        stats["gate"] += 1
        return None

    episode = agent.store.begin_episode(app, task.text, source="agent")
    agent._open_episode = episode
    done: list[str] = []
    try:
        agent.kill.arm()
        agent._stop_if_tripped()
        for i, link in enumerate(chain.links):
            seen = first if i == 0 else look_at(link)
            if seen is None or seen[4] > FIRE_BITS:
                return _stop_partial(agent, episode, chain, done, t_start, "the next button didn't look as I remember")
            rect, outer, inner, before, gap = seen
            obs, a = action_for(link, rect)
            verdict = agent.gate.check(a, obs, ctx)
            if verdict.decision != ALLOW:
                return _stop_partial(agent, episode, chain, done, t_start, "the safety check wanted a closer look")
            agent.audit.write("decide", task=task.text, app=app, step=i, action=a.to_dict(), desc=a.reason,
                              source="habit", confidence=0.9, gate=ALLOW, look_bits=gap,
                              check_ms=round((time.perf_counter() - t0) * 1000, 1))
            agent.emit("step", {"index": i, "desc": a.reason, "source": "habit",
                                "ms": round((time.perf_counter() - t0) * 1000), "target_rect": rect, "confidence": 0.9})
            agent._stop_if_tripped()
            agent._refocus(win)
            agent._execute(a, obs)
            done.append(link.label)
            agent.observer.invalidate(win)
            after = _settled(agent, outer, before)
            ok, how = _verify(agent, win, before, after, inner)
            agent.audit.write("result", step=i, ok=ok, how=how, path="habit")
            agent.emit("result", {"ok": ok, "desc": a.reason, "how": how})
            if not ok:
                return _stop_partial(agent, episode, chain, done, t_start, f"“{link.label}” seemed to do nothing")
        agent.habits.record_use(chain, True)
        ms = round((time.perf_counter() - t0) * 1000)
        stats["chain"] += 1
        return agent._finish(episode, True, f"Done: {chain.phrase}. (habit, {len(done)} clicks, {ms} ms)",
                             len(done), t_start)
    except Stopped as e:
        summary = f"Stopped. {e.reason}"
        agent.emit("state", {"state": "stopped", "text": summary})
        return agent._finish(episode, None, summary, len(done), t_start)
    except Exception as e:  # noqa: BLE001
        if not done:
            agent.store.end_episode(episode, None)
            agent._open_episode = None
            raise
        log.exception("habit chain failed part-way")
        agent.emit("error", {"text": f"Something went wrong part-way: {e}"})
        return agent._finish(episode, False, f"Something went wrong part-way through ({e}). I clicked: "
                             f"{', '.join(done)}. Please check the screen.", len(done), t_start)


def _stop_partial(agent, episode, chain, done, t_start, why) -> Optional[dict]:
    """The chain can't go on. Nothing done yet: hand back to the careful path. Otherwise say what happened."""
    agent.habit_stats["stopped"] += 1
    if not done:
        agent.store.end_episode(episode, None)
        agent._open_episode = None
        return None
    agent.habits.record_use(chain, False)
    msg = (f"I did {len(done)} of {len(chain.links)} clicks from habit ({', '.join(done)}), then stopped: {why}. "
           "Please check the screen; I haven't clicked anything else.")
    agent.emit("error", {"text": msg})
    return agent._finish(episode, False, msg, len(done), t_start)
