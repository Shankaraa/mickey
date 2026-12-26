"""The table of short spoken commands that run instantly (see docs/VOICE_COMMANDS.txt).

Each entry is a WHOLE phrase. "down" scrolls; "go down to the invoice and pay" does not match and goes the normal way.
Everything here comes from this table, never from what the user said, so a spoken phrase can only ever pick one of
these actions, it can't build a new one. Steps are:  ("scroll", dy) | ("key", combo) | ("click_here", "auto"|"single") |
("launch", uri_or_folder).  An entry with `code=True` (closing, deleting) is not done on the phrase alone: Mickey shows
a four digit number and does it only when the number is said or typed back.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Optional

_WORDS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "for": "4", "five": "5", "six": "6",
          "seven": "7", "eight": "8", "nine": "9",
          # what a poor microphone writes instead (only ever compared with the random code, so a stray word can't match it)
          "to": "2", "too": "2", "won": "1", "ate": "8", "tree": "3", "free": "3", "fore": "4", "nein": "9", "sicks": "6"}


@dataclass(frozen=True)
class Spec:
    steps: tuple
    caption: str
    code: bool = False          # needs the four digit number first
    bare: bool = True           # may run in always-listening mode without "Mickey"
    browser: bool = False       # browsers only


def _S(kind, payload, caption, **kw) -> Spec:
    return Spec(((kind, payload),), caption, **kw)


_T: dict[str, Spec] = {}


def _add(phrases: str, spec: Spec) -> None:
    for p in phrases.split("|"):
        _T[p.strip()] = spec


# -- moving around
for _p, _dy in (("down|go down|scroll", -3), ("up|go up", 3)):
    _add(_p, _S("scroll", _dy, "Scroll " + ("down" if _dy < 0 else "up"), ))
_add("scroll down|scroll down a bit|page down", _S("scroll", -3, "Scroll down"))
_add("scroll up|scroll up a bit|page up", _S("scroll", 3, "Scroll up"))
_add("go back|back|navigate back", _S("key", "alt+left", "Back", browser=True))
_add("top|go to top|go to the top|scroll to top|scroll to the top", _S("key", "ctrl+home", "Top"))
_add("bottom|go to bottom|go to the bottom|scroll to bottom|scroll to the bottom", _S("key", "ctrl+end", "Bottom"))
_add("left", _S("key", "left", "Left", bare=False))
_add("right", _S("key", "right", "Right", bare=False))
_add("next", _S("key", "down", "Next", bare=False))
_add("previous", _S("key", "up", "Previous", bare=False))
# -- in and out
_add("go in|go inside|go into it|open it|open this|enter it", _S("click_here", "auto", "Open what is under the pointer"))
_add("click|click here|click this|click it", _S("click_here", "single", "Click here"))
_add("double click|double click here", _S("click_here", "double", "Double-click here"))
_add("get out|go out|exit this|go up one folder|parent folder", _S("key", "alt+up", "Up one level"))
_add("cancel|escape|never mind", _S("key", "esc", "Escape", bare=False))
_add("first tab", _S("key", "ctrl+1", "First tab", browser=True))
_add("last tab", _S("key", "ctrl+9", "Last tab", browser=True))
_add("reopen tab|reopen the tab|reopen closed tab", _S("key", "ctrl+shift+t", "Reopen tab", browser=True))
_add("new window", _S("key", "ctrl+n", "New window"))
_add("close tab|close this tab|close the tab", _S("key", "ctrl+w", "Close the tab", code=True))
_add("close window|close this window|close the window|close this", _S("key", "alt+f4", "Close the window", code=True))
_add("delete|delete it|delete the file|delete file|delete the folder|delete folder|delete the selected file",
     _S("key", "delete", "Delete", code=True))
# -- keys by name
_add("enter|press enter", _S("key", "enter", "Enter"))
_add("submit|confirm", _S("key", "enter", "Submit", bare=False))      # a video saying "confirm" must not press Enter
_add("yes|okay|accept", _S("key", "enter", "Enter", bare=False))
_add("no|decline", _S("key", "esc", "Escape", bare=False))
_add("tab|next field", _S("key", "tab", "Tab", bare=False))
_add("previous field", _S("key", "shift+tab", "Previous field"))
_add("space", _S("key", "space", "Space", bare=False))
_add("backspace|delete that word", _S("key", "backspace", "Backspace"))
_add("select all", _S("key", "ctrl+a", "Select all"))
_add("copy|copy that|copy it", _S("key", "ctrl+c", "Copy"))
_add("cut|cut that", _S("key", "ctrl+x", "Cut"))
_add("paste|paste it|paste that", _S("key", "ctrl+v", "Paste"))
_add("new line|next line", _S("key", "enter", "New line", bare=False))
_add("new paragraph", Spec((("key", "enter"), ("key", "enter")), "New paragraph", bare=False))
_add("next cell", _S("key", "tab", "Next cell"))
_add("previous cell", _S("key", "shift+tab", "Previous cell"))
_add("next row", _S("key", "enter", "Next row", bare=False))
_add("previous row", _S("key", "shift+enter", "Previous row", bare=False))
_add("cell left", _S("key", "left", "Cell left"))
_add("cell right", _S("key", "right", "Cell right"))
_add("delete last word|delete the last word", _S("key", "ctrl+backspace", "Delete the last word"))
_add("bold|make it bold", _S("key", "ctrl+b", "Bold", bare=False))
_add("italic|make it italic", _S("key", "ctrl+i", "Italic", bare=False))
_add("underline|underline it", _S("key", "ctrl+u", "Underline", bare=False))
_add("right click|right click here|right click this", _S("click_here", "right", "Right-click here"))
_add("rename|rename it|rename this|rename this file|rename the file", _S("key", "f2", "Rename", bare=False))
_add("redo", _S("key", "ctrl+y", "Redo"))
_add("save|save it|save this|save this file|save file|save this document|save my work", _S("key", "ctrl+s", "Save"))
_add("print", _S("key", "ctrl+p", "Print", bare=False))
_add("full screen|fullscreen", _S("key", "f11", "Full screen"))
_add("reset zoom", _S("key", "ctrl+0", "Reset zoom"))
# -- windows and desktop (lock, Run, Task Manager are refused by the safety gate on purpose, so they are not here)
_add("show desktop|minimise everything|minimize everything", _S("key", "super+d", "Show desktop"))
for _p, _k, _c in (("minimize", "super+down", "Minimise"), ("maximize", "super+up", "Maximise")):
    _add("|".join(v + e for v in (_p, _p.replace("ze", "se")) for e in ("", " this", " it", " that", " window", " the window", " this window", " my window")),
         _S("key", _k, _c))
_add("hide this|hide it|hide the window|hide this window", _S("key", "super+down", "Minimise"))
_add("switch window|next window", _S("key", "alt+tab", "Switch window"))
_add("task view|show all windows", _S("key", "super+tab", "Task view"))
_add("snap left", _S("key", "super+left", "Snap left"))
_add("snap right", _S("key", "super+right", "Snap right"))
_add("screenshot|take a screenshot", _S("key", "super+shift+s", "Screenshot"))
_add("start menu|open start|open the start menu", _S("key", "super", "Start menu"))
_add("open search", _S("key", "super+s", "Search"))
_add("notifications", _S("key", "super+n", "Notifications"))
_add("quick settings", _S("key", "super+a", "Quick settings"))
_add("clipboard history", _S("key", "super+v", "Clipboard history"))
# -- sound
for _p, _k, _c, _n in (("volume up|louder", "volumeup", "Volume up", 5), ("volume down|quieter", "volumedown", "Volume down", 5),
                       ("mute|unmute", "volumemute", "Mute", 1), ("play|pause|play pause", "mediaplay", "Play / pause", 1),
                       ("next song|next track|skip", "medianext", "Next track", 1),
                       ("previous song|previous track", "mediaprev", "Previous track", 1)):
    _add(_p, Spec((("key", _k),) * _n, _c, bare=_p not in ("play|pause|play pause",)))
# -- settings pages (Windows ms-settings links) and folders
_SETTINGS = {
    "blue tooth": "bluetooth",
    "settings": "", "bluetooth": "bluetooth", "wifi": "network-wifi", "wi-fi": "network-wifi", "network": "network",
    "airplane mode": "network-airplanemode", "flight mode": "network-airplanemode",
    "brightness": "display", "display": "display", "screen": "display", "night light": "nightlight", "night mode": "nightlight",
    "sound": "sound", "audio": "sound", "speakers": "sound", "microphone": "sound", "mic": "sound",
    "battery": "batterysaver", "battery saver": "batterysaver", "power": "powersleep", "sleep": "powersleep",
    "notification": "notifications", "do not disturb": "quiethours", "focus": "quiethours",
    "apps": "appsfeatures", "installed apps": "appsfeatures", "uninstall": "appsfeatures", "default apps": "defaultapps",
    "startup apps": "startupapps", "storage": "storagesense", "disk space": "storagesense",
    "windows update": "windowsupdate", "updates": "windowsupdate", "privacy": "privacy",
    "camera privacy": "privacy-webcam", "microphone privacy": "privacy-microphone",
    "personalise": "personalization-background", "personalize": "personalization-background",
    "wallpaper": "personalization-background", "background": "personalization-background",
    "dark mode": "colors", "colours": "colors", "colors": "colors", "theme": "themes", "taskbar": "taskbar",
    "keyboard": "typing", "language": "regionlanguage", "mouse": "mousetouchpad", "pointer speed": "mousetouchpad",
    "touchpad": "devices-touchpad", "printers": "printers", "scanners": "printers", "accessibility": "easeofaccess",
    "ease of access": "easeofaccess", "date and time": "dateandtime", "time zone": "dateandtime", "vpn": "network-vpn",
    "hotspot": "network-mobilehotspot", "mobile hotspot": "network-mobilehotspot", "about this pc": "about",
    "system info": "about", "pc name": "about",
}
for _name, _uri in _SETTINGS.items():
    _target = "ms-settings:" + _uri
    _sp = _S("launch", _target, "Open settings" if not _uri else f"Open {_name} settings")
    _forms = [f"open {_name} settings", f"{_name} settings", f"go to {_name} settings", f"open {_name}"]
    if _name not in ("screen", "mouse", "sound", "power", "sleep", "focus", "mic", "background", "language", "keyboard",
                     "network", "apps", "privacy", "display", "storage", "battery", "updates", "theme", "taskbar"):
        _forms.append(_name)
    elif _name in ("apps", "storage", "battery", "updates", "display"):
        _forms.append(_name)
    _add("|".join(_forms), _sp)
_add("device manager|open device manager", _S("launch", "devmgmt.msc", "Device manager"))
_add("control panel|open control panel", _S("launch", "control", "Control panel"))
for _f, _target in (("downloads", "shell:Downloads"), ("documents", "shell:Personal"), ("desktop", "shell:Desktop"),
                    ("pictures", "shell:My Pictures"), ("music", "shell:My Music"), ("videos", "shell:My Video")):
    _add(f"open {_f}|open my {_f}|open the {_f} folder|{_f} folder", _S("launch", _target, f"Open {_f}"))

LAUNCHABLE = {s.steps[0][1] for s in _T.values() if s.steps and s.steps[0][0] == "launch"}

_NORM = re.compile(r"[^a-z0-9\- ]+")


def normalise(text: str) -> str:
    return " ".join(_NORM.sub(" ", (text or "").lower().replace("'", "")).split())


_SPELL = {"colour": "color", "colours": "color", "savour": "saver", "saviour": "saver", "minimise": "minimize", "maximise": "maximize"}


def _fold(text: str) -> str:
    """The phrase with the differences a speech model makes up removed: spaces ("night light" / "nightlight"), a final s
    ("printer settings" / "printers settings") and British or American spelling."""
    out = []
    for w in normalise(text).replace("-", " ").split():
        if w in ("the", "my"):
            continue
        w = _SPELL.get(w, w)
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return "".join(out)


_FOLDED: dict[str, Optional[Spec]] = {}
for _p, _sp in _T.items():
    _k = _fold(_p)
    _o = _FOLDED.get(_k, _sp)
    _FOLDED[_k] = _sp if _o is not None and (_o.steps, _o.code, _o.bare) == (_sp.steps, _sp.code, _sp.bare) else None          # two commands that fold to the same text: neither


_SHOW = re.compile(r"^(?:show me|take me to|bring up|go to|open up|open|show)\s+(?:the\s+|my\s+)?(.+?)"
                   r"(?:\s+(?:page|list|screen|panel|menu|options))?$")


_WHERE = re.compile(r"^(?:where|how) (?:can|do|could|should) i (?:change|set|find|see|adjust|open|get to) (?:the |my )?(.+?)(?: settings)?$")


def find(text: str) -> Optional[Spec]:
    t = normalise(text)
    spec = _T.get(t) or _FOLDED.get(_fold(t))
    m = (_WHERE.match(t) or _SHOW.match(t)) if spec is None else None
    if m:                                       # "show me the wifi settings", "go to windows update", "open the installed apps list"
        cand = _T.get("open " + m[1]) or _FOLDED.get(_fold("open " + m[1]))
        spec = cand if cand is not None and cand.steps[0][0] == "launch" else None
    return spec


def lookup(text: str, is_browser: bool = False) -> Optional[Spec]:
    spec = find(text)
    if spec is None or (spec.browser and not is_browser):
        return None
    if any(k == "launch" for k, _ in spec.steps) and sys.platform != "win32":
        return None
    return spec


def is_bare_command(text: str) -> bool:
    """True for a whole sentence that is one of these phrases and is safe to run without the wake word."""
    spec = find(text)
    return spec is not None and spec.bare


def spoken_digits(text: str) -> str:
    """'four eight two one' or '4821' or '48 21' -> '4821'."""
    out = []
    for w in normalise(text).split():
        if w.isdigit():
            out.append(w)
        elif w in _WORDS:
            out.append(_WORDS[w])
    return "".join(out)
