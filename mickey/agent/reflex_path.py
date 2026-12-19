"""Muscle memory, phase 2: use a very familiar control with a glance instead of a full read of the screen.

Opt-in: set MICKEY_REFLEX=1. Without it nothing here runs.

When a one-step task names a control ("click Save") that Mickey has already used many times, in this window, at the
same place and with the same look (memory/reflex.py), the normal path would read the whole screen first (about 0.6 s on
a real app). This path grabs one small patch of screen around where the control should be instead, and only if the
patch looks the same as it always did does it click. Then it checks the result with another small patch.

It is built to give up, not to guess. Before acting it hands back to the normal careful path (returns None) if:
  * the task isn't a plain one-step click, or the name matches no hot reflex, or matches more than one
  * the window isn't in front, or this window's title isn't one the reflex was learned in
  * the patch doesn't look the same (the control moved, was redrawn, or something is on top of it)
  * the safety gate says anything but a plain "allow", or the kill switch has been pressed

After acting it never retries: if it can't see the click do something, it says so and weakens the reflex. A second
click could undo the first (a toggle) or repeat it, and only the careful path should decide that.
"""

from __future__ import annotations

import time
from typing import Optional

from ..core.log import get_logger
from ..core.types import Action, Element, Observation, Rect
from ..grounding import scorer
from ..memory.cards import title_key
from ..memory.reflex import FIRE_BITS, FIRE_ROLES, Reflex, fingerprint, look_gap, rect_from_anchor
from ..perception import fingerprint as fp
from .killswitch import Stopped
from .safety import ALLOW, DIALOG_ANSWERS, GateContext, answer_word
from .settle import wait_settled

log = get_logger("reflex")

FIRE_VERBS = ("click", "press", "open")
MARGIN = 24                 # the verify patch includes this much around the control (a menu or dialog edge shows there)


def enabled() -> bool:
    import os
    return (os.environ.get("MICKEY_REFLEX") or "").strip().lower() in ("1", "true", "yes", "on")


def label_mode() -> bool:
    """MICKEY_REFLEX_LABEL=1: when a control's pixels no longer match (a new theme, a new scale), fire anyway if the
    text read from the patch is exactly the control's name. Everything else (place, gate, result check) is unchanged."""
    import os
    return (os.environ.get("MICKEY_REFLEX_LABEL") or "").strip().lower() in ("1", "true", "yes", "on")


LABEL_MIN_CHARS = 4          # short labels ("Edit", "OK") are too easy to misread as each other: pixels only
LABEL_MIN_CONF = 0.85


def _label_matches(agent, before, inner, r) -> bool:
    from ..memory.reflex import _name_words
    want = _name_words(r.label.split())
    if len("".join(sorted(want))) < LABEL_MIN_CHARS:
        return False
    try:
        crop = before.crop((int(inner[0]), int(inner[1]), int(inner[2]), int(inner[3])))
        text, conf = agent.observer.ocr.read_line(crop, fit=True)
    except Exception as e:  # noqa: BLE001 -- no label read means no label match
        log.debug("label read failed: %s", e)
        return False
    return conf >= LABEL_MIN_CONF and _name_words(text.split()) == want


def _patch(agent, rect: Rect, win_rect: Rect):
    """The control's rect grown by MARGIN (kept inside the window), and the control's place inside that patch."""
    outer = Rect(max(win_rect.left, rect.left - MARGIN), max(win_rect.top, rect.top - MARGIN),
                 min(win_rect.right, rect.right + MARGIN), min(win_rect.bottom, rect.bottom + MARGIN))
    inner = (rect.left - outer.left, rect.top - outer.top, rect.right - outer.left, rect.bottom - outer.top)
    return outer, inner


def try_reflex(agent, task, win, t_start: float) -> Optional[dict]:
    """Returns the finished result when the reflex handled the task (done, or acted and could not confirm).
    Returns None whenever the normal path should take over, which is before anything was clicked."""
    stats = agent.reflex_stats
    if task.mode != "act" or task.replay_episode is not None:
        return None
    verb, obj, ordinal, deictic = scorer.parse_query(task.text)
    if verb not in FIRE_VERBS or not obj or ordinal or deictic:
        return None
    fg = agent.p.foreground_window()
    if fg is None or fg.handle != win.handle:
        return None
    app = win.key()
    cands = agent.reflexes.candidates(app, win.title, obj)
    if len(cands) != 1:
        if cands:
            stats["ambiguous"] += 1
        return None
    r: Reflex = cands[0]
    if r.role not in FIRE_ROLES or not r.anchor or not r.fp:
        return None
    win_rect = win.rect
    rect = rect_from_anchor(r.anchor, r.size, win_rect)
    if not win_rect.contains_rect(rect, slack=2) or rect.area <= 0:
        stats["off_window"] += 1
        return None

    t0 = time.perf_counter()
    outer, inner = _patch(agent, rect, win_rect)
    before = agent.observer._capture(outer)               # one small patch (masks mickey's own windows)
    if before is None:
        return None
    shot_rel = Rect(*[int(v) for v in inner])
    look = fingerprint(before, shot_rel, Rect(0, 0, before.width, before.height))
    gap = look_gap(look, r.fp)
    by_label = False
    if gap > FIRE_BITS and label_mode() and _label_matches(agent, before, inner, r):
        by_label = True                                   # looks different, but it says the same thing
    if gap > FIRE_BITS and not by_label:
        stats["mismatch"] += 1
        log.debug("reflex for %s not fired: look differs by %d bits", r.label, gap)
        return None

    if answer_word(r.label) in DIALOG_ANSWERS:
        stats["gate"] += 1                                # could be answering a dialog this patch can't show: ask the careful path
        return None
    el = Element(id="reflex1", role=r.role, name=r.label, rect=rect, source="reflex", confidence=0.9)
    obs = Observation(window=win, elements=[el], cursor=agent.p.cursor_pos())
    a = Action("click", target="reflex1", reason=f"Click “{r.label}” (muscle memory)", source="reflex", confidence=0.9)
    ctx = GateContext(task=task.text, user_text=task.text, app_known=agent.store.known_app(app))
    verdict = agent.gate.check(a, obs, ctx)
    if verdict.decision != ALLOW:
        stats["gate"] += 1
        return None                                       # anything but a plain "allow": the careful path asks

    episode = agent.store.begin_episode(app, task.text, source="agent")
    agent._open_episode = episode
    acted = False
    try:
        agent.kill.arm()
        agent._stop_if_tripped()
        agent.audit.write("decide", task=task.text, app=app, step=0, action=a.to_dict(), desc=a.reason,
                          source="reflex", confidence=0.9, gate=verdict.decision, gate_reason=verdict.reason,
                          tags=verdict.tags, look_bits=gap, check_ms=round((time.perf_counter() - t0) * 1000, 1))
        agent.emit("step", {"index": 0, "desc": a.reason, "source": "reflex", "ms": round((time.perf_counter() - t0) * 1000),
                            "target_rect": rect, "confidence": 0.9})
        agent._stop_if_tripped()
        agent._refocus(win)
        acted = True                                      # from here on there is no handing back: a second click is not safe
        agent._execute(a, obs)
        agent.observer.invalidate(win)
        after = _settled(agent, outer, before)
        ok, how = _verify(agent, win, before, after, inner)
        agent.audit.write("result", step=0, ok=ok, how=how, path="reflex")
        agent.emit("result", {"ok": ok, "desc": a.reason, "how": how})
        agent.reflexes.record_fire(r, ok, look if (ok and not by_label) else "")
        ms = round((time.perf_counter() - t0) * 1000)
        if ok:
            stats["fired"] += 1
            if by_label:
                stats["label_fired"] += 1
            return agent._finish(episode, True, f"Done: {r.label}. (muscle memory, {ms} ms)", 1, t_start)
        stats["unconfirmed"] += 1
        return agent._finish(episode, False, f"I clicked “{r.label}” from muscle memory but couldn't confirm that it "
                             "worked. Please check the screen; I won't click again on my own.", 1, t_start)
    except Stopped as s:
        summary = f"Stopped. {s.reason}"
        agent.emit("state", {"state": "stopped", "text": summary})
        return agent._finish(episode, None, summary, 0, t_start)
    except Exception as e:  # noqa: BLE001
        if not acted:
            agent.store.end_episode(episode, None)        # nothing was clicked: the careful path can take over
            agent._open_episode = None
            raise
        log.exception("reflex path failed after clicking")
        agent.emit("error", {"text": f"Something went wrong after I clicked: {e}"})
        return agent._finish(episode, False, f"I clicked “{r.label}” from muscle memory, then something went wrong "
                             f"({e}). Please check the screen; I won't click again on my own.", 1, t_start)


def _settled(agent, outer: Rect, before):
    """The patch after the app has had time to react (the same adaptive wait as a normal step, on a small patch)."""
    if agent.adaptive_settle:
        st = wait_settled(lambda: agent.observer._capture(outer), before, quiet_s=agent.settle_s,
                          max_s=agent.settle_max_s, guard=agent.kill.guard)
        return st.shot if st.shot is not None else agent.observer._capture(outer)
    time.sleep(agent.settle_s)
    return agent.observer._capture(outer)


def _verify(agent, win, before, after, inner) -> tuple[bool, str]:
    """Did the click do something? Yes if the window changed (another window in front, a new title, or it's gone), or
    the pixels around the control changed. Anything less is "can't confirm"."""
    now = agent.p.foreground_window()
    if now is None or now.handle != win.handle:
        return True, "another window came to the front"
    if title_key(now.title) != title_key(win.title):
        return True, "the window title changed"
    if after is not None and fp.region_changed(before, after, inner):
        return True, "the control changed visually"
    if after is not None and fp.change_ratio(before, after) > 0.02:
        return True, "the area around the control changed"
    return False, "no visible effect"
