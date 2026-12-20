"""The app: one long-running process that owns the platform, the agent, the overlay and the hotkey.

State machine (what the user sees):

    Idle ──hotkey──▶ Listening (bar at pointer) ──Enter──▶ Thinking ──▶ Previewing (plan card) ──Enter──▶ Acting
      ▲                   │Esc                                 │ one-step / learned                     │
      │                   ▼                                    └──────────────────────────────▶ Acting ─┤
      └──────────── Done (toast + 👍) ◀── Asking (card / badges) ◀───── needs you ──────────────────────┤
                    Stopped ◀── user moved the mouse / pressed Esc / clicked Stop ◀────────────────────┘

Rules of the road:
  * The hotkey snapshots context *before* the bar takes focus (window, pointer, element under it, selection).
  * Pressing the hotkey while acting = Stop. Pressing it while recording = finish the recording.
  * Only one task at a time; the agent runs on a worker thread; the UI never blocks.
  * A local control socket lets `mickey toggle`, `mickey stop` and `mickey do "..."` reach the running app.
    This is how the hotkey works on Wayland (a desktop shortcut runs `mickey toggle`). The socket is a user-only
    unix socket in a private directory (or a free loopback port plus a random token on Windows); it accepts newline-delimited JSON.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from . import speak
from .agent.loop import Task
from .core.config import Config, load_config
from .core.log import data_dir, get_logger, setup_logging
from .core.types import Element
from .memory.replay import Recorder
from .runtime import GUIDE_RE, build_agent, find_recording, request_mode  # noqa: F401 -- GUIDE_RE re-exported

log = get_logger("app")

RECORD_RE = re.compile(r"^\s*(record|teach( you| me)?|watch me|learn)\b[:\s]*(?P<name>.*)$", re.I)
REPLAY_RE = re.compile(r"^\s*(replay|repeat|run|do again)\s+(?P<name>.+)$", re.I)

_LOOPBACK = ".".join(("127", "0", "0", "1"))


def _private_dir() -> Optional[Path]:
    """A user-only directory for the control socket when XDG_RUNTIME_DIR isn't set: <tempdir>/mickey-<uid>, created
    0700 and checked (a real directory, not a symlink, owned by us, no group/other access). None if someone else
    owns it or it can't be made safe: then there is no control socket rather than an exposed one."""
    import stat
    d = Path(tempfile.gettempdir()) / f"mickey-{os.getuid()}"
    try:
        os.mkdir(d, 0o700)
    except FileExistsError:
        pass
    except OSError as e:
        log.error("can't create %s: %s", d, e)
        return None
    try:
        st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            log.error("%s isn't a directory owned by you; the control socket is disabled", d)
            return None
        if st.st_mode & 0o077:
            os.chmod(d, 0o700)
            if os.lstat(d).st_mode & 0o077:
                return None
    except OSError as e:
        log.error("can't check %s: %s", d, e)
        return None
    return d


def control_address() -> tuple[str, object]:
    """('unix', path or None) on POSIX; ('tcp', (host, token_path, port_path)) on Windows, where the app binds a
    free loopback port and writes it next to the token file."""
    if sys.platform == "win32":
        base = data_dir()
        return "tcp", (_LOOPBACK, base / "control.token", base / "control.port")
    run = os.environ.get("XDG_RUNTIME_DIR")
    if run and os.path.isdir(run):
        return "unix", str(Path(run) / f"mickey-{os.getuid()}.sock")
    d = _private_dir()
    return "unix", (str(d / "control.sock") if d is not None else None)


def _owned_socket(path: str) -> bool:
    """POSIX client check: only talk to a socket that belongs to this user (never hand a request to someone else's)."""
    import stat
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISSOCK(st.st_mode) and st.st_uid == os.getuid()


def send_control(msg: dict, timeout: float = 3.0) -> Optional[dict]:
    """Client side of the control socket. Returns None if no app is running."""
    kind, addr = control_address()
    try:
        if kind == "unix":
            if not addr or not _owned_socket(addr):
                return None
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            try:
                s.connect(addr)
            except OSError:
                s.close()
                raise
        else:
            host, tok_path, port_path = addr
            msg = {**msg, "token": Path(tok_path).read_text().strip()}
            port = int(Path(port_path).read_text().strip())
            s = socket.create_connection((host, port), timeout=timeout)
        with s:
            s.sendall((json.dumps(msg) + "\n").encode())
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
        r = json.loads(buf.decode() or "{}")
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


def _call(obj, name: str, *args) -> None:
    fn = getattr(obj, name, None) if obj is not None else None
    if callable(fn):
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001 -- forgetting continues with the other parts
            log.warning("%s.%s(%r) failed: %s", type(obj).__name__, name, args, e)


def _drop_app_state(agent, app: str) -> None:
    """Drops every per-app in-memory cache an agent holds (cards, app map, memory index, decision heads and
    calibration, world model). Each part is optional: what a part doesn't support is skipped."""
    _call(getattr(agent, "cards", None), "drop", app)
    _call(getattr(agent, "map", None), "drop", app)
    _call(getattr(agent, "memory", None), "drop", app)
    built = getattr(agent, "_built", None)
    if isinstance(built, set):
        built.discard(app)
    dec = getattr(agent, "decider", None)
    if dec is not None:
        _call(dec, "forget", app)
        for b in getattr(dec, "backends", []) or []:
            _call(b, "forget", app)
            _call(b, "drop", app)
        cal = getattr(dec, "cal", None)
        _call(cal, "forget_app", app)
    try:
        from .decide import calibrate
        _call(calibrate, "forget_app", app)
    except Exception:  # noqa: BLE001
        pass
    world = getattr(agent, "world", None)
    _call(world, "drop", app)
    _call(world, "forget", app)


class App:
    def __init__(self, cfg: Optional[Config] = None, platform=None, shell: Optional[str] = None, llm=None):
        self.cfg = cfg or load_config()
        setup_logging(self.cfg.log_level)
        if platform is None:
            from .platform import get_platform
            platform = get_platform(self.cfg.platform)
        self.p = platform
        from .memory.store import Store
        self.store = Store()
        self.agent = build_agent(self.cfg, self.p, emit=self._on_agent_event, llm=llm, store=self.store,
                                 world_shadow=True)
        self.agent.planner.save_dir = self.cfg.files.save_dir
        self.observer = self.agent.observer
        self.planner = self.agent.planner
        self.audit = self.agent.audit
        self.kill = self.agent.kill
        self.world = self.agent.world
        self.gate = self.agent.gate
        self.decider = self.agent.decider
        self.recorder = Recorder(self.p, self.observer, self.store, on_step=self._on_record_step)
        self._submit_lock = threading.RLock()       # check-and-start of a task is one step (two submits can't race)
        self._bound: Optional[tuple] = None         # (path, inode) of the socket this instance bound
        self._port_file: Optional[Path] = None
        self.serving = threading.Event()            # set once the control socket is listening (or failed to)
        self.state = "idle"
        self._context: dict = {}
        self._active_window = None
        self._worker: Optional[threading.Thread] = None
        self._last_episode: Optional[int] = None
        self._sock_thread: Optional[threading.Thread] = None
        self._sock: Optional[socket.socket] = None
        self._token = secrets.token_hex(16)
        self.ui = self._make_shell(shell or self.cfg.ui.shell)
        self.talk = None                            # hold-to-talk, set up in run() when the voice extras are there
        self._lock_ended = False                    # a mouse lock ended during this task: offer always-listen after it
        self._always_declined = False               # "Not now" (or turned off): don't offer again this session
        self.speaker = None
        if speak.wanted(self.cfg.ui):
            self.speaker = speak.Speaker()
        self.companion = None
        self.tour = None                            # the first-run intro while it is on screen (mickey/ui/intro.py)
        self.tray = None
        self._summon_on_start = False               # `mickey ask` started the app: open the chat at once
        self._pending: Optional[str] = None         # a request waiting for the first-request setup to finish
        self._voice_ready: Optional[tuple] = None       # (session, transcriber) once the speech model is loaded
        if self.cfg.voice.listen_while_working:
            self._start_voice_setup()
        self.kill.on_trip(lambda reason: self.ui.post("state", {"state": "stopped", "text": f"Stopped. {reason}"}))

    # ------------------------------------------------------------------------------------------------ shells
    def _make_shell(self, kind: str):
        if kind in ("auto", "tk"):
            try:
                from .ui.overlay import TK_OK, Overlay
                if TK_OK and (sys.platform == "win32" or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                    ov = Overlay(self.cfg.ui, self.p, on_submit=self.submit, on_answer=self.agent.respond,
                                 on_feedback=self.feedback, on_stop=self.stop, on_always=self._always_answer)
                    return ov
            except Exception as e:  # noqa: BLE001 -- fall back to the terminal, never refuse to start
                log.warning("overlay unavailable (%s), using the terminal shell", e)
                if kind == "tk":
                    raise
        from .ui.terminal import TerminalShell
        return TerminalShell(self.agent.respond)

    @property
    def tk_ui(self) -> bool:
        return hasattr(self.ui, "root")

    # ------------------------------------------------------------------------------------------------ agent events
    def _on_agent_event(self, kind: str, data: dict) -> None:
        if kind == "state":
            self.state = data.get("state", self.state)
            if self.talk is not None and self.state in ("thinking", "acting", "previewing"):
                self.talk.always_pause(True)        # always listen doesn't hear Mickey's own work
        elif kind == "done":
            self.state = "idle"
            self._last_episode = data.get("episode")
            if self.talk is not None:
                self.talk.always_pause(False)
        elif kind == "lock" and not data.get("locked"):
            self._lock_ended = True
        sp = getattr(self, "speaker", None)
        if sp is not None:
            sp.event(kind, data)
        if kind == "step" and self._active_window is not None and self.tk_ui:
            self.ui.post("frame", {"rect": self._active_window.rect.to_list()})
        self.ui.post(kind, data)
        if kind == "done" and self._lock_ended:
            self._lock_ended = False
            self._maybe_offer_always()

    # ------------------------------------------------------------------------------------------------ always listen
    def _maybe_offer_always(self) -> None:
        """After a task that used the mouse lock: "Keep listening?" Yes by voice, Enter or a click turns always-listen on."""
        talk = self.talk
        if talk is None or talk.always or self._always_declined or not self.tk_ui:
            return
        self.ui.post("offer_always", {})
        talk.listen_for_yes(lambda yes: yes and self.ui.post("offer_answer", {"yes": True}))

    def _always_answer(self, on: bool) -> None:
        """From the offer card or the capsule's close button."""
        talk = self.talk
        if on and talk is not None:
            ok = talk.always_start(self._always_heard)
            self.ui.post("always", {"on": ok})
            if not ok:
                self.ui.post("toast", {"text": "I couldn't keep the microphone open.", "ok": False})
            return
        self._always_declined = True
        if talk is not None and talk.always:
            talk.always_stop()
        self.ui.post("always", {"on": False})

    def _always_heard(self, text: str) -> None:
        """A sentence heard in always-listen mode: it grows out of the capsule into the text box and runs (the plan preview
        and the safety gate apply as to anything typed). Ignored while a task is running."""
        if self.busy():
            return
        self._context = self.observer.snapshot_context()
        self.ui.post("heard", {"text": text, "run": True})

    def _on_record_step(self, desc: str) -> None:
        self.ui.post("state", {"state": "acting", "text": f"Recording · {desc}"})

    # ------------------------------------------------------------------------------------------------ user actions
    def summon(self) -> None:
        """Hotkey handler. Context first, UI second (review #10)."""
        if self.state in ("acting", "thinking", "previewing", "asking", "confirm"):
            self.stop()
            return
        if self.recorder.active:
            self.finish_recording()
            return
        self._context = self.observer.snapshot_context()
        x, y = self._context.get("cursor") or (400, 300)
        win = self._context.get("window")
        under: Optional[Element] = self._context.get("under_cursor")
        bits = []
        if win is not None:
            bits.append(win.title[:40] or win.app)
        if under is not None and under.name:
            bits.append(f"pointing at “{under.name[:30]}”")
        if self._context.get("selection"):
            bits.append(f"{len(self._context['selection'])} characters selected")
        label = "  ·  ".join(bits)
        self.state = "listening"
        if self.tour is not None:                   # the lesson worked: the intro steps aside for the chat
            tour, self.tour = self.tour, None
            self.ui.post("call", {"fn": tour.summoned})
            if not self._suggestions(win):
                self.ui.post("bar", {"at": (x, y), "label": "Ask me anything. Try: open the calculator",
                                     "suggestions": ["open the calculator", "open notepad"]})
                return
        self.ui.post("bar", {"at": (x, y), "label": label, "suggestions": self._suggestions(win)})

    # ------------------------------------------------------------------------------------------------ first run
    def _start_tour(self) -> bool:
        """The first-run intro (M, pick, wake-up, then 'tap Ctrl twice'). False if it isn't shown."""
        if not self.tk_ui:
            return False
        try:
            from .ui import intro
            if not intro.needed():
                return False
        except Exception as e:  # noqa: BLE001
            log.debug("intro unavailable: %s", e)
            return False
        self.show_tour()
        return True

    def show_tour(self) -> None:
        """Shows the intro (first run, or 'Show me around again' from the tray)."""
        def make(root=None):
            from .ui import intro
            try:
                self.tour = intro.Tour(self.ui.root, on_end=lambda: setattr(self, "tour", None))
                self.tour.start()
            except Exception as e:  # noqa: BLE001 -- the app works without the intro
                log.warning("intro failed: %s", e)
                self.tour = None
        self.ui.post("call", {"fn": make})

    def reload_settings(self) -> None:
        """Settings were saved (the settings page, the first-request setup): use them now, no restart."""
        try:
            from .core.config import load_config
            from .core.llm import build_clients
            self.cfg = load_config()
            main, fast, vision = build_clients(self.cfg)
            pl = self.agent.planner
            pl.llm, pl.fast, pl.vision = main, fast, vision
            pl.save_dir = self.cfg.files.save_dir
        except Exception as e:  # noqa: BLE001
            log.warning("could not apply the new settings: %s", e)

    def show_settings(self) -> None:
        def make(root=None):
            from .ui import settings
            try:
                settings.open(self.ui.root, on_saved=self.reload_settings)
            except Exception as e:  # noqa: BLE001
                log.warning("settings window failed: %s", e)
        self.ui.post("call", {"fn": make})

    def _start_tray(self) -> None:
        if not (self.cfg.ui.tray and self.tk_ui):
            return
        try:
            from .ui.tray import Tray
            t = Tray(on_ask=self._summon_threadsafe, on_quit=lambda: self.ui.post("quit", {}),
                     on_voice=self._tray_voice, voice_on=lambda: bool(self.talk is not None and self.talk.always),
                     on_tour=self.show_tour, on_settings=self.show_settings)
            if t.start():
                self.tray = t
        except Exception as e:  # noqa: BLE001
            log.warning("tray unavailable: %s", e)

    def _tray_voice(self, on: bool) -> None:
        if self.talk is None:
            self.ui.post("toast", {"text": "Voice needs the voice extras.", "meta": "pip install \"mickey-agent[voice]\"",
                                   "ok": False})
            return
        self._always_declined = False
        self._always_answer(on)

    def _needs_setup(self) -> bool:
        """The model and 'what leaves this computer' come at the first real request, not before the first look."""
        if not self.tk_ui or os.environ.get("MICKEY_NO_WELCOME") or self.cfg.platform == "fake":
            return False
        try:
            from .ui import welcome
            return welcome.needs_welcome()
        except Exception:  # noqa: BLE001
            return False

    def _open_setup(self, text: str) -> None:
        self._pending = text

        def make(root=None):
            from .ui import welcome
            try:
                welcome.show(master=self.ui.root, pages=("model", "privacy"), on_done=self._setup_done)
            except Exception as e:  # noqa: BLE001 -- never lose the request over the setup window
                log.warning("setup window failed: %s", e)
                welcome.mark_done()
                self._setup_done(None)
        self.ui.post("call", {"fn": make})

    def _setup_done(self, _saved) -> None:
        """Setup closed: use the model just chosen, then run the request that was waiting."""
        self.reload_settings()
        text, self._pending = self._pending, None
        if text:
            threading.Thread(target=self.submit, args=(text,), daemon=True).start()

    # ------------------------------------------------------------------------------------------------ hold to talk
    def _start_talk(self) -> bool:
        """Registers the talk hotkey when the voice extras are installed. False (and a log line) otherwise."""
        combo = (self.cfg.ui.talk_hotkey or "").strip()
        if not combo:
            return False
        from .talk import Talk, key_down_probe, voice_installed
        if not voice_installed():
            log.info("hold-to-talk is off: install the voice extras (pip install -e \".[voice]\")")
            return False
        from .languages import check, make_transcriber
        try:
            lang = check(self.cfg.ui.language)
        except ValueError as e:
            log.warning("%s; using English", e)
            lang = "en"
        self.talk = Talk(on_state=self._talk_state, transcriber_factory=lambda: make_transcriber(lang),
                         language=lang, on_level=lambda lv: self.ui.post("level", {"level": lv}),
                         on_text=self._talk_text, key_down=key_down_probe(combo))
        try:
            ok = self.p.register_hotkey(combo, lambda: threading.Thread(target=self._talk_pressed, daemon=True).start())
        except Exception as e:  # noqa: BLE001
            log.warning("talk hotkey registration failed: %s", e)
            ok = False
        if ok:
            self.talk.warm()
        else:
            self.talk = None
        return ok

    def _update_notice(self) -> None:
        """Opt-in (ui.check_updates): one request to GitHub's public release list; a toast if a newer one exists."""
        try:
            from . import __version__
            from .update import latest_release, newer
            rel = latest_release()
            if newer(__version__, rel):
                self.ui.post("toast", {"text": f"Mickey {rel.tag} is available", "meta": "Run `mickey update` for the notes and checksums."})
        except Exception as e:  # noqa: BLE001 -- never let a notice break the app
            log.debug("update check failed: %s", e)

    def _talk_pressed(self) -> None:
        if self.talk is None:
            return
        if self.talk.always:                          # the talk key turns always-listen off
            self._always_answer(False)
            return
        if self.state in ("acting", "thinking", "previewing", "asking", "confirm"):
            self.stop()                               # like the summon hotkey: while working, it means Stop
            return
        if not self.talk.listening and not self.talk.busy.is_set():
            self._context = self.observer.snapshot_context()   # what you were pointing at when you started talking
        self.talk.pressed()

    def _talk_state(self, state: str, text: str) -> None:
        if state == "listening":
            self.state = "listening"
            self.ui.post("state", {"state": "listening", "text": text})
        elif state == "transcribing":
            self.ui.post("state", {"state": "thinking", "text": text})
        else:
            self.state = "idle"
            self.ui.post("idle", {})
            if text:
                self.ui.post("toast", {"text": text, "ok": False})

    def _talk_text(self, text: str) -> None:
        """What was heard. By default it goes into the bar for you to check; Enter runs it."""
        self.state = "idle"
        if getattr(self, "speaker", None) is not None:
            self.speaker.say(speak.tidy(f"Heard: {text}"))
        if self.cfg.ui.talk_autorun:
            self.ui.post("idle", {})
            self.submit(text)
            return
        x, y = self._context.get("cursor") or (400, 300)
        self.state = "listening"
        self.ui.post("bar", {"at": (x, y), "label": "Heard you. Enter to go, or fix it first.", "text": text})

    def _suggestions(self, win) -> list[str]:
        """Recent successful tasks in this app, newest first. Re-running a habit is one keystroke."""
        if win is None:
            return []
        seen, out = set(), []
        for e in self.store.episodes(win.key()):   # newest first
            t = (e.get("name") and f"replay {e['name']}") or e["task"]
            if e.get("success") == 1 and t not in seen:
                seen.add(t)
                out.append(t)
            if len(out) >= 3:
                break
        return out

    def busy(self) -> bool:
        return (self._worker is not None and self._worker.is_alive()) or self.recorder.active

    def submit(self, text: str) -> None:
        """A request from the bar, the socket or the CLI."""
        text = text.strip()
        if not text:
            return
        with self._submit_lock:
            # one task at a time, and nothing new while a recording is running: checked before *every* branch,
            # so "record …" and "replay …" can't start alongside a running task
            if self._worker is not None and self._worker.is_alive():
                self.ui.post("error", {"text": "I'm still on the last task. Press the hotkey to stop it."})
                return
            if self.recorder.active:
                self.ui.post("error", {"text": "I'm recording. Press the hotkey to finish the recording first."})
                return
            if self._needs_setup():
                self._open_setup(text)
                return
            win = self._context.get("window")
            m = RECORD_RE.match(text)
            if m:
                allowed, why = request_mode("", win, self.cfg)
                if allowed is None:
                    self.ui.post("error", {"text": why})
                    return
                self.start_recording(m.group("name").strip() or "my task")
                return
            replay_ep = None
            m = REPLAY_RE.match(text)
            if m:
                name = m.group("name").strip()
                found = find_recording(self.store, name, win.key() if win is not None else None)
                if found is not None:   # the newest usable recording with that name (this app's first)
                    replay_ep, text = found
            mode, why = request_mode(text, win, self.cfg)
            if mode is None:
                self.ui.post("error", {"text": why})
                return
            task = Task(text=text, mode=mode, replay_episode=replay_ep, context=dict(self._context),
                        auto_approve=bool(self.cfg.safety.auto_run_safe_plans))
            self.state = "thinking"
            self._worker = threading.Thread(target=self._run_task, args=(task,), daemon=True, name="agent")
            self._worker.start()

    # ------------------------------------------------------------------------------------------------ voice while working
    def _start_voice_setup(self) -> None:
        """Loads the speech model in the background (it can take seconds) so the first task is not delayed. If voice is not
        installed, says so once and carries on without it."""
        from .voice_live import Companion, WakeProfile, make_hear

        def setup() -> None:
            try:
                from .voice import ApiTranscriber, FasterWhisperTranscriber, Speaker, VoiceSession, hear_fast
                v = self.cfg.voice
                if v.stt == "local":
                    tr = FasterWhisperTranscriber(v.stt_model)
                    tr.warm_up()
                else:
                    tr = ApiTranscriber.from_spec(v.stt)
                comp = Companion(self.agent, on_event=self._on_voice_event)
                speaker = Speaker() if v.speak else None
                fast = not isinstance(tr, ApiTranscriber)
                profile = WakeProfile.load()
                sess = comp.wire(VoiceSession, tr, on_command=comp.enqueue, require_wake=v.require_wake_word,
                                 wake=profile, busy_fn=lambda: self.agent.running,
                                 speaker=speaker if speaker is not None and speaker.available else None,
                                 hear=make_hear(tr, profile, lambda: self.agent.running) if fast else None)
                self.companion, self._voice_ready = comp, (sess, tr)
                self.ui.post("toast", {"text": "Voice is on while I work", "meta": 'Say "Mickey, ..." to add or change something, "stop" to stop.'})
            except Exception as e:  # noqa: BLE001 -- voice is optional: say why once, never block the app
                log.warning("voice while working is not available: %s", e)
                self.ui.post("toast", {"text": "Voice isn't available", "meta": str(e)[:120]})
        threading.Thread(target=setup, daemon=True, name="voice-setup").start()

    def set_voice(self, on: bool) -> None:
        """Turns the microphone-while-working feature on or off right now (the saved setting is the CLI's job)."""
        self.cfg.voice.listen_while_working = on
        if on and self.companion is None:
            self._start_voice_setup()
        elif not on:
            self.companion, self._voice_ready = None, None
            self.ui.post("toast", {"text": "Voice while working is off", "meta": "The microphone stays closed."})

    def _on_voice_event(self, kind: str, text: str) -> None:
        # mic_on / mic_off are how the UI shows that the microphone is open: always visible, never silent
        self.ui.post("error" if kind == "error" else "toast",
                     {"text": text[:160], "meta": "microphone" if kind.startswith("mic_") else "voice"})
        if kind.startswith("mic_"):
            self.ui.post("mic", {"open": kind == "mic_on"})

    def _voice_task(self, nxt) -> Optional[Task]:
        """Turns a queued spoken task into a Task, with the screen context from when it was said."""
        ctx = dict(nxt.context)
        win = ctx.get("window")
        mode, why = request_mode(nxt.text, win, self.cfg)
        if mode is None:
            self.ui.post("error", {"text": why})
            return None
        return Task(text=nxt.text, mode=mode, context=ctx, auto_approve=bool(self.cfg.safety.auto_run_safe_plans))

    def _run_task(self, task: Task) -> None:
        comp = self.companion
        if comp is not None and self._voice_ready is not None:
            comp.listen_while_working(self._voice_ready[0])        # the microphone opens now and closes when everything is done
        while task is not None:
            task = self._run_one(task)

    def _run_one(self, task: Task) -> Optional[Task]:
        """Runs one task; returns the next spoken one, if the user queued any."""
        self._active_window = task.context.get("window") or self.p.foreground_window()
        busy = False
        r = None
        nxt: Optional[Task] = None
        try:
            r = self.agent.run(task)
            busy = isinstance(r, dict) and r.get("summary") == "busy"
        except Exception as e:  # noqa: BLE001
            log.exception("task crashed")
            self.ui.post("error", {"text": f"Something went wrong: {e}"})
        finally:
            if self.companion is not None and not busy:
                queued = self.companion.after_task(r)
                nxt = self._voice_task(queued) if queued is not None else None
                if queued is not None and nxt is None:
                    self.companion.queue.clear()
        if nxt is not None:
            return nxt
        if not busy:          # another run owns the agent (and this state): leave it alone
            self._context = {}
            self._active_window = None
            self.state = "idle"   # whatever happened, the hotkey must open the bar again
            self.ui.post("idle", {})
        return None

    def stop(self) -> None:
        self.kill.trip("You pressed Stop.")
        self.agent.respond(None)

    def feedback(self, ok: bool, episode: Optional[int] = None) -> None:
        """👍/👎. Only a 👍 turns an agent run into training data (review #15)."""
        ep = episode or self._last_episode
        if ep is None:
            return
        self.store.mark(ep, ok)
        self.audit.write("feedback", episode=ep, ok=ok)
        if ok and (self.world is not None or self.decider is not None):
            threading.Thread(target=self._maybe_retrain, args=(ep,), daemon=True).start()

    def _maybe_retrain(self, ep: int) -> None:
        """Retrains the app's world model in the background once there's enough confirmed data. Trust still needs
        `mickey bench nextaction` (the model must beat memory on held-out episodes before it acts)."""
        from .world.planner import train_app
        rows = [e for e in self.store.episodes() if e["id"] == ep]
        if not rows:
            return
        app = rows[0]["app"]
        if self.decider is not None:
            # The decision head is tiny and trains in well under a second, so it learns from every 👍 right away.
            # It still acts only once calibration says it's earned trust.
            from .decide.head import train_and_calibrate
            try:
                train_and_calibrate(self.store, app, self.cfg.decide.threshold)   # trust from held-out episodes
                self.decider.cal = type(self.decider.cal)()                         # pick up the new calibration
                self.decider.refit(app)                                             # live outcomes, once there are enough
            except Exception as e:  # noqa: BLE001
                log.warning("decision head training failed: %s", e)
        if self.world is None or self.store.count(app) < self.cfg.world.min_transitions:
            return
        m = train_app(self.store, app, epochs=self.cfg.world.train_epochs, latent=self.cfg.world.latent_dim,
                      hidden=self.cfg.world.hidden)
        if m is not None and self.world is not None:
            self.world.set_model(app, m)

    def start_recording(self, name: str) -> None:
        win = self._context.get("window") or self.p.foreground_window()
        if win is None:
            self.ui.post("error", {"text": "Click into the app you want to teach first."})
            return
        try:
            self.p.focus_window(win)
            time.sleep(0.15)
            monitored = self.recorder.start(name, name)
        except Exception as e:  # noqa: BLE001
            self.ui.post("error", {"text": f"Couldn't start recording: {e}"})
            return
        self.agent.recorder = self.recorder
        hint = ("Do the task now. I'm watching. Press the hotkey when you're done." if monitored else
                "I can't watch your clicks on this desktop. Tell me each step instead (\"click Save\"), "
                "and press the hotkey when you're done.")
        self.state = "recording"
        self.ui.post("state", {"state": "acting", "text": f"Recording “{name}”. {hint}"})

    def finish_recording(self) -> None:
        steps = self.recorder.step
        ep = self.recorder.stop(keep=True)
        self.agent.recorder = None
        self.state = "idle"
        rows = [e for e in self.store.episodes() if e["id"] == ep] if ep else []
        name = rows[0].get("name") if rows else ""
        self.ui.post("done", {"ok": bool(steps), "summary": (f"Learned “{name}” ({steps} steps). Say “replay {name}” "
                                                             "to run it.") if steps else "Nothing was recorded.",
                              "steps": 0, "ms": 0, "episode": ep})

    # ------------------------------------------------------------------------------------------------ control socket
    def _bind_unix(self, addr: str) -> socket.socket:
        """Binds the socket. A leftover file is removed only when nothing answers on it (a crashed instance);
        a live socket, or a path that isn't our socket, is never touched."""
        import stat
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        for attempt in range(2):
            old = os.umask(0o177)
            try:
                s.bind(addr)
                break
            except OSError as e:
                if attempt or not os.path.exists(addr):
                    s.close()
                    raise
                try:
                    st = os.lstat(addr)
                    if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid():
                        raise OSError(f"{addr} exists and isn't your socket") from e
                    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    probe.settimeout(0.5)
                    try:
                        probe.connect(addr)
                        live = True
                    except OSError:
                        live = False
                    finally:
                        probe.close()
                    if live:
                        raise OSError("another mickey is already listening on " + addr) from e
                    os.unlink(addr)                  # stale: nobody is listening
                except OSError:
                    s.close()
                    raise
            finally:
                os.umask(old)
        st = os.stat(addr)
        self._bound = (addr, st.st_ino)
        return s

    def _serve(self) -> None:
        try:
            kind, addr = control_address()
            if kind == "unix":
                if not addr:
                    raise OSError("no private directory for the control socket")
                s = self._bind_unix(addr)
            else:
                host, tok_path, port_path = addr
                Path(tok_path).parent.mkdir(parents=True, exist_ok=True)
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.bind((host, 0))                    # any free loopback port; clients read it from the port file
                Path(tok_path).write_text(self._token)
                Path(port_path).write_text(str(s.getsockname()[1]))
                self._port_file = Path(port_path)
            s.listen(4)
        except Exception as e:  # noqa: BLE001 -- the app still works from the hotkey; say why `mickey toggle` won't
            log.error("control socket unavailable: %s", e)
            self.ui.post("error", {"text": f"`mickey toggle` and other commands can't reach this window: {e}"})
            self.serving.set()
            return
        self._sock = s
        self.serving.set()
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _handle_conn(self, conn: socket.socket) -> None:
        with conn:
            try:
                conn.settimeout(5)
                buf = b""
                while not buf.endswith(b"\n") and len(buf) < 65536:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                msg = json.loads(buf.decode() or "{}")
                if sys.platform == "win32" and not secrets.compare_digest(str(msg.get("token", "")), self._token):
                    conn.sendall(b'{"ok": false, "error": "bad token"}\n')
                    return
                reply = self._control(msg)
            except Exception as e:  # noqa: BLE001
                reply = {"ok": False, "error": str(e)}
            try:
                conn.sendall((json.dumps(reply) + "\n").encode())
            except OSError:
                pass

    def _control(self, msg: dict) -> dict:
        op = msg.get("op")
        if op == "toggle":
            self.summon()
        elif op == "stop":
            self.stop()
        elif op == "do":
            with self._submit_lock:
                if self.busy():
                    return {"ok": False, "error": "mickey is busy. Stop the current task first."}
                self._context = self.observer.snapshot_context()
                self.submit(str(msg.get("text", "")))
        elif op == "feedback":
            self.feedback(bool(msg.get("ok")), msg.get("episode"))
        elif op == "status":
            return {"ok": True, "state": self.state, "last_episode": self._last_episode,
                    "platform": self.p.name, "recording": self.recorder.active}
        elif op == "release":
            fn = getattr(self.p, "release_all", None)
            if callable(fn):
                fn()
        elif op == "voice":
            self.set_voice(bool(msg.get("on")))
        elif op == "tour":
            self.show_tour()
        elif op == "settings":
            self.show_settings()
        elif op == "forget":
            return self.forget_app(str(msg.get("app", "")), bool(msg.get("keep_recordings")))
        else:
            return {"ok": False, "error": f"unknown op {op!r}"}
        return {"ok": True}

    def forget_app(self, app: str, keep_recordings: bool = False) -> dict:
        """`mickey forget` while the app runs: the app deletes the data itself and drops everything it holds for
        that app in memory, so nothing forgotten comes back from a cache (or is written back by one)."""
        if not app:
            return {"ok": False, "error": "no app given"}
        with self._submit_lock:
            if self.busy():
                return {"ok": False, "error": "mickey is busy (a task or recording is running). Stop it, then retry."}
            n = self.store.forget(app, keep_named=keep_recordings)
            head = False
            try:
                from .decide.head import forget_head
                head = bool(forget_head(app))
            except Exception as e:  # noqa: BLE001
                log.warning("forget head %s: %s", app, e)
            _drop_app_state(self.agent, app)
            try:
                from .decide.calibrate import forget_app as forget_cal
                from .world.planner import forget_app_files
                forget_cal(app)
                forget_app_files(app)
            except Exception as e:  # noqa: BLE001
                log.warning("forget learned files %s: %s", app, e)
            self.audit.write("forget", app=app, keep_recordings=keep_recordings)
            return {"ok": True, "forgot": n, "head": head}

    # ------------------------------------------------------------------------------------------------ run
    def run(self) -> int:
        if send_control({"op": "status"}, timeout=0.5):
            print("mickey is already running. Use `mickey toggle` or the hotkey.")
            return 1
        self._sock_thread = threading.Thread(target=self._serve, daemon=True, name="control")
        self._sock_thread.start()
        keys = []
        for combo in (self.cfg.ui.hotkey, self.cfg.ui.hotkey_also):
            combo = (combo or "").strip()
            if not combo or combo in keys:
                continue
            try:
                if self.p.register_hotkey(combo, self._summon_threadsafe):
                    keys.append(combo)
            except Exception as e:  # noqa: BLE001
                log.warning("hotkey %s registration failed: %s", combo, e)
        tapped = False
        if self.cfg.ui.double_tap_ctrl and self.tk_ui:
            try:
                from .ui import doubletap
                tapped = doubletap.listen(self._summon_threadsafe)
            except Exception as e:  # noqa: BLE001
                log.warning("double tap unavailable: %s", e)
        self._start_tray()
        if self.cfg.ui.pick_pointer and self.tk_ui:
            try:
                from .ui import pointer
                pointer.restore()                    # a pointer left by a run that was killed
                self._pointer = pointer.install(max(1.0, self.ui.root.winfo_fpixels("1i") / 96.0))
            except Exception as e:  # noqa: BLE001
                log.warning("pick pointer: %s", e)
        caps = self.p.capabilities()
        ways = (["Tap Ctrl twice"] if tapped else []) + [k.replace("+", " + ").title() for k in keys[:1]]
        hint = (" or ".join(ways) + " anywhere to ask Mickey." if ways else
                "Bind a keyboard shortcut to `mickey toggle` (run `mickey doctor` to set it up).")
        hk = bool(ways)
        if self._start_talk():
            hint += f" Hold {self.cfg.ui.talk_hotkey.title()} to talk."
        if self.cfg.ui.check_updates:
            threading.Thread(target=self._update_notice, daemon=True, name="update-check").start()
        toured = False if self._summon_on_start else self._start_tour()   # first run: the intro teaches the hotkey
        if not toured:
            self.ui.post("toast", {"text": "Mickey is ready", "meta": hint})
        if self._summon_on_start:
            threading.Timer(0.6, self._summon_threadsafe).start()
        try:
            from .agent.warm import warm_in_background
            self._warm = warm_in_background(self.agent)        # first-use work happens now, not on the first task
        except Exception as e:  # noqa: BLE001
            log.debug("warm-up not started: %s", e)
        for n in caps.notes:
            log.info("capability: %s", n)
        try:
            if hasattr(self.ui, "run"):
                self.ui.run()
            else:
                self._terminal_loop()
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()
        return 0

    def _summon_threadsafe(self) -> None:
        # The hotkey fires on a platform thread. Snapshotting context is thread-safe; UI work goes through post().
        threading.Thread(target=self.summon, daemon=True).start()

    def _terminal_loop(self) -> None:
        print("mickey (terminal). Type a request, or 'quit'.")
        while True:
            try:
                text = input("» ").strip()
            except (EOFError, KeyboardInterrupt):
                return
            if text in ("quit", "exit"):
                return
            if not text:
                continue
            self._context = self.observer.snapshot_context()
            self.submit(text)
            if self._worker is not None:
                self._worker.join()

    def shutdown(self) -> None:
        if getattr(self, "tray", None) is not None:
            self.tray.stop()
        if getattr(self, "_pointer", False):
            from .ui import pointer
            pointer.restore()                        # the user's own arrow back
        if getattr(self, "speaker", None) is not None:
            self.speaker.close()
        w = getattr(self, "_warm", None)
        if w is not None:
            w[1].set()
        try:
            if self.recorder.active:
                self.recorder.stop(keep=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._sock:
                self._sock.close()
        except OSError:
            pass
        # only what this instance created is removed: never another instance's socket
        if self._bound is not None:
            path, ino = self._bound
            try:
                if os.stat(path).st_ino == ino:
                    os.unlink(path)
            except OSError:
                pass
            self._bound = None
        if self._port_file is not None:
            try:
                self._port_file.unlink()
            except OSError:
                pass
        try:
            self.p.shutdown()
        except Exception:  # noqa: BLE001
            pass
        self.observer.close()
        self.store.close()
