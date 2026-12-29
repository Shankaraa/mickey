"""The welcome and setup window: shown once on first start, and any time with `mickey welcome`.

It uses the website's look (site/home.css): a white page (or night, when Windows is in dark mode), the blue gradient for
"Meet" and the buttons, the black glass pick, and Segoe UI Variable. Four short pages: welcome, pick a model, what leaves
this computer, ready. Nothing is installed, sent or switched on unasked.

What it saves is in `apply_choice`, which has no window in it, so it is tested without a display. Without a display
`show` returns False and the caller falls back to the text welcome or `mickey setup`.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

MARKER = "welcome.done"
ICONS = Path(__file__).resolve().parent / "icons"
HOTKEYS = (("Ctrl, Ctrl", "tap Ctrl twice to ask Mickey (or Alt + M)"), ("Ctrl + Shift + M", "hold to talk"),
           ("Esc", "stop, at any moment"))
NICE = {"deepseek": ("DeepSeek", "hosted, inexpensive"), "openai": ("OpenAI", "hosted"),
        "openrouter": ("OpenRouter", "hosted, one key for many models"), "vllm": ("vLLM", "on this computer, GPU"),
        "ollama": ("Ollama", "on this computer, the easiest"), "llamacpp": ("llama.cpp", "on this computer, runs on a CPU"),
        "lmstudio": ("LM Studio", "on this computer, with an app")}

# The website's palette (site/home.css :root and its dark variant).
LIGHT = dict(page="#ffffff", panel="#f0f3f8", line="#e2e6ec", ink="#1f1f1f", sub="#5f6368", faint="#80868b",
             g1="#4e8df5", g2="#2660de", g3="#162c6e")
DARK = dict(page="#0d1117", panel="#181d26", line="#343a48", ink="#e8eaed", sub="#a0a6ae", faint="#7c828c",
            g1="#8ab4f8", g2="#6496f0", g3="#bed2ff")
FONT = ("Segoe UI Variable Display", "Segoe UI", "Inter", "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans",
        "Liberation Sans", "Helvetica")


@dataclass
class Choice:
    provider: str = ""            # "" = decide later (the demo works with no model)
    key: str = ""                 # typed into the window; saved to the user's .env only, never logged
    voice: bool = False           # "say Mickey while it works"; off unless ticked


def marker_path() -> Path:
    from ..core.log import data_dir
    return data_dir() / MARKER


def needs_welcome() -> bool:
    """True until the window has been finished (or closed) once on this computer."""
    if os.environ.get("MICKEY_NO_WELCOME") or os.environ.get("MICKEY_PLATFORM") == "fake":
        return False
    return not marker_path().exists()


def mark_done() -> None:
    try:
        marker_path().write_text("done\n", encoding="utf-8")
    except OSError:
        pass


def apply_choice(choice: Choice, config_path: Optional[Path] = None) -> str:
    """Saves the model, the key and the voice switch. Returns one plain sentence saying what was saved."""
    from ..core.config import config_path as default_config_path, file_config, save_config
    from ..core.providers import apply_provider
    from ..firstrun import save_key
    where = config_path or default_config_path()
    cfg = file_config(where)
    parts = []
    if choice.provider:
        p = apply_provider(cfg, choice.provider)
        parts.append(f"Thinking with {NICE.get(p.name, (p.name,))[0]}.")
        if choice.key.strip() and p.api_key_env:
            save_key(p.api_key_env, choice.key, where.parent / ".env")
            parts.append("Your key is saved for your user only.")
        elif not p.local and not choice.key.strip():
            parts.append(f"Add your key later as {p.api_key_env}.")
    else:
        parts.append("No model yet: the demo works without one.")
    cfg.voice.listen_while_working = bool(choice.voice)
    if choice.voice:
        parts.append("Voice while it works is on.")
    save_config(cfg, where)
    return " ".join(parts)


def system_is_dark() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def _font_file() -> Optional[str]:
    from . import fonts
    return fonts.find("SegUIVar.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf",
                      "NotoSans-Bold.ttf", "FreeSansBold.ttf")


def _font(size: int):
    from PIL import ImageFont
    ff = _font_file()
    if not ff:
        return ImageFont.load_default()
    f = ImageFont.truetype(ff, size)
    try:
        f.set_variation_by_name("Semibold")
    except Exception:  # noqa: BLE001 -- not a variable font
        pass
    return f


def _gradient(w: int, h: int, a: str, b: str):
    from PIL import Image
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    row = Image.new("RGB", (w, 1))
    row.putdata([tuple(int(ca[k] + (cb[k] - ca[k]) * x / max(1, w - 1)) for k in range(3)) for x in range(w)])
    return row.resize((w, h))


def title_image(c: dict, height: int):
    """'Meet' in the blue gradient, then Mickey's own lettering, as on the website and the README."""
    from PIL import Image, ImageDraw
    word = Image.open(ICONS / "welcome_word.png").convert("RGBA")
    wh = int(height * 1.25)
    word = word.resize((int(word.width * wh / word.height), wh), Image.LANCZOS)
    font = _font(int(height * 0.8))
    l, t, r, b = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), "Meet", font=font)
    tw, gap, H = r - l, int(height * 0.3), wh
    out = Image.new("RGBA", (tw + gap + word.width, H), (0, 0, 0, 0))
    m = Image.new("L", (tw, H), 0)
    ImageDraw.Draw(m).text((-l, (H - (b - t)) // 2 - t + int(height * 0.08)), "Meet", font=font, fill=255)
    out.paste(_gradient(tw, H, c["g1"], c["g2"]), (0, 0), m)
    out.paste(_gradient(word.width, H, c["g2"], c["g3"]), (tw + gap, 0), word.getchannel("A"))
    return out


def pill_image(text: str, fill_a: str, fill_b: str, fg: str, scale: float, line: str = ""):
    from PIL import Image, ImageDraw
    font = _font(int(15 * scale))
    l, t, r, b = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), text, font=font)
    ss = 3
    w, h = int((r - l) + 48 * scale), int(42 * scale)
    mask = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius=h * ss // 2, fill=255)
    mask = mask.resize((w, h), Image.LANCZOS)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    img.paste(_gradient(w, h, fill_a, fill_b), (0, 0), mask)
    d = ImageDraw.Draw(img)
    if line:
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, outline=line, width=max(1, int(scale)))
    d.text(((w - (r - l)) // 2 - l, (h - (b - t)) // 2 - t), text, font=font, fill=fg)
    return img


def show(dark: Optional[bool] = None, master=None, pages=None, on_done=None) -> bool:
    """Opens the window. On its own (no `master`) it waits until it is closed; False if there is no display.
    Inside the running app (`master` = the overlay's Tk root) it opens beside it and calls `on_done(saved)` when closed.
    `pages` picks the pages ("welcome", "model", "privacy", "ready"); the app asks only "model" and "privacy", at the
    first real request."""
    try:
        import tkinter as tk
    except ImportError:
        return False
    if master is None:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)      # sharp text on a scaled Windows screen
        except Exception:  # noqa: BLE001 -- not Windows, or already set
            pass
    try:
        root = tk.Tk() if master is None else tk.Toplevel(master)
    except Exception:  # noqa: BLE001 -- no display
        return False
    if master is not None:
        root.attributes("-topmost", True)
    try:
        from PIL import Image, ImageTk
    except ImportError:
        root.destroy()
        return False
    from ..core.providers import PROVIDERS

    c = DARK if (system_is_dark() if dark is None else dark) else LIGHT
    s = max(1.0, root.winfo_fpixels("1i") / 96.0)

    def px(v):
        return int(v * s)

    font = FONT[0] if FONT[0] in root.tk.call("font", "families") else FONT[1]
    root.title("Welcome to Mickey")
    root.configure(bg=c["page"])
    ww, wh = px(600), min(px(540), root.winfo_screenheight() - px(90))
    root.geometry(f"{ww}x{wh}+{max(0, (root.winfo_screenwidth() - ww) // 2)}+{max(0, (root.winfo_screenheight() - wh) // 2 - px(20))}")
    root.resizable(False, False)
    keep: list = []          # Tk drops images that nothing in Python holds on to
    try:
        icon = ImageTk.PhotoImage(Image.open(ICONS / "welcome_pick.png").resize((64, 64), Image.LANCZOS))
        root.iconphoto(True, icon)
        keep_icon = [icon]   # noqa: F841
    except Exception:  # noqa: BLE001
        pass

    var_provider = tk.StringVar(value="")
    var_key = tk.StringVar(value="")
    var_voice = tk.BooleanVar(value=False)
    status: dict = {}

    body = tk.Frame(root, bg=c["page"])
    body.pack(fill="both", expand=True, padx=px(44), pady=(px(26), 0))
    foot = tk.Frame(root, bg=c["page"])
    foot.pack(fill="x", padx=px(44), pady=px(22))

    def photo(img):
        p = ImageTk.PhotoImage(img)
        keep.append(p)
        return p

    def text(parent, words, size=11, weight="normal", color=None, center=False, pady=(0, 8), wrap=512):
        w = tk.Label(parent, text=words, bg=c["page"], fg=color or c["ink"], wraplength=px(wrap),
                     justify="center" if center else "left", anchor="center" if center else "w",
                     font=(font, size, weight))
        w.pack(fill="x", pady=(px(pady[0]), px(pady[1])))
        return w

    def pill(parent, words, cmd, primary=True):
        img = (pill_image(words, "#5a96fa", "#2867e6", "#ffffff", s) if primary
               else pill_image(words, c["page"], c["page"], c["ink"], s, line=c["line"]))
        b = tk.Label(parent, image=photo(img), bg=c["page"], cursor="hand2")
        b.bind("<Button-1>", lambda _e: cmd())
        return b

    def option(parent, var, value, title, note):
        row = tk.Frame(parent, bg=c["page"], cursor="hand2")
        row.pack(fill="x", pady=px(3))
        dot = tk.Canvas(row, width=px(18), height=px(18), bg=c["page"], highlightthickness=0)
        dot.pack(side="left", padx=(0, px(10)))
        tk.Label(row, text=title, bg=c["page"], fg=c["ink"], font=(font, 11, "bold")).pack(side="left")
        tk.Label(row, text="   " + note, bg=c["page"], fg=c["sub"], font=(font, 10)).pack(side="left")

        def paint(*_):
            if not dot.winfo_exists():
                return
            dot.delete("all")
            on = var.get() == value
            dot.create_oval(px(2), px(2), px(16), px(16), outline=c["g2"] if on else c["faint"],
                            width=max(1, int(1.5 * s)))
            if on:
                dot.create_oval(px(6), px(6), px(12), px(12), fill=c["g2"], outline="")
        for w in (row, dot, *row.winfo_children()):
            w.bind("<Button-1>", lambda _e: (var.set(value), refresh_key()))
        tid = var.trace_add("write", paint)
        row.bind("<Destroy>", lambda _e: var.trace_remove("write", tid) if tid in [t[1] for t in var.trace_info()] else None)
        paint()

    def page_welcome():
        pick = Image.open(ICONS / "welcome_pick.png").resize((px(118), px(118)), Image.LANCZOS)
        tk.Label(body, image=photo(pick), bg=c["page"]).pack(pady=(px(6), px(8)))
        tk.Label(body, image=photo(title_image(c, px(46))), bg=c["page"]).pack(pady=(0, px(10)))
        text(body, "The open-source AI mouse for your computer", 13, center=True, pady=(0, 18))
        for line in ("Say what you want, and watch it happen on your own screen.",
                     "It asks before it deletes, sends, pays or submits anything.",
                     "Esc stops it, at any moment."):
            text(body, line, 11, color=c["sub"], center=True, pady=(0, 4))

    def page_model():
        text(body, "Pick a model to think with", 20, "bold", pady=(0, 4))
        text(body, "You can change this any time. Not sure? Decide later and try the demo first.", 11,
             color=c["sub"], pady=(0, 14))
        for name in PROVIDERS:
            title, note = NICE.get(name, (name, ""))
            option(body, var_provider, name, title, note)
        option(body, var_provider, "", "Decide later", "the demo needs no model and no key")
        keyrow.pack(fill="x", pady=(px(14), 0))
        refresh_key()

    def refresh_key():
        for w in keyrow.winfo_children():
            w.destroy()
        p = PROVIDERS.get(var_provider.get())
        if p and not p.local:
            tk.Label(keyrow, text=f"Your {NICE[p.name][0]} key (you can add it later)", bg=c["page"], fg=c["sub"],
                     font=(font, 10), anchor="w").pack(fill="x")
            box = tk.Frame(keyrow, bg=c["line"])
            box.pack(fill="x", pady=(px(6), 0))
            tk.Entry(box, textvariable=var_key, show="•", relief="flat", bg=c["panel"], fg=c["ink"], bd=0,
                     insertbackground=c["ink"], font=(font, 11)).pack(fill="x", ipady=px(8), padx=1, pady=1)

    def page_privacy():
        text(body, "What leaves this computer", 20, "bold", pady=(0, 12))
        for line in ("A model on your computer: nothing leaves it.",
                     "A hosted model gets your request, the window's title and the names of the controls Mickey reads, "
                     "over HTTPS. Never your screenshots, unless you switch that on.",
                     "Your voice is turned into text on this computer. The audio is never sent.",
                     "What Mickey learns stays in its own folder. `mickey forget` deletes it."):
            text(body, line, 11, pady=(0, 9))
        card = tk.Frame(body, bg=c["panel"])
        card.pack(fill="x", pady=(px(12), 0))
        tk.Checkbutton(card, text="Let me say “Mickey” while it works. This opens the microphone, so it stays off "
                       "unless you tick it.", variable=var_voice, bg=c["panel"], fg=c["ink"], selectcolor=c["page"],
                       activebackground=c["panel"], activeforeground=c["ink"], font=(font, 10), anchor="w",
                       justify="left", wraplength=px(470)).pack(fill="x", padx=px(14), pady=px(12))

    def page_ready():
        tk.Label(body, image=photo(Image.open(ICONS / "welcome_pick.png").resize((px(72), px(72)), Image.LANCZOS)),
                 bg=c["page"], anchor="w").pack(fill="x", pady=(0, px(10)))
        text(body, "You're ready", 22, "bold", pady=(0, 6))
        text(body, status.get("saved", ""), 11, color=c["sub"], pady=(0, 18))
        for keys, what in HOTKEYS:
            row = tk.Frame(body, bg=c["page"])
            row.pack(fill="x", pady=px(5))
            tk.Label(row, text=keys, bg=c["panel"], fg=c["ink"], font=(font, 10, "bold"),
                     padx=px(12), pady=px(5)).pack(side="left")
            tk.Label(row, text="   " + what, bg=c["page"], fg=c["ink"], font=(font, 11)).pack(side="left")
        text(body, "Mickey waits in the tray, by the clock.", 11, color=c["sub"], pady=(18, 0))

    keyrow = tk.Frame(body, bg=c["page"])
    named = {"welcome": page_welcome, "model": page_model, "privacy": page_privacy, "ready": page_ready}
    pages = tuple(named[p] for p in (pages or ("welcome", "model", "privacy", "ready")))

    def go(n: int):
        for w in body.winfo_children():
            if w is not keyrow:
                w.destroy()
        keyrow.pack_forget()
        for w in foot.winfo_children():
            w.destroy()
        keep.clear()
        last = n == len(pages) - 1
        if last and pages[n] is page_ready:
            try:
                status["saved"] = apply_choice(Choice(var_provider.get(), var_key.get(), var_voice.get()))
            except Exception as e:  # noqa: BLE001 -- say it plainly, never a trace
                status["saved"] = f"Couldn't save the settings ({type(e).__name__}). `mickey setup` tries again."
            var_key.set("")
        pages[n]()
        if 0 < n and not last:
            pill(foot, "Back", lambda: go(n - 1), primary=False).pack(side="left")
        first_label = "Get started" if pages[0] is page_welcome else "Continue"
        pill(foot, ("Open Mickey" if pages[n] is page_ready else "Done") if last else ("Continue" if n else first_label),
             finish if last else (lambda: go(n + 1))).pack(side="right")
        dots = tk.Canvas(foot, width=px(64), height=px(10), bg=c["page"], highlightthickness=0)
        for i in range(len(pages)):
            x = px(6 + i * 16)
            dots.create_oval(x - px(3), px(2), x + px(3), px(8), fill=c["g2"] if i == n else c["line"], outline="")
        dots.pack(side="right", padx=px(16))
        root.bind("<Return>", lambda _e: finish() if last else go(n + 1))

    def finish():
        if "saved" not in status:              # closed early, or no "ready" page: save what was chosen
            try:
                status["saved"] = apply_choice(Choice(var_provider.get(), var_key.get(), var_voice.get()))
            except Exception as e:  # noqa: BLE001
                status["saved"] = f"Couldn't save the settings ({type(e).__name__}). `mickey setup` tries again."
            var_key.set("")
        mark_done()
        root.destroy()
        if on_done is not None:
            on_done(status.get("saved"))

    root.protocol("WM_DELETE_WINDOW", finish)
    go(0)
    if master is None:
        root.mainloop()
    else:
        root.lift()
        root.focus_force()
    return True
