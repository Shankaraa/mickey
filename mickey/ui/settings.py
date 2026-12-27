"""Home and settings, one window. Home is what you see after installing: Launch Mickey, whether its brain is set up, and the
places people need first. The rest: the brain (which model, where, the key, a connection test), how you call Mickey, voice, the third eye and its
calibration, memory, speed, privacy, folders, connectors (MCP), a short manual, how to contribute, and how to support Mickey.

Drawn on Workstream 2's frosted glass (glasswin, glassui), like the chat bar and the cards: no box behind anything, the
name in Mickey's own lettering, every other word in Bahnschrift. Open it from the pick by the clock (right-click > Settings)
or with `mickey settings`.

What it saves is in `apply`, which has no window in it, so it is tested without a display. The key goes to the user's own
.env file only; it is never shown back, logged or put in the config file.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

from ..core.log import get_logger

log = get_logger("ui.settings")

SECTIONS = ("Home", "Brain", "Personality", "Calling Mickey", "Voice", "Third eye", "Memory", "Speed", "Privacy & safety", "Folders",
            "Connectors", "How to use", "Contribute", "Support")

REPO = "https://github.com/Shankaraa/mickey"
SUPPORT_URL = "https://buymeacoffee.com/shankara"   # the "Buy me a coffee" page

# what each section edits: (dotted config key, label, help, kind)   kind: text | toggle | toggle_not | folder | list
# "env:NAME" keys are switches kept in the user's .env file: env_on is on unless NAME=0, env_off is off unless NAME=1
FIELDS = {
    "Brain": [
        ("llm.base_url", "Server address", "Where the model answers. Hosted or on this computer.", "text"),
        ("llm.model", "Model", "The model's name on that server.", "text"),
        ("key", "Key", "Saved to your own .env file, for your user only. Never shown again.", "secret"),
        ("llm.fast_model", "Fast model (optional)", "A small model for easy steps, on the same server.", "text"),
    ],
    "Folders": [
        ("files.save_dir", "Save new files in", "When you ask Mickey to save something and name no folder.", "folder"),
    ],
    "Personality": [
        ("ui.pick_style", "How the Mickey pick talks", "The words next to your pointer. The Mickey bar always speaks plainly.", "styles"),
    ],
    "Calling Mickey": [
        ("ui.double_tap_ctrl", "Tap Ctrl twice", "Calls Mickey from anywhere.", "toggle"),
        ("ui.hotkey", "Shortcut", "A key combination that calls Mickey, like alt+m.", "text"),
        ("ui.talk_hotkey", "Hold to talk", "Hold these keys and speak. Empty turns it off.", "text"),
        ("ui.pick_pointer", "Your pointer is the pick", "While Mickey runs. Your own pointer comes back when it quits.", "toggle"),
        ("ui.tray", "The pick by the clock", "Click it to ask; right-click for this menu.", "toggle"),
    ],
    "Voice": [
        ("voice.listen_while_working", "Listen for “Mickey” while it works", "Opens the microphone during a task.", "toggle"),
        ("voice.speak", "Say replies out loud", "Short replies, spoken.", "toggle"),
        ("voice.require_wake_word", "Only act on “Hey Mickey”", "While it listens all the time. Stop and pause always work.", "toggle"),
        ("ui.talk_autorun", "Run what it hears at once", "Off: your words go into the bar first, so you can check them.", "toggle"),
        ("ui.language", "Language you speak", "en, hi, ta, ... or auto.", "text"),
    ],
    "Third eye": [
        ("ui.hand_gestures", "Hand gestures", "With the third eye on: open palm stops, swipe scrolls, pinch clicks where you look.", "toggle"),
    ],
    "Memory": [
        ("env:MICKEY_REFLEX", "Fast mode", "Controls it clicks again and again become reflexes; the pick turns blue. Experimental.", "env_off"),
        ("env:MICKEY_HABITS", "Habits", "A shortcut or short chain of clicks that has always worked is reused. Experimental.", "env_off"),
    ],
    "Speed": [
        ("speed.adaptive", "Watch the screen, not the clock", "Moves on as soon as the app has finished reacting.", "toggle"),
        ("env:MICKEY_SPECULATE", "Plan the first step early", "Works it out while you read the plan.", "env_on"),
        ("env:MICKEY_UIA_BATCH", "Read a window in one request", "Windows. Turn off if an app looks empty to Mickey.", "env_on"),
        ("env:MICKEY_FAST_CAPTURE", "Quick screenshots", "Copies only the window's pixels instead of the whole desktop.", "env_on"),
    ],
    "Privacy & safety": [
        ("safety.send_screenshots_to_cloud", "Send screenshots to a hosted model", "Off: only text leaves this computer.", "toggle"),
        ("safety.auto_run_safe_plans", "Ask before every plan", "On: every plan waits for your Enter.", "toggle_not"),
        ("safety.lock_mouse", "Lock the mouse during long drawings", "Any key unlocks it and stops.", "toggle"),
        ("safety.blocked_apps", "Never touch these apps", "Comma separated, e.g. keepass.exe, 1password.exe", "list"),
    ],
    "Connectors": [
        ("env:MICKEY_MCP_ALLOW_DO", "Let AI tools run whole tasks", "Off: they can look, find and do single steps through the safety gate.", "env_off"),
    ],
}
TEXT_ROWS = ("text", "secret", "folder", "list")
ENV_KINDS = ("env_on", "env_off")


def env_value(name: str, kind: str) -> bool:
    v = (os.environ.get(name) or "").strip().lower()
    return v != "0" if kind == "env_on" else v in ("1", "true", "yes", "on")


def mcp_command() -> str:
    """The command an MCP client runs to start Mickey: this Python, so it works without anything on PATH."""
    exe = "python" if getattr(sys, "frozen", False) else sys.executable
    return f'"{exe}" -m mickey mcp' if " " in exe else f"{exe} -m mickey mcp"


def mcp_desktop_json() -> str:
    import json
    exe = "python" if getattr(sys, "frozen", False) else sys.executable
    return json.dumps({"mcpServers": {"mickey": {"command": exe, "args": ["-m", "mickey", "mcp"]}}})


def calibration_note() -> str:
    """When the third eye was last calibrated, in plain words."""
    import time
    try:
        from ..eye import calibration_path
        p = calibration_path()
        if p.is_file():
            return "Calibrated " + time.strftime("%d %b %Y, %H:%M", time.localtime(p.stat().st_mtime)) + "."
    except Exception:  # noqa: BLE001
        pass
    return "Not calibrated yet. The nine dots come up the first time you turn it on."


def forget_calibration() -> str:
    """The nine dots again next time: the saved calibration is set aside (renamed, not destroyed)."""
    try:
        from ..eye import calibration_path
        p = calibration_path()
        if not p.is_file():
            return "There is no calibration yet."
        p.replace(p.with_suffix(".old.json"))
        return "Done. The nine dots come up the next time you turn the third eye on."
    except Exception as e:  # noqa: BLE001
        return f"Couldn't reset it ({type(e).__name__})."


# the pages that are words and buttons rather than settings: (kind, ...) blocks, drawn under the section's switches.
#   ("p", text)  ("h", heading)  ("copy", label, text-or-callable)  ("links", [(label, url-or-callable), ...])
PAGES = {
    "Third eye": [
        ("p", "Experimental and off by default. Drag the mic to the left to turn it on, and to the right to turn it off. "
              "Your webcam gives Mickey a rough idea of where you are looking, so \u201cclick that\u201d means what you look at. "
              "It is a hint, never a click target. The camera picture stays on this computer and is never saved."),
        ("status", calibration_note),
        ("links", [("Redo the nine dots", "calibrate")]),
    ],
    "Memory": [
        ("p", "Tasks you approved are remembered on this computer, and asked again they can run with no model call. "
              "The two switches above go further and take effect the next time Mickey starts."),
        ("links", [("Open the memory folder", "memory"), ("How fast mode works", REPO + "/blob/main/docs/MUSCLE_MEMORY.md")]),
    ],
    "Speed": [
        ("p", "All on by default. Turn one off only if an app behaves oddly; it takes effect the next time Mickey starts."),
    ],
    "Connectors": [
        ("p", "Claude Code, Claude Desktop and any other MCP client can see your screen through Mickey and act through "
              "its safety gate. Delete, pay, send and closing are refused unless you said so."),
        ("copy", "Claude Code: run this once", lambda: "claude mcp add mickey -- " + mcp_command()),
        ("copy", "Claude Desktop: add this to claude_desktop_config.json", mcp_desktop_json),
        ("links", [("Connector guide", REPO + "/blob/main/docs/GUIDE.md#use-mickey-from-claude-and-other-ai-tools-mcp")]),
    ],
    "How to use": [
        ("p", "Talk: tap the mic and speak; it stops when you do. Or type in the bar (Alt+M, or tap Ctrl twice)."),
        ("p", "The mic is a gear stick: push it up to keep listening (it acts on \u201cHey Mickey\u201d), down to stop, "
              "left to turn the third eye on or off, right to turn it off."),
        ("p", "Short commands run at once: \u201cdown\u201d, \u201cgo back\u201d, \u201ccopy\u201d, \u201cnext tab\u201d, "
              "\u201cright-click\u201d, \u201copen the calculator\u201d."),
        ("p", "Bigger tasks: say what you want. Mickey shows the plan; press Enter to go. \u201cWhere is Export?\u201d "
              "points without clicking."),
        ("p", "Esc stops it, or move the mouse. Delete, pay and closing always ask first."),
        ("links", [("The full guide", REPO + "/blob/main/docs/GUIDE.md"), ("Voice commands", REPO + "/blob/main/docs/VOICE.md")]),
    ],
    "Contribute": [
        ("p", "Mickey is open source (Apache-2.0) and mostly ordinary, readable Python. Students, self-taught builders, "
              "designers and testers are all welcome, and a bug report helps as much as code."),
        ("links", [("How to contribute", REPO + "/blob/main/CONTRIBUTING.md"),
                   ("Starter issues", REPO + "/issues?q=is%3Aopen+label%3A%22good+first+issue%22")]),
        ("links", [("Report a problem", REPO + "/issues/new/choose"), ("Say hello", REPO + "/discussions")]),
    ],
    "Support": [
        ("p", "Mickey is free, and it is made by one person. If it saves you time, a coffee keeps it going, "
              "and a star helps other people find it."),
        ("links", [("Buy me a coffee", "coffee"), ("Star on GitHub", REPO)]),
        ("links", [("Copy the website link", "copy:https://shankaraa.github.io/mickey/")]),
    ],
}
NEEDS_RESTART = {"ui.double_tap_ctrl", "ui.hotkey", "ui.talk_hotkey", "ui.pick_pointer", "ui.tray", "voice.listen_while_working", "ui.hand_gestures", "voice.require_wake_word"}


def current(config_path: Optional[Path] = None) -> dict:
    """Every value the page shows, as dotted key -> value (the key itself only as 'set' or '')."""
    from ..core.config import file_config, load_config
    cfg = file_config(config_path)
    out = {}
    for rows in FIELDS.values():
        for key, _label, _hint, kind in rows:
            if key == "key":
                continue
            if kind in ENV_KINDS:
                out[key] = env_value(key[4:], kind)
                continue
            node = cfg
            for p in key.split("."):
                node = getattr(node, p)
            out[key] = node
    full = load_config(config_path) if config_path is None else cfg
    out["key"] = "set" if full.api_key() else ""
    out["provider"] = provider_of(cfg.llm.base_url)
    return out


def provider_of(base_url: str) -> str:
    from ..core.providers import PROVIDERS
    for p in PROVIDERS.values():
        if p.base_url.rstrip("/") == (base_url or "").rstrip("/"):
            return p.name
    return "custom"


def apply(values: dict, config_path: Optional[Path] = None) -> str:
    """Saves the page. `values`: dotted key -> new value (bool, str, or list), plus "key" (typed, may be empty) and
    "provider". Returns one plain sentence saying what happened."""
    from ..core.config import config_path as default_path, file_config, save_config
    from ..core.providers import PROVIDERS
    from ..firstrun import save_key
    where = config_path or default_path()
    cfg = file_config(where)
    prov = PROVIDERS.get(values.get("provider", ""))
    if prov is not None and values.get("llm.base_url", "").rstrip("/") == prov.base_url.rstrip("/"):
        cfg.llm.api_key_env = prov.api_key_env or cfg.llm.api_key_env
    changed = []
    kinds = {k: kind for rows in FIELDS.values() for k, _l, _h, kind in rows}
    for key, val in values.items():
        if key in ("key", "provider"):
            continue
        if key.startswith("env:"):
            kind = kinds.get(key)
            if kind in ENV_KINDS and bool(val) != env_value(key[4:], kind):
                save_key(key[4:], "1" if val else "0", where.parent / ".env")      # sets os.environ too
                changed.append(key)
            continue
        node = cfg
        parts = key.split(".")
        for p in parts[:-1]:
            node = getattr(node, p)
        old = getattr(node, parts[-1])
        if isinstance(old, list) and isinstance(val, str):
            val = [x.strip() for x in val.split(",") if x.strip()]
        elif isinstance(old, bool):
            val = bool(val)
        elif isinstance(old, str):
            val = str(val).strip()
        if val != old:
            setattr(node, parts[-1], val)
            changed.append(key)
    save_config(cfg, where)
    said = ["Saved."]
    typed = (values.get("key") or "").strip()
    if typed:
        env = cfg.llm.api_key_env or "MICKEY_LLM_API_KEY"
        save_key(env, typed, where.parent / ".env")
        os.environ[env] = typed                      # the running app uses it at once
        said.append("Your key is saved for your user only.")
    if any(k in NEEDS_RESTART or k.startswith("env:") for k in changed):
        said.append("Some changes apply the next time Mickey starts.")
    return " ".join(said)


def test_connection(base_url: str, model: str, key: str) -> str:
    """One request to the server's model list. A plain sentence back, never the key."""
    from ..core.llm import LLMClient, LLMError
    try:
        names = LLMClient(base_url, model or "x", key or "local", 8.0, 0).list_models()
    except LLMError as e:
        msg = str(e)
        if key:
            msg = msg.replace(key, "[key]")
        return f"Couldn't connect: {msg[:120]}"
    except Exception as e:  # noqa: BLE001
        return f"Couldn't connect: {type(e).__name__}"
    if model and names and model not in names:
        return f"Connected, but this server has no model named {model}. It has {len(names)}."
    return f"Connected. {len(names)} model{'s' if len(names) != 1 else ''} available." if names else "Connected."


def open_folder(path: Path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606 -- the user's own folder, from a button they pressed
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as e:  # noqa: BLE001
        log.warning("could not open %s: %s", path, e)


# ======================================================================================================== the window
def open(root, on_saved: Optional[Callable[[], None]] = None, theme: Optional[str] = None, section: str = "Home",  # noqa: A001
         on_launch: Optional[Callable[[], None]] = None, on_tour: Optional[Callable[[], None]] = None,
         running: Callable[[], bool] = lambda: True):
    """`on_launch` puts the Mickey bar on the screen, `on_tour` plays the introductions again, `running` says whether the bar is there."""
    return Settings(root, on_saved, theme, section, on_launch, on_tour, running)


def brain_ready(values: dict, has_key: bool) -> tuple:
    """(is there a model to think with, one plain sentence about it)"""
    from ..core.providers import PROVIDERS
    from .welcome import NICE
    name = values.get("provider") or provider_of(values.get("llm.base_url", ""))
    p = PROVIDERS.get(name)
    nice = NICE.get(name, (name.title(),))[0] if name != "custom" else "your own server"
    if p is not None and p.local:
        return True, f"Its brain runs on this computer ({nice})."
    if has_key or name == "custom":
        return True, f"Its brain is {nice}. All set."
    return False, "It has no brain yet: pick a model and add a key."


# Home's shortcuts: (what it says, what it is for, the section it opens)
QUICK = (("Brain", "Which AI it thinks with", "Brain"), ("Voice", "How it listens", "Voice"),
         ("Calling Mickey", "Ctrl twice, shortcuts", "Calling Mickey"), ("How to use", "A two-minute manual", "How to use"))


class Settings:
    def __init__(self, root, on_saved=None, theme: Optional[str] = None, section: str = "Home", on_launch=None, on_tour=None,
                 running=lambda: True):
        import tkinter as tk

        from PIL import Image

        from . import brandtype, glassui, glasswin
        from .welcome import system_is_dark

        self.tk, self.Image, self.bt, self.gu = tk, Image, brandtype, glassui
        self.on_saved = on_saved
        self.on_launch, self.on_tour, self.running = on_launch, on_tour, running
        self.theme = theme or ("dark" if system_is_dark() else "light")
        self.lk = glassui.look(self.theme)
        self.values = current()
        self.values["key"] = ""                      # never shown back; typing replaces it
        self.has_key = bool(current().get("key"))
        self.section = section if section in SECTIONS else SECTIONS[0]
        self.note = ""
        s = self.s = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.f = brandtype.family()
        self.w, self.h = int(820 * s), int(620 * s)
        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.g = glasswin.GlassWindow(self.top, self.theme)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        self.x, self.y = (sw - self.w) // 2, max(20, (sh - self.h) // 2 - int(20 * s))
        self.entries: dict = {}
        self.top.bind("<Escape>", lambda _e: self.close())
        self.render()
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def px(self, v: float) -> int:
        return int(v * self.s)

    # ------------------------------------------------------------------------------------------------ layout
    def rows(self):
        return FIELDS.get(self.section, [])

    def render(self) -> None:
        for e in self.entries.values():
            e.destroy()
        self.entries = {}
        S, px = self.gu.SHADOW, self.px
        content_x = S + px(214)
        self.layout = []
        y = S + px(106)
        if self.section == "Brain":
            y += px(74)                               # the provider chips
        for key, label, hint, kind in self.rows():
            self.layout.append((key, label, hint, kind, y))
            y += px(84) if kind in TEXT_ROWS else px(400) if kind == "styles" else px(64)

        def decorate(img):
            for key, label, hint, kind, yy in self.layout:
                if kind in TEXT_ROWS:
                    right = S + self.w - px(36) - (px(110) if kind == "folder" else 0) - (px(150) if kind == "secret" else 0)
                    self.gu.field(img, (content_x, yy + px(24), right, yy + px(24) + px(36)), self.theme, radius=px(10))
        self.g.paint(self.x, self.y, self.w, self.h, decorate=decorate)
        self.g.clear()
        self.draw()

    def draw(self) -> None:
        g, lk, px, S, f = self.g, self.lk, self.px, self.gu.SHADOW, self.f
        tk = self.tk
        # header: Mickey's lettering, then "Settings"
        word = self.bt.wordmark(px(34), (lk.accent, lk.accent2) if self.theme == "dark" else ("#2660de", "#162c6e"))
        g.image(S + px(28), S + px(22), word)
        if self.section != "Home":
            g.text(S + px(28) + word.width + px(12), S + px(30), "Settings", (f, 18, "bold"), lk.text)
        g.icon_button(S + self.w - px(34), S + px(38), px(30), "close", 9, self.close)
        # the sections, as words; the current one in blue with a small blue mark (no box)
        y = S + px(98)
        for name in SECTIONS:
            on = name == self.section
            tag = f"sec{SECTIONS.index(name)}"
            if on:
                g.c.create_oval(S + px(26), y + px(7), S + px(34), y + px(15), fill=lk.accent, outline="", tags=("ui", tag))
            g.text(S + px(42), y, name, (f, 12, "bold" if on else "normal"), lk.accent if on else lk.subtle, tags=(tag,))
            g._clickable(tag, lambda n=name: self.go(n))
            y += px(32)
        g.text(S + px(28), S + self.h - px(40), "Saved on this computer.", (f, 9), lk.faint)
        cx = S + px(214)
        g.c.create_line(cx - px(22), S + px(92), cx - px(22), S + self.h - px(84), fill=self.gu.mix(lk.subtle, lk.text, 0.2),
                        width=1, tags=("ui",), stipple="gray50")
        if self.section == "Home":
            self.home(cx)
            return
        g.text(cx, S + px(88) - px(24), self.section, (f, 16, "bold"), lk.text)
        if self.section == "Brain":
            self.provider_chips(cx, S + px(104))
        for key, label, hint, kind, yy in self.layout:
            self.row(cx, key, label, hint, kind, yy)
        if self.section in PAGES:
            self.page(cx, (self.layout[-1][4] + px(70)) if self.layout else S + px(106))
        if self.section == "Folders":
            from ..core.log import data_dir
            yy = self.layout[-1][4] + px(96)
            g.text(cx, yy, "Mickey's own folder", (f, 11, "bold"), lk.text)
            g.text(cx, yy + px(22), f"Memory, recordings and the log. {data_dir()}", (f, 9), lk.subtle, width=self.w - px(300))
            g.button(S + self.w - px(36), yy + px(2), px(96), px(32), "Open", (f, 10), lambda: open_folder(data_dir()))
        # the foot: a note, Cancel and Save
        if self.note:
            g.text(cx, S + self.h - px(62), self.note, (f, 10), lk.ok if self.note.startswith(("Saved", "Connected")) else lk.subtle,
                   width=self.w - px(470))
        left = g.button(S + self.w - px(36), S + self.h - px(70), px(110), px(38), "Save", (f, 11, "bold"), self.save, primary=True)
        g.text_button(left - px(8), S + self.h - px(70), px(38), "Cancel", (f, 11), self.close)

    def home(self, x) -> None:
        """The launch pad: the pick, one big button, whether it is ready, and the places people need first."""
        g, lk, px, S, f = self.g, self.lk, self.px, self.gu.SHADOW, self.f
        right = S + self.w - px(36)
        mid = (x + right) // 2
        d = px(150)
        pick = self.Image.open(Path(__file__).resolve().parent / "icons" / "welcome_pick.png").convert("RGBA")
        g.image(mid, S + px(64), pick.resize((d, d), self.Image.LANCZOS), anchor="n")
        g.text(mid, S + px(226), "Hi, I'm Mickey.", (f, 22, "bold"), lk.text, anchor="n")
        g.text(mid, S + px(262), "Say it or type it, and I do it on your screen.", (f, 11), lk.subtle, anchor="n")
        up = bool(self.running())
        w = px(210)
        g.button(mid + w // 2, S + px(300), w, px(50), "Show me around" if up else "Launch Mickey", (f, 14, "bold"),
                 self.tour if up else self.launch, primary=True)
        ok, words = brain_ready(self.values, self.has_key)
        note = ("Mickey is running: the bar at the bottom of your screen. " if up and ok else "") + words
        item = g.text(mid, S + px(364), note, (f, 10), lk.subtle if ok else lk.accent, anchor="n", width=right - x, tags=("brainline",))
        g.c.itemconfigure(item, justify="center")
        if not ok:
            g._clickable("brainline", lambda: self.go("Brain"))
        gap, y = px(12), S + px(420)
        cw, ch = (right - x - gap) // 2, px(62)
        for i, (title, what, section) in enumerate(QUICK):
            bx, by = x + (i % 2) * (cw + gap), y + (i // 2) * (ch + gap)
            tag = g._tag()
            g.image(bx, by, self.gu.pill_button(cw, ch, self.theme, False), tags=(tag,))
            g.text(bx + px(26), by + px(12), title, (f, 11, "bold"), lk.text, tags=(tag,))
            g.text(bx + px(26), by + px(33), what, (f, 9), lk.subtle, tags=(tag,))
            g._clickable(tag, lambda s=section: self.go(s))

    def launch(self) -> None:
        self.close()
        if self.on_launch:
            self.on_launch()

    def tour(self) -> None:
        self.close()
        if self.on_tour:
            self.on_tour()

    def provider_chips(self, x, y) -> None:
        from ..core.providers import PROVIDERS
        from .welcome import NICE
        g, px, f = self.g, self.px, self.f
        names = list(PROVIDERS) + ["custom"]
        cur = self.values.get("provider") or provider_of(self.values.get("llm.base_url", ""))
        cx = x
        for n in names:
            label = NICE.get(n, ("Custom",))[0] if n != "custom" else "Custom"
            w = px(18) + int(len(label) * 7.4 * self.s) + px(14)
            if cx + w > self.gu.SHADOW + self.w - px(36):
                cx, y = x, y + px(36)
            tag = self.g._tag()
            on = n == cur
            g.image(cx, y, self.gu.pill_button(w, px(28), self.theme, on), tags=(tag,))
            g.text(cx + w / 2, y + px(14), label, (f, 10, "bold" if on else "normal"), "#ffffff" if on else self.lk.text,
                   anchor="center", tags=(tag,))
            g._clickable(tag, lambda n=n: self.pick_provider(n))
            cx += w + px(8)

    def row(self, x, key, label, hint, kind, y) -> None:
        g, lk, px, f, S = self.g, self.lk, self.px, self.f, self.gu.SHADOW
        tk = self.tk
        right = S + self.w - px(36)
        if kind == "styles":
            self.styles(x, right, key, hint, y)
            return
        if kind in ("toggle", "toggle_not") + ENV_KINDS:
            g.text(x, y, label, (f, 11, "bold"), lk.text)
            g.text(x, y + px(22), hint, (f, 9), lk.subtle, width=self.w - px(360))
            on = bool(self.values.get(key))
            if kind == "toggle_not":
                on = not on
            tag = g._tag()
            g.image(right - px(46), y + px(4), self.switch(on), tags=(tag,))
            g._clickable(tag, lambda: self.flip(key))
            return
        g.text(x, y, label, (f, 11, "bold"), lk.text)
        g.text(x + px(4) + len(label) * 8 * self.s + px(12), y + px(2), hint, (f, 9), lk.subtle)
        fr = right - (px(110) if kind == "folder" else 0) - (px(150) if kind == "secret" else 0)
        val = self.values.get(key, "")
        if isinstance(val, list):
            val = ", ".join(val)
        bg = g.colour_at(x + px(4), y + px(30), x + px(10), y + px(54))
        e = tk.Entry(self.top, relief="flat", bd=0, bg=bg, fg=lk.text, insertbackground=lk.text, font=(f, 11),
                     show="•" if kind == "secret" else "", highlightthickness=0)
        e.insert(0, str(val))
        g.c.create_window(x + px(12), y + px(24) + px(18), window=e, anchor="w", width=fr - x - px(24), height=px(26), tags=("ui",))
        e.bind("<KeyRelease>", lambda _e, k=key, w=e: self.values.__setitem__(k, w.get()))
        self.entries[key] = e
        if kind == "secret":
            if self.has_key and not val:
                g.text(x + px(14), y + px(42), "A key is saved. Type to replace it.", (f, 10), lk.faint, anchor="w",
                       tags=("keyhint",))
                g.c.tag_raise("keyhint")
                e.bind("<FocusIn>", lambda _e: g.c.delete("keyhint"))
            g.button(right, y + px(26), px(140), px(32), "Test connection", (f, 10), self.test)
        if kind == "folder":
            g.button(right, y + px(26), px(100), px(32), "Choose", (f, 10), lambda k=key: self.choose_folder(k))

    def page(self, x, y) -> None:
        """The words-and-buttons part of a section (PAGES): paragraphs, a status line, copyable commands, link buttons."""
        g, lk, px, f, S = self.g, self.lk, self.px, self.f, self.gu.SHADOW
        right = S + self.w - px(36)
        width = right - x
        for block in PAGES[self.section]:
            kind = block[0]
            if kind == "p":
                y = g.bottom(g.text(x, y, block[1], (f, 10), lk.text, width=width)) + px(10)
            elif kind == "status":
                y = g.bottom(g.text(x, y, block[1](), (f, 10, "bold"), lk.subtle, width=width)) + px(10)
            elif kind == "copy":
                label, text = block[1], block[2]() if callable(block[2]) else block[2]
                g.text(x, y, label, (f, 10, "bold"), lk.text)
                g.button(right, y - px(4), px(80), px(28), "Copy", (f, 10), lambda t=text, l=label: self.copy(t, l))
                item = g.text(x, y + px(24), text, ("Consolas", 9), lk.subtle, width=width - px(90))
                y = g.bottom(item) + px(14)
            elif kind == "links":
                bx = x
                for label, target in block[1]:
                    w = px(28) + int(len(label) * 7.2 * self.s)
                    primary = target == "coffee"
                    g.button(bx + w, y, w, px(32), label, (f, 10, "bold" if primary else "normal"),
                             lambda t=target, l=label: self.follow(t, l), primary=primary)
                    bx += w + px(10)
                y += px(44)

    def follow(self, target: str, label: str = "") -> None:
        """A link button: a web page, or one of the few things the page does itself."""
        if target == "calibrate":
            self.note = forget_calibration()
        elif target == "memory":
            from ..core.log import data_dir
            open_folder(data_dir())
            return
        elif target == "coffee":
            if not SUPPORT_URL:
                self.note = "The coffee page is coming soon. A star on GitHub helps in the meantime."
            else:
                self._open_url(SUPPORT_URL)
                return
        elif target.startswith("copy:"):
            self.copy(target[5:], "The link")
            return
        else:
            self._open_url(target)
            return
        self.collect()
        self.render()

    def _open_url(self, url: str) -> None:
        import webbrowser
        try:
            webbrowser.open(url)
        except Exception as e:  # noqa: BLE001
            log.warning("could not open %s: %s", url, e)

    def copy(self, text: str, label: str = "") -> None:
        try:
            self.top.clipboard_clear()
            self.top.clipboard_append(text)
            self.note = "Copied. Paste it where it goes."
        except Exception as e:  # noqa: BLE001
            self.note = f"Couldn't copy ({type(e).__name__})."
        self.collect()
        self.render()

    def switch(self, on: bool):
        """A toggle switch: Mickey's blue when on, a quiet glass chip when off."""
        from PIL import ImageDraw
        Image, px, lk = self.Image, self.px, self.lk
        w, h, k = px(42), px(24), 3
        img = self.gu.pill_button(w, h, self.theme, on)
        knob = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(knob)
        r = (h - px(6)) * k
        x0 = (w - h + px(3)) * k if on else px(3) * k
        d.ellipse((x0, px(3) * k, x0 + r, px(3) * k + r), fill=(255, 255, 255, 255) if on else self.gu._rgb(lk.subtle) + (255,))
        img.alpha_composite(knob.resize((w, h), Image.LANCZOS))
        return img

    # ------------------------------------------------------------------------------------------------ actions
    def go(self, name: str) -> None:
        self.collect()
        self.section = name
        self.note = ""
        self.render()

    def collect(self) -> None:
        for k, e in self.entries.items():
            try:
                self.values[k] = e.get()
            except Exception:  # noqa: BLE001
                pass

    def styles(self, x, right, key, hint, y) -> None:
        """One button per personality: its name, what it is like, and what it really says. The chosen one is blue."""
        from . import attitude
        g, lk, px, f = self.g, self.lk, self.px, self.f
        g.text(x, y, hint, (f, 10), lk.subtle, width=right - x)
        cur = attitude.of(self.values.get(key, ""))
        yy, h = y + px(34), px(62)
        for name, (label, what) in attitude.STYLES.items():
            on, tag = name == cur, g._tag()
            g.image(x, yy, self.gu.pill_button(right - x, h, self.theme, on), tags=(tag,))
            item = g.text(x + px(26), yy + px(11), label, (f, 12, "bold"), "#ffffff" if on else lk.text, tags=(tag,))
            g.text(g.c.bbox(item)[2] + px(12), yy + px(13), what, (f, 10), "#ffffff" if on else lk.subtle, tags=(tag,))
            g.text(x + px(26), yy + px(34), attitude.sample(name), (f, 10), "#ffffff" if on else lk.text, tags=(tag,))
            g._clickable(tag, lambda n=name: self.choose_style(key, n))
            yy += h + px(9)

    def choose_style(self, key: str, name: str) -> None:
        self.collect()
        self.values[key] = name
        self.render()

    def flip(self, key: str) -> None:
        self.collect()
        self.values[key] = not bool(self.values.get(key))
        self.render()

    def pick_provider(self, name: str) -> None:
        from ..core.providers import PROVIDERS
        self.collect()
        self.values["provider"] = name
        p = PROVIDERS.get(name)
        if p is not None:
            self.values["llm.base_url"], self.values["llm.model"] = p.base_url, p.model
        self.note = "" if p is None or p.local else f"{p.name.title() if p.name != 'openai' else 'OpenAI'} needs a key."
        self.render()

    def choose_folder(self, key: str) -> None:
        from tkinter import filedialog
        self.top.attributes("-topmost", False)
        d = filedialog.askdirectory(parent=self.top, initialdir=self.values.get(key) or str(Path.home()))
        self.top.attributes("-topmost", True)
        if d:
            self.collect()
            self.values[key] = d
            self.render()

    def test(self) -> None:
        self.collect()
        from ..core.config import load_config
        key = (self.values.get("key") or "").strip() or load_config().api_key()
        url, model = self.values.get("llm.base_url", ""), self.values.get("llm.model", "")
        self.note = "Testing…"
        self.render()
        box: dict = {}

        def work():
            box["r"] = test_connection(url, model, key)
        threading.Thread(target=work, daemon=True).start()

        def wait():
            if "r" in box:
                self.collect()
                self.note = box["r"]
                self.render()
            else:
                self.top.after(150, wait)
        wait()

    def save(self) -> None:
        self.collect()
        try:
            self.note = apply(dict(self.values))
        except Exception as e:  # noqa: BLE001 -- say it plainly
            self.note = f"Couldn't save ({type(e).__name__})."
            self.render()
            return
        self.values["key"] = ""
        self.has_key = self.has_key or bool(current().get("key"))
        if self.on_saved:
            threading.Thread(target=self.on_saved, daemon=True).start()
        self.render()

    def close(self) -> None:
        try:
            self.top.destroy()
        except Exception:  # noqa: BLE001
            pass
