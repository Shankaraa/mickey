"""Hold to talk: hold the talk hotkey, say what you want, let go. Mickey shows a level meter while it listens, turns the
speech into text on this computer, and puts the text in the bar at your pointer. Enter runs it, like anything typed.

    Hold Ctrl+Shift+M (ui.talk_hotkey) ── Listening, meter moves ── let go ── "Heard: open the File menu" in the bar

Why the text lands in the bar rather than running at once: speech-to-text mishears, and a misheard "delete" must never
act. You see the words and press Enter (or fix them). `ui.talk_autorun = true` skips that and submits straight away; the
plan preview, the safety gate and the kill switch still apply exactly as for typed requests.

Holding is detected by polling the key while it is down (Windows: GetAsyncKeyState). Where that isn't possible (Linux
today), the same hotkey toggles: press to start, press again to stop. Either way recording stops by itself after
`max_s` seconds, and audio never leaves this computer (faster-whisper runs locally) and is never written to disk.

Everything hardware-shaped (the microphone stream, the key state, the transcriber) is injected, so this is unit tested
without a microphone. The speech engine and the text clean-up come from `voice.py`.
"""

from __future__ import annotations

import math
import sys
import threading
import time
from typing import Callable, Optional

from .core.log import get_logger

log = get_logger("talk")

SAMPLE_RATE = 16000
BLOCK = 480                 # 30 ms of audio per callback
FLOOR_DB = -60.0            # silence on the meter
METER_HZ = 30               # how often the overlay hears about the level


def voice_installed() -> bool:
    """True when the optional voice libraries are importable (without importing them, which is slow)."""
    import importlib.util
    return all(importlib.util.find_spec(m) is not None for m in ("faster_whisper", "sounddevice"))


# ------------------------------------------------------------------------------------------------ the meter
def rms_db(block, floor_db: float = None) -> float:
    """Loudness of one block of float audio in dBFS (0 = full scale), floored at FLOOR_DB."""
    import numpy as np
    lo = FLOOR_DB if floor_db is None else floor_db
    a = np.asarray(block, dtype=np.float64).reshape(-1)
    if a.size == 0:
        return lo
    r = float(np.sqrt(np.mean(a * a)))
    return max(lo, 20.0 * math.log10(r)) if r > 0 else lo


class LevelMeter:
    """Maps loudness to 0..1 for the overlay, quick to rise and slow to fall, the way a VU meter feels right."""

    def __init__(self, attack: float = 0.6, release: float = 0.15):
        self.attack, self.release = attack, release
        self.level = 0.0

    def update(self, block) -> float:
        target = (rms_db(block) - FLOOR_DB) / -FLOOR_DB      # -60 dB → 0, 0 dB → 1
        target = max(0.0, min(1.0, target))
        k = self.attack if target > self.level else self.release
        self.level += (target - self.level) * k
        return self.level


# ------------------------------------------------------------------------------------------------ the microphone
def _sounddevice_stream(callback):
    """A started-on-enter microphone stream calling `callback(block)` with mono float32 blocks."""
    try:
        import sounddevice as sd
    except ImportError as e:
        from .voice import VoiceUnavailable
        raise VoiceUnavailable('Voice needs sounddevice. Install it with: pip install -e ".[voice]"') from e
    return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=BLOCK,
                          callback=lambda data, frames, t, status: callback(data[:, 0].copy()))


class Recording:
    """Collects audio blocks from a stream until stopped, reporting the level as it goes."""

    def __init__(self, on_level: Callable[[float], None], stream_factory=None, max_s: float = 30.0):
        self._blocks: list = []
        self._meter = LevelMeter()
        self._on_level = on_level
        self._last_level = 0.0
        self._max_blocks = int(max_s * SAMPLE_RATE / BLOCK)
        self.full = threading.Event()
        self._stream = (stream_factory or _sounddevice_stream)(self._take)
        self._stream.__enter__()
        self.started = time.monotonic()

    def _take(self, block) -> None:
        if self.full.is_set():
            return
        self._blocks.append(block)
        lv = self._meter.update(block)
        now = time.monotonic()
        if now - self._last_level >= 1.0 / METER_HZ:
            self._last_level = now
            try:
                self._on_level(lv)
            except Exception:  # noqa: BLE001 -- a UI hiccup must not stop the recording
                pass
        if len(self._blocks) >= self._max_blocks:
            self.full.set()

    def stop(self):
        """Stops the stream and returns all audio as one float32 numpy array."""
        try:
            self._stream.__exit__(None, None, None)
        except Exception as e:  # noqa: BLE001
            log.debug("closing the microphone: %s", e)
        import numpy as np
        if not self._blocks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate([np.asarray(b, dtype=np.float32).reshape(-1) for b in self._blocks])

    @property
    def seconds(self) -> float:
        return sum(len(b) for b in self._blocks) / SAMPLE_RATE


# ------------------------------------------------------------------------------------------------ the key
def key_down_probe(combo: str) -> Optional[Callable[[], bool]]:
    """A function that says whether the combo's main key is still held, or None where that can't be read."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from .platform.base import parse_combo
        from .platform.windows import _vk_for
        vk = _vk_for(parse_combo(combo)[-1])
        get = ctypes.windll.user32.GetAsyncKeyState
        return lambda: bool(get(vk) & 0x8000)
    except Exception as e:  # noqa: BLE001 -- toggle mode works everywhere
        log.debug("no key-state probe for %s: %s", combo, e)
        return None


# ------------------------------------------------------------------------------------------------ the controller
class Talk:
    """Hold-to-talk. `pressed()` is the hotkey callback. Results come back through the callbacks:
    on_state("listening" | "transcribing" | "idle", text), on_level(0..1), on_text(request) or on_state("idle", why)."""

    MIN_S = 0.35            # shorter than this is a tap, not speech

    def __init__(self, on_state: Callable[[str, str], None], on_level: Callable[[float], None],
                 on_text: Callable[[str], None], transcriber_factory: Optional[Callable[[], object]] = None,
                 stream_factory=None, key_down: Optional[Callable[[], bool]] = None, max_s: float = 30.0,
                 poll_s: float = 0.025, language: str = "en"):
        self.on_state, self.on_level, self.on_text = on_state, on_level, on_text
        self.language = language
        self._factory = transcriber_factory or _default_transcriber
        self._stream_factory = stream_factory
        self.key_down = key_down
        self.max_s = max_s
        self.poll_s = poll_s
        self._rec: Optional[Recording] = None
        self._lock = threading.Lock()
        self._tr = None
        self._tr_lock = threading.Lock()
        self.busy = threading.Event()        # set from press until the text is delivered
        self.on_partial: Optional[Callable[[str, bool], None]] = None   # (words so far, in always-listen) while you talk

    @property
    def listening(self) -> bool:
        return self._rec is not None

    def warm(self) -> None:
        """Loads the speech model in the background, so the first request doesn't wait for it."""
        threading.Thread(target=self._transcriber, daemon=True, name="talk-warm").start()

    def _transcriber(self):
        with self._tr_lock:
            if self._tr is None:
                self._tr = self._factory()
            return self._tr

    def pressed(self) -> None:
        """The hotkey went down. Starts listening, or (toggle mode, or a second press) stops."""
        with self._lock:
            if self._rec is not None:
                rec, self._rec = self._rec, None
            elif self.busy.is_set():
                return                       # still transcribing the last one
            else:
                rec = None
                try:
                    self._rec = Recording(self.on_level, self._stream_factory, self.max_s)
                except Exception as e:  # noqa: BLE001 -- no microphone, no library: say so, once
                    self.on_state("idle", str(e) or "I couldn't use the microphone.")
                    return
                self.busy.set()
                hint = "release to stop" if self.key_down else "press again to stop"
                self.on_state("listening", f"Listening… {hint}")
                threading.Thread(target=self._watch, args=(self._rec,), daemon=True, name="talk-watch").start()
        if rec is not None:
            self._finish(rec)

    def _watch(self, rec: Recording) -> None:
        """Stops when the key is let go (if it can be read), when the time cap is hit, or when pressed() stops it."""
        released = 0
        while True:
            time.sleep(self.poll_s)
            with self._lock:
                if self._rec is not rec:
                    return                   # pressed() already stopped it
                done = rec.full.is_set() or time.monotonic() - rec.started > self.max_s
                if self.key_down is not None and not done:
                    released = released + 1 if not self.key_down() else 0
                    done = released >= 2     # two polls in a row: not a bounce
                if not done:
                    continue
                self._rec = None
            self._finish(rec)
            return

    def _finish(self, rec: Recording) -> None:
        audio = rec.stop()
        self.on_level(0.0)
        if len(audio) < self.MIN_S * SAMPLE_RATE:
            self.busy.clear()
            self.on_state("idle", "Hold the key while you talk.")
            return
        self.on_state("transcribing", "Got it, writing it down…")
        threading.Thread(target=self._transcribe, args=(audio,), daemon=True, name="talk-stt").start()

    def _transcribe(self, audio) -> None:
        from .languages import clean_for
        try:
            text = clean_for(self._transcriber().transcribe(audio), self.language)
        except Exception as e:  # noqa: BLE001
            log.warning("transcription failed: %s", e)
            self.busy.clear()
            self.on_state("idle", f"I couldn't turn that into text: {e}")
            return
        self.busy.clear()
        if text:
            self.on_text(text)
        else:
            self.on_state("idle", "I didn't catch that. Try again a little closer to the microphone.")

    # -------------------------------------------------------------------------------------------- always listen
    _always = None

    @property
    def always(self) -> bool:
        return self._always is not None and self._always.running

    def _stt(self, audio) -> str:
        from .languages import clean_for
        audio = lift_quiet(audio)
        return clean_for(self._transcriber().transcribe(audio), self.language)

    def _detector(self):
        return speech_detector if self._stream_factory is None else None       # only for the real microphone

    # -------------------------------------------------------------------------------------------- one tap
    _tap = None

    @property
    def tap_listening(self) -> bool:
        return self._tap is not None and self._tap.running

    def tap_start(self, timeout: float = 12.0) -> bool:
        """A tap on the mic: listen to ONE request, stop when you stop talking (no key to hold), then hand the text on.
        False if the microphone can't be opened or something is already being heard."""
        if self.tap_listening or self.busy.is_set() or self.always:
            return False

        stt = self._stt

        def done(text: str) -> None:
            self._tap = None
            self.busy.clear()
            self.on_level(0.0)
            if text.strip():
                self.on_text(text.strip())
            else:
                self.on_state("idle", "I didn't hear anything. Tap the mic and try again.")

        self.busy.set()
        try:
            self._tap = Listener(stt, done, self.on_level, self._stream_factory, once=True, timeout=timeout,
                                 on_final=lambda: self.on_state("transcribing", "Got it, writing it down…"),
                                 on_partial=lambda t: self.on_partial and self.on_partial(t, False),
                                 detector=self._detector())
        except Exception as e:  # noqa: BLE001 -- no microphone, no library: say so
            self._tap = None
            self.busy.clear()
            self.on_state("idle", str(e) or "I couldn't use the microphone.")
            return False
        self.on_state("listening", "Listening… just talk")
        return True

    def tap_cancel(self) -> None:
        """A second tap while listening: stop, hear nothing."""
        t, self._tap = self._tap, None
        if t is not None:
            t.stop()
        self.busy.clear()
        self.on_level(0.0)
        self.on_state("idle", "")

    def _stt_raw(self, audio) -> str:
        """Like _stt but the wake word is kept in: always-listen needs to hear "Mickey" to know it was called."""
        audio = lift_quiet(audio)
        tr = self._transcriber()
        try:
            return tr.transcribe(audio, clean=False)
        except TypeError:                                   # an engine that never strips the name anyway
            return tr.transcribe(audio)

    def _stt_hinted(self, audio) -> str:
        from .voice import COMMAND_HINT
        try:
            return self._transcriber().transcribe(lift_quiet(audio), hint=COMMAND_HINT).strip()
        except TypeError:                                   # another engine: it takes no hints
            return ""

    def _stt_command(self, audio) -> str:
        from .agent import instant
        from .voice import _heard_as, _wake_heard, clean_command
        text = _heard_as(Talk._stt_hinted(self, audio))
        called = _wake_heard(text) and not clean_command(text)              # just its name: the bar may glow
        return text if called or instant.only_looks(text) else ""

    def always_start(self, on_text: Callable[[str], None], quick: Optional[Callable[[str], bool]] = None,
                     on_busy: Optional[Callable[[str], bool]] = None) -> bool:
        """Always listen: the microphone stays open and every sentence comes back through on_text, until always_stop().
        False if the microphone can't be opened."""
        self.always_stop()
        check = None
        if self._stream_factory is None:             # the real microphone: also listen to what the speakers are doing
            from . import speakers
            w = speakers.watch()
            check = w.playing
            if not w.available:
                log.warning("can't read the speaker level here, so a video or call can't be told apart from you")
        try:
            self._always = Listener(self._stt_raw, on_text, self.on_level, self._stream_factory,
                                    on_partial=lambda t: self.on_partial and self.on_partial(t, True), speaker_check=check, quick=quick,
                                    second=self._stt_command if quick is not None else None, detector=self._detector(),
                                    on_busy=on_busy, hinted=self._stt_hinted)
        except Exception as e:  # noqa: BLE001
            log.warning("always listen unavailable: %s", e)
            self._always = None
            return False
        return True

    def always_stop(self) -> None:
        a, self._always = self._always, None
        if a is not None:
            a.stop()
            self.on_level(0.0)

    def always_pause(self, paused: bool) -> None:
        """While Mickey works, what is heard is dropped (it would otherwise hear itself, or a half-finished thought)."""
        if self._always is not None:
            (self._always.paused.set if paused else self._always.paused.clear)()

    def listen_for_yes(self, on_answer: Callable[[bool], None], timeout: float = 6.0) -> bool:
        """Listens for one short answer (up to `timeout` s) and calls on_answer(True) only for a clear yes."""
        try:
            Listener(self._stt, lambda t: on_answer(is_yes(t)), None, self._stream_factory, once=True, timeout=timeout,
                     detector=self._detector())
        except Exception as e:  # noqa: BLE001
            log.debug("no spoken answer: %s", e)
            return False
        return True


# ------------------------------------------------------------------------------------------------ always listen
YES = ("yes", "yeah", "yep", "yup", "sure", "ok", "okay", "please", "go ahead", "keep listening", "do it", "of course")


def is_yes(text: str) -> bool:
    """Did the answer mean yes? Plain words only: anything unclear is a no, so Mickey never starts listening by mistake."""
    import re
    t = " " + re.sub(r"[^a-z ]+", " ", (text or "").lower()) + " "
    if any(f" {w} " in t for w in ("no", "nope", "not now", "don't", "dont", "stop", "cancel")):
        return False
    return any(f" {w} " in t for w in YES)


def lift_quiet(audio, target: float = 0.7):
    """A laptop microphone array is quiet: the model does badly on a soft voice. Brings the loudest part up to `target`
    (never more than 30x, so room hiss is not turned into speech)."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float32).reshape(-1)
    peak = float(np.abs(a).max()) if a.size else 0.0
    if 1e-4 < peak < target:
        a = np.clip(a * min(target / peak, 30.0), -1.0, 1.0)
    return a


class SpeechDetector:
    """How likely it is that the sound coming in right now is somebody talking (0..1), from the small detector that comes with
    faster-whisper. Loudness alone can't tell a voice from a key press, a chair or a fan, and each of those used to restart
    the wait for the end of your sentence. Runs on this computer, about 30 times a second; keeps no sound."""

    CHUNK, BEFORE = 512, 64             # what the detector was made for: 32 ms at a time, plus the 4 ms before it

    def __init__(self, session=None):
        import numpy as np
        if session is None:
            from faster_whisper.vad import get_vad_model
            session = get_vad_model().session
        self._np, self._session = np, session
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._last = np.zeros(self.BEFORE, dtype=np.float32)
        self._wait = np.zeros(0, dtype=np.float32)
        self._peak = 0.0
        self.p = 0.0

    def __call__(self, block) -> float:
        np = self._np
        b = np.asarray(block, dtype=np.float32).reshape(-1)
        self._peak = max(self._peak * 0.995, float(np.abs(b).max()) if b.size else 0.0)       # halves in about 4 s
        self._wait = np.concatenate([self._wait, b])
        while len(self._wait) >= self.CHUNK:
            x, self._wait = self._wait[:self.CHUNK], self._wait[self.CHUNK:]
            gain = min(30.0, max(1.0, 0.5 / max(self._peak, 1e-4)))        # a laptop microphone is quiet
            chunk = np.clip(np.concatenate([self._last, x]) * gain, -1.0, 1.0)[None, :]
            self._last = x[-self.BEFORE:]
            out, self._h, self._c = self._session.run(None, {"input": chunk, "h": self._h, "c": self._c})
            self.p = float(np.asarray(out).reshape(-1)[-1])
        return self.p


def speech_detector() -> Optional[SpeechDetector]:
    """None where it can't be loaded: then loudness alone decides, as before."""
    try:
        d = SpeechDetector()
        import numpy as np
        d(np.zeros(SpeechDetector.CHUNK, dtype=np.float32))
        return d
    except Exception as e:  # noqa: BLE001
        log.warning("no speech detector (%r): going by loudness alone", e)
        return None


class Segmenter:
    """Cuts a continuous microphone stream into utterances: speech starts when a block is clearly louder than the room's
    background, and ends after `silence_s` of quiet. A short pre-roll keeps the first syllable. Feed it blocks; it hands
    back one float32 array per utterance (or None)."""

    def __init__(self, start_db: float = -62.0, margin_db: float = 12.0, silence_s: float = 0.8, min_s: float = 0.2,
                 max_s: float = 15.0, preroll_s: float = 0.3, warm_s: float = 0.6):
        self.start_db, self.margin_db = start_db, margin_db
        per = SAMPLE_RATE / BLOCK
        self.silence_n, self.min_n, self.max_n = int(silence_s * per), int(min_s * per), int(max_s * per)
        self.pre_n = max(1, int(preroll_s * per))
        self.floor = -55.0             # the room's background: the quiet end of the last few seconds, whatever Mickey was doing
        self._hist: list = []
        self._hist_n = int(5.0 * per)
        self._since = 0
        self._pre: list = []
        self._speech: list = []
        self._quiet = 0
        self._voiced = 0
        self.last_voiced = 0              # how much voice was in the utterance handed back last
        self.sure_n = int(0.33 * per)     # a pause this long may already be the end of a short command
        self.quick_n = self.sure_n        # when to start writing it down: earlier with a speech detector (Listener)
        self._warm = int(warm_s * per)    # the first 0.6 s only listens to the room, so a fan is never mistaken for a voice

    def _learn(self, db: float) -> None:
        """The background level is the quiet fifth of the last 5 s. It follows a fan or a noisy mic up and down by itself,
        so steady noise never counts as speech for long, and a silence after speech is silence however loud the room is."""
        self._hist.append(db)
        del self._hist[:-self._hist_n]
        self._since += 1
        if (len(self._hist) >= self._hist_n // 5 and self._since >= 5) or (self._warm > 0 and len(self._hist) >= 8 and self._since >= 4):
            self._since = 0
            srt = sorted(self._hist)
            self.floor = srt[len(srt) // 5]

    VOICE = 0.35                          # the detector's chance that this is a voice; the model itself needs 0.5

    def feed(self, block, voice: Optional[float] = None):
        """`voice`: how likely this block is speech (SpeechDetector). None: loudness alone decides."""
        db = rms_db(block, -90.0)           # a very quiet microphone sits below the meter's -60 dB floor
        self._learn(db)
        if self._warm > 0 and not self._speech:
            self._warm -= 1
            self._pre = (self._pre + [block])[-self.pre_n:]
            return None
        loud = db > max(self.start_db, self.floor + self.margin_db)
        if self._speech:
            loud = db > self.floor + self.margin_db * 0.6          # inside a sentence: anything clearly above the room still counts
        if voice is not None and voice < self.VOICE:
            loud = False                                           # loud, but a key press or a chair, not a voice
        if not self._speech:
            if not loud:
                self._pre = (self._pre + [block])[-self.pre_n:]
                return None
            self._speech, self._pre, self._quiet, self._voiced = self._pre + [block], [], 0, 1
            return None
        self._speech.append(block)
        if loud:
            self._quiet, self._voiced = 0, self._voiced + 1
        else:
            self._quiet += 1
        if self._quiet >= self.silence_n or len(self._speech) >= self.max_n:
            blocks, voiced = self._speech, self._voiced
            self.last_voiced = voiced
            self._speech, self._quiet, self._voiced = [], 0, 0
            if voiced < self.min_n:
                return None                                       # a cough, a click: not speech
            import numpy as np
            return np.concatenate([np.asarray(b, dtype=np.float32).reshape(-1) for b in blocks])
        return None

    def pause(self):
        """What has been said so far, once, when a short utterance (up to 6 s) has just gone quiet. The utterance goes on
        unless taken() is called."""
        if not self._speech or self._quiet != self.quick_n or self._voiced < self.min_n or len(self._speech) > 6 * SAMPLE_RATE / BLOCK:
            return None
        import numpy as np
        return np.concatenate([np.asarray(b, dtype=np.float32).reshape(-1) for b in self._speech])

    def taken(self) -> None:
        self._pre = self._speech[-min(self.pre_n, self._quiet):]
        self._speech, self._quiet, self._voiced = [], 0, 0


class Listener:
    """Keeps the microphone open and turns each utterance into text, until stopped: `on_text(text)` for every one.
    `once=True` stops after the first utterance or after `timeout` seconds (then on_text gets "")."""

    def __init__(self, transcribe: Callable, on_text: Callable[[str], None], on_level: Optional[Callable[[float], None]] = None,
                 stream_factory=None, once: bool = False, timeout: float = 0.0, segmenter: Optional[Segmenter] = None,
                 on_partial: Optional[Callable[[str], None]] = None, partial_s: float = 0.35,
                 on_final: Optional[Callable[[], None]] = None,
                 speaker_check: Optional[Callable[[float], Optional[bool]]] = None,
                 quick: Optional[Callable[[str], bool]] = None, second: Optional[Callable] = None,
                 detector: Optional[Callable] = None, on_busy: Optional[Callable[[str], bool]] = None,
                 hinted: Optional[Callable] = None):
        import queue
        self._early = None                      # (how much voice, the words): written down in the pause, so not needed twice
        self.on_busy = on_busy                  # (text) -> True if it was for the running task ("stop"): the one thing heard while paused
        self.hinted = hinted                    # (audio) -> text: another try at a word as short as "stop"
        self.detector = None                    # (block) -> 0..1, is this a voice? None: loudness alone decides
        self._make_detector = detector          # () -> the above; made on the listening thread, so the mic opens at once
        self.second = second                    # (audio) -> text: another try at a single short word that made no sense, or ""
        self.quick = quick                      # (text) -> True if these words are complete as they are: act without waiting out the
        #                                         whole pause; or the seconds of quiet it takes to be sure of them
        self.speaker_check = speaker_check       # (seconds) -> True if the computer's own speakers were playing meanwhile
        self._transcribe, self.on_text, self.on_level = transcribe, on_text, on_level
        self.on_partial, self.partial_s, self._last_partial, self.on_final = on_partial, partial_s, 0.0, on_final
        self.once, self.timeout = once, timeout
        self.seg = segmenter or Segmenter(warm_s=0.0 if once else 0.6)     # a tap is you pressing a button: no warm-up
        self.paused = threading.Event()          # while set, what is heard is dropped (Mickey is busy working)
        self._q: "queue.Queue" = queue.Queue()
        self._stop = threading.Event()
        self._meter = LevelMeter()
        self._last_level = 0.0
        self._stream = (stream_factory or _sounddevice_stream)(self._q.put)
        self._stream.__enter__()
        self.started = time.monotonic()
        self._thread = threading.Thread(target=self._run, daemon=True, name="talk-always")
        self._thread.start()

    @property
    def running(self) -> bool:
        return not self._stop.is_set()

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        try:
            self._stream.__exit__(None, None, None)
        except Exception as e:  # noqa: BLE001
            log.debug("closing the microphone: %s", e)

    def _level(self, block) -> None:
        if self.on_level is None:
            return
        lv = self._meter.update(block)
        now = time.monotonic()
        if now - self._last_level >= 1.0 / METER_HZ:
            self._last_level = now
            try:
                self.on_level(lv)
            except Exception:  # noqa: BLE001
                pass

    def _run(self) -> None:
        import queue
        if self._make_detector is not None:
            self.detector = self._make_detector()
        if self.detector is not None:            # start on the words early; by the time they are there, the pause is long enough
            self.seg.quick_n = min(self.seg.sure_n, int(0.15 * SAMPLE_RATE / BLOCK))
        while not self._stop.is_set():
            if self.timeout and time.monotonic() - self.started > self.timeout:
                self.stop()
                self._deliver("")
                return
            try:
                block = self._q.get(timeout=0.1)
            except queue.Empty:
                continue
            self._level(block)
            audio = self.seg.feed(block, self._voice(block))
            if audio is None and self.quick is not None and not self.once and self._quick_command():
                continue
            if audio is None and self.on_partial is not None and not self.paused.is_set():
                self._stream_partial()
            if audio is not None and self._while_busy(audio):
                continue
            if audio is not None and len(audio) < 4 * SAMPLE_RATE:
                self._wait_unpaused()                # said while the last short command was still finishing
            if audio is not None and self.paused.is_set():
                log.info("heard %.1fs of speech but Mickey is busy, dropped", len(audio) / SAMPLE_RATE)
            if audio is None or self.paused.is_set():
                continue
            if self.speaker_check is not None:
                secs = len(audio) / SAMPLE_RATE
                if self._from_speakers(secs):        # the computer was playing sound: a video or a call, not the user
                    log.info("heard %.1fs while the speakers were playing: dropped, not transcribed", secs)
                    continue
            if self.on_final is not None:
                try:
                    self.on_final()
                except Exception:  # noqa: BLE001
                    pass
            early, self._early = self._early, None
            try:
                text = early[1] if early is not None and early[0] == self.seg.last_voiced else self._transcribe(audio) or ""
            except Exception as e:  # noqa: BLE001 -- one bad utterance must not end listening
                log.warning("always-listen transcription failed: %r", e, exc_info=True)
                continue
            while self._q.qsize() > 10 * SAMPLE_RATE / BLOCK:        # far behind (a very slow machine): the oldest sound goes. The
                # rest is kept: "up" said while "down" was being written down is a command, not noise
                try:
                    self._q.get_nowait()
                except queue.Empty:
                    break
            if self.once:
                self.stop()
                self._deliver(text)
                return
            log.info("listener heard %.1fs: %r", len(audio) / SAMPLE_RATE, text.strip()[:80])
            if text.strip():
                self._deliver(text.strip())

    def _voice(self, block) -> Optional[float]:
        if self.detector is None:
            return None
        try:
            return self.detector(block)
        except Exception as e:  # noqa: BLE001 -- loudness alone still works
            log.warning("speech detector stopped: %r", e)
            self.detector = None
            return None

    def _from_speakers(self, secs: float) -> bool:
        try:
            return bool(self.speaker_check is not None and self.speaker_check(secs + 1.0))
        except Exception:  # noqa: BLE001
            return False

    def _while_busy(self, audio) -> bool:
        """Mickey is working: everything said is dropped, except what is about that work ("stop")."""
        if self.on_busy is None or not self.paused.is_set() or len(audio) > 5 * SAMPLE_RATE:
            return False
        try:
            if self.on_busy((self._transcribe(audio) or "").strip()):
                return True
            return bool(self.hinted is not None and len(audio) < 1.7 * SAMPLE_RATE and self.on_busy((self.hinted(audio) or "").strip()))
        except Exception as e:  # noqa: BLE001
            log.debug("while busy: %r", e)
            return False

    def _wait_unpaused(self, longest: float = 1.5) -> None:
        end = time.monotonic() + longest
        while self.paused.is_set() and not self._stop.is_set() and time.monotonic() < end:
            time.sleep(0.02)

    def _quick_command(self) -> bool:
        """A short pause after "down" is enough: if what was said so far is a whole command it is handed on now, and the next
        one starts fresh. Anything else keeps being listened to."""
        audio = self.seg.pause()
        if audio is None:
            return False
        if self._while_busy(audio):
            self.seg.taken()
            return True
        try:
            text = (self._transcribe(audio) or "").strip()
            self._early = (self.seg._voiced, text)
            ok = self.quick(text) if text else False
            if not ok:
                text = self.second(audio) if self.second is not None and len(audio) < 1.7 * SAMPLE_RATE else ""
                ok = self.quick(text) if text else False
                if not ok:
                    return False
        except Exception as e:  # noqa: BLE001 -- the usual end of the sentence still comes
            log.debug("quick command: %r", e)
            return False
        if not self._still_quiet(self.seg.sure_n if ok is True else int(ok * SAMPLE_RATE / BLOCK)):
            return False                         # "scroll" ... "down a lot": there was more to come
        self._early = None
        self.seg.taken()
        secs = len(audio) / SAMPLE_RATE
        if self._from_speakers(secs):
            log.info("heard %.1fs while the speakers were playing: dropped", secs)
            return True
        self._wait_unpaused()
        if self.paused.is_set():
            return True
        log.info("listener heard %.1fs: %r (quick)", secs, text[:80])
        self._deliver(text)
        return True

    def _still_quiet(self, need: int) -> bool:
        """The words were written down while the microphone went on. Did you stay quiet meanwhile, for long enough to be done?"""
        import queue
        while self.seg._quiet < need:
            if self._stop.is_set():
                return False
            try:
                block = self._q.get(timeout=0.2)
            except queue.Empty:                  # the microphone gives nothing more
                return True
            self._level(block)
            self.seg.feed(block, self._voice(block))
            if self.seg._quiet == 0:
                return False
        return True

    def _stream_partial(self) -> None:
        """While you are still talking: every `partial_s` the words so far are turned into text and shown, so the bar writes
        along with you. The final pass (after you stop) still decides what runs."""
        speech = self.seg._speech
        if self._early is not None and speech and self._early[0] == self.seg._voiced:
            return                               # nothing was said since the words were last written down
        now = time.monotonic()
        if not speech or now - self._last_partial < self.partial_s or self.seg._voiced < max(self.seg.min_n, int(0.5 * SAMPLE_RATE / BLOCK)):     # on less than half a second of voice the
            # model finds nothing and takes a second over it, which held up everything said after
            return
        self._last_partial = now
        try:
            import numpy as np
            text = (self._transcribe(np.concatenate([np.asarray(b, dtype=np.float32).reshape(-1) for b in list(speech)])) or "").strip()
        except Exception as e:  # noqa: BLE001 -- a live preview that fails is just missing
            log.debug("live transcription: %r", e)
            return
        self._last_partial = time.monotonic()
        if text and not self._stop.is_set():
            try:
                self.on_partial(text)
            except Exception:  # noqa: BLE001
                pass

    def _deliver(self, text: str) -> None:
        try:
            self.on_text(text)
        except Exception as e:  # noqa: BLE001
            log.warning("always-listen callback failed: %s", e)


def _default_transcriber():
    from .voice import FasterWhisperTranscriber
    return FasterWhisperTranscriber()
