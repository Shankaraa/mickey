"""Built-in muscle memory: the keyboard shortcuts and right-click actions everybody already knows, so Mickey does them at
once, with no model and no screen read (they run through agent/instant.py, and so through the same safety gate).

A phrase matches only when the whole request is that phrase ("copy", "paste that", "show the desktop"); anything longer
("copy the invoice number into the email") goes to the normal path as before. Each entry has a scope, so a shortcut is
only used where it means what you asked:

    any        every app except terminals and consoles (where Ctrl+C stops a program and a paste can run commands)
    browser    Chrome, Edge, Firefox, Brave, Opera, Vivaldi
    files      File Explorer, Nautilus, Dolphin, Thunar, Nemo, PCManFM, Caja
    doc        apps that are not a browser, a file manager or a terminal (text editors, Word, LibreOffice...)
    windows    the Windows desktop (Win key shortcuts)
    linux      a GNOME-style Linux desktop (Super key shortcuts); other desktops may differ

Left out on purpose, so they keep going through the normal path, which shows the plan and asks: anything that closes,
deletes, quits, locks or opens system tools (Alt+F4, Ctrl+W, Delete, Ctrl+Q, Win+L, Win+R, Win+X, Ctrl+Shift+Esc), and
Ctrl+D / Ctrl+J, which the gate treats as risky. Keys that can answer a dialog (Enter, Alt+letter) are not here either.

The table is data: adding a shortcut is one line, and tests/test_shortcuts.py checks every line parses and is allowed by
the gate.
"""

from __future__ import annotations

import re
import sys
from typing import Optional

from .safety import BROWSER_APPS, COMMAND_APPS

FILE_APPS = re.compile(r"explorer\.exe|^explorer$|nautilus|dolphin|thunar|nemo|pcmanfm|caja", re.I)

# optional words people put after a verb: "copy", "copy it", "copy this", "copy that", "copy the selection"
_IT = r"(?:\s+(?:it|this|that|them|these|those|the\s+selection|the\s+selected\s+(?:text|item|items|file|files)))?"
_THE = r"(?:the\s+)?"
_WIN = r"(?:\s+(?:this|the|my)\s+window|\s+it|\s+this)?"

# (scope, combo, caption, phrase regex). The phrase must match the whole cleaned request.
BOOK: list[tuple[str, str, str, str]] = [
    # ---- editing, in any app ----
    ("any", "ctrl+c", "Copy", r"copy" + _IT),
    ("any", "ctrl+x", "Cut", r"cut" + _IT),
    ("any", "ctrl+v", "Paste", r"paste(?:\s+(?:it|this|that|here|it\s+here))?"),
    ("any", "ctrl+a", "Select all", r"select\s+(?:all|everything)(?:\s+(?:the\s+)?text)?|highlight\s+everything"),
    ("any", "ctrl+s", "Save", r"save(?:\s+(?:it|this|the\s+file|the\s+document|my\s+work|changes|the\s+changes))?"),
    ("any", "ctrl+p", "Open the print dialog", r"print(?:\s+(?:it|this|this\s+page|the\s+page|the\s+document))?"),
    ("any", "ctrl+f", "Open find", r"find|search\s+(?:on\s+)?(?:this|the)\s+page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?"),
    ("any", "ctrl+0", "Reset the zoom", r"reset\s+(?:the\s+)?zoom|actual\s+size|zoom\s+(?:to\s+)?100(?:\s*%|\s+percent)?"),
    ("any", "ctrl+home", "Go to the top", r"(?:go\s+to|jump\s+to|scroll\s+to)\s+(?:the\s+)?(?:top|start|beginning)"),
    ("any", "ctrl+end", "Go to the end", r"(?:go\s+to|jump\s+to|scroll\s+to)\s+(?:the\s+)?(?:bottom|end)"),
    ("any", "f11", "Full screen", r"(?:go\s+|make\s+it\s+|toggle\s+)?full\s*screen|exit\s+full\s*screen"),
    ("any", "shift+f10", "Open the context menu",
     r"(?:open|show)\s+(?:the\s+)?(?:context|right[\s-]?click|shortcut)\s+menu|context\s+menu"),
    # ---- documents and editors (not browsers, file managers or terminals) ----
    ("doc", "ctrl+b", "Bold", r"(?:make\s+(?:it|this|that)\s+)?bold"),
    ("doc", "ctrl+i", "Italic", r"(?:make\s+(?:it|this|that)\s+)?italics?"),
    ("doc", "ctrl+u", "Underline", r"underline" + _IT),
    ("doc", "ctrl+n", "New document", r"(?:new|open\s+a\s+new|create\s+a\s+new)\s+(?:document|file|doc)"),
    ("doc", "ctrl+o", "Open a file", r"open\s+(?:a\s+)?file|open\s+(?:a\s+)?document"),
    ("doc", "ctrl+h", "Find and replace", r"(?:find\s+and\s+)?replace|open\s+(?:find\s+and\s+)?replace"),
    # ---- browsers ----
    ("browser", "ctrl+shift+t", "Reopen the closed tab",
     r"reopen\s+(?:the\s+)?(?:last\s+)?(?:closed\s+)?tab|undo\s+close\s+tab|bring\s+back\s+(?:the\s+)?(?:closed\s+)?tab"),
    ("browser", "ctrl+l", "Go to the address bar", r"(?:go\s+to|focus|select|click)\s+(?:the\s+)?address\s+bar|address\s+bar"),
    ("browser", "ctrl+h", "Open history", r"(?:open|show)\s+(?:the\s+|my\s+)?(?:browser\s+)?history|history"),
    ("browser", "ctrl+n", "Open a new window", r"(?:open\s+a\s+)?new\s+window"),
    ("browser", "ctrl+1", "Go to the first tab", r"(?:go\s+to|switch\s+to)\s+(?:the\s+)?first\s+tab|first\s+tab"),
    ("browser", "ctrl+9", "Go to the last tab", r"(?:go\s+to|switch\s+to)\s+(?:the\s+)?last\s+tab|last\s+tab"),
    ("browser", "ctrl+shift+r", "Hard reload", r"hard\s+(?:reload|refresh)|(?:reload|refresh)\s+without\s+(?:the\s+)?cache"),
    ("browser", "alt+home", "Go to the home page", r"(?:go\s+to\s+)?(?:the\s+)?home\s*page|go\s+home"),
    ("browser", "esc", "Stop loading", r"stop\s+loading(?:\s+(?:the\s+)?page)?"),
    ("browser", "f12", "Open developer tools", r"(?:open\s+)?(?:the\s+)?(?:developer|dev)\s+tools|inspect\s+(?:the\s+)?page"),
    ("browser", "ctrl+shift+o", "Open bookmarks", r"(?:open|show)\s+(?:my\s+|the\s+)?bookmarks(?:\s+manager)?|bookmarks"),
    ("browser", "ctrl+shift+v", "Paste as plain text",
     r"paste\s+(?:as\s+plain\s+text|without\s+(?:the\s+)?formatting|plain\s+text)"),
    # ---- file managers ----
    ("files", "f2", "Rename", r"rename" + _IT),
    ("files", "f5", "Refresh", r"refresh|reload"),
    ("files", "ctrl+shift+n", "New folder", r"(?:make|create|add)?\s*(?:a\s+)?new\s+folder"),
    ("files", "alt+up", "Go up a folder",
     r"(?:go\s+)?up\s+(?:a|one)\s+(?:folder|level)|(?:go\s+to\s+)?(?:the\s+)?parent\s+folder|go\s+up"),
    ("files", "alt+left", "Go back", r"(?:go\s+)?back|navigate\s+back"),
    ("files", "alt+right", "Go forward", r"(?:go\s+)?forward|navigate\s+forward"),
    ("files", "ctrl+l", "Go to the address bar", r"(?:go\s+to|focus)\s+(?:the\s+)?(?:address|path|location)\s+bar|address\s+bar"),
    ("files", "ctrl+n", "Open a new window", r"(?:open\s+a\s+)?new\s+window"),
    # ---- the Windows desktop ----
    ("windows", "super+d", "Show the desktop",
     r"(?:show|go\s+to)\s+(?:the\s+)?desktop|minimi[sz]e\s+(?:everything|all(?:\s+(?:the\s+)?windows)?)|hide\s+all\s+windows"),
    ("windows", "super+e", "Open File Explorer", r"open\s+(?:the\s+)?(?:file\s+)?explorer|open\s+my\s+files|open\s+file\s+manager"),
    ("windows", "alt+tab", "Switch to the last window",
     r"switch\s+(?:to\s+the\s+)?(?:last|previous|other)\s+(?:window|app)|switch\s+(?:windows|apps)|alt[\s-]?tab"),
    ("windows", "super+tab", "Open task view", r"(?:open\s+)?task\s+view|show\s+(?:me\s+)?all\s+(?:my\s+)?(?:open\s+)?windows"),
    ("windows", "super+up", "Maximize the window", r"maximi[sz]e" + _WIN),
    ("windows", "super+down", "Minimize the window", r"minimi[sz]e" + _WIN),
    ("windows", "super+down", "Restore the window", r"restore" + _WIN),
    ("windows", "super+left", "Snap the window left", r"snap" + _WIN + r"\s+(?:to\s+the\s+)?left|move" + _WIN + r"\s+to\s+the\s+left\s+half"),
    ("windows", "super+right", "Snap the window right",
     r"snap" + _WIN + r"\s+(?:to\s+the\s+)?right|move" + _WIN + r"\s+to\s+the\s+right\s+half"),
    ("windows", "super+shift+s", "Take a screenshot (snip)",
     r"(?:take\s+a\s+)?screenshot|(?:take\s+a\s+)?screen\s*shot|snip(?:\s+(?:the\s+)?screen)?|(?:open\s+)?(?:the\s+)?snipping\s+tool"),
    ("windows", "super+v", "Open clipboard history", r"(?:open|show)\s+(?:the\s+)?clipboard(?:\s+history)?|clipboard\s+history"),
    ("windows", "super+.", "Open the emoji panel", r"(?:open\s+)?(?:the\s+)?emoji(?:\s+(?:panel|picker|keyboard))?"),
    ("windows", "super+i", "Open Windows Settings", r"open\s+windows\s+settings|windows\s+settings"),
    ("windows", "super+n", "Open notifications", r"(?:open|show)\s+(?:the\s+|my\s+)?notifications|notification\s+cent(?:er|re)"),
    ("windows", "super+a", "Open quick settings", r"(?:open\s+)?quick\s+settings|action\s+cent(?:er|re)"),
    ("windows", "ctrl+esc", "Open the Start menu", r"(?:open\s+)?(?:the\s+)?start\s+menu|open\s+start"),
    ("windows", "super+s", "Open Windows search", r"(?:open\s+)?windows\s+search|search\s+windows|open\s+search"),
    ("windows", "ctrl+super+d", "New virtual desktop", r"(?:add\s+a\s+|create\s+a\s+|open\s+a\s+)?new\s+(?:virtual\s+)?desktop"),
    ("windows", "ctrl+super+right", "Next virtual desktop", r"(?:go\s+to\s+|switch\s+to\s+)?(?:the\s+)?next\s+desktop"),
    ("windows", "ctrl+super+left", "Previous virtual desktop", r"(?:go\s+to\s+|switch\s+to\s+)?(?:the\s+)?previous\s+desktop"),
    ("windows", "super+h", "Start voice typing", r"(?:start\s+)?(?:voice\s+typing|dictation)"),
    # ---- a GNOME-style Linux desktop ----
    ("linux", "alt+f1", "Show activities", r"(?:show\s+|open\s+)?(?:the\s+)?(?:activities|overview)|show\s+(?:me\s+)?all\s+(?:my\s+)?(?:open\s+)?windows"),
    ("linux", "alt+tab", "Switch to the last window",
     r"switch\s+(?:to\s+the\s+)?(?:last|previous|other)\s+(?:window|app)|switch\s+(?:windows|apps)|alt[\s-]?tab"),
    ("linux", "super+up", "Maximize the window", r"maximi[sz]e" + _WIN),
    ("linux", "super+down", "Restore the window", r"restore" + _WIN + r"|unmaximi[sz]e" + _WIN),
    ("linux", "super+h", "Minimize the window", r"minimi[sz]e" + _WIN + r"|hide" + _WIN),
    ("linux", "super+left", "Snap the window left", r"snap" + _WIN + r"\s+(?:to\s+the\s+)?left|move" + _WIN + r"\s+to\s+the\s+left\s+half"),
    ("linux", "super+right", "Snap the window right",
     r"snap" + _WIN + r"\s+(?:to\s+the\s+)?right|move" + _WIN + r"\s+to\s+the\s+right\s+half"),
    ("linux", "printscreen", "Take a screenshot", r"(?:take\s+a\s+)?screen\s*shot"),
]

# right-click: on the thing under the pointer. Nothing is chosen from the menu; the next request can name a command.
RIGHT_CLICK = re.compile(r"^right[\s-]?click(?:\s+(?:here|it|this|that|on\s+(?:it|this|that)|there))?$", re.I)

# after a right-click, these close the menu first (Esc), then use the keyboard shortcut for the same command
MENU_FOLLOWUPS = {"ctrl+c", "ctrl+x", "ctrl+v", "f2", "ctrl+a", "ctrl+shift+n", "f5"}

_COMPILED = [(scope, combo, caption, re.compile(r"^(?:" + rx + r")$", re.I)) for scope, combo, caption, rx in BOOK]


def os_name() -> str:
    return "windows" if sys.platform.startswith("win") else "linux"


def scopes_for(app: str, osn: str, is_browser: Optional[bool] = None) -> list[str]:
    """The scopes that apply in this app, most specific first (so a browser's "new window" beats nothing else)."""
    app = app or ""
    if COMMAND_APPS.search(app):
        return [osn]                       # terminals: only the desktop shortcuts, never copy/paste/select
    browser = bool(BROWSER_APPS.search(app)) if is_browser is None else is_browser
    files = bool(FILE_APPS.search(app))
    out = []
    if browser:
        out.append("browser")
    if files:
        out.append("files")
    if not browser and not files:
        out.append("doc")
    out += ["any", osn]
    return out


def lookup(text: str, app: str = "", osn: Optional[str] = None, is_browser: Optional[bool] = None) -> Optional[tuple[str, str]]:
    """(combo, caption) for a cleaned request in this app, or None."""
    osn = osn or os_name()
    t = (text or "").strip()
    if not t:
        return None
    for scope in scopes_for(app, osn, is_browser):
        for s, combo, caption, rx in _COMPILED:
            if s == scope and rx.match(t):
                return combo, caption
    return None


def combos_elsewhere(text: str) -> set[str]:
    """The keys the book gives this request in any app or on any OS. Called after lookup found nothing for the app in
    front, so these are keys that mean the request somewhere else, not here."""
    t = (text or "").strip()
    return {combo for _, combo, _, rx in _COMPILED if t and rx.match(t)}


def table(osn: Optional[str] = None) -> list[tuple[str, str, str]]:
    """(where, keys, what) for every built-in shortcut on this OS: for `mickey shortcuts` and the docs."""
    osn = osn or os_name()
    where = {"any": "Any app", "doc": "Documents", "browser": "Browser", "files": "Files",
             "windows": "Windows", "linux": "Linux desktop"}
    # the commands agent/instant.py has always understood, listed with the book so the table is the whole picture
    rows = [("Any app", "ctrl+z", "Undo"), ("Any app", "ctrl+y" if osn == "windows" else "ctrl+shift+z", "Redo"),
            ("Any app", "scroll", "Scroll up or down (\"scroll down a lot\", \"again\")"),
            ("Any app", "pageup / pagedown", "Page up or down"), ("Any app", "ctrl+= / ctrl+-", "Zoom in or out"),
            ("Any app", "ctrl+tab / ctrl+shift+tab", "Next or previous tab"),
            ("Any app", "right-click", "Right-click where the pointer is; then \"copy\", \"rename\"... close the menu first"),
            ("Browser", "alt+left / alt+right", "Go back or forward"), ("Browser", "ctrl+r", "Reload the page"),
            ("Browser", "ctrl+t", "Open a new tab")]
    rows += [(where[s], c, cap) for s, c, cap, _ in BOOK if s in ("any", "doc", "browser", "files", osn)]
    order = list(where.values())
    return sorted(rows, key=lambda r: order.index(r[0]))
