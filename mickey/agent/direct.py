"""Spoken commands about the thing in front of you, done without a language model or a network.

    move right | move the mouse up a little | move left 200      the pointer moves
    click that folder | go into that folder | delete that folder whatever is under the pointer
    click Photos | open the photos folder | delete apple         the control or file with that name
    type hello world | write 42 and press enter                  exactly those words, where the caret is
    new folder called bills | rename it to invoices              in a file window
    put 42 in B2 | go to B5 | rent 1200 | total                  in a spreadsheet

`parse` only reads the words. `try_direct` finds the one thing they point at, passes every step through the safety gate,
acts, and hands back None (nothing done) whenever it is not sure, so the careful path can look. Deleting always names the
item and waits for the four digit code.
"""
from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass, field
from typing import Optional

from ..core.log import get_logger
from ..core.types import Action, Element, Observation
from .instant import _AGAIN, _NUM, REPEAT_WINDOW_S, _code_confirmed, clean
from .killswitch import Stopped
from .safety import ALLOW, COMMAND_APPS, GateContext, is_secret_field
from .settle import wait_settled
from .verify import Check, verify

log = get_logger("direct")

STEP_PX, LITTLE_PX, LOT_PX = 150, 40, 500
FILE_APPS = re.compile(r"explorer|nautilus|dolphin|thunar|nemo", re.I)
SHEET_APPS = re.compile(r"excel|soffice|scalc|gnumeric", re.I)
SHEET_TITLE = re.compile(r"excel|libreoffice calc|gnumeric", re.I)
ITEM_ROLES = ("listitem", "treeitem", "row", "cell", "icon")
CLICK_ROLES = ITEM_ROLES + ("button", "link", "menuitem", "tab", "checkbox", "radio", "combobox", "edit", "splitbutton", "switch")


@dataclass
class Cmd:
    kind: str                    # pointer | here | name | keys
    caption: str
    verb: str = ""               # click | double | right | open | select | delete
    name: str = ""
    dx: int = 0
    dy: int = 0
    steps: list = field(default_factory=list)       # keys: [("key", combo) | ("type", text)]
    where: str = ""              # keys: "files" or "sheet" when they only make sense there
    item: bool = False           # name: a file or folder was asked for, not a button


_NUMW = r"\d{1,4}|" + "|".join(k for k in _NUM if k != "a")
_MOVE = re.compile(rf"^(?:move|nudge)(?:\s+(?:the\s+|my\s+)?(mouse|pointer|cursor))?\s+(?:to\s+the\s+)?(left|right|up|down)"
                   rf"(?:\s+(?:by\s+)?(?:({_NUMW})(?:\s+(pixels?|steps?|times))?|(a\s+little(?:\s+bit)?|a\s+bit|slightly)|(a\s+lot|more|far)))?$", re.I)
_VERBS = {"click": "click", "click on": "click", "tap": "click", "tap on": "click", "press": "click", "press on": "click",
          "select": "select", "highlight": "select", "double click": "double", "double click on": "double",
          "right click": "right", "right click on": "right", "open": "open", "open up": "open", "go in": "open", "go into": "open",
          "go inside": "open", "enter": "open", "get into": "open", "delete": "delete", "remove": "delete"}
_VERB = "|".join(sorted((re.escape(v) for v in _VERBS), key=len, reverse=True))
_THING = r"(folder|file|document|picture|photo|image|button|link|item|icon|tab|menu|option|one|thing|box|checkbox)"
_HERE = re.compile(rf"^({_VERB})\s+(?:(?:this|that)(?:\s+{_THING})?|it|here|there|the\s+{_THING})$", re.I)
_NAME = re.compile(rf"^({_VERB})\s+(?:the\s+|my\s+)?(.+?)(?:\s+{_THING})?$", re.I)
_TYPE = re.compile(r"^(type|write|enter|dictate|type in|write down)\s*[:,]?\s+(.+)$", re.I | re.S)
_COMPOSE = re.compile(r"^(?:me\s+)?(?:(?:a|an|the|some|my|another|few|two|three|\d+)\s+)?(?:\w+\s+){0,3}(?:letter|e-?mail|mail|poem|story|essay|"
                      r"message|note|reply|summary|paragraph|sentences?|list|article|report|code|program|function|script|song|joke|apology|invitation|"
                      r"points|numbers|lines|names|words|ideas|reasons|things|steps)\b"
                      r"|^(?:down\s+)?(?:the|their|its)\s+(?:\w+\s+)?(?:total|sum|average|number|count|answer|result|difference|highest|lowest|largest|smallest|biggest)"
                      r"(?=\s+(?:of|for|to|in|from|between)\b|\s+number\s+of\b|$)", re.I)
_TYPE_MORE = re.compile(r"\b(?:and|then)\s+(?:then\s+)?(?:click|press|open|save|send|submit|select|make|go|search|delete)\b"
                        r"|\b(?:in|into|on)\s+(?:the\s+|that\s+|this\s+)?(?:[\w'-]+\s+){0,3}(?:box|field|bar|form|column|row)$", re.I)
_THEN_ENTER = re.compile(r"\s*,?\s*(?:and\s+)?(?:then\s+)?(?:press|hit)\s+enter$", re.I)
_CELL = r"([a-z]{1,2}|be|bee|see|sea|dee|gee|jay|kay|ay|eff)\s*[- ]?\s*(\d{1,4}|" + "|".join(k for k in _NUM if k != "a") + r"|to|too|for|full|fall|floor)"
_LETTER = {"be": "b", "bee": "b", "see": "c", "sea": "c", "dee": "d", "gee": "g", "jay": "j", "kay": "k", "ay": "a", "eff": "f"}
_GOCELL = re.compile(rf"^(?:(?:go|jump|move)\s+to\s+|select\s+)(?:the\s+)?(?:cell\s+)?{_CELL}$", re.I)
_PUT = re.compile(rf"^(?:put|type|write|enter|set)\s+(.+?)\s+(?:in|into|at)\s+(?:the\s+)?(?:cell\s+)?{_CELL}$", re.I)
_MONEY = r"(?:rs\.?|rupees|₹|\$)?\s*(-?[\d,]+(?:\.\d+)?)\s*(?:rupees|dollars|rs\.?)?"
_ADDNUM = re.compile(rf"^(?:add|at|ad|and|had|enter|put|next|then)\s+{_MONEY}$", re.I)
_BARENUM = re.compile(rf"^{_MONEY}$", re.I)
_ENTRY = re.compile(rf"^(?:add\s+)?([a-z][a-z '&-]{{1,30}}?)\s*[,:]?\s+{_MONEY}$", re.I)
_TOTAL = re.compile(r"^(?:add\s+(?:a\s+|the\s+)?|show\s+(?:me\s+)?(?:the\s+)?|give\s+me\s+(?:the\s+)?|get\s+(?:the\s+)?|the\s+)?(?:grand\s+)?(?:total|tally|sum)"
                    r"(?:\s+(?:it|them|that)(?:\s+(?:all|up))?|\s+(?:here|up))?$|^(?:add|sum|total)\s+(?:it|them|these|those)\s+(?:all\s+)?up$", re.I)
_NEWDIR = re.compile(r"^(?:make|create|add)?\s*(?:a\s+)?new\s+folder(?:\s+(?:called|named|name)\s+(.+))?$"
                     r"|^(?:make|create|add)\s+a\s+folder(?:\s+(?:called|named|name)\s+(.+))?$", re.I)
_RENAME = re.compile(r"^rename\s+(?:it|this|that|(?:the|this|that)\s+(?:file|folder))\s+(?:to|as)\s+(.+)$", re.I)
_BADNAME = re.compile(r'[\\/:*?"<>|\r\n]')
_WORKED = re.compile(r"^(?:the|their|there|its|his|her|a|an|some|this|that|it|every|all|each|sum|total|average|highest|lowest|answer)\b|percent|%", re.I)
_LABEL_NO = re.compile(r"\b(?:who|what|how|why|when|there|their|the|this|that|to|too|in|into|by|of|with|from|than)\b", re.I)
_JOINED = re.compile(r"\b(?:and|then)\b", re.I)


def _n(w: str) -> int:
    return int(w) if w.isdigit() else {"to": 2, "too": 2, "for": 4, "full": 4, "fall": 4, "floor": 4}.get(w.lower()) or _NUM.get(w.lower(), 1)


def _cell(a: str, b: str) -> str:
    return f"{_LETTER.get(a.lower(), a)}{_n(b)}".upper()


def _amount(s: str) -> str:
    return s.replace(",", "")


def _formula(text: str) -> bool:
    return text.lstrip()[:1] in ("=", "+", "@")


def parse(text: str, sheet: bool = False, files: bool = False) -> Optional[Cmd]:
    """What the words mean here, or None. `sheet` / `files`: a spreadsheet / a file window is in front."""
    if not text or len(text) > 600:
        return None
    if text.startswith(DICTATE):
        return _dictated(text[len(DICTATE):].strip(), sheet)
    t = clean(text)
    if not t:
        return None
    m = _MOVE.match(t)
    if m:
        px = (_n(m[3]) * (1 if (m[4] or "").lower().startswith("pixel") or _n(m[3]) >= 20 else STEP_PX) if m[3]
              else LITTLE_PX if m[5] else LOT_PX if m[6] else STEP_PX)
        d = m[2].lower()
        return Cmd("pointer", f"Move {d}", dx={"left": -px, "right": px}.get(d, 0), dy={"up": -px, "down": px}.get(d, 0))
    if sheet:
        c = _sheet(t)
        if c:
            return c
    if files:
        m = _NEWDIR.match(t)
        if m:
            name = (m[1] or m[2] or "").strip()
            if _BADNAME.search(name):
                return None
            return Cmd("keys", f"New folder {name}".strip(), steps=[("key", "ctrl+shift+n")] + ([("type", name), ("key", "enter")] if name else []), where="files")
        m = _RENAME.match(t)
        if m:
            return None if _BADNAME.search(m[1]) else Cmd("keys", f"Rename to {m[1]}", steps=[("key", "f2"), ("type", m[1]), ("key", "enter")], where="files")
    m = _HERE.match(t)
    if m:
        v = _VERBS[" ".join(m[1].lower().split())]
        return Cmd("here", f"{v.capitalize()} what is under the pointer", verb=v)
    m = _TYPE.match(t)
    if m and not (m[1].lower() == "enter" and not (sheet or re.fullmatch(_MONEY, m[2], re.I))):
        said = m[2].strip().strip('"“”')
        body = _THEN_ENTER.sub("", said)
        if not body or _TYPE_MORE.search(body) or ((sheet or m[1].lower().startswith("write")) and _COMPOSE.match(body)):
            return None
        return Cmd("keys", f"Type “{body[:40]}”", steps=[("type", body)] + ([("key", "enter")] if body != said else []))
    m = _NAME.match(t)
    if m and len(t) <= 80 and not _JOINED.search(m[2]):
        v = _VERBS[" ".join(m[1].lower().split())]
        return Cmd("name", f"{v.capitalize()} {m[2]}", verb=v, name=m[2].strip(), item=(m[3] or "").lower() in ("folder", "file", "document", "picture", "photo", "image"))
    return None


DICTATE = "dictate: "            # what the app puts in front of a sentence while dictation is on
START = re.compile(r"^(?:start|begin)\s+(?:dictation|dictating|typing|writing)$|^take\s+dictation$|^dictation\s+on$", re.I)
STOP = re.compile(r"^(?:stop|end|finish)\s+(?:dictation|dictating|typing|writing)$|^dictation\s+off$", re.I)
_LINE = {"new line": 1, "next line": 1, "newline": 1, "new paragraph": 2, "next paragraph": 2}


def _dictated(said: str, sheet: bool) -> Optional[Cmd]:
    """While dictation is on every sentence is text, except the few that are about the text itself."""
    t = clean(said).lower().strip(" ,")
    if t in _LINE:
        return Cmd("keys", "New line", steps=[("key", "enter")] * _LINE[t])
    if t in ("undo", "undo that", "scratch that"):
        return Cmd("keys", "Undo", steps=[("erase", "all")])
    if t in ("delete last word", "delete the last word"):
        return Cmd("keys", "Delete the last word", steps=[("erase", "word")])
    if sheet:
        c = _sheet(clean(said))
        if c:
            return c
        return None if not said or _formula(said) else Cmd("keys", f"Type “{t[:40]}”", steps=[("type", clean(said)), ("key", "enter")], where="sheet")
    return Cmd("keys", f"Type “{said[:40]}”", steps=[("type", said + " ")]) if said else None


def _erase(kept, win, what: str) -> int:
    """How many characters to take back: the last sentence, or the last word with what follows it."""
    if not kept or kept[0] != win.handle or not kept[1]:
        return 0
    last = kept[1][-1]
    n = len(last) if what == "all" else len(last) - len(re.sub(r"\w[\w'’-]*\W*$", "", last))
    return min(n, 400)


def _remember(agent, win, cmd: Cmd) -> None:
    kept = getattr(agent, "_dictated", None)
    said = kept[1] if kept and kept[0] == win.handle else []
    for kind, payload in cmd.steps:
        if kind == "type":
            said.append(payload)
        elif kind == "erase" and said:
            rest = "" if payload == "all" else re.sub(r"\w[\w'’-]*\W*$", "", said[-1])
            said[-1:] = [rest] if rest else []
        elif kind == "key" and payload == "enter":
            said.append("\n")
    agent._dictated = (win.handle, said[-50:])


def is_bare(text: str, sheet: bool = False, files: bool = False) -> bool:
    """May run in always-listen mode without "Mickey": moving the pointer, pointing words ("click that folder") and cell jumps."""
    c = parse(text, sheet=sheet, files=files)
    if c is None or c.verb == "delete":
        return False
    return c.kind in ("pointer", "here") or bool(sheet and c.steps and all(k == "cell" for k, _ in c.steps))


def _sheet(t: str) -> Optional[Cmd]:
    t = re.sub(r"\b(\d{1,3},?\d00|\d00) and (\d{1,2})\b(?!,)", lambda m: str(int(m[1].replace(",", "")) + int(m[2])), t)       # "1100 and 25" is how 1125 is heard
    m = _GOCELL.match(t)
    if m:
        c = _cell(m[1], m[2])
        return Cmd("keys", f"Go to {c}", steps=[("cell", c)], where="sheet")
    m = _PUT.match(t)
    if m and (len(m[1].split()) > 3 or _WORKED.match(m[1])):
        return None                                        # "put the sum of these in A11" has to be worked out, not written down
    if m:
        c, v = _cell(m[2], m[3]), m[1].strip()
        v = _amount(v) if re.fullmatch(r"-?[\d,]+(?:\.\d+)?", v) else v
        return None if _formula(v) else Cmd("keys", f"Put {v} in {c}", steps=[("cell", c), ("type", v), ("key", "enter")], where="sheet")
    if _TOTAL.match(t):
        return Cmd("keys", "Total", steps=[("total", "")], where="sheet")
    m = _ADDNUM.match(t) or _BARENUM.match(t)
    if m:
        return Cmd("keys", f"Enter {_amount(m[1])}", steps=[("type", _amount(m[1])), ("key", "enter")], where="sheet")
    m = _ENTRY.match(t)
    if m and len(m[1].split()) <= 3 and not _LABEL_NO.search(m[1]) and not re.match(r"^(?:scroll|move|go|press|page|zoom|open|click|type|write|select|delete|row|column|cell|sheet|step|nudge|put|set|plus|minus|times)\b", m[1], re.I):
        return Cmd("keys", f"{m[1]} {_amount(m[2])}", steps=[("type", m[1].strip().capitalize()), ("key", "right"), ("type", _amount(m[2])), ("key", "enter"), ("home", "")], where="sheet")
    return None


# ---------------------------------------------------------------------------------------- finding what was named
def _plain(s: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", (s or "").lower(), flags=re.U).split())


def _stem(name: str) -> str:
    return _plain(re.sub(r"\.\w{1,5}$", "", name or ""))


def best(name: str, elements: list, item: bool = False) -> list:
    """The controls that `name` can mean, best kind of match only. One entry: that is the one. Several: it is unclear."""
    want = _plain(name)
    pool = [e for e in elements if (e.name or "").strip() and e.enabled and e.rect.area > 0 and e.role in (ITEM_ROLES if item else CLICK_ROLES)]
    if not want:
        return []
    squeeze = want.replace(" ", "")
    for same in (lambda e: _plain(e.name) == want or _stem(e.name) == want,
                 lambda e: _plain(e.name).replace(" ", "") == squeeze or _stem(e.name).replace(" ", "") == squeeze,
                 lambda e: len(want) > 2 and re.search(rf"(?<!\w){re.escape(want)}(?!\w)", _plain(e.name)) is not None,
                 lambda e: len(squeeze) > 3 and difflib.SequenceMatcher(None, squeeze, _stem(e.name).replace(" ", "")).ratio() >= 0.82):
        hits = [e for e in pool if same(e)]
        if hits:
            items = [e for e in hits if e.role in ("listitem", "row", "icon")]       # the file itself, not the same name in the side tree
            hits = items or hits
            out: list = []
            for e in hits:                                 # a cell inside its own row is the same thing
                if not any(o.rect.contains(*e.center) or e.rect.contains(*o.center) for o in out):
                    out.append(e)
            return out
    return []


def _elements(agent, win) -> list:
    els = agent.p.read_tree(win, max_elements=500, max_visits=2500, timeout_ms=1500)
    return [e for e in els if win.rect.contains(*e.center)]


def is_sheet(win) -> bool:
    return bool(win is not None and SHEET_APPS.search(win.app or "") and SHEET_TITLE.search(win.title or ""))


def is_files(win) -> bool:
    return bool(win is not None and FILE_APPS.search(win.app or "") and win.title != "Program Manager")


# ---------------------------------------------------------------------------------------- doing it
class _Lost(Exception):
    """Another window came to the front half way: nothing more is typed."""


def try_direct(agent, task, win, t_start: float) -> Optional[dict]:
    """The finished result, or None when nothing was done and the normal path should look."""
    if task.mode != "act" or task.replay_episode is not None:
        return None
    sheet, files = is_sheet(win), is_files(win)
    cmd = parse(task.text, sheet=sheet, files=files)
    last = getattr(agent, "_direct_last", None)
    if cmd is None and last is not None and time.monotonic() - last[0] <= REPEAT_WINDOW_S and _AGAIN.match(clean(task.text)):
        cmd = last[1]                                      # "move right" ... "again"
    if cmd is None:
        return None
    fg = agent.p.foreground_window()
    if fg is None or fg.handle != win.handle or agent.gate.blocked(win):
        return None
    t0 = time.perf_counter()
    cx, cy = agent.p.cursor_pos()
    els: list = []
    acts: list[Action] = []
    target: Optional[Element] = None
    say = cmd.caption
    before: Optional[Observation] = None                   # a named control: how things looked, to see that the click did something

    def act(kind, **kw):
        acts.append(Action(kind, reason=say, source="instant", confidence=1.0, **kw))

    if cmd.kind == "pointer":
        s = agent.p.screen_rect()
        x, y = min(max(cx + cmd.dx, s.left), s.right - 1), min(max(cy + cmd.dy, s.top), s.bottom - 1)
        act("move", point=(x, y))
    elif cmd.kind in ("here", "name"):
        if cmd.kind == "here":
            if not win.rect.contains(cx, cy):
                return None
            item_at = getattr(agent.p, "item_at", None)
            target = (item_at(cx, cy) if callable(item_at) else None) or agent.p.element_at(cx, cy)
            near = [] if target is not None and target.role in CLICK_ROLES and target.name else [e for e in _elements(agent, win) if e.rect.contains(cx, cy) and e.role in CLICK_ROLES]
            if near:                                       # the label inside a file is what is under the pointer: take the file
                target = min(near, key=lambda e: (files and e.role not in ("listitem", "row"), e.rect.area))
            if target is None:
                return None
            target.id = target.id or "here"
            els = [target]
            if cmd.verb == "delete" and files and target.role not in ITEM_ROLES:
                return None
            if target.role not in CLICK_ROLES:             # plain page or window: the pointer's own place is the best there is
                target = None
                els = []
        else:
            seen = _elements(agent, win)
            hits = best(cmd.name, seen, item=cmd.item or cmd.verb == "delete")
            if len(hits) != 1:
                return None
            target = hits[0]
            target.id = target.id or "named"
            els = [target] + [e for e in seen if e.role in ("dialog", "window")]
            if cmd.verb != "delete":
                before = Observation(window=win, elements=seen, cursor=(cx, cy), screenshot=agent.observer.grab(win))
        label = (target.name if target is not None else "") or "this spot"
        verb = cmd.verb
        if verb == "delete" and not files and cmd.kind == "name":
            return None
        if verb == "open":
            verb = "double" if files and target is not None and target.role in ("listitem", "row", "icon") else "click"
        say = f"{ {'click': 'Click', 'double': 'Open', 'right': 'Right-click', 'select': 'Select', 'delete': 'Delete'}[verb]} “{label[:40]}”"
        if verb == "delete" and not files:                 # "delete this" in a document: whatever is selected there
            say, target, els = "Delete what is selected", None, []
            act("key", text="delete")
        kind = {"click": "click", "select": "click", "delete": "click", "double": "double_click", "right": "right_click"}[verb]
        if not acts:
            act(kind, **({"target": target.id} if target is not None else {"point": (cx, cy)}))
            if verb == "delete":
                act("key", text="delete")
    else:
        if COMMAND_APPS.search(win.app or ""):
            return None                                    # words typed into a terminal are commands: the careful path asks
        typing = any(k == "type" for k, _ in cmd.steps)
        if typing and not cmd.where and not sheet:
            box = focused(agent)
            if box is None or box.role not in ("edit", "document", "combobox") or (box.extra or {}).get("password") or is_secret_field(box.name):
                return None                                # no text box has the caret: the letters would be shortcuts
            box.id = box.id or "focus"
            els = [Element(id="focus", role=box.role, name=box.name, rect=win.rect, focused=True)]
        for kind, payload in cmd.steps:
            if kind == "cell":
                box = _name_box(agent, win)
                if box is None:
                    return None
                els = [box]
                act("click", target=box.id, ms=120)
                act("key", text="ctrl+a", ms=30)
                act("type", text=payload, ms=60)
                act("key", text="enter", ms=120)
            elif kind == "total":
                acts += _total(agent, win, say)
            elif kind == "erase":                          # exactly what dictation typed, not what the app thinks one undo is
                n = _erase(getattr(agent, "_dictated", None), win, payload)
                if n:
                    for _ in range(n):
                        act("key", text="backspace", ms=1)
                else:
                    act("key", text="ctrl+z" if payload == "all" else "ctrl+backspace")
            elif kind == "home":
                act("key", text="left")
            else:
                act(kind, text=payload)

    obs = Observation(window=win, elements=els, cursor=(cx, cy))
    app = win.key()
    ctx = GateContext(task=task.text, user_text=task.text + " " + " ".join(a.text for a in acts if a.type == "type"), app_known=agent.store.known_app(app))
    deleting = cmd.verb == "delete"
    for a in acts:
        v = agent.gate.check(a, obs, ctx)
        if v.decision != ALLOW and not (deleting and v.decision != "block"):
            agent.instant_stats["gate"] += 1
            return None
        ctx.last_action = a
    if deleting:
        from types import SimpleNamespace
        if not _code_confirmed(agent, SimpleNamespace(caption=say), obs):
            return {"ok": False, "summary": "Not done: the code wasn't said back."}

    episode = agent.store.begin_episode(app, task.text, source="agent")
    agent._open_episode = episode
    done = 0
    try:
        agent.kill.arm()
        agent._stop_if_tripped()
        agent.audit.write("decide", task=task.text, app=app, step=0, action=acts[0].to_dict(), desc=say, source="instant",
                          confidence=1.0, gate=ALLOW, count=len(acts), check_ms=round((time.perf_counter() - t0) * 1000, 1))
        agent.emit("step", {"index": 0, "desc": say, "source": "instant", "ms": round((time.perf_counter() - t0) * 1000),
                            "target_rect": target.rect if target is not None else None, "confidence": 1.0})
        for i, a in enumerate(acts):
            agent._stop_if_tripped()
            now = agent.p.foreground_window()
            if a.type != "move" and (now is None or now.handle != win.handle):
                raise _Lost()
            agent._execute(a, obs)
            done += 1
            if i + 1 < len(acts):
                time.sleep(0.45 if a.text in ("ctrl+shift+n", "f2") else 0.12 if deleting else a.ms / 1000 or 0.03)
        agent.observer.invalidate(win)
        if sheet and cmd.where == "sheet":
            agent._sheet_pairs = win.handle if any(k == "home" for k, _ in cmd.steps) else None
        if task.text.startswith(DICTATE):
            _remember(agent, win, cmd)
        else:
            agent._dictated = None                         # something else happened in between: the text may have moved
        if cmd.kind == "pointer":
            agent._instant_last = None                     # "again" is about the last thing done
        agent._direct_last = (time.monotonic(), cmd) if cmd.kind == "pointer" else None
        ms = round((time.perf_counter() - t0) * 1000)
        check = _worked(agent, win, acts[-1], before) if before is not None else None
        if check is not None and not check.ok:
            agent.audit.write("result", step=0, ok=False, how=check.how, path="instant")
            agent.emit("result", {"ok": False, "desc": say, "how": check.how})
            return agent._finish(episode, False, f"{say}: I clicked it, but nothing changed on the screen.", done, t_start)
        agent.audit.write("result", step=0, ok=True, how=check.how if check else "direct (not verified)", path="instant")
        agent.emit("result", {"ok": True, "desc": say, "how": "instant"})
        agent.instant_stats["ran"] += 1
        return agent._finish(episode, True, f"Done: {say[0].lower() + say[1:]}. (instant, {ms} ms)", done, t_start)
    except _Lost:
        return agent._finish(episode, False, "Stopped: another window came to the front.", done, t_start)
    except Stopped as s:
        agent.emit("state", {"state": "stopped", "text": f"Stopped. {s.reason}"})
        return agent._finish(episode, None, f"Stopped. {s.reason}", done, t_start)
    except Exception as e:  # noqa: BLE001
        log.exception("direct command failed")
        agent.emit("error", {"text": f"Something went wrong: {e}"})
        return agent._finish(episode, False, f"Something went wrong ({e}). Please check the screen.", done, t_start)


def _worked(agent, win, a: Action, before: Observation) -> Check:
    """Did a click on a named control do anything? Looks as soon as the picture holds still, and once more for a slow app."""
    shot = before.screenshot
    check = Check(False, "the click had no visible effect")
    for longest in (0.6, 1.4):
        if shot is not None:
            wait_settled(lambda: agent.observer.grab(win), shot, quiet_s=longest / 2, max_s=longest, guard=agent.kill.guard)
        else:
            time.sleep(longest / 2)
        now = agent.p.foreground_window()
        if now is None or now.handle != win.handle:
            return Check(True, "window changed")
        after = Observation(window=now, elements=_elements(agent, now), cursor=before.cursor, screenshot=agent.observer.grab(now))
        check = verify(a, before, after)
        if check.ok:
            break
    return check


def _name_box(agent, win) -> Optional[Element]:
    """The box above the grid that shows the current cell: "Name Box" in Excel, named after the cell itself in LibreOffice.
    Reading a spreadsheet's controls takes most of a second, so its place is remembered while the window stays put."""
    key = (win.handle, tuple(win.rect.to_list()))
    kept = getattr(agent, "_cell_box", None)
    if kept is not None and kept[0] == key:
        return kept[1]
    box = next((e for e in agent.p.read_tree(win, max_elements=400, max_visits=2500, timeout_ms=3000) if e.role in ("edit", "combobox")
                and ((e.name or "").lower().startswith("name box") or re.fullmatch(r"[A-Z]{1,3}\d+(?::[A-Z]{1,3}\d+)?", e.name or ""))), None)
    if box is not None:
        r = box.rect
        box = Element(id="namebox", role="edit", name="Name Box", rect=r.__class__(r.left, r.top, r.left + (r.right - r.left) * 2 // 3, r.bottom))   # not its arrow
        agent._cell_box = (key, box)
    return box


def _total(agent, win, say: str) -> list:
    """AutoSum under the numbers. After "rent 1200" lines the numbers are one column to the right, and the row gets a label."""
    mk = lambda kind, text, ms=0: Action(kind, text=text, reason=say, source="instant", confidence=1.0, ms=ms)  # noqa: E731
    acts = [mk("key", "alt+=", 200), mk("key", "enter", 60)]
    if getattr(agent, "_sheet_pairs", None) == win.handle:
        acts = [mk("type", "Total"), mk("key", "right")] + acts + [mk("key", "left")]
    return acts


def focused(agent) -> Optional[Element]:
    f = getattr(agent.p, "focused_element", None)
    return f() if callable(f) else None
