"""Settings: the brain (which model, where, the key, a connection test), folders, how you call Mickey, voice, and privacy.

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

SECTIONS = ("Brain", "Folders", "Calling Mickey", "Voice", "Privacy & safety")

# what each section edits: (dotted config key, label, help, kind)   kind: text | toggle | toggle_not | folder | list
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
        ("ui.language", "Language you speak", "en, hi, ta, ... or auto.", "text"),
    ],
    "Privacy & safety": [
        ("safety.send_screenshots_to_cloud", "Send screenshots to a hosted model", "Off: only text leaves this computer.", "toggle"),
        ("safety.auto_run_safe_plans", "Ask before every plan", "On: every plan waits for your Enter.", "toggle_not"),
        ("safety.lock_mouse", "Lock the mouse during long drawings", "Any key unlocks it and stops.", "toggle"),
        ("safety.blocked_apps", "Never touch these apps", "Comma separated, e.g. keepass.exe, 1password.exe", "list"),
    ],
}
NEEDS_RESTART = {"ui.double_tap_ctrl", "ui.hotkey", "ui.talk_hotkey", "ui.pick_pointer", "ui.tray", "voice.listen_while_working"}


def current(config_path: Optional[Path] = None) -> dict:
    """Every value the page shows, as dotted key -> value (the key itself only as 'set' or '')."""
    from ..core.config import file_config, load_config
    cfg = file_config(config_path)
    out = {}
    for rows in FIELDS.values():
        for key, *_ in rows:
            if key == "key":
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
    for key, val in values.items():
        if key in ("key", "provider"):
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
    if any(k in NEEDS_RESTART for k in changed):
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
def open(root, on_saved: Optional[Callable[[], None]] = None, theme: Optional[str] = None):  # noqa: A001
    return Settings(root, on_saved, theme)


class Settings:
    def __init__(self, root, on_saved=None, theme: Optional[str] = None):
        import tkinter as tk

        from PIL import Image

        from . import brandtype, glassui, glasswin
        from .welcome import system_is_dark

        self.tk, self.Image, self.bt, self.gu = tk, Image, brandtype, glassui
        self.on_saved = on_saved
        self.theme = theme or ("dark" if system_is_dark() else "light")
        self.lk = glassui.look(self.theme)
        self.values = current()
        self.values["key"] = ""                      # never shown back; typing replaces it
        self.has_key = bool(current().get("key"))
        self.section = SECTIONS[0]
        self.note = ""
        s = self.s = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.f = brandtype.family()
        self.w, self.h = int(780 * s), int(560 * s)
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
        return FIELDS[self.section]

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
            y += px(84) if kind in ("text", "secret", "folder", "list") else px(64)

        def decorate(img):
            for key, label, hint, kind, yy in self.layout:
                if kind in ("text", "secret", "folder", "list"):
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
            y += px(38)
        g.text(S + px(28), S + self.h - px(40), "Settings are saved on this computer.", (f, 9), lk.faint)
        cx = S + px(214)
        g.c.create_line(cx - px(22), S + px(92), cx - px(22), S + self.h - px(84), fill=self.gu.mix(lk.subtle, lk.text, 0.2),
                        width=1, tags=("ui",), stipple="gray50")
        g.text(cx, S + px(88) - px(24), self.section, (f, 16, "bold"), lk.text)
        if self.section == "Brain":
            self.provider_chips(cx, S + px(104))
        for key, label, hint, kind, yy in self.layout:
            self.row(cx, key, label, hint, kind, yy)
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
        if kind in ("toggle", "toggle_not"):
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
