"""Instant commands: a small English grammar matched before anything else, with no model and no screen read.

    scroll up|down [N | a bit | a lot]     -> scroll N notches (default 3) in the window
    keep scrolling [up] [slowly], scroll to the top
                                           -> goes on until "stop" or the end. Whatever only scrolls goes to the window under
                                              the pointer (agent/look.py), not to the one that was clicked last
    page up | page down | scroll down a page, two pages
                                           -> press pageup / pagedown (that many times, at most 10)
    again | a little more | more           -> within 15 s of a scroll: the same scroll (a little more: half)
    next tab | previous tab                -> press ctrl+tab | ctrl+shift+tab
    zoom in | zoom out                     -> press ctrl+= | ctrl+-
    find | go back | go forward | reload | new tab
                                           -> press ctrl+f | alt+left | alt+right | ctrl+r | ctrl+t   (browsers only)
    undo | redo                            -> press ctrl+z | ctrl+y (Linux: ctrl+shift+z)
    right click [here]                     -> a right-click where the pointer is
    copy | paste | save | rename | show the desktop | maximize | take a screenshot | ...
                                           -> the everyday shortcut for it, where it means that (agent/shortcuts.py)
    press <key chord>                      -> press that chord

Built-in muscle memory: agent/shortcuts.py is a table of the shortcuts everybody knows, by app type and desktop, so
"copy", "new folder" or "snap this window left" never wait for a model. After a right-click, "copy", "rename" and the
like close the menu first (Esc), then use the shortcut for the same command.

A match runs through the same safety gate as everything else (it must say ALLOW, otherwise the normal path takes over
and asks), the same kill switch, and the same audit log. Nothing here ever clicks or types text. Anything that only
*looks* like one of these ("scroll down to the invoices", "press the save button") does not match, and goes to the
normal path as before. A phrase only matches if the whole sentence does.

What it does not do: check the result. A scroll or a key press has no small place on screen to compare, so it says
"done", not "verified". If you want every step checked, set MICKEY_INSTANT=0.

Why it is fast: the normal path reads the whole screen (about 0.6 s on a real app) and may ask a model (seconds) before
the first key goes down. These tasks need neither.
"""

from __future__ import annotations

import os
import re
import time
from typing import Optional

from ..core.log import get_logger
from ..core.types import Action, Observation
from . import phrases
from .killswitch import Stopped
from . import shortcuts
from .safety import ALLOW, BLOCK, BROWSER_APPS, RISKY_KEYS, GateContext

log = get_logger("instant")

REPEAT_WINDOW_S = 15.0
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
MAX_PAGES = 10
CHAIN_GAP_S = 0.2                # between the commands of "up, up, down, down", so each one can be seen
MAX_CHAIN = 20
KEY_GAP_S = 0.04                 # between repeated key presses, so the app sees each one


def enabled() -> bool:
    return (os.environ.get("MICKEY_INSTANT") or "1").strip().lower() not in ("0", "false", "no", "off")


_POLITE = re.compile(r"^(?:please\s+|hey\s+mickey[,\s]+|mickey[,\s]+|can you\s+|could you\s+)+", re.I)
_PLEASE_SUFFIX = re.compile(r"\s+please[.!]*$", re.I)
_END = re.compile(r"[.!]+$")

_NUM = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
        "ten": 10}
_NUMBER = r"(?:\d{1,3}|" + "|".join(k for k in _NUM if k != "a") + ")"

_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(?:(" + _NUMBER + r")(?:\s+(?:times|notches|steps|lines|clicks))?"
    r"|(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more)))?$", re.I)
_PAGES = re.compile(
    r"^(?:(?:scroll|go|move)\s+(up|down)\s+(?:by\s+)?(a|one|two|three|four|five|\d{1,2})\s+(?:full\s+)?(?:page|screen)s?"
    r"|page\s+(up|down))$", re.I)
_WAY = r"(up|down|upwards?|downwards?)"
_SPEED = r"(slowly|slow|slower|fast|faster|quickly)"
_KEEP = re.compile(                                      # scrolling that goes on until "stop" (agent/look.py)
    r"^(?:(?:keep(?:\s+on)?|continue|start|carry\s+on|don'?t\s+stop)\s+scroll(?:ing)?|scroll\s+(?:continuously|non[\s-]?stop)|auto[\s-]?scroll|"
    r"(keep\s+(?:on\s+)?going|don'?t\s+stop|scroll))(?:\s+" + _WAY + r")?(?:\s+" + _SPEED + r")?$", re.I)
_EDGE = re.compile(
    r"^(?:keep\s+)?(?:scroll(?:ing)?|go|move|take\s+me)\s+(?:(?:all\s+the\s+way|right|straight)\s+)?(?:(?:back\s+)?(?:up|down)\s+)?(?:to|till|until|up\s?to)\s+"
    r"(?:the\s+)?(?:very\s+)?(top|start|beginning|bottom|end)(?:\s+of\s+(?:the|this)\s+(?:page|screen|document|list|chat))?$"
    r"|^(?:keep\s+)?(?:scroll(?:ing)?|go)\s+all\s+the\s+way\s+(up|down)$", re.I)
_AGAIN = re.compile(r"^(again|once more|one more time|more|a little more|a bit more|a little again)$", re.I)
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I)
_ZOOM = re.compile(r"^zoom\s+(in|out)$", re.I)
_UNDO = re.compile(r"^undo(?:\s+that)?$", re.I)
_REDO = re.compile(r"^redo(?:\s+that)?$", re.I)
MENU_WINDOW_S = 10.0             # "copy" within this long after a right-click closes the context menu first
_PRESS = re.compile(r"^press\s+([A-Za-z0-9+\-= ]{1,30})$", re.I)
_BROWSER_PHRASES = (
    (re.compile(r"^(?:find|find\s+(?:on|in)\s+(?:this\s+|the\s+)?page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?)$", re.I),
     "ctrl+f", "Open the find bar"),
    (re.compile(r"^(?:go\s+back|back|navigate\s+back)$", re.I), "alt+left", "Go back"),
    (re.compile(r"^(?:go\s+forward|forward|navigate\s+forward)$", re.I), "alt+right", "Go forward"),
    (re.compile(r"^(?:reload|refresh|reload\s+(?:the\s+|this\s+)?page|refresh\s+(?:the\s+|this\s+)?page)$", re.I),
     "ctrl+r", "Reload the page"),
    (re.compile(r"^(?:new\s+tab|open\s+a\s+new\s+tab)$", re.I), "ctrl+t", "Open a new tab"),
)


_FIND_WORD = re.compile(r"^(?:find|search\s+for|look\s+for)\s+(?:the\s+)?(?:word|words|text)\s+(.{1,40}?)"
                        r"(?:\s+(?:on|in)\s+(?:this|the)\s+(?:page|document|file|note|text))?$", re.I)


def _count(word: str) -> int:
    word = word.lower()
    return int(word) if word.isdigit() else _NUM.get(word, 1)


def clean(text: str) -> str:
    t = " ".join((text or "").strip().split())
    t = _POLITE.sub("", t)
    t = _PLEASE_SUFFIX.sub("", t)
    return _END.sub("", t).strip()


class Parsed:
    """What a phrase means: a list of (kind, payload) steps and a short caption, plus the scroll it repeats."""

    def __init__(self, steps: list, caption: str, scroll: Optional[int] = None, code: bool = False, chain: bool = False):
        self.steps = steps            # [("scroll", dy)] or [("key", "ctrl+t"), ...] or click_here / launch (see phrases.py)
        self.caption = caption
        self.chain = chain            # several commands said one after the other
        self.code = code              # closing and deleting: said back as a four digit number first
        self.scroll = scroll          # the signed notches, to remember for "again"


# what a chain may hold: looking around. Nothing that types, closes, answers a dialog or leaves the page ("back up")
_CHAIN_KEYS = {"pageup", "pagedown", "ctrl+home", "ctrl+end", "ctrl+tab", "ctrl+shift+tab", "ctrl+=", "ctrl+-", "ctrl+0"}
_FILLER = {"okay", "ok", "no", "yes", "and", "then", "now", "please", "uh", "um", "so", "oh", "hey", "just", "lets", "again"}
_MISHEARD = {"done": "down", "dawn": "down", "town": "down", "app": "up", "op": "up"}      # only next to another command


def _chain(text: str, is_browser: bool, last_scroll: Optional[int], app: str = "", osn: Optional[str] = None) -> Optional[Parsed]:
    """"Up, up, down, down" / "scroll up, scroll down" / "okay, no, scroll down": short commands said in one breath. Every
    word has to belong to one of them (or be a filler), otherwise it is a sentence and None."""
    words = [w.replace("'", "") for w in re.findall(r"[a-z0-9'\-]+", text.lower().replace("’", "'"))]
    if not 2 <= len(words) <= 3 * MAX_CHAIN:
        return None
    steps: list = []
    names: list = []
    filler = guessed = 0
    said_words = 0
    i = 0
    while i < len(words):
        for n in range(min(6, len(words) - i), 0, -1):
            part = " ".join(words[i:i + n])
            p = _one(part, is_browser, last_scroll, app, osn)
            if p is None and n == 1 and part in _MISHEARD:
                p = _one(_MISHEARD[part], is_browser, last_scroll, app, osn)
                guessed += p is not None
            if p is not None and not p.code and all(k in ("scroll", "glide") or (k == "key" and v in _CHAIN_KEYS) for k, v in p.steps):
                steps += p.steps
                names.append(p.caption)
                last_scroll = p.scroll if p.scroll is not None else last_scroll
                said_words += n
                i += n
                break
        else:
            if words[i] not in _FILLER:
                return None
            filler += 1
            i += 1
    if not names or len(names) > MAX_CHAIN or (len(names) == 1 and (guessed or said_words < 2)):
        return None                                        # "so, up": too little to be sure it was meant for Mickey
    if guessed == len(names) and len(set(words)) > 1:
        return None                                        # "done, done, done" is "down" three times; "app, done" is chatter
    shown = [n for i, n in enumerate(names) if i == 0 or n != names[i - 1]]
    return Parsed(steps, ", then ".join(shown[:3]).capitalize() + ("…" if len(shown) > 3 else ""), scroll=last_scroll, chain=len(names) > 1)


def parse(text: str, is_browser: bool = False, last_scroll: Optional[int] = None, app: str = "",
          osn: Optional[str] = None, menu_open: bool = False) -> Optional[Parsed]:
    """The instant meaning of `text`, or None when it is anything else (so the normal path handles it). `app` is the
    window's app (picks the shortcuts that mean the request there), `osn` "windows" or "linux", and `menu_open` says a
    context menu from our own right-click may still be open."""
    if len(text or "") > 200:
        return None              # cleaning a very long string is slow, and no command is this long
    t = clean(text)
    return _one(t, is_browser, last_scroll, app, osn, menu_open) or _chain(t, is_browser, last_scroll, app, osn)


def _one(t: str, is_browser: bool = False, last_scroll: Optional[int] = None, app: str = "",
         osn: Optional[str] = None, menu_open: bool = False) -> Optional[Parsed]:
    if not t or len(t) > 60:
        return None
    m = _SCROLL.match(t)
    if m:
        up = m.group(1).lower() == "up"
        if m.group(2):
            n = _count(m.group(2))
        else:
            word = (m.group(3) or "").lower()
            n = 10 if "lot" in word else 1 if word else DEFAULT_NOTCHES
        n = max(1, min(MAX_NOTCHES, n))
        dy = n if up else -n
        return Parsed([("scroll", dy)], f"Scroll {'up' if up else 'down'}", scroll=dy)
    m = _KEEP.match(t)
    if m and (not m[1] or m[3] or (m[1].lower() != "scroll" and (m[2] or last_scroll is not None))):    # "keep going" alone: only while scrolling
        way = {"u": "up", "d": "down"}.get((m[2] or " ")[0].lower())
        word = (m[3] or "").lower()
        speed = "slow" if word.startswith("slow") else "fast" if word else "normal"
        up = way == "up" if way else (last_scroll or -1) > 0
        return Parsed([("glide", (way, speed))], f"Scrolling {'up' if up else 'down'}", scroll=3 if up else -3)
    m = _PAGES.match(t)
    if m:
        up = (m.group(1) or m.group(3)).lower() == "up"
        n = 1 if m.group(3) else max(1, min(MAX_PAGES, _count(m.group(2))))
        key = "pageup" if up else "pagedown"
        return Parsed([("key", key)] * n, f"Page {'up' if up else 'down'}" + (f" x {n}" if n > 1 else ""))
    m = _AGAIN.match(t)
    if m:
        if last_scroll is None:
            return None
        half = "little" in t.lower() or "bit" in t.lower()
        dy = last_scroll if not half else (last_scroll // 2 or (1 if last_scroll > 0 else -1))
        return Parsed([("scroll", dy)], f"Scroll {'up' if dy > 0 else 'down'} again", scroll=last_scroll)
    m = _TAB.match(t)
    if m:
        nxt = m.group(1).lower() == "next"
        return Parsed([("key", "ctrl+tab" if nxt else "ctrl+shift+tab")], "Next tab" if nxt else "Previous tab")
    m = _ZOOM.match(t)
    if m:
        zin = m.group(1).lower() == "in"
        return Parsed([("key", "ctrl+=" if zin else "ctrl+-")], "Zoom in" if zin else "Zoom out")
    if _UNDO.match(t):
        return Parsed([("key", "ctrl+z")], "Undo")
    osn = osn or shortcuts.os_name()
    if _REDO.match(t):
        return Parsed([("key", "ctrl+y" if osn == "windows" else "ctrl+shift+z")], "Redo")
    if is_browser:
        for rx, combo, caption in _BROWSER_PHRASES:
            if rx.match(t):
                return Parsed([("key", combo)], caption)
    if shortcuts.RIGHT_CLICK.match(t):
        return Parsed([("right_click", None)], "Right-click")
    hit = shortcuts.lookup(t, app=app, osn=osn, is_browser=is_browser if not app else None)
    if hit is not None:
        combo, caption = hit
        steps = [("key", combo)]
        if menu_open and combo in shortcuts.MENU_FOLLOWUPS:
            steps = [("key", "esc")] + steps            # close the context menu, keep the selection, then the shortcut
        return Parsed(steps, caption)
    elsewhere = shortcuts.combos_elsewhere(t)   # the book's keys for this request in other apps or on the other OS
    m = _PRESS.match(t)
    if m:
        from ..platform.base import parse_combo
        raw = m.group(1).strip()
        try:
            parts = parse_combo(raw)
        except ValueError:
            return None
        if len(parts) > 4 or any(len(p) > 12 for p in parts):
            return None
        # "press the save button" must not become a key press: every part has to be a modifier or a real key name
        if not all(_is_keyname(p) for p in parts):
            return None
        return Parsed([("key", "+".join(parts))], f"Press {raw}")
    m = _FIND_WORD.match(t)
    if m:
        return Parsed([("key", "ctrl+f"), ("type", m[1])], f"Find “{m[1]}”")
    spec = phrases.lookup(t, is_browser)
    if spec is not None and any(k == "key" and p in elsewhere for k, p in spec.steps):
        return None              # those keys don't mean this here: Ctrl+B in a browser, Ctrl+C in a terminal
    if spec is not None:
        dy = next((p for k, p in spec.steps if k == "scroll"), None)
        return Parsed(list(spec.steps), spec.caption, scroll=dy, code=spec.code)
    m = _EDGE.match(t)
    if m:
        top = (m[1] or m[2]).lower() in ("top", "start", "beginning", "up")
        return Parsed([("key", "ctrl+home" if top else "ctrl+end")], "Top" if top else "Bottom")
    return None


def is_bare(text: str, is_browser: bool = True, last_scroll: Optional[int] = None) -> bool:
    """May this whole sentence run in always-listen mode without "Mickey" in front, in the window that is in front now?
    Only what this file can do by itself: a short phrase that means nothing here ("go back" outside a browser, "again" with
    nothing to repeat) is ignored rather than handed to the planner, which would think about it for seconds."""
    if parse(text, is_browser=is_browser, last_scroll=last_scroll) is None:
        return False
    t = clean(text)
    spec = phrases.find(t)
    if spec is not None:
        return spec.bare
    # the shortcut book's own phrases ("history", "print this page", "go home") are easy to say in a chat: they need "Mickey"
    return not _PRESS.match(t) and shortcuts.lookup(t, is_browser=is_browser) is None


def only_looks(text: str) -> bool:
    """Scrolling, paging, zooming and tab switching only: what a word that was hard to hear may do."""
    p = parse(text, is_browser=True)
    return p is not None and not p.code and all(k in ("scroll", "glide") or (k == "key" and v in _CHAIN_KEYS) for k, v in p.steps)


_NAMED_KEYS = {"enter", "esc", "tab", "space", "backspace", "delete", "insert", "home", "end", "pageup", "pagedown",
               "up", "down", "left", "right", "ctrl", "alt", "shift", "super", "minus", "plus", "equal", "=", "-", "+"}


def _is_keyname(p: str) -> bool:
    return p in _NAMED_KEYS or (len(p) == 1 and p.isalnum()) or bool(re.fullmatch(r"f([1-9]|1[0-2])", p))


def _may_answer_dialog(combo: str) -> bool:
    """Keys that can answer or confirm a dialog nobody has looked at: Delete and friends, Alt+letter (menu and button
    mnemonics), a bare letter or digit (dialog accelerators), and Enter/Space with any modifier. Plain Enter and Space
    are left to the gate, which knows whether the app is familiar and whether the title shows a dialog."""
    from ..platform.base import parse_combo
    try:
        parts = parse_combo(combo)
    except ValueError:
        return True
    mods, key = parts[:-1], parts[-1]
    if combo in RISKY_KEYS and combo not in ("enter", "space"):
        return True
    if key in ("enter", "return", "space", "kp_enter", "numpad_enter") and mods:
        return True
    if "alt" in mods and len(key) == 1:
        return True
    return not mods and len(key) == 1


def _code_confirmed(agent, parsed, obs) -> bool:
    """Closing or deleting by voice: Mickey shows a random four digit number and does it only when that number is said or
    typed back (so a mishearing or someone else talking in the room can't do it). Any other reply cancels."""
    import secrets
    code = f"{secrets.randbelow(9000) + 1000}"
    agent._code_wait = code                                # the app listens for the number even while a task runs
    try:
        ans = agent._ask_text(f"To {parsed.caption.lower()}, say or type {code}", obs)
    finally:
        agent._code_wait = None
    return bool(ans) and phrases.spoken_digits(ans) == code


def try_instant(agent, task, win, t_start: float) -> Optional[dict]:
    """Returns the finished result when the phrase was an instant command (and it ran), or None to hand back to the
    normal path. Nothing is acted on before every step has passed the safety gate."""
    if task.mode != "act" or task.replay_episode is not None:
        return None
    last = getattr(agent, "_instant_last", None)
    last_scroll = last[1] if last and time.monotonic() - last[0] <= REPEAT_WINDOW_S else None
    is_browser = bool(BROWSER_APPS.search(win.app or ""))
    if len(task.text or "") > 200:
        return None                                        # no spoken command is this long; don't spend time cleaning it
    menu_t = getattr(agent, "_instant_menu", None)
    menu_open = bool(menu_t is not None and time.monotonic() - menu_t <= MENU_WINDOW_S)
    parsed = parse(task.text, is_browser=is_browser, last_scroll=last_scroll, app=win.app or "", menu_open=menu_open)
    if parsed is None or any(k == "glide" for k, _ in parsed.steps):
        return None                                        # scrolling that goes on belongs to look.py
    if not parsed.code and any(k == "key" and _may_answer_dialog(p) for k, p in parsed.steps):
        agent.instant_stats["gate"] += 1
        return None                                        # Enter, Delete, Space... may answer a dialog this path can't see
    t0 = time.perf_counter()
    stats = agent.instant_stats
    fg = agent.p.foreground_window()
    if fg is None or fg.handle != win.handle:
        return None
    cx, cy = agent.p.cursor_pos()
    obs = Observation(window=win, elements=[], cursor=(cx, cy))
    app = win.key()
    ctx = GateContext(task=task.text, user_text=task.text, app_known=agent.store.known_app(app))
    actions: list[Action] = []
    launches = []
    for kind, payload in parsed.steps:
        if kind == "launch":
            launches.append(payload)
        elif kind == "click_here":                         # whatever is under the pointer, which is what the pointer is for
            if not win.rect.contains(cx, cy):
                return None
            double = payload == "double" or (payload == "auto" and "explorer" in (win.app or "").lower())
            actions.append(Action("double_click" if double else "right_click" if payload == "right" else "click", point=(cx, cy), reason=parsed.caption,
                                  source="instant", confidence=1.0))
        elif kind == "scroll":
            pt = (cx, cy) if win.rect.contains(cx, cy) else None
            actions.append(Action("scroll", point=pt, dy=payload, reason=parsed.caption, source="instant", confidence=1.0))
        elif kind == "right_click":
            # where the pointer is; outside the window the gate asks, and this path hands back
            actions.append(Action("right_click", point=(cx, cy), reason=parsed.caption, source="instant", confidence=1.0))
        else:
            actions.append(Action("type" if kind == "type" else "key", text=payload, reason=parsed.caption, source="instant",
                                  confidence=1.0))
    unique = {(a.type, a.text, a.dy): a for a in actions}.values()      # a repeated key is checked once
    verdicts = [agent.gate.check(a, obs, ctx) for a in unique]
    if parsed.code:
        if any(v.decision == BLOCK for v in verdicts):
            stats["gate"] += 1
            return None
        if not _code_confirmed(agent, parsed, obs):
            return {"ok": False, "summary": "Not done: the code wasn't said back."}
    elif any(v.decision != ALLOW for v in verdicts):
        stats["gate"] += 1
        return None                                        # anything but a plain "allow": the careful path asks

    episode = agent.store.begin_episode(app, task.text, source="agent")
    agent._open_episode = episode
    try:
        agent.kill.arm()
        agent._stop_if_tripped()
        agent.audit.write("decide", task=task.text, app=app, step=0, action=(actions[0].to_dict() if actions else {"type": "launch", "text": launches[0]}), desc=parsed.caption,
                          source="instant", confidence=1.0, gate=ALLOW, count=len(actions) + len(launches),
                          check_ms=round((time.perf_counter() - t0) * 1000, 2))
        agent.emit("step", {"index": 0, "desc": parsed.caption, "source": "instant",
                            "ms": round((time.perf_counter() - t0) * 1000), "target_rect": None, "confidence": 1.0})
        for uri in launches:
            agent._stop_if_tripped()
            if uri not in phrases.LAUNCHABLE:               # only what the table holds, never something that was said
                raise RuntimeError("not a known page")
            os.startfile(uri)                               # Windows only; phrases.lookup() hides these elsewhere
        for i, a in enumerate(actions):
            agent._stop_if_tripped()
            small = getattr(agent.p, "minimize_window", None)
            if a.type == "key" and a.text == "super+down" and parsed.caption.startswith("Minimi") and small is not None:
                small(win)                                  # Win+Down only makes a maximized window smaller
            else:
                agent._execute(a, obs)
            if i + 1 < len(actions):
                time.sleep(0.35 if actions[i + 1].type == "type" else CHAIN_GAP_S if parsed.chain else KEY_GAP_S)     # the find box needs a moment to open
        agent.observer.invalidate(win)
        if parsed.scroll is not None:
            agent._instant_last = (time.monotonic(), parsed.scroll)
        agent._instant_menu = time.monotonic() if any(a.type == "right_click" for a in actions) else None
        ms = round((time.perf_counter() - t0) * 1000, 1)
        agent.audit.write("result", step=0, ok=True, how="instant (not verified)", path="instant")
        agent.emit("result", {"ok": True, "desc": parsed.caption, "how": "instant"})
        stats["ran"] += 1
        return agent._finish(episode, True, f"Done: {parsed.caption.lower()}. (instant, {ms:g} ms)", len(actions) + len(launches), t_start)
    except Stopped as s:
        summary = f"Stopped. {s.reason}"
        agent.emit("state", {"state": "stopped", "text": summary})
        return agent._finish(episode, None, summary, 0, t_start)
    except Exception as e:  # noqa: BLE001
        log.exception("instant command failed")
        agent.emit("error", {"text": f"Something went wrong: {e}"})
        return agent._finish(episode, False, f"Something went wrong ({e}). Please check the screen.", 0, t_start)
