"""Voice while Mickey works: a queue of spoken tasks, a wake word that learns how you say "Mickey", and the glue that
lets the always-open microphone steer a long job.

    "Mickey, add this window in this wall itself"   -> joins the queue; runs when the current task is done
    "Mickey, actually make it bigger"               -> a correction: the planner sees it on its next step
    "pause" / "Mickey, continue" / "stop"           -> hold, carry on, stop (stop also clears the queue)
    "Mickey, skip this" / "what's next" / "clear the queue"

"This" and "here" in a queued request mean what the pointer was on when you *said* it, so the screen context is captured at
that moment and travels with the task. Every queued task still goes through the same plan approval, safety gate and kill
switch as one you typed. If a task fails or is stopped, the rest of the queue is dropped (and you are told), never carried
on blindly.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .core.log import data_dir, get_logger

log = get_logger("voice_live")

MAX_QUEUE = 20


@dataclass
class QueuedTask:
    text: str
    context: dict = field(default_factory=dict)
    at: float = field(default_factory=time.time)


class TaskQueue:
    """Spoken tasks waiting their turn (first in, first out). Thread-safe, and bounded so a noisy room cannot fill it."""

    def __init__(self, limit: int = MAX_QUEUE):
        self._items: deque[QueuedTask] = deque()
        self._lock = threading.Lock()
        self.limit = limit

    def add(self, text: str, context: Optional[dict] = None) -> int:
        """Adds a task; returns how many are waiting now, or 0 if the queue is full."""
        text = " ".join((text or "").split())[:300]
        if not text:
            return 0
        with self._lock:
            if len(self._items) >= self.limit:
                return 0
            self._items.append(QueuedTask(text, dict(context or {})))
            return len(self._items)

    def pop(self) -> Optional[QueuedTask]:
        with self._lock:
            return self._items.popleft() if self._items else None

    def clear(self) -> int:
        with self._lock:
            n = len(self._items)
            self._items.clear()
            return n

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def texts(self) -> list[str]:
        with self._lock:
            return [t.text for t in self._items]


# --- a wake word that learns how you say it ---------------------------------------------------------------------------

def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


class WakeProfile:
    """The wake word as this person's voice gets written down. The speech model may write "Mickey" as "Micky", "Mikey",
    "Nikki" or "Mickie" depending on voice and accent; training with three sentences learns which spellings to accept for
    *you*, so it works for you without letting any random word wake it. Optionally an acoustic template (`WakeTemplate`)
    is stored with it. Nothing is uploaded; the profile is one small file in the data folder."""

    BASE = ("mickey", "mickie", "micky", "mikey", "mikki")
    MAX_ALIASES = 12

    def __init__(self, aliases=(), template: Optional["WakeTemplate"] = None, path: Optional[Path] = None):
        self.aliases: list[str] = []
        for a in aliases:
            self.add_alias(a)
        self.template = template
        self.path = path
        self._rx = self._compile()

    def _compile(self):
        words = "|".join(re.escape(w) for w in list(self.BASE) + self.aliases)
        return re.compile(rf"^\W*(?:[a-z]{{1,6}}[\s,.]+)?(?:{words})(?:'s)?\b", re.I)

    def add_alias(self, word: str) -> bool:
        w = re.sub(r"[^a-z]", "", (word or "").lower())
        if not 3 <= len(w) <= 10 or w in self.BASE or w in self.aliases or len(self.aliases) >= self.MAX_ALIASES:
            return False
        if _distance(w, "mickey") > 3:                  # it must still sound like the name, not be any word at all
            return False
        self.aliases.append(w)
        self._rx = self._compile()
        return True

    def matches(self, text: str) -> bool:
        return bool(self._rx.match(text or ""))

    def strip(self, text: str) -> str:
        t = (text or "").strip()
        m = self._rx.match(t)
        if m is None:
            return t
        return t[m.end():].lstrip(" \t,:.!-")

    def learn(self, heard_texts) -> list[str]:
        """Learns the spellings from sentences that start with the name. Returns the new aliases."""
        new = []
        for t in heard_texts:
            words = re.findall(r"[A-Za-z']+", t or "")[:3]
            for w in words:
                if self.add_alias(w):
                    new.append(w.lower())
        return new

    @classmethod
    def default_path(cls) -> Path:
        return data_dir() / "wake.json"

    def save(self, path: Optional[Path] = None) -> Path:
        path = Path(path or self.path or self.default_path())
        path.write_text(json.dumps({"aliases": self.aliases, "trained": time.strftime("%Y-%m-%d"),
                                    "template": self.template.to_dict() if self.template else None}), encoding="utf-8")
        self.path = path
        return path

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "WakeProfile":
        path = Path(path or cls.default_path())
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            tpl = WakeTemplate.from_dict(d["template"]) if d.get("template") else None
            return cls([a for a in d.get("aliases", []) if isinstance(a, str)], tpl, path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return cls(path=path)               # no profile yet (or a damaged one): the default wake word works


class WakeTemplate:
    """A small acoustic fingerprint of how you say the name: the average of a few recordings, compared with dynamic time
    warping on log-mel features. No neural network, a few kilobytes, runs in milliseconds. It is a second opinion to the
    spelling check (it can accept "Nikki" said exactly like your "Mickey"); it is **not** a replacement for speech-to-text,
    and how well it separates your voice from others is measured only on synthetic speech (see docs/VOICE.md)."""

    N_MELS = 24
    FRAME = 400
    HOP = 160
    WINDOW_S = 0.6

    def __init__(self, samples: list, threshold: float):
        self.samples = samples                 # each: list of feature frames (n x N_MELS)
        self.threshold = float(threshold)

    # features -------------------------------------------------------------------------------------------------
    @classmethod
    def _mel_bank(cls, rate: int = 16000):
        import numpy as np
        n_fft = 512
        hz = lambda m: 700 * (10 ** (m / 2595) - 1)       # noqa: E731
        mel = lambda f: 2595 * np.log10(1 + f / 700)      # noqa: E731
        pts = hz(np.linspace(mel(80), mel(rate / 2 - 100), cls.N_MELS + 2))
        bins = np.floor((n_fft + 1) * pts / rate).astype(int)
        bank = np.zeros((cls.N_MELS, n_fft // 2 + 1), dtype="float32")
        for i in range(cls.N_MELS):
            l, c, r = bins[i], bins[i + 1], bins[i + 2]
            for k in range(l, c):
                bank[i, k] = (k - l) / max(1, c - l)
            for k in range(c, r):
                bank[i, k] = (r - k) / max(1, r - c)
        return bank

    @classmethod
    def _logmel(cls, seg, rate: int = 16000):
        import numpy as np
        if seg.size < cls.FRAME * 3:
            return None
        win = np.hanning(cls.FRAME).astype("float32")
        bank = cls._mel_bank(rate)
        frames = []
        for i in range(0, seg.size - cls.FRAME, cls.HOP):
            spec = np.abs(np.fft.rfft(seg[i:i + cls.FRAME] * win, 512)) ** 2
            frames.append(np.log(bank @ spec + 1e-6))
        f = np.array(frames, dtype="float32")
        f -= f.mean(axis=0, keepdims=True)                 # removes the microphone and room's own colour
        return f

    @classmethod
    def _speech_start(cls, a) -> Optional[int]:
        import numpy as np
        if a.size < cls.FRAME * 2:
            return None
        env = np.array([float(np.sqrt((a[i:i + cls.FRAME] ** 2).mean())) for i in range(0, a.size - cls.FRAME, cls.HOP)])
        floor = max(0.01, float(np.percentile(env, 10)) * 3)
        above = np.nonzero(env > floor)[0]
        return int(above[0]) * cls.HOP if above.size else None

    @classmethod
    def features(cls, audio, rate: int = 16000, span: Optional[tuple] = None):
        """Log-mel frames of the name: the clip `span` (start, end seconds) when it is known, otherwise the first
        `WINDOW_S` seconds from where the speech starts."""
        import numpy as np
        a = np.asarray(audio, dtype="float32")
        if span is not None:
            return cls._logmel(a[max(0, int((span[0] - 0.04) * rate)):int((span[1] + 0.04) * rate)], rate)
        start = cls._speech_start(a)
        if start is None:
            return None
        return cls._logmel(a[start:start + int(cls.WINDOW_S * rate)], rate)

    @staticmethod
    def dtw(a, b) -> float:
        import numpy as np
        n, m = len(a), len(b)
        cost = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).mean(axis=2)).tolist()
        inf = float("inf")
        prev = [0.0] + [inf] * m
        for i in range(1, n + 1):
            cur = [inf] + [0.0] * m
            ci = cost[i - 1]
            for j in range(1, m + 1):
                cur[j] = ci[j - 1] + min(prev[j], cur[j - 1], prev[j - 1])
            prev = cur
        return float(prev[m] / (n + m))

    @classmethod
    def fit(cls, recordings: list, rate: int = 16000, spans: Optional[list] = None, slack: float = 1.2) -> Optional["WakeTemplate"]:
        """`spans`: where the name is in each recording (seconds), from the speech model's word timings. Without them each
        recording's first 0.6 s is used, which includes whatever followed the name and makes the template loose."""
        spans = spans or [None] * len(recordings)
        feats = [f for f in (cls.features(r, rate, sp) for r, sp in zip(recordings, spans)) if f is not None]
        if len(feats) < 2:
            return None
        n = len(feats)
        dist = {(i, j): cls.dtw(feats[i], feats[j]) for i in range(n) for j in range(i + 1, n)}
        d = lambda i, j: dist[(min(i, j), max(i, j))]      # noqa: E731
        nearest = [min(d(i, j) for j in range(n) if j != i) for i in range(n)]
        floor = max(min(nearest), 0.05)
        keep = [i for i in range(n) if nearest[i] <= 4 * floor] if n >= 3 else list(range(n))     # a clip far from all the others is a bad take
        if len(keep) < 2:
            keep = list(range(n))
        within = [d(i, j) for i in keep for j in keep if i < j]
        return cls(feats, max(max(within) * slack, 0.05))      # every take is a template; the margin comes from the consistent ones

    def score(self, audio, rate: int = 16000) -> Optional[float]:
        """How close the opening of `audio` is to the name: the best match of the template slid over the first 1.6 s of
        speech (lower is closer)."""
        import numpy as np
        a = np.asarray(audio, dtype="float32")
        start = self._speech_start(a)
        if start is None:
            return None
        seg = a[max(0, start - int(0.1 * rate)):start + int(1.6 * rate)]
        f = self._logmel(seg, rate)
        if f is None:
            return None
        best = None
        for s in self.samples:
            L = len(s)
            if len(f) < L:
                d = self.dtw(f, s)
                best = d if best is None else min(best, d)
                continue
            for off in range(0, len(f) - L + 1, 3):
                w = f[off:off + L] - f[off:off + L].mean(axis=0, keepdims=True)
                d = self.dtw(w, s)
                best = d if best is None else min(best, d)
        return best

    def matches(self, audio, rate: int = 16000) -> bool:
        sc = self.score(audio, rate)
        return sc is not None and sc <= self.threshold

    def to_dict(self) -> dict:
        return {"threshold": self.threshold, "samples": [[[round(float(x), 3) for x in row] for row in s] for s in self.samples]}

    @classmethod
    def from_dict(cls, d: dict) -> "WakeTemplate":
        import numpy as np
        return cls([np.array(s, dtype="float32") for s in d["samples"]], float(d["threshold"]))


def _name_span(transcriber, audio) -> Optional[tuple]:
    """Where the name is in a recording, from the speech model's word timings (None if it cannot say)."""
    fn = getattr(transcriber, "transcribe_words", None)
    if not callable(fn):
        return None
    try:
        for word, start, end in fn(audio):
            if _distance(re.sub(r"[^a-z]", "", word.lower()), "mickey") <= 3:
                return (start, end)
    except Exception as e:  # noqa: BLE001 -- the template just becomes looser without it
        log.debug("word timings failed: %s", e)
    return None


def train_wake(transcriber, record: Callable[[], object], say: Callable[[str], None] = print, n: int = 3) -> WakeProfile:
    """Trains the wake word from `n` sentences that each start with "Mickey" (for example "Mickey, open Notepad"). It
    learns how the speech model writes your "Mickey" and keeps an acoustic template of it. Say it the way you will really
    say it: from a distance, a little fast, tired."""
    prompts = ["Mickey, open Notepad", "Hey Mickey, scroll down", "Mickey, what are you doing?", "Mickey, add this here",
               "Mickey, stop"]
    prof = WakeProfile.load()
    heard, audio = [], []
    tries = 0
    while len(heard) < n and tries < n + 3:
        tries += 1
        say(f"Sentence {len(heard) + 1} of {n}: say \"{prompts[len(heard) % len(prompts)]}\"")
        a = record()
        if a is None or len(a) == 0:
            say("I didn't hear anything. Try again.")
            continue
        t = (transcriber.transcribe(a) or "").strip()
        first = re.findall(r"[A-Za-z']+", t)[:3]
        if not any(_distance(w.lower().strip("'"), "mickey") <= 3 for w in first):
            say(f"I heard {t!r}, which doesn't sound like the name. Try again, clearly.")
            continue
        heard.append(t)
        audio.append(a)
        say(f"Heard: {t!r}")
    new = prof.learn(heard)
    spans = [_name_span(transcriber, a) for a in audio]
    tpl = WakeTemplate.fit(audio, spans=spans if all(spans) else None) if len(audio) >= 2 else None
    if tpl is not None:
        prof.template = tpl
    prof.save()
    say(f"Learned {len(new)} new spelling(s): {', '.join(new) or 'none (it already heard you correctly)'}."
        + (" Saved your voice template too." if tpl else ""))
    return prof


# --- the glue: queue + steering + (optionally) a microphone that is open only while Mickey works -----------------------

class Companion:
    """Connects the voice session to an agent. It owns the queue and decides what each spoken thing means; the app (or the
    CLI loop) owns running tasks.

    `run_task(text, context) -> dict` runs one task and returns the agent's result. `after_task(result)` is what
    to call when one ends: it returns the next queued task to run, or None. After a failure or a stop it drops the rest of
    the queue (and says so), unless you said "skip", which stops only the current task."""

    def __init__(self, agent, queue: Optional[TaskQueue] = None, on_event: Optional[Callable[[str, str], None]] = None):
        self.agent = agent
        self.queue = queue or TaskQueue()
        self.on_event = on_event or (lambda kind, text: None)
        self._skip = False
        self._lock = threading.Lock()
        self._listening = False
        self._thread: Optional[threading.Thread] = None
        self._session = None

    # what the voice session calls ----------------------------------------------------------------------------
    def capture_context(self) -> dict:
        """What "this" means right now: the window, what the pointer is on and any selection."""
        try:
            return dict(self.agent.observer.snapshot_context())
        except Exception as e:  # noqa: BLE001 -- the queue works without it; "this" just becomes less precise
            log.debug("context capture failed: %s", e)
            return {}

    def enqueue(self, text: str) -> int:
        n = self.queue.add(text, self.capture_context())
        if n == 0:
            self.on_event("busy", "The queue is full (20 tasks). Say \"clear the queue\" or wait for some to finish.")
        else:
            self.agent.audit.write("voice_queue", text=text[:120], waiting=n)
            self.on_event("queued", f"Added: {text!r}. {n} waiting after this one." if n > 1 else f"Added: {text!r}. It's next.")
        return n

    def stop_all(self) -> None:
        """Voice "stop": ends the current task and forgets the rest, so a stopped job never carries on by itself."""
        dropped = self.queue.clear()
        self.agent.kill.trip("you said stop")
        if dropped:
            self.on_event("dropped", f"Stopped. I also dropped {dropped} waiting task(s).")

    def skip(self) -> None:
        self._skip = True
        self.agent.kill.trip("you said skip")

    def clear_queue(self) -> int:
        n = self.queue.clear()
        self.on_event("dropped", f"Cleared {n} waiting task(s)." if n else "Nothing was waiting.")
        return n

    def queue_text(self) -> str:
        items = self.queue.texts()
        if not items:
            return "Nothing is waiting."
        listing = "; ".join(f"{i + 1}. {t[:60]}" for i, t in enumerate(items[:5]))
        return f"{len(items)} waiting: {listing}" + (" …" if len(items) > 5 else "")

    def status_text(self) -> str:
        base = self.agent.status_text()
        n = len(self.queue)
        return base + (f" {n} more waiting." if n else "")

    # what the app / loop calls --------------------------------------------------------------------------------
    def after_task(self, result: Optional[dict]) -> Optional[QueuedTask]:
        """Called when a task has ended. Returns the next one to run, or None."""
        ok = isinstance(result, dict) and bool(result.get("ok"))
        skipped, self._skip = self._skip, False
        with self._lock:
            if not ok and not skipped:
                dropped = self.queue.clear()
                if dropped:
                    self.on_event("dropped", f"That task didn't finish, so I dropped the {dropped} waiting after it.")
                return None
            nxt = self.queue.pop()
            if nxt is None:
                self._listening = False
            return nxt

    def wire(self, session_cls, transcriber, **kw):
        """Builds the voice session whose commands this companion handles."""
        s = session_cls(transcriber, on_command=kw.pop("on_command"), on_stop=self.stop_all, on_event=self.on_event,
                        on_interject=self.agent.interject, on_pause=self.agent.pause, on_resume=self.agent.resume,
                        on_status=self.status_text, on_queue=self.enqueue, on_queue_list=self.queue_text,
                        on_queue_clear=self.clear_queue, on_skip=self.skip, **kw)
        self._session = s
        return s

    # the microphone that is open only while Mickey works -------------------------------------------------------
    def listen_while_working(self, session) -> None:
        """Opens the microphone now (on its own thread) and keeps it open until the task and its queue are done."""
        with self._lock:
            if self._listening:
                return
            self._listening = True
        self._session = session
        self.on_event("mic_on", "Microphone is open while I work. Say \"Mickey, ...\" or \"stop\".")

        def run():
            try:
                while True:
                    session.step()
                    with self._lock:
                        if not self._listening and not len(self.queue):
                            break
            except Exception as e:  # noqa: BLE001 -- a microphone problem must never stop the work itself
                self.on_event("error", f"Voice stopped: {type(e).__name__}: {e}")
            finally:
                with self._lock:
                    self._listening = False
                self.on_event("mic_off", "Microphone is closed.")
        self._thread = threading.Thread(target=run, name="mickey-voice-companion", daemon=True)
        self._thread.start()

    @property
    def listening(self) -> bool:
        return self._listening


# --- the template as a gate in front of the speech model ----------------------------------------------------------------

class TemplateGate:
    """Decides, from the sound alone and in milliseconds, whether a recording could start with the name. When it clearly
    does not, the speech model is never run on it: less CPU, and what you say in the room never reaches the model.

    Three outcomes for a recording: **clearly not** (score above `margin` times the template's own limit: dropped without
    transcribing), **maybe** (transcribed, and the words must contain the wake word), **strong match** (at or under the
    limit: transcribed, and accepted as the wake word even if the model wrote a different first word, which is then
    replaced by "Mickey"). Used only while idle; while a task runs everything is transcribed, because "stop" and "pause"
    need no wake word."""

    def __init__(self, template: "WakeTemplate", margin: float = 2.5):
        self.template, self.margin = template, margin
        self.last_score: Optional[float] = None
        self.stats = {"dropped": 0, "transcribed": 0, "strong": 0}

    def allows(self, audio) -> bool:
        sc = self.template.score(audio)
        self.last_score = sc
        if sc is None or sc > self.template.threshold * self.margin:
            self.stats["dropped"] += 1
            return False
        self.stats["transcribed"] += 1
        self.stats["strong"] += sc <= self.template.threshold
        return True

    @property
    def strong(self) -> bool:
        return self.last_score is not None and self.last_score <= self.template.threshold


def make_hear(transcriber, profile: "WakeProfile", busy_fn: Callable[[], bool], max_s: float = 12.0, fast: bool = True):
    """The listening function for a VoiceSession: speculative transcription (`hear_fast`) plus, when a voice template
    is trained, the gate above while idle. The returned function has `.gate` (or None) for the counts."""
    from .voice import hear_fast
    gate = TemplateGate(profile.template) if profile is not None and profile.template is not None else None

    def hear() -> str:
        use = gate is not None and not busy_fn()
        text = hear_fast(transcriber, max_s=max_s, gate=gate.allows if use else None) if fast else ""
        if use and text and gate.strong and not (profile and profile.matches(text)):
            words = text.split(None, 1)                       # the model wrote another name for what you said: it was "Mickey"
            text = "Mickey, " + (words[1] if len(words) > 1 else "")
        return text
    hear.gate = gate
    return hear
