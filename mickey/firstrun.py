"""First run: a dry run on your real screen that clicks nothing, and a short setup that ends with one.

    mickey dry-run "save this as a pdf"     plan on the real window, show where the first action would land, act on nothing
    mickey setup                            pick a model, say plainly what leaves this computer, then a dry run or the demo

The dry run uses the real agent, unchanged, with two independent locks so it can never act:

  1. The platform is wrapped in `DryRunPlatform`. Every input method (click, type, key, scroll, drag, move, act on an
     element, focus a window, lock the mouse) is recorded instead of performed. Reading the screen still works.
  2. The agent emits a `step` event just before each action. On the first one, the dry run trips the kill switch, which
     the agent checks next, so the run stops before it reaches the platform at all. Lock 1 is there in case it doesn't.

Risky steps that would ask you first are answered "no", and reported as "would ask you first". Because nothing changes on
screen, only the plan and the first action can be shown honestly: the steps after it would depend on what the first
one does.
"""

from __future__ import annotations

import getpass
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

INPUT_METHODS = ("click", "type_text", "key", "scroll", "drag", "path", "move_to", "act_on_element", "focus_window",
                 "set_input_lock")
STOP_REASON = "Dry run: stopped before the first action. Nothing was clicked or typed."


class DryRunPlatform:
    """Reads go to the real platform; input is recorded, never sent. Anything not listed here is passed through."""

    def __init__(self, inner):
        self._inner = inner
        self.blocked: list[tuple[str, tuple, dict]] = []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _record(self, name: str, args: tuple, kw: dict):
        kw = {k: v for k, v in kw.items() if k != "guard"}
        if name == "type_text":
            args = ("<%d characters>" % len(str(args[0] if args else "")),) + tuple(args[1:])
        self.blocked.append((name, args, kw))

    def click(self, *a, **kw):
        self._record("click", a, kw)

    def type_text(self, *a, **kw):
        self._record("type_text", a, kw)

    def key(self, *a, **kw):
        self._record("key", a, kw)

    def scroll(self, *a, **kw):
        self._record("scroll", a, kw)

    def drag(self, *a, **kw):
        self._record("drag", a, kw)

    def path(self, *a, **kw):
        self._record("path", a, kw)

    def move_to(self, *a, **kw):
        self._record("move_to", a, kw)

    def act_on_element(self, *a, **kw):
        self._record("act_on_element", a, kw)
        return True

    def focus_window(self, *a, **kw):
        self._record("focus_window", a, kw)
        return True

    def set_input_lock(self, *a, **kw):
        self._record("set_input_lock", a, kw)
        return False


@dataclass
class DryRunReport:
    task: str
    window: str = ""
    plan_summary: str = ""
    plan_steps: list = field(default_factory=list)
    first_step: Optional[dict] = None        # {desc, source, target_rect, confidence}
    would_ask: list = field(default_factory=list)
    message: str = ""
    blocked_input: int = 0                   # input calls that reached the platform wrapper and were dropped
    ms: int = 0                              # from the request to the first decision (Mickey's own time)

    @property
    def ok(self) -> bool:
        return self.first_step is not None or bool(self.would_ask)

    def lines(self) -> list[str]:
        out = [f"Dry run in {self.window or 'the current window'}: “{self.task}”"]
        if self.plan_steps:
            out.append(f"Plan ({self.plan_summary})" if self.plan_summary else "Plan")
            out += [f"  {i}. {s}" for i, s in enumerate(self.plan_steps, 1)]
        if self.first_step:
            r = self.first_step.get("target_rect")
            where = f" at {_centre(r)}" if r else ""
            from .ui.theme import SOURCE_LABEL
            src = SOURCE_LABEL.get(self.first_step.get("source") or "", self.first_step.get("source") or "")
            out.append(f"First action: {self.first_step.get('desc', '')}{where}" + (f"  ({src})" if src else ""))
        for a in self.would_ask:
            out.append(f"Would ask you first: {a}")
        if not self.ok:
            out.append(self.message or "I couldn't work out a first action here.")
        out.append(f"Decided in {self.ms} ms. Nothing was clicked or typed"
                   + (f" ({self.blocked_input} input call(s) blocked)." if self.blocked_input else "."))
        return out


def _centre(rect) -> str:
    left, top, right, bottom = (int(v) for v in list(rect)[:4])
    return f"({(left + right) // 2}, {(top + bottom) // 2})"


def dry_run(agent, platform: DryRunPlatform, text: str, context: Optional[dict] = None,
            show: Optional[Callable[[str, dict], None]] = None) -> DryRunReport:
    """Runs `text` through `agent` (built on `platform`) until its first action, and reports what it would have done.
    `show` gets every event too (an overlay, to point at the target on screen)."""
    from .agent.loop import Task
    win = (context or {}).get("window")
    rep = DryRunReport(task=text, window=getattr(win, "title", "") or getattr(win, "app", "") or "")
    original = agent._ui_emit
    t0 = time.monotonic()

    def answer(v, prompt):
        threading.Timer(0.01, agent.respond, args=(v, prompt)).start()

    def emit(kind: str, d: dict) -> None:
        if show is not None:
            try:
                show(kind, d)
            except Exception:  # noqa: BLE001 -- showing is a nicety; the report is what matters
                pass
        if kind == "plan":
            rep.plan_summary = d.get("summary", "")
            rep.plan_steps = list(d.get("steps") or [])
            answer(True, d.get("prompt"))              # approving the plan acts on nothing: lock 1 and 2 still hold
        elif kind == "confirm":
            rep.would_ask.append(f"{d.get('desc', '')} ({d.get('reason', '')})".strip())
            if rep.first_step is None and not rep.ms:
                rep.ms = int((time.monotonic() - t0) * 1000)
            answer(False, d.get("prompt"))
        elif kind in ("choices", "state") and (kind == "choices" or d.get("state") == "asking"):
            rep.message = d.get("question") or d.get("text") or ""
            answer(None, d.get("prompt"))
        elif kind == "step" and rep.first_step is None:
            rep.ms = int((time.monotonic() - t0) * 1000)
            rep.first_step = {k: d.get(k) for k in ("desc", "source", "target_rect", "confidence")}
            agent.kill.trip(STOP_REASON)               # the agent checks this right after the event, before acting
        elif kind == "error":
            rep.message = d.get("text", "")

    agent._ui_emit = emit
    try:
        agent.run(Task(text=text, mode="act", context=context or {}))
    finally:
        agent._ui_emit = original
        agent.kill.reset()
    if not rep.ms:
        rep.ms = int((time.monotonic() - t0) * 1000)
    rep.blocked_input = len(platform.blocked)
    return rep


def point_on_screen(report: DryRunReport, seconds: float = 4.0) -> bool:
    """Shows the first target with the companion and the ring, for a few seconds. False if there's no display."""
    if not report.first_step or not report.first_step.get("target_rect"):
        return False
    try:
        from .core.config import load_config
        from .ui.overlay import TK_OK, Overlay
        if not TK_OK:
            return False
        o = Overlay(load_config().ui)
    except Exception:  # noqa: BLE001 -- no display, no Tk: the terminal report is enough
        return False
    o.post("guide", {"desc": "Would: " + (report.first_step.get("desc") or ""),
                     "target_rect": report.first_step["target_rect"]})
    o.root.after(int(seconds * 1000), o.root.quit)
    o.run()
    o.close()
    return True


# ===================================================================================================== mickey setup
PRIVACY = """What leaves this computer
  * With a hosted model (DeepSeek, OpenAI, OpenRouter): your request, the window's title, and the names and positions
    of the controls Mickey reads (accessibility and OCR text) go to that provider, over HTTPS, with your key.
    Screenshots are sent only if you turn on safety.send_screenshots_to_cloud. It is off.
  * With a local model (Ollama, vLLM, llama.cpp, LM Studio): nothing leaves this computer.
  * Voice is turned into text on this computer (faster-whisper). Audio is never sent anywhere.
  * What Mickey learns (button cards, recordings, reflexes) stays in its data folder. `mickey forget <app>` deletes it.
"""


def save_key(env_name: str, key: str, env_file: Path) -> Path:
    """Adds or replaces `env_name=key` in the user's .env file, readable only by them where the OS allows it."""
    env_file.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if env_file.exists():
        lines = [ln for ln in env_file.read_text(encoding="utf-8").splitlines()
                 if not ln.strip().removeprefix("export ").startswith(env_name + "=")]
    lines.append(f"{env_name}={key.strip()}")
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_file, 0o600)
    except OSError:
        pass
    os.environ[env_name] = key.strip()
    return env_file


def setup(ask: Callable[[str], str] = input, secret: Callable[[str], str] = getpass.getpass,
          out=None, run_dry: Optional[Callable[[], int]] = None, run_demo: Optional[Callable[[], int]] = None) -> int:
    """The first-run conversation. Every prompt has a safe default (Enter), and nothing is installed or sent unasked."""
    from .core.config import config_path, file_config, save_config
    from .core.llm import LLMClient, LLMError
    from .core.providers import PROVIDERS, apply_provider
    out = out or sys.stdout

    def say(s: str = "") -> None:
        print(s, file=out)

    say("Welcome to Mickey. Three short questions, then a safe try on your real screen.\n")
    names = list(PROVIDERS)
    say("1) Which model should Mickey think with?")
    say("   0. none for now: run the demo (no key, no network)")
    for i, n in enumerate(names, 1):
        p = PROVIDERS[n]
        say(f"   {i}. {n:<10} {'local ' if p.local else 'hosted'}  {p.note}")
    choice = ask("   Pick a number [0]: ").strip() or "0"
    if not choice.isdigit() or not 0 <= int(choice) <= len(names):
        say("   That isn't on the list; let's start with the demo.")
        choice = "0"
    if choice == "0":
        say("\n" + PRIVACY)
        say("Running the demo: a simulated app, a scripted teacher, no key and no network.\n")
        return run_demo() if run_demo else 0

    cfg = file_config()
    p = apply_provider(cfg, names[int(choice) - 1])
    if not p.local and not cfg.api_key():
        key = secret(f"\n2) Paste your {p.api_key_env} (input is hidden; Enter to skip): ").strip()
        if key:
            where = save_key(p.api_key_env, key, config_path().parent / ".env")
            say(f"   Saved to {where} (only your user can read it). It is never printed or logged.")
        else:
            say(f"   Skipped. Set {p.api_key_env} later in {config_path().parent / '.env'}.")
    else:
        say("\n2) No key needed." if p.local else "\n2) Found your key already.")
    client = LLMClient(cfg.llm.base_url, cfg.llm.model or "x", cfg.api_key() or "local", 6.0, 0)
    try:
        models = client.list_models()
        if p.local and not cfg.llm.model and models:
            cfg.llm.model = models[0]
        say(f"   {p.name} answered at {cfg.llm.base_url}." + (f" Using {cfg.llm.model}." if cfg.llm.model else ""))
    except LLMError as e:
        say(f"   {p.name} didn't answer yet ({e}). Saved anyway; `mickey models` checks it again later.")
    save_config(cfg)
    say("\n3) " + PRIVACY)
    if (ask("Try a dry run now? Click into any app within 5 seconds after pressing Enter. "
            "Mickey plans on the real screen and clicks nothing. [Y/n] ").strip().lower() or "y").startswith("y"):
        return run_dry() if run_dry else 0
    say("Okay. `mickey dry-run \"...\"` does it any time, and `mickey` starts the app.")
    return 0
