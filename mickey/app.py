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
        self.agent.glide.on_end = lambda why: self.ui.post("toast", {"text": why, "ok": True})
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
        self._mouse_locked = False                  # the bar's lock holds the mouse until Esc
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
                    ov.on_mic = self._mic_pressed
                    ov.on_lock = self._lock_pressed
                    ov.on_eye = self._eye_pressed             # the mic dragged left: the third eye
                    ov.eye_point = self._eye_point
                    ov._lock_mode = "off"                # "off" | "listen" (mic locked) | "full" (mouse locked too)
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

    def _always_answer(self, on: bool, mode: Optional[str] = None) -> None:
        """From the offer card, the tray, the capsule's close button or the bar's lock / mic. `mode` is how the bar
        shows it: "listen" (microphone only) or "full" (the mouse is held too)."""
        talk = self.talk
        if on and talk is not None:
            ok = talk.always_start(self._always_heard, quick=self._quick_ok, on_busy=self._heard_busy)
            if ok and mode == "full" and not self._mouse_lock(True):
                talk.always_stop()
                ok = False
                self.ui.post("toast", {"text": "I can't lock the mouse here.",
                                       "meta": "Without a way to unlock it with Esc, I won't hold it.", "ok": False})
            if ok:
                App._touch_session(self)               # you just pulled the mic up: you are talking to Mickey
            self.ui.post("always", {"on": ok, "mode": (mode or "listen") if ok else "off"})
            if not ok and mode != "full":
                self.ui.post("toast", {"text": "I couldn't keep the microphone open.", "ok": False})
            return
        self._always_declined = True
        self._dictating = False
        self._mouse_lock(False)
        if talk is not None and talk.always:
            talk.always_stop()
        if getattr(self, "_session_until", 0.0):
            App._end_session(self)
        self.ui.post("always", {"on": False, "mode": "off"})

    AWAKE_S = 8.0                      # after "Mickey" on its own: how long the next sentence is meant for it

    def _awake(self) -> bool:
        return time.monotonic() < getattr(self, "_awake_until", 0.0)

    def _set_awake(self, on: bool) -> None:
        """Mickey heard its name: the bar glows until the request comes or the time is up."""
        self._awake_until = time.monotonic() + self.AWAKE_S if on else 0.0
        self.ui.post("awake", {"on": on, "ms": int(self.AWAKE_S * 1000)})

    OPEN_QUIET_S = 0.5                 # "Mickey, open Chrome" ... "and go to YouTube": a little longer than after "scroll down"

    # ---- the five minutes after you called it: no name needed ----
    def _session_s(self) -> float:
        return 60.0 * float(getattr(getattr(getattr(self, "cfg", None), "voice", None), "awake_minutes", 5.0) or 0.0)

    def _in_session(self) -> bool:
        return time.monotonic() < getattr(self, "_session_until", 0.0)

    def _touch_session(self) -> None:
        """You called Mickey, or it did something for you: the five minutes start again."""
        secs = App._session_s(self)
        if secs <= 0:
            return
        was, self._session_until = App._in_session(self), time.monotonic() + secs
        if not was:
            self.ui.post("session", {"on": True})
            App._session_timer(self, secs)

    def _session_timer(self, secs: float) -> None:
        t = threading.Timer(secs + 0.05, lambda: App._session_check(self))
        t.daemon = True
        self._session_t = t
        t.start()

    def _session_check(self) -> None:
        left = getattr(self, "_session_until", 0.0) - time.monotonic()
        if left > 0:
            App._session_timer(self, left)
        elif getattr(self, "_session_until", 0.0):
            App._end_session(self)

    def _end_session(self) -> None:
        self._session_until, self._maybe = 0.0, None
        t, self._session_t = getattr(self, "_session_t", None), None
        if t is not None:
            t.cancel()
        self.ui.post("session", {"on": False})

    _YES = re.compile(r"^(?:yes|yeah|yep|yes please|yes do it|do it|yes mickey|go ahead)$", re.I)

    # right after "Mickey" a question or a wish is for it too, not only an order
    _ASKING = re.compile(r"^(?:please|can you|could you|will you|would you|i want|i need|i'd like|help|what|how|who|when|where|why|which|is there|are there|"
                         r"tell|go|take|look|check|call|let's|use|put|get|give|bring|run|close|stop|remove|sort|count|press|scroll|book|note)\b", re.I)

    def _said_yes(self, text: str) -> str:
        """The request that was waiting for a yes, if this is one."""
        text0, until = getattr(self, "_maybe", None) or ("", 0.0)
        return text0 if text0 and time.monotonic() < until and App._YES.match(re.sub(r"[^\w\s]", "", text).strip()) else ""

    def _for_me(self, text: str) -> bool:
        """During the five minutes: words said without the name that are for Mickey, not for the room."""
        from .voice import _heard_as, is_goodnight, is_request
        t = _heard_as(text.strip())
        return self._bare_ok(t) or App._opens(t) or is_request(t) or is_goodnight(t)

    def _quick_ok(self, text: str):
        """Is this, after only a short pause, already all there is? A bare command, "Mickey", or "Mickey, scroll down": True.
        "Mickey, open Chrome": the seconds of quiet it takes, as more may follow."""
        from .agent import instant
        from .voice import _heard_as, _wake_heard, called_as, clean_command
        if getattr(self, "_dictating", False) or getattr(self.agent, "_code_wait", None):
            return False
        if App._gliding(self):                         # while it scrolls by itself, "stop" must not wait
            from .agent.look import means_stop
            if means_stop(clean_command(text) if _wake_heard(text) else text, spoken=True):
                return True
        if not _wake_heard(text):
            if App._said_yes(self, text):
                return True
            awake = App._awake(self)                   # after "Mickey" alone the next words are for it as well
            if (awake or App._in_session(self) or App._gliding(self)) and self._bare_ok(_heard_as(text.strip())):
                return True
            if not awake and not App._in_session(self):
                return False
        rest = _heard_as(called_as(clean_command(text)))
        return not rest or instant.is_bare(rest, is_browser=True) or (App.OPEN_QUIET_S if App._opens(rest) else False)

    @staticmethod
    def _opens(text: str) -> bool:
        """Only opens an app or a site known by name: no model, nothing to read through first."""
        from .agent import launch
        plan = launch.split_open(text)
        return plan is not None and not plan[1]

    def _heard_busy(self, text: str) -> bool:
        """What always-listen hears while a task runs. Only two things count: "stop", and the four digits a close or delete is
        waiting for. True when it was one of them."""
        from .voice import is_stop
        if getattr(self.agent, "_code_wait", None):
            from .agent import phrases
            if phrases.spoken_digits(text) == self.agent._code_wait:
                self._always_heard(text)
                return True
        if not is_stop(text):
            return False
        log.info("heard while working, stopping: %r", text[:40])
        self.stop()
        return True

    def _gliding(self) -> bool:
        g = getattr(self.agent, "glide", None)
        return g is not None and g.active

    def _glide_told(self, text: str, spoken: bool = False) -> bool:
        """"Stop", "slower" while it is scrolling by itself: said, typed or tapped."""
        from .voice import _wake_heard, clean_command
        return App._gliding(self) and self.agent.glide.tell(clean_command(text) if _wake_heard(text) else text, spoken)

    def _bare_ok(self, text: str) -> bool:
        """A short command that needs no "Mickey" and does something in the window that is in front now."""
        from .agent import instant
        from .agent.safety import BROWSER_APPS
        try:
            browser = bool(BROWSER_APPS.search(self.p.foreground_window().app or ""))
        except Exception:  # noqa: BLE001 -- no window to ask about: the instant path checks again before it acts
            browser = True
        last = getattr(self.agent, "_instant_last", None)
        fresh = last is not None and time.monotonic() - last[0] <= instant.REPEAT_WINDOW_S
        if instant.is_bare(text, is_browser=browser, last_scroll=last[1] if fresh else None):
            return True
        from .agent import direct
        try:
            win = self.p.foreground_window()
        except Exception:  # noqa: BLE001
            return False
        return direct.is_bare(text, sheet=direct.is_sheet(win), files=direct.is_files(win))

    def _dictation(self, text: str) -> bool:
        """Dictation: "Mickey, start dictation" and then every sentence is typed as it was said, until "stop dictation".
        True when the sentence was about dictation or part of it."""
        from .agent import direct
        from .agent.instant import clean
        from .voice import _wake_heard, clean_command
        said = clean(clean_command(text) if _wake_heard(text) else text)
        if not getattr(self, "_dictating", False):
            if not direct.START.match(said) or (self.cfg.voice.require_wake_word and not _wake_heard(text)
                                                and not App._in_session(self)):
                return False
            self._dictating = True
            log.info("dictation on")
            self._say_at_pointer("Typing what you say. Say “stop dictation” to end.", ms=4000)
            return True
        if direct.STOP.match(said):
            self._dictating = False
            log.info("dictation off")
            self._say_at_pointer("Dictation is off.", ms=2500)
            return True
        if _wake_heard(text):
            return False                               # "Mickey, scroll down" is a command even while dictating
        end = time.monotonic() + 5                     # the sentence before this one may still be going in
        while self.busy() and time.monotonic() < end:
            time.sleep(0.02)
        self._context = self.observer.snapshot_context()
        self.ui.post("heard", {"text": direct.DICTATE + text.strip(), "run": True})
        return True

    def _always_heard(self, text: str) -> None:
        """A sentence heard in always-listen mode: it grows out of the capsule into the text box and runs (the plan preview
        and the safety gate apply as to anything typed). Ignored while a task is running."""
        code = getattr(self.agent, "_code_wait", None)
        if code:                                       # a close or delete is waiting for its four digit number
            from .agent import phrases
            if phrases.spoken_digits(text) == code:
                self.agent.respond(code)
            else:
                log.info("heard while waiting for the code, ignored: %r", text[:60])
            return
        if App._glide_told(self, text, spoken=True):
            log.info("heard while scrolling: %r", text[:40])
            return
        if (getattr(self, "_dictating", False) or not self.busy()) and self._dictation(text):
            return
        from .voice import _heard_as, _wake_heard, is_noise
        fixed = _heard_as(text.strip())                # "scrolled down", "go bag": what a poor microphone writes
        if self.busy() and len(text) < 60:             # the command before this one takes a moment to finish
            end = time.monotonic() + 1.5
            while self.busy() and time.monotonic() < end:
                time.sleep(0.02)
        if self.busy():
            log.info("heard while busy, ignored: %r", text[:80])
            return
        from .agent import instant
        yes = App._said_yes(self, text)
        self._maybe = None
        if self.cfg.voice.require_wake_word and not yes and not _wake_heard(text) and (self._awake() or App._in_session(self)) and self._bare_ok(fixed):
            log.info("heard a short command, running: %r", fixed[:60])      # "down", "go back", "bluetooth": no wake word needed
            if getattr(self, "_awake_until", 0.0):
                self._woke = False
                self.ui.post("pointer_hide", {})
                self._set_awake(False)
            App._touch_session(self)
            self._context = self.observer.snapshot_context()
            self.ui.post("heard", {"text": fixed, "run": True, "fast": True})
            return
        if self.cfg.voice.require_wake_word:           # like "Alexa": only a sentence that starts with "Hey Mickey" counts
            from .voice import _wake_heard, called_as, clean_command
            try:
                from .voice_live import WakeProfile
                prof = WakeProfile.load()
            except Exception:  # noqa: BLE001
                prof = None
            called = _wake_heard(text, prof)
            if yes:
                called, text = True, yes
            from .voice import is_goodnight, is_request
            if (called or App._in_session(self)) and is_goodnight(clean_command(text, prof) if called else text):
                self._woke = False
                self._set_awake(False)
                App._end_session(self)
                self._say_at_pointer("Okay. Say “Mickey” when you need me.", ms=3000)
                return
            if not called and not self._awake() and App._in_session(self):      # the five minutes: known things just run
                if App._opens(fixed):
                    text = fixed
                    self._awake_until = time.monotonic() + 1.0
                elif is_request(fixed):                # a job for the AI: worth one "yes", it may have been said to somebody else
                    log.info("for me? asking: %r", fixed[:80])
                    self._maybe = (fixed, time.monotonic() + App.AWAKE_S)
                    self._say_at_pointer(f"“{fixed[:60]}”? Say yes and I'll do it.", "asking", ms=int(App.AWAKE_S * 1000))
                    return
            if not called and self._awake():           # "Mickey" ... "open the calculator": it is still listening to you
                if is_noise(text):
                    return
                if not App._for_me(self, text) and not App._ASKING.match(text.strip()) and instant.parse(_heard_as(text), is_browser=True) is None:
                    log.info("no request in that: %r", text[:80])          # "Hello, you guys" once became typing into a terminal
                    self._say_at_pointer(f"I heard “{text[:60]}”. Say it once more?", ms=int(App.AWAKE_S * 1000))
                    return
            elif not called:
                log.info("heard, but not for me (no “Mickey” in it): %r", text[:80])
                if getattr(self, "_woke", False):
                    self._woke = False
                    self.ui.post("pointer_hide", {})
                    self._set_awake(False)
                return
            self._woke = False
            from .languages import clean_for
            text = _heard_as(called_as(clean_command(text, prof)) if called else clean_command(text, prof))
            text = re.sub(r"^(?:right|rite),?\s+(?!click|arrow|side|hand|now|here|there|align|tab\b|one\b)(?=\w+\s+\w)", "write ", text, flags=re.I)   # "write a letter"
            lang = getattr(getattr(self.cfg, "ui", None), "language", "en")
            if lang != "en":
                text = clean_for(text, lang)
            App._touch_session(self)
            if not text:
                self._say_at_pointer("Yes? I'm listening. What should I do?", ms=int(App.AWAKE_S * 1000))
                self._set_awake(True)
                return
            from .agent import instant
            from .voice import is_filler, is_unclear
            if instant.parse(text, is_browser=True) is None:
                if is_filler(text):                    # "yeah, yeah", "go ahead": nothing to do, and never a job for the AI
                    log.info("nothing to do in that, ignored: %r", text[:80])
                    return
                if is_unclear(text):
                    log.info("not clear enough to act on: %r", text[:80])
                    self._say_at_pointer(f"I heard “{text[:60]}”. Say it once more?", ms=int(App.AWAKE_S * 1000))
                    self._set_awake(True)
                    return
            self._set_awake(False)
        log.info("heard Mickey, running: %r", text[:120])
        self._say_at_pointer("On it.", "acting", ms=1500)
        self._context = self.observer.snapshot_context()
        from .agent import instant
        fast = instant.parse(text, is_browser=True) is not None or App._opens(text)
        self.ui.post("heard", {"text": text, "run": True, **({"fast": True} if fast else {})})

    def _on_record_step(self, desc: str) -> None:
        self.ui.post("state", {"state": "acting", "text": f"Recording · {desc}"})

    # ------------------------------------------------------------------------------------------------ user actions
    def summon(self) -> None:
        """Hotkey handler. Context first, UI second (review #10)."""
        if self.state in ("acting", "thinking", "previewing", "asking", "confirm"):
            if getattr(self.ui, "docked", False) and self.state in ("acting", "thinking"):
                # the hotkey while Mickey works puts you in the bar to correct it; Esc or the Stop button stops it
                self.ui.post("bar", {"at": (0, 0)})
                return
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
        """The first run: Home, with Launch Mickey on it. Launch brings the bar and the introductions. False if it isn't shown."""
        if not self.tk_ui:
            return False
        try:
            from .ui import intro
            if not intro.needed():
                return False
        except Exception as e:  # noqa: BLE001
            log.debug("intro unavailable: %s", e)
            return False
        self.show_settings()
        return True

    def launch(self) -> None:
        """Launch Mickey, on Home: the bar comes up; the first time, it and the pick introduce themselves."""
        from .ui import intro
        if intro.needed():
            self.show_tour()
        elif hasattr(self.ui, "dock_show"):
            self.ui.post("call", {"fn": self.ui.dock_show})

    def show_tour(self) -> None:
        """The introductions: the Mickey bar says what its buttons are, then the Mickey pick arrives, then a note by the clock
        says where the settings are. First launch, or 'Show me around again'."""
        def make(root=None):
            if self.tour is not None or not hasattr(self.ui, "bar_places"):
                return
            from .ui import bartour
            try:
                self.ui.no_tip = True
                self.ui.dock_show()

                def begin():
                    try:
                        self.tour = bartour.BarTour(self.ui.root, *self.ui.bar_places(), on_end=over, still=bool(self.ui.reduce_motion))
                        self.tour.start()
                    except Exception as e:  # noqa: BLE001
                        log.warning("the bar's introduction failed: %s", e)
                        over(True)
                self.ui.root.after(650, begin)             # the bar has risen by then
            except Exception as e:  # noqa: BLE001 -- the app works without the introductions
                log.warning("introductions failed: %s", e)
                self.tour = None

        def over(finished: bool):
            self.tour = None
            if finished:
                self._pick_tour()
            else:
                from .ui import intro
                intro.mark_done()
                self._where_i_live()
        self.ui.post("call", {"fn": make})

    def _where_i_live(self) -> None:
        """After the introductions, once: the pick by the clock, which has the settings."""
        if self.tray is not None:
            self.tray.notify("I live here, by the clock",
                             "Click my pick to ask me something. Right-click it for settings, voice and quitting. "
                             "Can't see it? It is behind the little ^ arrow.")

    def _pick_tour(self) -> None:
        """The pick's own entrance (ui/intro.py)."""
        def make(root=None):
            from .ui import attitude, intro
            try:
                self.tour = intro.Tour(self.ui.root, on_end=lambda: (setattr(self, "tour", None), self._where_i_live()),
                                       hello=attitude.say(self.cfg.ui.pick_style, intro.HELLO))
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

    def show_settings(self, section: str = "Home") -> None:
        """Home and settings: one window, Home first."""
        def make(root=None):
            from .ui import settings
            try:
                old = getattr(self, "_home", None)
                if old is not None:
                    old.close()
                self._home = settings.open(self.ui.root, on_saved=self.reload_settings, section=section, on_launch=self.launch,
                                           on_tour=self.show_tour, running=lambda: bool(getattr(self.ui, "docked", False)))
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

    def _mic_pressed(self) -> None:
        """The bar's microphone button."""
        if self.talk is None:
            self.ui.post("toast", {"text": "Voice isn't installed yet",
                                   "meta": "Mickey needs its voice add-on to hear you (pip install -e \".[voice]\")."})
            return
        threading.Thread(target=self._mic_tapped, daemon=True).start()

    def _mic_tapped(self) -> None:
        """One tap on the bar's mic: listen to one request and stop when you stop talking. Tapped again while it listens, it
        stops. (Always-listening is turned off by the bar itself, through the lock callback.)"""
        talk = self.talk
        if talk is None:
            return
        if talk.always:
            self._always_answer(False)
            return
        if talk.tap_listening:
            talk.tap_cancel()
            return
        if self.state in ("acting", "thinking", "previewing", "asking", "confirm"):
            self.stop()
            return
        self._context = self.observer.snapshot_context()
        talk.tap_start()

    # ------------------------------------------------------------------------------------------------ the bar's lock
    def _mouse_lock(self, on: bool) -> bool:
        """Holds your physical mouse (Mickey's own input still works) until Esc. Refused where nothing could hear that Esc."""
        p = self.p
        if not on:
            self._mouse_locked = False
            try:
                p.set_input_lock(False)
                p.stop_input_monitor(self._lock_key)
            except Exception:  # noqa: BLE001
                pass
            return True
        try:
            if not p.start_input_monitor(self._lock_key) or not p.set_input_lock(True, max_s=7200.0):
                p.stop_input_monitor(self._lock_key)
                return False
        except Exception as e:  # noqa: BLE001
            log.warning("mouse lock unavailable: %s", e)
            return False
        self._mouse_locked = True

        def keep() -> None:                            # the lock has a deadline as a backstop; a task that ends its own
            while self._mouse_locked:                  # lock must not leave this one open or let it lapse
                time.sleep(5)
                if self._mouse_locked and not p.input_locked:
                    p.set_input_lock(True, max_s=7200.0)
        threading.Thread(target=keep, daemon=True, name="lock-keeper").start()
        return True

    def _lock_key(self, ev: dict) -> None:
        """Esc, from the real keyboard, ends the lock: the mouse is yours and the microphone closes."""
        if ev.get("kind") == "key" and str(ev.get("key", "")).lower() in ("esc", "escape"):
            threading.Thread(target=self._always_answer, args=(False,), daemon=True).start()

    def _lock_pressed(self, mode: str) -> None:
        """The bar's lock ("full": microphone open and the mouse held until Esc) or the mic dragged up ("listen": the
        microphone only). "off" puts both away. Without the voice add-on it springs back and says why."""
        if mode == "off":
            # closing the microphone can take a moment: never on the UI thread (the bar already shows it off)
            threading.Thread(target=self._always_answer, args=(False,), daemon=True).start()
            return
        if self.talk is None:
            self.ui.post("always", {"on": False, "mode": "off"})
            self.ui.post("toast", {"text": "Voice isn't installed yet",
                                   "meta": "Always-listening needs the voice add-on (pip install -e \".[voice]\").", "ok": False})
            return
        self._always_declined = False
        threading.Thread(target=self._always_answer, args=(True, mode), daemon=True).start()

    # ------------------------------------------------------------------------------------------------ the third eye
    EYE_FRESH_S = 8 * 3600                                  # a calibration newer than this is reused; older, the dots again

    def _eye_point(self):
        t = getattr(self, "eye_tracker", None)
        return t.point() if t is not None else None

    def _eye_pressed(self, on: bool) -> None:
        threading.Thread(target=self._eye_toggle, args=(on,), daemon=True, name="eye-toggle").start()

    def _eye_stop(self) -> None:
        self._eye_cancel = True
        t, self.eye_tracker = getattr(self, "eye_tracker", None), None
        self.observer.gaze = None
        if t is not None:
            t.stop()

    def _hand_gesture(self, ev: str) -> None:
        """A hand gesture seen by the third eye's camera. Stop always works; the others wait while Mickey is working."""
        threading.Thread(target=self._hand_do, args=(ev,), daemon=True, name="hand-gesture").start()

    def _hand_do(self, ev: str) -> None:
        try:
            if ev == "stop":
                log.info("hand gesture: open palm, stopping")
                self.stop()
                return
            if self.busy():
                return
            if ev in ("scroll_up", "scroll_down"):
                x, y = self.p.cursor_pos()
                self.p.scroll(x, y, 0, 3 if ev == "scroll_up" else -3)
                return
            if ev == "click":
                self._hand_click()
        except Exception as e:  # noqa: BLE001
            log.warning("hand gesture %s failed: %r", ev, e)

    def _hand_click(self) -> None:
        """Pinch: click the control nearest to where the person is looking, but only if the safety gate allows it."""
        from . import hands
        from .core.types import Action, Observation
        from .agent.safety import ALLOW, GateContext
        gaze = self._eye_point()
        if gaze is None:
            return
        win = self.p.foreground_window()
        els = self.p.read_tree(win) if win is not None else []
        el = hands.snap(els, gaze)
        if el is not None:
            el.id = "gaze-target"
        if el is None or win is None:
            log.info("pinch: nothing clickable near %s", gaze)
            return
        x, y = el.center
        act = Action("click", target=el.id, point=(x, y), reason=f"Click {el.name[:40]}", source="user", confidence=1.0)
        obs = Observation(window=win, elements=[el], cursor=self.p.cursor_pos())
        v = self.agent.gate.check(act, obs, GateContext(app_known=self.store.known_app(win.key())))
        if v.decision != ALLOW:
            log.info("pinch: not clicking %s %r (%s)", el.role, el.name[:40], v.decision)
            self._say_at_pointer("I won't click that from a gesture.", "asking", ms=2500)
            return
        log.info("pinch: clicking %s %r at (%s, %s), gaze %s", el.role, el.name[:40], x, y, gaze)
        self._hand_click_until = time.monotonic() + 1.0      # this click is Mickey's: the gaze must not learn from it
        self.p.click(x, y)

    def _eye_click_watch(self, tracker) -> None:
        """While the third eye is on, each real left click of the person teaches it a little (they look where they click).
        Clicks made while Mickey is working are Mickey's, not the person's eyes, so they are skipped. Windows only for now."""
        if sys.platform != "win32":
            return
        import ctypes
        down = False
        while getattr(self, "eye_tracker", None) is tracker and tracker.running:
            now = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
            if now and not down and not self.busy() and time.monotonic() > getattr(self, "_hand_click_until", 0.0):
                try:
                    x, y = self.p.cursor_pos()
                    tracker.learn_click(x, y)
                except Exception as e:  # noqa: BLE001
                    log.debug("eye click learn: %s", e)
            down = now
            time.sleep(0.02)

    def _eye_toggle(self, on: bool) -> None:
        """Turns the third eye on (camera, then the nine dots the first time) or off. Says what happened in plain words."""
        from . import eye
        if not on:
            self._eye_stop()
            self.ui.post("eye", {"state": "off"})
            return
        self._eye_cancel = False
        root = self.ui.root
        screen = (root.winfo_screenwidth(), root.winfo_screenheight())
        tracker = None
        try:
            self.ui.post("eye", {"state": "starting", "text": "Starting the third eye… (the first time it downloads a 4 MB model)"})
            tracker = eye.GazeTracker(screen, on_gesture=self._hand_gesture if getattr(self.cfg.ui, "hand_gestures", True) else None)
            fresh = tracker.calibrated and (time.time() - eye.calibration_path().stat().st_mtime) < self.EYE_FRESH_S
            tracker.start()
            deadline = time.monotonic() + 90
            while tracker.running and tracker._feats is None and time.monotonic() < deadline and not self._eye_cancel:
                time.sleep(0.1)                              # model download, then the camera warming up
            if tracker.error:
                raise eye.EyeUnavailable(tracker.error)
            if self._eye_cancel:
                tracker.stop()
                return
            if tracker._feats is None:
                raise eye.EyeUnavailable("I can't see your face. Sit in front of the camera with some light on your face.")
            if not fresh:
                tracker.reset_calibration()
                dots = eye.calibration_dots(screen)
                for i, (x, y) in enumerate(dots, 1):
                    if self._eye_cancel:
                        tracker.stop()
                        self.ui.post("eye", {"state": "dot", "done": True})
                        return
                    self.ui.post("eye", {"state": "dot", "x": x, "y": y, "n": i, "of": len(dots)})
                    tracker.look_at(x, y)
                self.ui.post("eye", {"state": "dot", "done": True})
                if not tracker.finish_calibration():
                    raise eye.EyeUnavailable("I couldn't see your eyes at enough dots. Face the camera, add some light, and try again.")
            self.eye_tracker = tracker
            self.observer.gaze = tracker.point
            threading.Thread(target=self._eye_click_watch, args=(tracker,), daemon=True, name="eye-clicks").start()
            time.sleep(0.3)
            note = ("Third eye on · hands off: " + tracker.hands_error) if tracker.hands_error else ""
            self.ui.post("eye", {"state": "on", "text": note[:70]})
        except eye.EyeUnavailable as e:
            if tracker is not None:
                tracker.stop()
            self.ui.post("eye", {"state": "error", "text": str(e)})
        except Exception as e:  # noqa: BLE001
            log.warning("third eye failed: %r", e, exc_info=True)
            if tracker is not None:
                tracker.stop()
            self.ui.post("eye", {"state": "error", "text": "The third eye couldn't start."})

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
            self.talk.on_partial = self._words_so_far
            self.talk.warm()
        else:
            self.talk = None
        return ok

    _GREETINGS = ("Yes?", "Hi, I'm here.", "Yes, I'm listening.", "Hi! Go ahead.")

    def _say_at_pointer(self, text: str, state: str = "listening", ms: int = 0) -> None:
        """The pointer is Mickey and talks in the first person, next to your mouse arrow. (The bar is the remote control.)"""
        if self.tk_ui:
            from .ui import attitude
            self.ui.post("pointer", {"text": attitude.say(self.cfg.ui.pick_style, text), "state": state, "ms": ms})

    def _pick_ends(self, r) -> None:
        """A job that took a moment is over: the pick says so in its own style. Quick commands, stops and refusals stay quiet."""
        if not isinstance(r, dict) or not r.get("steps") or str(r.get("summary", "")).startswith(("Stopped", "Cancel")):
            return
        ok = bool(r.get("ok"))
        if ok and r.get("ms", 0) < 2000:
            return
        from .ui import attitude
        text = attitude.line(self.cfg.ui.pick_style, "done" if ok else "failed")
        if text:
            self._say_at_pointer(text, "done" if ok else "error", ms=2200)

    def _words_so_far(self, text: str, always: bool) -> None:
        """Live transcription. What YOU say is written in the Mickey bar as you say it; the pointer only ever carries what
        MICKEY says. In always-listen, the moment the wake word shows up (not when the sentence ends) the pointer answers
        "Yes?"; from then on your words go into the bar. Without the wake word it stays quiet: that is the room, not you."""
        if self.busy():
            return
        if always and self.cfg.voice.require_wake_word:
            from .voice import _wake_heard, clean_command
            if not _wake_heard(text, None):
                if self._awake() or (App._in_session(self) and App._for_me(self, text)):      # already called: these words are for Mickey
                    self.ui.post("words", {"text": text})
                return
            if not getattr(self, "_woke", False):
                self._woke = True
                self._greet = (getattr(self, "_greet", -1) + 1) % len(self._GREETINGS)
                self._say_at_pointer(self._GREETINGS[self._greet])
                self._set_awake(True)
            rest = clean_command(text, None)
            if rest:
                self.ui.post("words", {"text": rest})
            return
        self.ui.post("words", {"text": text})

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
            self._say_at_pointer("I'm listening…")
        elif state == "transcribing":
            self.ui.post("state", {"state": "thinking", "text": text})
            self._say_at_pointer("Got it, writing it down…", "thinking")
        else:
            self.state = "idle"
            self.ui.post("idle", {})
            if text:
                self.ui.post("toast", {"text": text, "ok": False})
                self._say_at_pointer("I didn't catch that." if "hear" in text or "catch" in text else text, "error", ms=2500)
            else:
                self.ui.post("pointer_hide", {})

    def _talk_text(self, text: str) -> None:
        """What was heard. By default it goes into the bar for you to check; Enter runs it."""
        self.state = "idle"
        self._say_at_pointer("Got it.", "done", ms=1200)
        if getattr(self, "speaker", None) is not None:
            self.speaker.say(speak.tidy(f"Heard: {text}"))
        from .agent import instant
        if self.cfg.ui.talk_autorun or instant.is_bare(text, is_browser=True):      # "scroll up, scroll down" needs no checking first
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

    def _track_last_window(self) -> None:
        """The chat bar is a remote control that never goes away, so it is often the window with the keyboard. Mickey's
        hands work on the last real window you were in, however the screen changes, not on the bar."""
        me = os.getpid()
        while True:
            try:
                w = self.p.foreground_window()      # None for Mickey's own (excluded) windows
                if w is not None and w.pid != me and (w.title or w.app):
                    self._last_window = w
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.3)

    def busy(self) -> bool:
        return (self._worker is not None and self._worker.is_alive()) or self.recorder.active

    def submit(self, text: str) -> None:
        """A request from the bar, the socket or the CLI."""
        text = text.strip()
        if not text or self._glide_told(text):
            return
        with self._submit_lock:
            # one task at a time, and nothing new while a recording is running: checked before *every* branch,
            # so "record …" and "replay …" can't start alongside a running task
            if self._worker is not None and self._worker.is_alive():
                # Typed while Mickey works ("no, Flipkart"): it's a correction to the running task, not a new one.
                if self.agent.interject(text):
                    return
                self.ui.post("error", {"text": "I'm still finishing the last task. A moment."})
                return
            if self.recorder.active:
                self.ui.post("error", {"text": "I'm recording. Press the hotkey to finish the recording first."})
                return
            if self._needs_setup():
                self._open_setup(text)
                return
            if self._context.get("window") is None and getattr(self, "_last_window", None) is not None:
                self._context = dict(self._context, window=self._last_window)     # typed straight into the dock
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
            self._pick_ends(r)
        return None

    def stop(self) -> None:
        self.agent.glide.stop("Stopped.")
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
            send_control({"op": "settings"}, timeout=2.0)     # opened again from the Start menu: show something, it is running
            print("mickey is already running. Use `mickey toggle` or the hotkey.")
            return 1
        self._sock_thread = threading.Thread(target=self._serve, daemon=True, name="control")
        self._sock_thread.start()
        keys = []
        for combo in (self.cfg.ui.hotkey, self.cfg.ui.hotkey_also, getattr(self.cfg.ui, "hotkey_open", "")):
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
                scale = max(1.0, self.ui.root.winfo_fpixels("1i") / 96.0)
                self._pointer = pointer.install(scale)
                if self._pointer:
                    self.ui.pick_cursor = scale          # the pick on screen is the pointer: it changes its own face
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
        if self.tk_ui:
            threading.Thread(target=self._track_last_window, daemon=True, name="last-window").start()
        if not toured and self.tk_ui and hasattr(self.ui, "dock_show"):
            self.ui.post("call", {"fn": self.ui.dock_show})     # the chat bar lives above the taskbar from now on
        elif not toured:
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
        self._mouse_lock(False)                      # never leave the mouse held behind
        self._eye_stop()                             # and the camera off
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
