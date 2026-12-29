"""The `mickey` command.

    mickey                     start the app (hotkey, overlay, tray-less; the hotkey is the whole UI)
    mickey do "export INV-1003 as pdf"     run one task in the foreground window (terminal UI)
    mickey guide "where is Save As?"       point at it; never clicks
    mickey dry-run "save this as a pdf"    plan on the real screen and show the first action; clicks nothing
    mickey setup                           first run: pick a model, see what leaves this computer, try a dry run
    mickey toggle | stop | status          talk to the running app (bind `mickey toggle` to a desktop shortcut)
    mickey feedback <episode> up|down      teach from a finished run (only 👍 runs are learned from)
    mickey record <name>  / replay <name>  teach a task by doing it once, and run it again
    mickey recordings                      list what has been taught
    mickey train [app] / bench [which]     train world models; measure grounding, next-action and end-to-end
    mickey demo [-y]                       the whole loop on a simulated legacy ERP (no real input, no API key)
    mickey program-demo [--out canvas.png] a generic two-window long-horizon program on the fake desktop
    mickey mcp                             stdio MCP server, so other AI tools can use mickey's hands
    mickey mcp-resume                      let MCP clients act again after you stopped them
    mickey doctor [--setup-hotkey]         what works on this machine, and how to fix what doesn't
    mickey release                         release any stuck keys or mouse buttons
    mickey config [key=value ...]          show or change settings
    mickey memory                          what has been learned, per app
    mickey forget <app> [--keep-recordings] delete what was learned in one app (asks first)
    mickey --version                       the installed version
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
import threading
import time


def _shell_agent(platform=None, llm=None, auto_yes: bool = False, tweak=None):
    """A terminal-UI agent for one-shot commands (do/guide/replay/demo). Built by runtime.build_agent, the same
    function the app uses, so both get the same parts and safety settings."""
    from .core.config import load_config
    from .core.log import setup_logging
    from .runtime import build_agent
    from .ui.terminal import TerminalShell

    cfg = load_config()
    if tweak is not None:
        tweak(cfg)
    setup_logging(cfg.log_level)
    if platform is None:
        from .platform import get_platform
        platform = get_platform(cfg.platform)
    holder: dict = {}

    def answer(v, prompt=None):
        holder["agent"].respond(v, prompt)

    if auto_yes:
        def inp(prompt: str) -> str:
            # -y approves the plan only. A risky step ("Do it? [y/N]") still needs a human: with -y it's declined.
            if "Go?" in prompt:
                print(prompt + "y")
                return "y"
            print(prompt + "n  (-y doesn't approve risky steps)")
            return ""
        shell = TerminalShell(answer, input_fn=inp)
    else:
        shell = TerminalShell(answer)
    agent = build_agent(cfg, platform, emit=shell.post, llm=llm)
    holder["agent"] = agent
    return agent, agent.store, platform, cfg


def _close_agent(agent, store=None, platform=None) -> None:
    """Releases what a one-shot agent holds: the observer's worker threads, the store, the platform."""
    for fn in (getattr(getattr(agent, "observer", None), "close", None), getattr(store, "close", None),
               getattr(platform, "shutdown", None)):
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001 -- cleanup must not mask the result
                pass


WELCOME = """Welcome to mickey, an AI mouse for any app.

  1. Click into the app you want help with.
  2. Press the hotkey (or run `mickey do "what you want"`) and say what you want.
  3. mickey shows its plan, you approve it, and it clicks. Move the mouse or press Esc to stop at any time.
  4. Reply 👍 when a run went right; that is how it learns your apps. Risky steps always ask first.

  `mickey setup` walks you through the first run. `mickey dry-run "..."` plans on your screen and clicks nothing.
  `mickey doctor` checks what works on this machine. `mickey demo` shows the whole loop safely.
  Everything stays on this computer unless you turn on a cloud model.
"""


def _welcome(out=None) -> bool:
    """Prints the short guide once per data folder. Returns True if it was shown."""
    from .core.log import data_dir
    mark = data_dir() / ".welcomed"
    if mark.exists():
        return False
    if out is None:
        from .ui import welcome
        if welcome.needs_welcome() and welcome.show():     # the window; with no display the text below is the fallback
            try:
                mark.write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
            except OSError:
                pass
            return True
    print(WELCOME, file=out or sys.stdout)
    try:
        mark.write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
    except OSError:
        pass
    return True


def _intro_ahead() -> bool:
    """True when the app will show its first-run intro (a display, the files, not seen yet): no text welcome then."""
    try:
        from .ui import intro
        return intro.needed() and (sys.platform == "win32" or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")))
    except Exception:  # noqa: BLE001
        return False


def cmd_run(a, summon: bool = False) -> int:
    from .app import App
    if getattr(a, "shell", None) in ("terminal",) or not _intro_ahead():
        _welcome(out=sys.stdout) if getattr(a, "shell", None) == "terminal" else _welcome()
    app = App(shell=getattr(a, "shell", None))
    app._summon_on_start = summon
    return app.run()


def cmd_ask(a) -> int:
    """'Ask Mickey' (Explorer's right-click menu, a shortcut): opens the chat, starting Mickey first if needed."""
    from .app import send_control
    if send_control({"op": "toggle"}, timeout=1.0) is not None:
        return 0
    a.shell = None
    return cmd_run(a, summon=True)


def cmd_settings(a) -> int:
    """The settings page (in the running app, or on its own)."""
    from .app import send_control
    if send_control({"op": "settings"}, timeout=1.0) is not None:
        return 0
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    import tkinter as tk
    from .ui import settings
    try:
        root = tk.Tk()
    except Exception:  # noqa: BLE001 -- no display
        print("No display here. `mickey config` lists and changes every setting.")
        return 1
    root.withdraw()
    s = settings.open(root)
    s.top.bind("<Destroy>", lambda e: root.quit() if e.widget is s.top else None)
    root.mainloop()
    return 0


def cmd_tour(a) -> int:
    """Shows the first-run intro again (in the running app, or by starting it)."""
    from .app import send_control
    if send_control({"op": "tour"}, timeout=1.0) is not None:
        return 0
    from .ui import intro
    try:
        intro.marker_path().unlink()
    except OSError:
        pass
    a.shell = None
    return cmd_run(a)


def _forward(op: str, **kw) -> int:
    from .app import send_control
    r = send_control({"op": op, **kw})
    if r is None:
        print("mickey isn't running. Start it with `mickey`.")
        return 1
    if op == "status":
        print(json.dumps(r, indent=2))
    elif not r.get("ok"):
        print(r.get("error", "failed"))
        return 1
    return 0


def cmd_do(a, mode: str = "act") -> int:
    from .agent.loop import Task
    from .runtime import request_mode
    text = " ".join(a.task)
    if not text.strip():
        print('Tell me what to do, for example: mickey do "open save as"')
        return 2
    _welcome()
    agent, store, platform, cfg = _shell_agent(auto_yes=a.yes)
    try:
        if a.delay:
            print(f"Switch to the target window… starting in {a.delay}s")
            time.sleep(a.delay)
        ctx = agent.observer.snapshot_context()
        m, why = request_mode(text, ctx.get("window"), cfg, mode="guide" if mode == "guide" else None)
        if m is None:
            print(why)
            return 2
        r = agent.run(Task(text=text, mode=m, context=ctx))
        return 0 if r.get("ok") or m == "guide" else 2
    finally:
        _close_agent(agent, store, platform)


def _make_transcriber(a):
    """The speech-to-text engine: local faster-whisper by default, or `--stt openai|groq|<server address>`."""
    from .voice import ApiTranscriber, FasterWhisperTranscriber
    spec = getattr(a, "stt", None) or "local"
    if spec == "local":
        print("Loading the speech model (the first time it downloads about 75 MB, then it is instant)…")
        tr = FasterWhisperTranscriber(a.model)
        tr.warm_up()
        return tr
    tr = ApiTranscriber.from_spec(spec)
    local = tr.destination.split(":")[0] in ("localhost", "127.0.0.1", "::1", "[::1]")
    print(f"Speech-to-text through {tr.destination}: " + ("this stays on your computer." if local else
          "your voice recording is sent there. Press Ctrl+C now if you didn't mean that."))
    return tr


def _listen_loop(a) -> int:
    """Always listening: say "Mickey, <request>" and it starts. While it works: "stop", "pause", "Mickey, continue",
    "Mickey, what are you doing?", a correction ("Mickey, use the blue one") or a new request, which joins the queue
    ("Mickey, add the window to this wall"). "Stop listening" ends it."""
    from .runtime import request_mode
    from .voice import ApiTranscriber, Speaker, VoiceSession, VoiceUnavailable
    from .voice_live import Companion, WakeProfile, make_hear
    try:
        tr = _make_transcriber(a)
        speaker = Speaker() if a.speak else None
        if speaker is not None and not speaker.available:
            print("I can't find a speech voice on this computer, so I'll show replies as text only.")
            speaker = None
    except VoiceUnavailable as e:
        print(e)
        return 2
    agent, store, platform, cfg = _shell_agent(auto_yes=a.yes)
    box: dict = {}

    def event(kind: str, text: str) -> None:
        print({"heard": f"I heard: {text!r}", "stop": "Stopping.", "quit": "Okay, I'll stop listening.",
               "listening": "I'm listening.", "interject": f"Noted: {text}", "error": f"That task failed: {text}"}.get(kind, text))

    comp = Companion(agent, on_event=event)

    def run_chain(text: str) -> None:
        """Runs the task, then whatever was queued behind it."""
        from .agent.loop import Task
        ctx = agent.observer.snapshot_context()
        while text:
            m, why = request_mode(text, ctx.get("window"), cfg)
            if m is None:
                box["s"].say(why)
                r = {"ok": False}
            else:
                r = agent.run(Task(text=text, mode=m, context=ctx))
                box["s"].say("Done." if r.get("ok") else f"Stopped. {r.get('summary', '')}"[:200])
            nxt = comp.after_task(r)
            text, ctx = (nxt.text, nxt.context) if nxt else ("", {})
            if text:
                print(f"Next in the queue: {text!r}")

    fast = not isinstance(tr, ApiTranscriber)           # speculation would double the cost of a paid speech API
    profile = WakeProfile.load()
    hear = make_hear(tr, profile, lambda: session.busy, max_s=a.seconds) if fast else None
    session = comp.wire(VoiceSession, tr, on_command=run_chain, require_wake=not a.no_wake, max_s=a.seconds,
                        speaker=speaker, wake=profile, hear=hear)
    box["s"] = session
    if hear is not None and hear.gate is not None:
        print("Your voice template is on: while idle, sounds that clearly aren't your \"Mickey\" are not sent to the speech model.")
    wake = "" if a.no_wake else 'Say "Mickey, ..." and then what you want. '
    print(f'Listening. {wake}While I work: "stop", "pause", "Mickey, continue", "Mickey, what are you doing?", a correction '
          '("Mickey, use the blue one") or a new request, which waits its turn ("Mickey, add the window to this wall"). '
          '"Stop listening" ends it. (Ctrl+C also ends it.)')
    try:
        stats = session.run()
    except VoiceUnavailable as e:
        print(e)
        return 2
    except KeyboardInterrupt:
        session.quit()
        stats = dict(session.stats)
    finally:
        _close_agent(agent, store, platform)
    g = hear.gate if hear is not None else None
    if g is not None:
        print(f"Voice template: {g.stats['dropped']} recording(s) skipped without transcribing, {g.stats['transcribed']} transcribed.")
    print(f"Session over: {stats['commands']} request(s), {stats['queued']} queued, {stats['stops']} stop(s), "
          f"{stats['interjections']} correction(s); ignored {stats['noise']} noise, {stats['no_wake']} without the wake word.")
    return 0


def cmd_wake(a) -> int:
    """Teach Mickey how you say its name (three sentences), or show what it has learned."""
    from .voice import FasterWhisperTranscriber, VoiceUnavailable, record_until_silence
    from .voice_live import WakeProfile, train_wake
    if a.action == "show":
        p = WakeProfile.load()
        print(f"Wake word: Mickey (and Mickie, Micky, Mikey, Mikki). Learned from you: {', '.join(p.aliases) or 'nothing yet'}. "
              f"Voice template: {'saved' if p.template else 'none'}. File: {p.path or WakeProfile.default_path()}")
        return 0
    if a.action == "reset":
        f = WakeProfile.default_path()
        if f.exists():
            f.unlink()
        print("Forgot how you say it. The default wake word still works.")
        return 0
    try:
        tr = FasterWhisperTranscriber(a.model)
        tr.warm_up()
        print("I'll ask for three short sentences that start with Mickey. Say them the way you really will: from where you sit, at your normal speed.")
        train_wake(tr, lambda: record_until_silence(max_s=8.0), n=3)
    except VoiceUnavailable as e:
        print(e)
        return 2
    return 0


def voice_example() -> str:
    """A spoken request using an app that actually exists on this OS (Notepad is Windows-only)."""
    if sys.platform == "win32":
        return "open Notepad"
    if sys.platform == "darwin":
        return "open TextEdit"
    return "open the text editor"


def cmd_listen(a) -> int:
    """Experimental: speak a request. It is transcribed locally, shown to you, and only runs after you confirm."""
    from .voice import FasterWhisperTranscriber, VoiceUnavailable, is_noise, listen_once, spoken_to_text
    if getattr(a, "loop", False):
        return _listen_loop(a)
    try:
        tr = _make_transcriber(a)
        print(f"Listening… say what you want done (for example: \"Hey Mickey, {voice_example()}\"). "
              f"I stop when you stop talking (up to {a.seconds:g} s).")
        text = listen_once(tr, seconds=a.seconds)
    except VoiceUnavailable as e:
        print(e)
        return 2
    if not text or is_noise(text):
        print("I didn't catch anything. Try again a bit closer to the microphone.")
        return 2
    text = spoken_to_text(text)
    print(f"I heard: {text!r}")
    if not a.yes:
        if input("Run this? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Okay, not running it.")
            return 0
    a.task, a.delay = text.split(), a.delay
    return cmd_do(a)


def cmd_dry_run(a) -> int:
    """Plans on the real screen and shows where the first action would land. Nothing is clicked or typed."""
    from .firstrun import DryRunPlatform, dry_run, point_on_screen
    from .platform import get_platform
    from .core.config import load_config
    text = " ".join(a.task)
    plat = DryRunPlatform(get_platform(load_config().platform))
    agent, store, _, _ = _shell_agent(platform=plat)
    try:
        if a.delay:
            print(f"Click into the app you want… planning in {a.delay:g}s (nothing will be clicked)")
            time.sleep(a.delay)
        rep = dry_run(agent, plat, text, agent.observer.snapshot_context())
    finally:
        _close_agent(agent, store, plat)
    print("\n".join(rep.lines()))
    if rep.ok and not a.no_show:
        point_on_screen(rep)
    return 0 if rep.ok else 2


def cmd_voice_check(a) -> int:
    """A short microphone check to paste into an issue. Audio stays in memory and is never sent anywhere."""
    from .voice import VoiceUnavailable
    from .voicecheck import run
    try:
        rep = run(a.seconds)
    except VoiceUnavailable as e:
        print(e)
        return 2
    return 0 if rep.usable else 2


def cmd_update(a) -> int:
    """Says whether a newer release exists, with links. It never downloads or installs anything."""
    from . import __version__
    from .update import check
    newer, msg = check(__version__)
    print(msg)
    return 0


def cmd_languages(a) -> int:
    from .languages import describe
    print("\n".join(describe()))
    return 0


def cmd_shortcuts(a) -> int:
    """Built-in muscle memory: the everyday shortcuts Mickey uses at once, with no model and no screen read."""
    from .agent.shortcuts import os_name, table
    rows = table(a.os or os_name())
    print("Say any of these on its own (\"copy\", \"show the desktop\") and Mickey presses the shortcut at once.")
    print("Longer requests, and anything that closes, deletes or locks, still show a plan and ask.\n")
    w = max(len(r[0]) for r in rows)
    k = max(len(r[1]) for r in rows)
    for where, keys, what in rows:
        print(f"  {where:<{w}}  {keys:<{k}}  {what}")
    return 0


def cmd_welcome(a) -> int:
    from .ui import welcome
    if not welcome.show():
        print("No display to draw the window on. `mickey setup` does the same in the terminal.")
        return 1
    return 0


def cmd_setup(a) -> int:
    from .firstrun import setup

    def dry() -> int:
        text = input("What should Mickey plan? (for example: open the File menu) ").strip() or "open the File menu"
        a.task, a.delay, a.no_show = text.split(), 5.0, False
        return cmd_dry_run(a)

    def demo() -> int:
        a.yes, a.slow = True, False
        return cmd_demo(a)
    return setup(run_dry=dry, run_demo=demo)


def cmd_feedback(a) -> int:
    from .app import send_control
    ok = a.verdict.lower() in ("up", "yes", "good", "1", "true", "👍")
    r = send_control({"op": "feedback", "ok": ok, "episode": a.episode})
    if r is not None:                       # the running app took it (it also retrains from it)
        if not r.get("ok"):
            print(r.get("error", "failed"))
            return 1
        print("Thanks. I'll learn from that run." if ok else "Noted. I won't learn from that run.")
        return 0
    from .memory.store import Store
    s = Store()
    try:
        s.mark(a.episode, ok)
    finally:
        s.close()
    print("Thanks. I'll learn from that run." if ok else "Noted. I won't learn from that run.")
    return 0


def cmd_record(a) -> int:
    from .core.config import load_config
    from .memory.replay import Recorder
    from .memory.store import Store
    from .perception.observer import Observer
    from .platform import get_platform
    cfg = load_config()
    p = get_platform(cfg.platform)
    store = Store()
    obs = Observer(p, cfg.perception)
    rec = Recorder(p, obs, store, on_step=lambda d: print(f"  ● {d}"))
    try:
        print(f"Switch to the app. Recording “{a.name}” starts in {a.delay}s…")
        time.sleep(a.delay)
        monitored = rec.start(a.name, a.task or a.name)
        if not monitored:
            print("This desktop doesn't let me watch your clicks. Use `mickey` and say each step "
                  "(\"click Save\") while recording, or run `mickey doctor`.")
            rec.stop(keep=False)
            return 1
        print("Recording. Do the task, then press Enter here to finish.")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
        ep = rec.stop(keep=True)
        print(f"Learned “{a.name}” ({rec.step} steps, episode {ep}). Run it with: mickey replay {a.name}")
        return 0
    finally:
        if getattr(rec, "active", False):
            try:
                rec.stop(keep=False)
            except Exception:  # noqa: BLE001
                pass
        for fn in (obs.close, store.close, p.shutdown):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass


def cmd_replay(a) -> int:
    from .agent.loop import Task
    from .runtime import find_recording, request_mode
    agent, store, platform, cfg = _shell_agent(auto_yes=a.yes)
    try:
        if a.delay:
            print(f"Switch to the target window… starting in {a.delay}s")
            time.sleep(a.delay)
        ctx = agent.observer.snapshot_context()
        win = ctx.get("window")
        found = find_recording(store, a.name, win.key() if win is not None else None)
        if found is None:
            print(f"No recording called “{a.name}”. See `mickey recordings`.")
            return 1
        ep, task = found
        m, why = request_mode(task, win, cfg, mode="act")     # a replay acts, unless the app is guide-only / blocked
        if m is None:
            print(why)
            return 2
        r = agent.run(Task(text=task, mode=m, replay_episode=ep if m == "act" else None, context=ctx))
        return 0 if r.get("ok") else 2
    finally:
        _close_agent(agent, store, platform)


def cmd_recordings(a) -> int:
    from .memory.store import Store
    s = Store()
    rows = [e for e in s.episodes() if e.get("source") == "demo" or e.get("name")]
    if not rows:
        print("Nothing taught yet. Try `mickey record <name>` or say “record <name>” in the bar.")
    for e in rows:
        n = len(s.episode(e["id"]))
        print(f"  {e.get('name') or '-':<24} {n:>2} steps  {e['app']:<28} {e['task'][:50]}")
    s.close()
    return 0


def cmd_map(a) -> int:
    """What mickey has learned about each app: its screens, the reliable clicks between them, and the skills."""
    from .memory.appmap import AppMap
    from .memory.store import Store
    s = Store()
    apps = [a.app] if a.app else [x for x, _ in s.apps()]
    if not apps:
        print("Nothing learned yet. Run some tasks and confirm the ones that went right.")
    for app in apps:
        m = AppMap.build(app, s.history(app), s.episodes(app))
        st = m.stats()
        print(f"{app}: {st['screens']} screens, {st['reliable']}/{st['edges']} reliable clicks, {st['skills']} skills")
        for k in m.skills()[: a.top]:
            print("   " + k.line())
    s.close()
    return 0


def cmd_reflex(a) -> int:
    """Muscle memory (experimental): the controls mickey has used so often, in the same place and look, that they are
    becoming reflexes. Listing is always safe; reflexes are only *used* with MICKEY_REFLEX=1."""
    from .memory.reflex import ReflexBook
    from .memory.store import Store
    s = Store()
    book = ReflexBook(s)
    try:
        if a.action == "forget":
            if not a.app:
                print("usage: mickey reflex forget <app>")
                return 2
            print(f"forgot {book.forget(a.app)} reflexes for {a.app}")
            return 0
        apps = [a.app] if a.app else book.apps()
        if not apps:
            print("No reflexes yet. They are learned as mickey clicks the same plain controls again and again.")
            return 0
        for app in apps:
            rs = book.reflexes(app)
            hot = sum(1 for r in rs if r.hot)
            print(f"{app}: {len(rs)} controls seen, {hot} hot")
            for r in rs[: a.top]:
                mark = "READY" if r.fireable else ("HOT  " if r.hot else "     ")
                print(f"   {mark}{r.role} '{r.label}'  {r.where()}  seen {r.n:.1f}x  worked {r.success:.0%}"
                      + (f"  (moved/changed {r.looks - 1}x)" if r.looks > 1 else ""))
        print("Experimental. READY = detailed and reliable enough to fire. Reflexes are only used when MICKEY_REFLEX=1 is set,")
        print("and only for one-step clicks like \"click Save\". Otherwise they are just recorded.")
        return 0
    finally:
        s.close()


def _read_json(path):
    """The parsed JSON in `path`, or None after printing what is wrong in plain words (not a traceback)."""
    import json
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data is None:
            print(f"{path} is empty (just null), so there is nothing to read.")
        return data
    except FileNotFoundError:
        print(f"I can't find {path}.")
    except (OSError, UnicodeDecodeError) as e:
        print(f"I can't read {path}: {type(e).__name__}.")
    except (ValueError, RecursionError):
        print(f"{path} isn't a valid JSON file.")
    return None


def cmd_cards(a) -> int:
    """Button cards: list, export to a file, or import from one. Nothing is uploaded; files are the only transport."""
    import json
    from .memory.cards import CardBook
    from .memory.store import Store
    s = Store()
    book = CardBook(s)
    try:
        if a.action == "export":
            if not a.app or not a.file:
                print("usage: mickey cards export <app> <file>")
                return 2
            if _exists(a.file):
                return 2
            data = book.export(a.app)
            Path(a.file).write_text(json.dumps(data, indent=1), encoding="utf-8")
            print(f"exported {len(data['cards'])} cards for {a.app} to {a.file} (secrets removed, nothing uploaded)")
            return 0
        if a.action == "pack":
            from .memory.pack import make_pack, verify_pack
            if not a.app or not a.file:
                print("usage: mickey cards pack <app|all> <file>    (a shareable memory pack; review it before you share it)")
                return 2
            if _exists(a.file):
                return 2
            apps = [x for x, _ in s.apps()] if a.app == "all" else [a.app]
            data = make_pack(book, apps)
            if not data["apps"]:
                print("Nothing to share yet: no app has controls Mickey has seen enough times, without personal text.")
                return 2
            Path(a.file).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            n = sum(len(e["cards"]) for e in data["apps"].values())
            print(f"wrote {n} cards for {len(data['apps'])} app(s) to {a.file}. Nothing was uploaded.")
            print("Open the file and read it before you share it. It has control names and what they did: no typing, "
                  "no window content, no file names, numbers masked. It is public-domain data (CC0).")
            for p in verify_pack(data):
                print("  note:", p)
            return 0
        if a.action == "verify":
            from .memory.pack import verify_pack
            path = a.file or a.app
            if not path:
                print("usage: mickey cards verify <file>")
                return 2
            data = _read_json(path)
            if data is None:
                return 2
            problems = verify_pack(data)
            for p in problems:
                print("  -", p)
            print("OK: this pack is safe to share and to install." if not problems else f"{len(problems)} problem(s): not safe to share.")
            return 0 if not problems else 2
        if a.action == "import":
            path = a.file or a.app
            if not path:
                print("usage: mickey cards import <file>")
                return 2
            data = _read_json(path)
            if data is None:
                return 2
            if isinstance(data, dict) and "mickey_memory_pack" not in data and (
                    not isinstance(data.get("app"), str) or len(data["app"]) > 120 or not isinstance(data.get("cards"), list)):
                print("That file isn't a Mickey card export (it needs an app name and a list of cards).")
                return 2
            if isinstance(data, dict) and "mickey_memory_pack" in data:
                from .memory.pack import install_pack
                try:
                    added = install_pack(book, data)
                except ValueError as e:
                    print(e)
                    return 2
                s.flush()
                print(f"installed {sum(added.values())} cards for {', '.join(added) or 'no apps'}. They inform the planner "
                      "but are only trusted once they work on this machine.")
                return 0
            n = book.import_(data)
            s.flush()
            print(f"imported {n} cards. They inform the planner but are only trusted once they work on this machine.")
            return 0
        apps = [a.app] if a.app else [x for x, _ in s.apps()]
        for app in apps:
            st = book.stats(app)
            print(f"{app}: {st['cards']} cards, {st['trusted']} trusted, {st['risky']} risky controls")
        return 0
    finally:
        s.close()


def _ago(ts: float, now: float | None = None) -> str:
    if not ts:
        return "never"
    d = max(0.0, (now or time.time()) - ts)
    for unit, n in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if d >= n:
            k = int(d // n)
            return f"{k} {unit}{'s' if k != 1 else ''} ago"
    return "just now"


def cmd_memory(a) -> int:
    """What has been learned, per app, in plain words."""
    from .core.log import data_dir
    from .memory.cards import CardBook
    from .memory.store import Store
    s = Store()
    try:
        rows = s.summary()
        if not rows:
            print("Nothing learned yet. Run a task and reply 👍 when it went right, or teach one with `mickey record`.")
            return 0
        book = CardBook(s)
        for r in rows:
            st = book.stats(r["app"])
            print(f"{r['app']}")
            print(f"   {r['runs']} runs ({r['confirmed']} confirmed, {r['recordings']} taught) · {r['steps']} steps · "
                  f"{st['cards']} button cards ({st['trusted']} trusted) · last used {_ago(r['last'])}")
        print(f"\nStored in {data_dir()}. `mickey forget <app>` deletes one app's memory.")
        return 0
    finally:
        s.close()


def cmd_forget(a) -> int:
    """Deletes one app's runs, steps, button cards and decision head. Asks first unless -y. When the app is running,
    it does the deleting itself (so it also drops what it holds in memory and can't write it back)."""
    from .app import send_control
    from .decide.head import forget_head
    from .memory.store import Store
    running = send_control({"op": "status"}, timeout=0.3) is not None      # checked before anything is deleted
    s = Store()
    try:
        known = {r["app"]: r for r in s.summary()}
        if a.app not in known:
            print(f"Nothing is stored for {a.app!r}." + (f" Known apps: {', '.join(sorted(known))}." if known else ""))
            return 1
        r = known[a.app]
        keep = " (taught recordings are kept)" if a.keep_recordings else ""
        if not a.yes:
            ans = input(f"Forget {r['runs']} runs and {r['steps']} steps in {a.app}{keep}? This can't be undone. [y/N] ")
            if ans.strip().lower() not in ("y", "yes"):
                print("Kept everything.")
                return 1
    finally:
        s.close()
    if running:
        rep = send_control({"op": "forget", "app": a.app, "keep_recordings": bool(a.keep_recordings)}, timeout=10)
        if rep is None:
            print("mickey is running but didn't answer. Nothing was deleted; stop it or try again.")
            return 1
        if not rep.get("ok"):
            print(rep.get("error", "failed") + " Nothing was deleted.")
            return 1
        n, head = rep.get("forgot") or {}, rep.get("head")
    else:
        s = Store()
        try:
            n = s.forget(a.app, keep_named=a.keep_recordings)
        finally:
            s.close()
        head = forget_head(a.app)
        from .decide.calibrate import forget_app as forget_cal
        from .world.planner import forget_app_files
        forget_cal(a.app)
        forget_app_files(a.app)
    print(f"Forgot {n.get('episodes', 0)} runs, {n.get('steps', 0)} steps and {n.get('cards', 0)} button cards in "
          f"{a.app}" + (", and its trained decision head" if head else "") + ".")
    return 0


def cmd_train(a) -> int:
    from .core.config import load_config
    from .memory.store import Store
    from .world.planner import train_app
    cfg = load_config()
    s = Store()
    apps = [a.app] if a.app else [x for x, _ in s.apps()]
    if not apps:
        print("No confirmed runs yet. Use mickey, give 👍 to runs that went right, then train.")
    for app in apps:
        m = train_app(s, app, epochs=a.epochs or cfg.world.train_epochs, latent=cfg.world.latent_dim,
                      hidden=cfg.world.hidden)
        if m is None:
            print(f"  {app}: not enough confirmed steps yet (need 8+)")
        else:
            r = m.report
            print(f"  {app}: trained on {r.n} steps · val loss {r.val_loss} (no-change baseline "
                  f"{r.identity_val_loss}). Run `mickey bench nextaction` to decide whether to trust it.")
        if cfg.decide.enabled:
            from .decide.head import train_and_calibrate
            out = train_and_calibrate(s, app, cfg.decide.threshold)
            if out is None:
                print(f"  {app}: quick decisions: not enough confirmed steps yet (need 6+)")
            else:
                c, st, _h = out
                state = "acts on its own" if c.trusted else "watching only (shadow mode)"
                print(f"  {app}: quick decisions: held-out accuracy {st['accuracy']} · precision above "
                      f"{c.threshold:.2f}: {c.precision} on {c.coverage:.0%} of steps · {st['median_ms']} ms → {state}")
    s.close()
    return 0


def _bench_record(a) -> int:
    if not a.task:
        print("Give the task to time: mickey bench record --task \"open save as\" --app notepad")
        return 2
    print("This drives your REAL mouse and keyboard in the front window, about "
          f"{2 * a.runs + a.learn} times. Put the app in its starting state and don't touch the mouse until it finishes.")
    if not a.yes and input("Go? [y/N] ").strip().lower() != "y":
        print("Cancelled. Nothing was done.")
        return 1
    from .bench import record as rec
    agent, store, p, _cfg = _shell_agent(auto_yes=True)
    try:
        from .agent.loop import Task
        reset = (lambda: agent.run(Task(a.reset, auto_approve=True))) if a.reset else None
        entries = rec.record(agent, a.task, a.app or "unknown", a.runs, a.learn, reset)
    finally:
        _close_agent(agent, store, p)
    out = a.out or f"mickey-timings-{a.app or 'app'}.json"
    rec.save(entries, out)
    for e in entries:
        ms = e["ms"] or [0]
        print(f"{e['path']:<8} median {sorted(ms)[len(ms) // 2]:g} ms  ({e['ok_runs']}/{e['runs']} worked, "
              f"{e['screen_reads_median']} screen reads)")
    print(f"Saved {out}. Copy it into mickey/bench/real/ to list it in `mickey bench speedups`.")
    return 0


def _exists(path) -> bool:
    """True (after saying so) when `path` is already there: files mickey writes never replace an existing file."""
    if path and Path(path).exists():
        print(f"{path} already exists, so I won't overwrite it. Pick another name, or delete it first.")
        return True
    return False


def cmd_bench(a) -> int:
    os.environ.setdefault("MICKEY_PLATFORM", "fake")
    if a.which == "record":
        if _exists(a.out or f"mickey-timings-{a.app or 'app'}.json"):
            return 2
    elif _exists(a.out):
        return 2
    if a.which == "latency":
        from .bench import latency
        r = latency.run(max(1, a.reps))
        print(latency.format_report(r))
        if a.out:
            import json as _json
            Path(a.out).write_text(_json.dumps(r, indent=2), encoding="utf-8")
        return 0 if r["budget"]["ok"] else 1
    if a.which == "record":
        return _bench_record(a)
    if a.which == "speedups":
        from .bench import speedups
        r = speedups.run(max(1, a.reps))
        print(speedups.format_report(r))
        if a.out:
            import json as _json
            Path(a.out).write_text(_json.dumps(r, indent=2), encoding="utf-8")
        return 0 if all(c["careful"]["ok"] and c["fast"]["ok"] for c in r["cases"]) else 1
    from .bench.run import main as bench_main
    r = bench_main(a.which, a.reps, a.out)
    if "grounding" in r:
        for k in ("grounding", "grounding_noisy"):
            g = r[k]
            print(f"{k:<16} top1 {g['top1']:.2f} · answered locally {g['local_rate']:.0%} · "
                  f"local precision {g['local_precision']} · OCR noise {g['ocr_noise']}")
    if "teach" in r:
        ok = sum(1 for x in r["teach"] if x["ok"])
        print(f"teaching runs    {ok}/{len(r['teach'])} succeeded (scripted teacher)")
    for app, v in (r.get("nextaction") or {}).items():
        print(f"next-action      {app}: memory acc {v['memory']['accuracy']:.2f} ({v['memory']['median_ms']} ms) · "
              f"world acc {v['world']['accuracy']:.2f} prec {v['world']['precision']} ({v['world']['median_ms']} ms)"
              f" · world trusted: {v['world_trusted']}")
        d = v.get("decide")
        if d:
            print(f"quick decision   {app}: acc {d['accuracy']} · prec {d['precision']} · answers {d['coverage']} "
                  f"({d['median_ms']} ms) · above 0.85: prec {d['precision_at_thr']} on {d['coverage_at_thr']:.0%} "
                  f"· ECE {d['ece_raw']}→{d['ece']} · trusted: {d['trusted']}")
    if "e2e_no_llm" in r:
        print(f"end-to-end       {r['e2e_no_llm']['success_rate']:.0%} of tasks completed with no LLM calls")
    if "e2e_decide" in r:
        e = r["e2e_decide"]
        n = sum(s == "decide" for x in e["runs"] for s in x["sources"])
        print(f"quick decisions  {e['success_rate']:.0%} of tasks completed with clicks from the decision layer only "
              f"({n} steps; trusted for {', '.join(k for k, v in e['trusted'].items() if v) or 'no app'})")
    if a.out:
        print(f"full report: {a.out}")
    return 0


def cmd_program_demo(a) -> int:
    """A read-only reference window plus a fake drawing app; a checked generic program draws an outline.
    No input reaches the real desktop. The sample image is synthetic, not a photograph."""
    from .bench.program_demo import run
    from pathlib import Path
    if _exists(a.out):
        return 2
    r = run(Path(a.out) if a.out else None, a.style)
    print(f"Generic two-window program: {'OK' if r['ok'] else 'failed'} · {r['strokes']} strokes, "
          f"{r['points']} pointer points · {r['ms'] / 1000:.1f} s · {r['result']}")
    print(f"Canvas: {r['output']}")
    return 0 if r["ok"] else 1


def _offline(cfg) -> None:
    """The demo must behave the same for everyone and never send anything anywhere, whatever the user's own settings."""
    cfg.llm.vision_model = ""
    cfg.llm.fast_model = ""
    cfg.safety.send_screenshots_to_cloud = False
    cfg.decide.model = ""
    cfg.decide.base_url = ""


def cmd_demo(a) -> int:
    """The full loop on the simulated legacy ERP: teach once with a scripted teacher, then repeat a *different*
    invoice with no AI at all, from memory. Shows what mickey does without touching the real desktop."""
    from .agent.loop import Task
    from .bench.scenarios import scenarios
    from .core.scripted_llm import ScriptedLLM
    from .platform.fake import FakePlatform
    os.environ.setdefault("MICKEY_HOME", os.path.join(os.path.expanduser("~"), ".cache", "mickey-demo"))
    sc = {s.name: s for s in scenarios()}
    print("\n1) A legacy ERP with no accessibility (the kind of app no model was trained on).")
    print("   I read it with OCR plus a pixel detector, and a scripted teacher shows me one invoice export.\n")
    p = FakePlatform()
    p.focus_app, p.state["acmeerp.exe"] = "acmeerp.exe", "main"
    teacher = ScriptedLLM(sc["export_INV-1001"].rules)
    agent, store, _, _ = _shell_agent(platform=p, llm=teacher, auto_yes=True, tweak=_offline)
    agent.motion_ms = lambda d: 0
    r = agent.run(Task("export invoice INV-1001 as pdf"))
    store.mark(r["episode"], bool(r.get("ok")))
    print(f"\n   👍 recorded for episode {r['episode']}  (teacher LLM calls: {teacher.calls})")
    print("\n2) Now a different invoice, with the LLM switched off. Watch where each step comes from.\n")
    p2 = FakePlatform()
    p2.focus_app, p2.state["acmeerp.exe"] = "acmeerp.exe", "main"
    from .core.llm import LLMClient
    agent2, store2, _, _ = _shell_agent(platform=p2, llm=LLMClient("", "", ""), auto_yes=True, tweak=_offline)
    agent2.motion_ms = lambda d: 0
    r2 = agent2.run(Task("export invoice INV-1003 as pdf", auto_approve=True))
    print(f"\n   Final screen: {p2.state['acmeerp.exe']}  →  {'success' if p2.state['acmeerp.exe'] == 'exported' else 'not done'}"
          f"  ·  {r2.get('ms', 0)} ms total, 0 LLM calls")
    print("\n3) Safety: asking it to delete is gated, even with a plan approved.\n")
    p3 = FakePlatform()
    p3.focus_app, p3.state["acmeerp.exe"] = "acmeerp.exe", "invoice_1001"
    rogue = ScriptedLLM([(r"delete", r"Invoice", {"type": "click", "name": r"Delete", "reason": "Delete the invoice"})])
    agent3, store3, _, _ = _shell_agent(platform=p3, llm=rogue, tweak=_offline)
    agent3.motion_ms = lambda d: 0
    show = agent3._ui_emit

    def scripted_user(kind, d):
        if kind == "plan":
            print(f"   plan: {d['steps']}  → you approve it")
            threading.Timer(0.05, agent3.respond, args=(True, d.get("prompt"))).start()
        elif kind == "confirm":
            print(f"   ⚠ asks first: {d['desc']} — {d['reason']}")
            print("     → you say no")
            threading.Timer(0.05, agent3.respond, args=(False, d.get("prompt"))).start()
        else:
            show(kind, d)
    agent3._ui_emit = scripted_user
    agent3.run(Task("delete invoice INV-1001"))
    print(f"   Invoice screen after: {p3.state['acmeerp.exe']} (nothing deleted)\n")
    for s in (store, store2, store3):
        s.close()
    return 0


def cmd_mcp(a) -> int:
    from .mcp.server import main as mcp_main
    return mcp_main()


def cmd_mcp_resume(a) -> int:
    """After you stopped an MCP client (moved the mouse, pressed Esc), lets it act again. Local only."""
    from .mcp.server import request_resume
    request_resume()
    print("MCP clients may act again. Moving the mouse or pressing Esc stops them, as before.")
    return 0


def cmd_doctor(a) -> int:
    from .core.config import config_path, load_config
    from .core.log import data_dir
    cfg = load_config()
    print(f"mickey · Python {sys.version.split()[0]} · {sys.platform}")
    print(f"config  {config_path()}")
    print(f"data    {data_dir()}")

    def line(ok, what, fix=""):
        print(f"  {'✓' if ok else '·'} {what}" + (f"\n      → {fix}" if fix and not ok else ""))

    try:
        import numpy  # noqa: F401
        line(True, "numpy")
    except ImportError:
        line(False, "numpy", "Run `pip install numpy` to add it, then run `mickey doctor` again to check.")
    try:
        import PIL  # noqa: F401
        line(True, "Pillow")
    except ImportError:
        line(False, "Pillow", "Run `pip install pillow` to add it, then run `mickey doctor` again to check.")
    try:
        import tkinter  # noqa: F401
        line(True, "overlay UI (tkinter)")
    except ImportError:
        line(False, "overlay UI (tkinter)",
             "The terminal UI still works without it — to get the overlay, install your distro's python3-tk package, "
             "then run `mickey doctor` again.")
    from .perception.ocr import make_ocr
    ocr = make_ocr(cfg.perception.ocr)
    line(ocr is not None, f"OCR engine ({type(ocr).__name__ if ocr else 'none'})",
         "Run `pip install rapidocr-onnxruntime` (or install tesseract) so mickey can read text in older apps "
         "without accessibility support.")
    env_var = "MICKEY_LLM_API_KEY" if os.environ.get("MICKEY_LLM_API_KEY") else cfg.llm.api_key_env
    local = any(h in cfg.llm.base_url for h in ("localhost", "127.0.0.1", "0.0.0.0"))
    if local and not env_var:
        line(True, f"LLM key (not needed for {cfg.llm.base_url})")
    else:
        env_var = env_var or "MICKEY_LLM_API_KEY"
        line(bool(cfg.api_key()), f"LLM key ({env_var})",
             f"Set {env_var} in your environment or in {config_path().parent / '.env'} — or skip the key "
             f"and teach tasks with `mickey record` instead.")
    try:
        from .platform import get_platform
        p = get_platform(cfg.platform)
        c = p.capabilities()
        print(f"platform  {p.name}")
        line(c.a11y, "accessibility (Tier 1)",
             "Turn on your desktop's accessibility support, then run `mickey doctor` again to check.")
        line(c.screenshot, "screenshots",
             "Check your desktop's screenshot permission for mickey and allow it, then run `mickey doctor` again to check.")
        line(c.input, "mouse and keyboard control",
             "Mickey can only press named buttons and fill fields for now — on Wayland, allow uinput (see README) "
             "for full mouse and keyboard control." if getattr(c, "a11y_actions", False) else
             "Mickey can't control the mouse or keyboard on this machine yet — check the setup guide for your "
             "system, then run `mickey doctor` again.")
        line(c.cursor_shape, "cursor shape (Tier 0)",
             "This only affects how mickey reads the mouse pointer shape, so you can safely ignore it for now.")
        line(c.input_monitor, "physical input monitor (instant kill switch, recording)",
             "On Linux, add yourself to the 'input' group with `sudo usermod -aG input $USER`, then log in again "
             "and run `mickey doctor` to check.")
        line(c.global_hotkey, "global hotkey",
             "Bind a desktop shortcut to `mickey toggle`, or run `mickey doctor --setup-hotkey` and follow the prompt.")
        for n in c.notes:
            print(f"      {n}")
        if a.setup_hotkey and sys.platform.startswith("linux") and not c.global_hotkey:
            _setup_gnome_hotkey()
        p.shutdown()
        ready = c.input or getattr(c, "a11y_actions", False)
        print("\n" + ("Ready: try `mickey demo`, then `mickey do \"...\"` in a real app." if ready else
                      "Not ready to act yet: fix the items marked · above. `mickey demo` still works without them."))
    except Exception as e:  # noqa: BLE001
        line(False, f"platform: {e}",
             "Something went wrong while checking this machine — run with `MICKEY_DEBUG=1` for the full details.")
    return 0


def _setup_gnome_hotkey() -> None:
    if not shutil.which("gsettings"):
        print("      gsettings not found; add a shortcut for `mickey toggle` in your desktop settings.")
        return
    from .platform.linux import gnome_keybinding_commands
    exe = f"{sys.executable} -m mickey toggle"
    cmds = gnome_keybinding_commands(exe)
    print("      This will add a GNOME shortcut Ctrl+Shift+Space → mickey toggle:")
    for c in cmds:
        print("        " + " ".join(c))
    if input("      Apply? [y/N] ").strip().lower() != "y":
        return
    key = "org.gnome.settings-daemon.plugins.media-keys"
    path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/mickey/"
    cur = subprocess.run(["gsettings", "get", key, "custom-keybindings"], capture_output=True, text=True).stdout.strip()
    items = [x.strip(" '") for x in cur.strip("@as []").split(",") if x.strip(" '")]
    if path not in items:
        items.append(path)
    subprocess.run(["gsettings", "set", key, "custom-keybindings", str(items)], check=False)
    for c in cmds:
        subprocess.run(c, check=False)
    print("      Done. Start `mickey` and press Ctrl+Shift+Space.")


def cmd_release(a) -> int:
    from .app import send_control
    r = send_control({"op": "release"})
    if r is not None and r.get("ok"):
        return 0
    from .platform import get_platform
    p = get_platform()
    fn = getattr(p, "release_all", None)
    if callable(fn):
        fn()
    p.shutdown()
    return 0


def cmd_config(a) -> int:
    from .core.config import file_config, load_config, save_config, set_value
    if not a.set:
        print(json.dumps(load_config().to_dict(), indent=2))
        return 0
    cfg = file_config()          # the file plus defaults; environment overrides are never written back
    for kv in a.set:
        if "=" not in kv:
            print(f"expected key=value, got {kv!r}")
            return 1
        k, v = kv.split("=", 1)
        try:
            set_value(cfg, k.strip(), v)
        except KeyError:
            print(f"unknown setting {k.strip()!r}. `mickey config` lists them (use section.name, e.g. ui.hotkey).")
            return 1
        except ValueError as e:
            print(f"bad value: {e}")
            return 1
    path = save_config(cfg)
    print(f"saved {path}")
    return 0


def cmd_voice(a) -> int:
    """Turns "the microphone opens while Mickey works" on or off (saved, and applied at once if Mickey is running)."""
    from .app import send_control
    from .core.config import file_config, save_config
    cfg = file_config()
    if a.action == "status":
        on = cfg.voice.listen_while_working
        print(f"Voice while working: {'ON' if on else 'off'}. Speech-to-text: {cfg.voice.stt}"
              + (" (stays on this computer)" if cfg.voice.stt == "local" else " (your voice is sent there)")
              + f". Wake word needed: {'yes' if cfg.voice.require_wake_word else 'no'}.")
        return 0
    cfg.voice.listen_while_working = a.action == "on"
    path = save_config(cfg)
    r = send_control({"op": "voice", "on": cfg.voice.listen_while_working})
    print(f"Voice while working is now {'ON: the microphone opens when a task starts and closes when it and its queue are done' if a.action == 'on' else 'off'}. "
          f"(saved to {path}" + (", applied to the running app)" if r and r.get("ok") else "; takes effect the next time mickey starts)"))
    return 0


def cmd_autostart(a) -> int:
    from . import autostart
    try:
        if a.action == "status":
            print("Mickey starts at login: " + ("yes" if autostart.status() else "no"))
        else:
            print(autostart.enable() if a.action == "on" else autostart.disable())
    except (RuntimeError, OSError) as e:
        print(e)
        return 2
    return 0


def cmd_use(a) -> int:
    """Switch the model server in one command (a preset from core/providers.py), then check it answers."""
    from .core.config import file_config, save_config
    from .core.llm import LLMClient, LLMError
    from .core.providers import PROVIDERS, apply_provider
    if not a.provider:
        print("Model servers you can switch to:\n")
        for p in PROVIDERS.values():
            print(f"  {p.name:<10} {'local ' if p.local else 'hosted'}  {p.base_url}\n             {p.note}")
        print("\nExample: mickey use vllm --model Qwen/Qwen3-8B-Instruct")
        return 0
    cfg = file_config()
    try:
        p = apply_provider(cfg, a.provider, model=a.model or "", base_url=a.base_url or "")
    except KeyError:
        print(f"unknown provider {a.provider!r}. Run `mickey use` to see the list.")
        return 1
    client = LLMClient(cfg.llm.base_url, cfg.llm.model or "x", cfg.api_key() or "local", 5.0, 0)
    models: list[str] = []
    try:
        models = client.list_models()
    except LLMError:
        pass
    if p.local and not cfg.llm.model:
        if models:
            cfg.llm.model = models[0]
        else:
            print(f"{p.name} isn't answering at {cfg.llm.base_url}, and no --model was given.\n{p.note}")
            return 1
    path = save_config(cfg)
    print(f"Using {p.name}: {cfg.llm.base_url}  model {cfg.llm.model}\n(saved {path})")
    if models:
        print("The server is up. Models it offers: " + ", ".join(models[:8]))
    elif p.local:
        print(f"Heads up: nothing is answering at {cfg.llm.base_url} yet.\n{p.note}")
    elif p.api_key_env and not cfg.api_key():
        print(f"Set {p.api_key_env} (in your environment or a .env file) before running a task.")
    return 0


def cmd_models(a) -> int:
    from .core.config import load_config
    from .core.llm import LLMClient, LLMError
    cfg = load_config()
    c = LLMClient(cfg.llm.base_url, cfg.llm.model or "x", cfg.api_key() or "local", 8.0, 0)
    try:
        names = c.list_models()
    except LLMError as e:
        print(e)
        return 2
    print(f"{cfg.llm.base_url} offers {len(names)} model(s):")
    for n in names:
        print(("* " if n == cfg.llm.model else "  ") + n)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mickey", description="An AI mouse for any app.")
    ap.add_argument("--shell", choices=["auto", "tk", "terminal"], default=None, help="UI for the app")
    from . import __version__
    ap.add_argument("--version", action="version", version=f"mickey {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    def task_cmd(name, help_):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("task", nargs="+")
        sp.add_argument("-y", "--yes", action="store_true", help="approve the plan automatically (risky steps still ask)")
        sp.add_argument("--delay", type=float, default=0.0, help="seconds to wait so you can switch windows")
        return sp
    task_cmd("do", "run one task in the foreground window")
    task_cmd("guide", "point at something without clicking")
    sp = task_cmd("dry-run", "plan on the real screen and show the first action; clicks nothing")
    sp.add_argument("--no-show", action="store_true", help="don't point at the target on screen")
    sp = sub.add_parser("voice-check", help="a short microphone check to paste into an issue; needs: pip install -e \".[voice]\"")
    sp.add_argument("--seconds", type=float, default=8.0, help="how long to record")
    sub.add_parser("update", help="check for a newer release (links only; never installs)")
    sub.add_parser("languages", help="the languages you can speak to Mickey in, and what each needs")
    sp = sub.add_parser("shortcuts", help="the everyday shortcuts and right-click Mickey does at once (built-in muscle memory)")
    sp.add_argument("--os", choices=["windows", "linux"], help="show another desktop's list")
    sub.add_parser("setup", help="first run: pick a model, see what leaves this computer, try a dry run")
    sub.add_parser("welcome", help="open the welcome and setup window")
    sub.add_parser("ask", help="open the chat (starts Mickey first if it is not running)")
    sub.add_parser("tour", help="show the first-run intro again")
    sub.add_parser("settings", help="open the settings page")
    for n in ("toggle", "stop", "status", "release", "recordings", "mcp", "mcp-resume"):
        sub.add_parser(n)
    sp = sub.add_parser("use", help="switch model server: deepseek, openai, openrouter, vllm, ollama, llamacpp, lmstudio")
    sp.add_argument("provider", nargs="?")
    sp.add_argument("--model", default=None)
    sp.add_argument("--base-url", default=None)
    sub.add_parser("models", help="list the models the configured server offers")
    sp = sub.add_parser("listen", help="(experimental) speak a request; needs: pip install -e \".[voice]\"")
    sp.add_argument("--seconds", type=float, default=12.0, help="the longest to listen; it stops sooner when you stop talking")
    sp.add_argument("--loop", action="store_true", help="keep listening: say \"Mickey, ...\" to start a task, \"stop\" to stop it")
    sp.add_argument("--stt", default="local", help="speech-to-text: local (default, on this computer), openai, groq, or a server "
                    "address like http://localhost:8000/v1 (needs MICKEY_STT_API_KEY for hosted ones; audio is sent there)")
    sp.add_argument("--speak", action="store_true", help="with --loop: say replies out loud with this computer's voice")
    sp.add_argument("--no-wake", action="store_true", help="with --loop: act on anything said, without the wake word (not advised)")
    sp.add_argument("--model", default="tiny.en", help="faster-whisper model name")
    sp.add_argument("-y", "--yes", action="store_true", help="don't ask me to confirm what I heard (the plan is still shown)")
    sp.add_argument("--delay", type=float, default=0.0, help="seconds to wait so you can switch windows")
    sp = sub.add_parser("wake", help="teach Mickey how you say its name (three sentences), show it, or reset it")
    sp.add_argument("action", choices=["train", "show", "reset"], nargs="?", default="show")
    sp.add_argument("--model", default="tiny.en", help="faster-whisper model name")
    sp = sub.add_parser("voice", help="the microphone while Mickey works: on, off or status")
    sp.add_argument("action", choices=["on", "off", "status"], nargs="?", default="status")
    sp = sub.add_parser("autostart", help="start Mickey when you log in: on, off or status")
    sp.add_argument("action", choices=["on", "off", "status"], nargs="?", default="status")
    sp = sub.add_parser("feedback")
    sp.add_argument("episode", type=int)
    sp.add_argument("verdict")
    sp = sub.add_parser("record")
    sp.add_argument("name")
    sp.add_argument("--task", default="")
    sp.add_argument("--delay", type=float, default=3.0)
    sp = sub.add_parser("replay")
    sp.add_argument("name")
    sp.add_argument("-y", "--yes", action="store_true")
    sp.add_argument("--delay", type=float, default=0.0)
    sp = sub.add_parser("map", help="show what mickey has learned about an app")
    sp.add_argument("app", nargs="?")
    sp.add_argument("--top", type=int, default=10)
    sp = sub.add_parser("reflex", help="muscle memory (experimental): controls mickey uses so often they become reflexes")
    sp.add_argument("action", nargs="?", default="list", choices=["list", "forget"])
    sp.add_argument("app", nargs="?")
    sp.add_argument("--top", type=int, default=15)
    sp = sub.add_parser("cards", help="list, export, import, pack or verify button cards (files only, nothing is uploaded)")
    sp.add_argument("action", nargs="?", default="list", choices=["list", "export", "import", "pack", "verify"])
    sp.add_argument("app", nargs="?")
    sp.add_argument("file", nargs="?")
    sp = sub.add_parser("train")
    sp.add_argument("app", nargs="?")
    sp.add_argument("--epochs", type=int, default=0)
    sp = sub.add_parser("bench")
    sp.add_argument("which", nargs="?", default="all", choices=["all", "grounding", "nextaction", "e2e", "latency", "speedups", "record"])
    sp.add_argument("--reps", type=int, default=3)
    sp.add_argument("--out", default=None)
    sp.add_argument("--task", default=None, help="record: the task to time, e.g. \"open save as\"")
    sp.add_argument("--app", default="", help="record: the app's name, for the file")
    sp.add_argument("--reset", default=None, help="record: a task that puts the app back between runs (not timed)")
    sp.add_argument("--runs", type=int, default=8, help="record: timed runs per path")
    sp.add_argument("--learn", type=int, default=5, help="record: untimed runs so habits can form")
    sp.add_argument("--yes", action="store_true", help="record: don't ask before taking the mouse")
    sp = sub.add_parser("demo")
    sp.add_argument("-y", "--yes", action="store_true")
    sp.add_argument("--slow", action="store_true", help="pause between parts, for screen recordings")
    sp = sub.add_parser("program-demo", help="simulate two windows and a generic long-horizon drawing program")
    sp.add_argument("--out", default=None, help="optional path for the simulated canvas PNG")
    sp.add_argument("--style", choices=["outline", "watercolor"], default="outline")
    sp = sub.add_parser("doctor")
    sp.add_argument("--setup-hotkey", action="store_true")
    sp = sub.add_parser("config")
    sp.add_argument("set", nargs="*")
    sub.add_parser("memory", help="what has been learned, per app")
    sp = sub.add_parser("forget", help="delete what was learned in one app")
    sp.add_argument("app")
    sp.add_argument("--keep-recordings", action="store_true", help="keep tasks taught with `mickey record`")
    sp.add_argument("-y", "--yes", action="store_true", help="don't ask")
    return ap


def _force_utf8_output() -> None:
    """The Windows console defaults to a legacy code page that can't print ✓ → 👍; never crash on output."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None) -> int:
    _force_utf8_output()
    a = build_parser().parse_args(argv)
    cmd = a.cmd
    if cmd is None:
        return cmd_run(a)
    if cmd in ("toggle", "stop", "status"):
        return _forward(cmd)
    table = {"do": cmd_do, "guide": lambda x: cmd_do(x, "guide"), "dry-run": cmd_dry_run, "setup": cmd_setup, "welcome": cmd_welcome, "ask": cmd_ask, "tour": cmd_tour, "settings": cmd_settings, "languages": cmd_languages, "shortcuts": cmd_shortcuts, "voice-check": cmd_voice_check, "update": cmd_update, "listen": cmd_listen, "wake": cmd_wake, "voice": cmd_voice, "autostart": cmd_autostart, "use": cmd_use, "models": cmd_models, "feedback": cmd_feedback, "record": cmd_record,
             "replay": cmd_replay, "recordings": cmd_recordings, "train": cmd_train, "map": cmd_map, "reflex": cmd_reflex, "cards": cmd_cards, "bench": cmd_bench,
             "demo": cmd_demo, "program-demo": cmd_program_demo, "mcp": cmd_mcp,
             "doctor": cmd_doctor, "release": cmd_release, "config": cmd_config,
             "memory": cmd_memory, "forget": cmd_forget, "mcp-resume": cmd_mcp_resume}
    try:
        return table[cmd](a)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    except Exception as e:  # noqa: BLE001 -- one clear line for people, the full trace for the log
        return _fail(cmd, e)


def _fail(cmd: str, e: BaseException) -> int:
    import traceback
    from .core.log import data_dir
    if os.environ.get("MICKEY_DEBUG"):
        raise e
    try:                                   # the trace goes to the log file only, never to the person's terminal
        with open(data_dir() / "mickey.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} ERROR mickey.cli: `mickey {cmd}` failed\n")
            f.write("".join(traceback.format_exception(type(e), e, e.__traceback__)))
    except OSError:
        pass
    print(f"✗ mickey {cmd} hit an unexpected problem: {type(e).__name__}: {e}", file=sys.stderr)
    print(f"  Details are in {data_dir() / 'mickey.log'}. `mickey doctor` checks this machine; "
          f"MICKEY_DEBUG=1 shows the full trace.", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
