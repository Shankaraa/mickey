"""Voice in: the first small step toward a voice-driven mouse (EXPERIMENTAL, see docs/ROADMAP.md).

`mickey listen` records a few seconds from the microphone, turns the speech into text, shows you what it heard, and
(after you confirm) hands that text to the same agent that `mickey do` uses. Nothing here is special-cased: a spoken
request goes through the normal safety gate, plan approval and kill switch.

The speech-to-text engine is pluggable (`Transcriber`). The default is `faster-whisper`, which runs locally on a CPU,
so no audio leaves your machine. Both libraries are optional and imported only when you use this:

    pip install -e ".[voice]"

Status: the text handling is tested; the microphone and Whisper paths have not been tried on many machines yet.
That is a good first contribution (see the issue list).
"""

from __future__ import annotations

import os
import re
import threading
import time
from typing import Callable, Optional, Protocol

SAMPLE_RATE = 16000

# A short hint of the words Mickey hears most. Without it the small model heard "export in Voice 1003"; with it,
# "export invoice 1003" (tested on a real machine). It only biases spelling; it never adds words.
# Only the name, never a command: in a noisy room the model writes its hint down as if it had been said. "Okay Mickey, open Settings."
# used to be here, and Mickey opened the Settings 17 times in one evening.
VOCAB_HINT = "Hey Mickey."

# for a second look at one short word that made no sense: "Tonk." -> "Top." (39 -> 45 of 48 computer-spoken commands right)
COMMAND_HINT = "Up. Down. Top. Bottom. Scroll up. Scroll down. Page up. Page down. Scroll to the top. Keep scrolling. Stop. Go back. Next tab. Zoom in. Mickey."

_WAKE = re.compile(r"^\W*(?:(?:[a-z]{1,6})[\s,]+)?(?:mickey|mickie|micky|mikey|mikki|mic[\s-]key)[\s,:.!-]*", re.I)   # "Play Mickey": any short word before the name
_FILLER = re.compile(r"^\s*(?:please|um+|uh+|so|can you|could you|i want you to|i'd like you to)[\s,]+", re.I)


class Transcriber(Protocol):
    def transcribe(self, audio, sample_rate: int = SAMPLE_RATE) -> str:      # audio: mono float32 numpy array
        ...


class VoiceUnavailable(RuntimeError):
    """The optional voice libraries (or a microphone) aren't there; the message says what to install."""


def _is_speech_segment(seg) -> bool:
    """Whisper reports how likely a segment is not speech and how sure it was. Silence and noise it was unsure about
    are where it invents "Thank you." or a repeated phrase, so those segments are dropped (the usual Whisper rule)."""
    no_speech = getattr(seg, "no_speech_prob", 0.0) or 0.0
    logprob = getattr(seg, "avg_logprob", 0.0) or 0.0
    ratio = getattr(seg, "compression_ratio", 0.0) or 0.0
    if no_speech > 0.6 and logprob < -1.0:
        return False
    return ratio <= 2.4


class FasterWhisperTranscriber:
    """Local speech-to-text on CPU. The model downloads on first use (about 75 MB for "tiny.en")."""

    def __init__(self, model: Optional[str] = None, language: Optional[str] = None) -> None:
        self.language = language or os.environ.get("MICKEY_STT_LANG") or "en"
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise VoiceUnavailable('Voice needs faster-whisper. Install it with: pip install -e ".[voice]"') from e
        # tiny.en is small and quick; base.en (~145 MB) is more accurate. MICKEY_STT_MODEL picks one.
        self._model = WhisperModel(model or os.environ.get("MICKEY_STT_MODEL") or "tiny.en",
                                   device="cpu", compute_type="int8")

    def transcribe(self, audio, sample_rate: int = SAMPLE_RATE, hint: str = VOCAB_HINT) -> str:
        segments, _ = self._model.transcribe(audio, language=self.language, beam_size=1, vad_filter=True,
                                             initial_prompt=hint, condition_on_previous_text=False,
                                             temperature=0.0)
        return " ".join(s.text.strip() for s in segments if _is_speech_segment(s)).strip()

    def transcribe_words(self, audio, sample_rate: int = SAMPLE_RATE) -> list:
        """[(word, start_s, end_s), ...]: used to find the name inside a training recording."""
        segments, _ = self._model.transcribe(audio, language=self.language, beam_size=1, word_timestamps=True,
                                             condition_on_previous_text=False, temperature=0.0)
        return [(w.word.strip(), w.start, w.end) for s in segments for w in (s.words or [])]

    def warm_up(self) -> None:
        """One second of silence through the model, so the first real request does not pay start-up cost."""
        try:
            import numpy as np
            self.transcribe(np.zeros(SAMPLE_RATE, dtype="float32"))
        except Exception:  # noqa: BLE001 -- warming up is a courtesy; a failure shows on the first real use
            pass


def record_seconds(seconds: float, rate: int = SAMPLE_RATE):
    """Records `seconds` of mono audio from the default microphone as a float32 numpy array."""
    try:
        import sounddevice as sd
    except ImportError as e:
        raise VoiceUnavailable('Voice needs sounddevice. Install it with: pip install -e ".[voice]"') from e
    try:
        data = sd.rec(int(seconds * rate), samplerate=rate, channels=1, dtype="float32")
        sd.wait()
    except Exception as e:  # noqa: BLE001 -- no mic, permission denied, busy device: one clear message
        raise VoiceUnavailable(f"I couldn't use the microphone: {e}") from e
    return data[:, 0]


class Endpointer:
    """Decides when you have finished speaking, from the loudness of each small slice of audio. No model, no network.

    A fixed 5-second recording makes every request cost 5 seconds, however short. This ends the recording about
    `silence_s` after you stop talking instead. It learns the room's background level from the first `calibrate_s`, so a
    fan or a quiet voice both work, and it only counts something as speech if it is clearly above that level for at
    least `min_speech_s` (a cough or a click is not a request).

    Feed it one frame at a time (`feed`). It answers "keep going", "done" (you spoke and then stopped), or "nothing"
    (no speech at all for `no_speech_s`, or the time limit `max_s` came with no speech)."""

    CONTINUE, DONE, NOTHING = "continue", "done", "nothing"

    def __init__(self, rate: int = SAMPLE_RATE, frame_s: float = 0.03, silence_s: float = 0.7, min_speech_s: float = 0.15,
                 calibrate_s: float = 0.3, no_speech_s: float = 4.0, max_s: float = 15.0, factor: float = 2.0,
                 floor: float = 0.008, noise_cap: float = 0.04):
        self.frame_s, self.silence_s, self.min_speech_s = frame_s, silence_s, min_speech_s
        self.calibrate_s, self.no_speech_s, self.max_s = calibrate_s, no_speech_s, max_s
        self.factor, self.floor, self.noise_cap = factor, floor, noise_cap
        self.t = 0.0                 # seconds fed so far
        self.noise = 0.0             # background level: learned during calibration, then followed while it is quiet
        self._calib: list[float] = []
        self.speech_s = 0.0          # total time above the threshold
        self.quiet_s = 0.0           # time below the threshold since the last speech
        self.heard = False           # real speech started (min_speech_s above the threshold)
        self.first_speech_t: Optional[float] = None

    @staticmethod
    def level(frame) -> float:
        """The loudness of a frame (root mean square, 0 to 1)."""
        n = len(frame)
        if not n:
            return 0.0
        return (sum(float(x) * float(x) for x in frame) / n) ** 0.5

    @property
    def threshold(self) -> float:
        return max(self.floor, self.noise * self.factor)

    def feed(self, frame) -> str:
        lvl = self.level(frame)
        self.t += self.frame_s
        if self.t <= self.calibrate_s:
            self._calib.append(lvl)
            # the median, so one click does not raise it, capped so that speaking straight away is not mistaken for a loud room
            self.noise = min(sorted(self._calib)[len(self._calib) // 2], self.noise_cap)
            return self.CONTINUE
        # hysteresis: a level has to clear the threshold to start speech, but only the lower "release" line to keep it
        # going, so the soft end of a word or a breath between words does not start the silence timer
        line = self.threshold * (0.6 if self.speech_s > 0 and self.quiet_s < self.silence_s else 1.0)
        if lvl < line and not self.heard:
            self.noise += (0.3 if lvl < self.noise else 0.05) * (lvl - self.noise)   # quiet falls fast, a louder fan creeps up
        if lvl >= line:
            self.speech_s += self.frame_s
            self.quiet_s = 0.0
            if not self.heard and self.speech_s >= self.min_speech_s:
                self.heard = True
                self.first_speech_t = self.t - self.speech_s
        else:
            self.quiet_s += self.frame_s
            if not self.heard:
                self.speech_s = max(0.0, self.speech_s - 1.5 * self.frame_s)   # fades, so one soft frame in noise does not reset it
        if self.heard and self.quiet_s >= self.silence_s:
            return self.DONE
        if not self.heard and self.t >= self.no_speech_s:
            return self.NOTHING
        if self.t >= self.max_s:
            return self.DONE if self.heard else self.NOTHING
        return self.CONTINUE


def record_until_silence(max_s: float = 15.0, rate: int = SAMPLE_RATE, on_level: Optional[Callable[[float], None]] = None,
                         endpointer: Optional[Endpointer] = None, stream_factory=None):
    """Records from the default microphone until you stop talking, and returns mono float32 audio (empty if you said
    nothing). `on_level` gets the loudness of each slice, for a level meter. A short lead-in is kept so the first word
    is not clipped."""
    try:
        import numpy as np
        if stream_factory is None:
            import sounddevice as sd
            stream_factory = lambda blocksize: sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=blocksize)  # noqa: E731
    except ImportError as e:
        raise VoiceUnavailable('Voice needs sounddevice. Install it with: pip install -e ".[voice]"') from e
    ep = endpointer or Endpointer(rate=rate, max_s=max_s)
    block = int(rate * ep.frame_s)
    frames: list = []
    try:
        with stream_factory(block) as st:
            while True:
                data, _overflow = st.read(block)
                frame = data[:, 0] if getattr(data, "ndim", 1) > 1 else data
                frames.append(frame)
                if on_level:
                    on_level(ep.level(frame))
                verdict = ep.feed(frame)
                if verdict == Endpointer.NOTHING:
                    return np.zeros(0, dtype="float32")
                if verdict == Endpointer.DONE:
                    break
    except Exception as e:  # noqa: BLE001 -- no mic, permission denied, busy device: one clear message
        if isinstance(e, VoiceUnavailable):
            raise
        raise VoiceUnavailable(f"I couldn't use the microphone: {e}") from e
    start = max(0, int(((ep.first_speech_t or 0.0) - 0.3) / ep.frame_s))      # keep 0.3 s before the first word
    keep = frames[start:]
    return np.concatenate(keep).astype("float32") if keep else np.zeros(0, dtype="float32")


def clean_command(text: str, wake=None) -> str:
    """Turns what was heard into a task: drops the wake word ("Hey Mickey,"), polite filler, and trailing noise."""
    t = (text or "").strip()
    t = (wake.strip(t) if wake is not None else _WAKE.sub("", t, count=1))
    for _ in range(2):                                   # "Mickey, Mickey, open paint": the name said twice
        t2 = _WAKE.sub("", t, count=1)
        if t2 == t:
            break
        t = t2
    for _ in range(3):
        t2 = _FILLER.sub("", t, count=1)
        if t2 == t:
            break
        t = t2
    t = t.strip(" \t\r\n.,;!?")
    t = re.sub(r"[\s,.]+(?:thank you|thanks|please)[\s.!]*$", "", t, flags=re.I) if " " in t else t     # a polite tail is not part of the task
    return (t[:1].lower() + t[1:]) if t else ""


def listen_once(transcriber: Transcriber, record: Optional[Callable[[float], object]] = None,
                seconds: float = 5.0) -> str:
    """Record, transcribe, clean. Returns "" if nothing intelligible was said. By default the recording ends when you
    stop talking (`seconds` is the longest it will wait); pass `record` to use your own recorder for a fixed time."""
    audio = record(seconds) if record is not None else record_until_silence(max_s=seconds)
    if audio is None or len(audio) == 0:
        return ""
    return clean_command(transcriber.transcribe(audio))


# --- what was heard, made safe and useful -----------------------------------------------------------------------------

# What Whisper writes when there was only silence, a hum or music. None of it is a request; running it as a task would
# make Mickey act on nothing.
_NOISE_PHRASES = {
    "you", "thank you", "thanks", "thanks for watching", "thank you for watching", "bye", "bye bye", "goodbye",
    "okay", "ok", "uh", "um", "hmm", "mm", "huh", "oh", "ah", "so", "the", "and", "yeah", "yes", "no",
    "subscribe", "please subscribe", "like and subscribe", "see you next time", "i'm sorry", "sorry",
}
_NOISE_MARKS = re.compile(r"^\s*[\[\(\*♪_<].*[\]\)\*♪_>]\s*$|^[\W_]*$")


def is_noise(text: str) -> bool:
    """True when `text` is what a speech model writes for silence or background sound rather than a request:
    "Thank you.", "[BLANK_AUDIO]", "(music)", a lone filler word, or the same word repeated."""
    t = (text or "").strip()
    if not t or _NOISE_MARKS.match(t):
        return True
    bare = re.sub(r"[^\w\s']", "", t.lower()).strip()
    if bare in _NOISE_PHRASES or len(bare) < 2:
        return True
    words = bare.split()
    return len(words) >= 3 and len(set(words)) == 1          # "the the the the"


_FILLER_WORDS = frozenset("""okay ok oh yeah yes yep yay no nope good great cool nice right alright fine sure wow hmm um uh ah so well
    thank thanks you your you're welcome very much go ahead come on bye hello hi hey sorry please god my the end""".split())
_CHATTER = re.compile(r"^(?:is|was|has|had|are|were|hello|i'm|i am|he|he's|she|she's|they|they're|we|we're|it's|it is|it was|that's|that was|you can|you are|you're|"
                      r"when (?:he|she|they|we|i|you))\b(?!\s+(?:looking for|trying to|please|now)\b)", re.I)
_VERB_ALONE = {"open", "go", "click", "find", "search", "type", "write", "play", "press", "select", "start", "show", "make"}


def is_filler(text: str) -> bool:
    """Only polite or empty words ("yeah, yeah", "go ahead", "oh, okay"): there is nothing in it to do."""
    words = re.findall(r"[a-z']+", (text or "").lower())
    if any(w in _VERB_ALONE and w != "go" for w in words):
        return False                                     # "open, open, open": somebody wants something
    return is_noise(text) or (bool(words) and not re.search(r"\d", text) and all(w in _FILLER_WORDS for w in words))


_ASKS = frozenset("""open close find search play send write type make create add click select move copy delete rename show turn set book
    buy order read summarize summarise translate download upload draw calculate start save email remind schedule compare explain fill
    change switch""".split())


def is_request(text: str) -> bool:
    """Without "Mickey" in front: does it start like something to do ("find cheap flights to Delhi")? Words people also begin a
    chat with ("go", "look", "tell", "come", "check") don't count."""
    words = re.findall(r"[a-z']+", (text or "").lower())
    words = words[1:] if words[:1] == ["please"] else words
    return 2 <= len(words) <= 30 and words[0] in _ASKS and not is_unclear(text) and not is_filler(text)


_SLEEP = re.compile(r"^(?:go (?:back )?to sleep|sleep now|sleep mode|that's all|that is all|that will be all|we're done)$", re.I)


def is_goodnight(text: str) -> bool:
    return bool(_SLEEP.match(re.sub(r"[^\w\s']", "", (text or "")).strip()))


def is_unclear(text: str) -> bool:
    """Heard after "Mickey", but no request can be made out: "open, open, open" (open what?), "it's color", "when he raised
    his phone". Given to the AI, such words once became nine minutes of clicking through the Windows settings."""
    t = re.sub(r"\s+", " ", (text or "").lower()).strip(" .,!?")
    if _CHATTER.match(t):
        return True
    parts = [p.strip() for p in re.split(r"[,.;!?]+", t) if p.strip()]
    if len(parts) > 1:                                   # the same few words over and over, whatever trails behind
        first = [p for p in parts if not is_filler(p)]
        if len(first) > 1 and len(set(first)) == 1 and len(first[0].split()) <= 2 and first[0].split()[0] in _VERB_ALONE:
            return True
    words = re.findall(r"[a-z']+", t)
    return bool(words) and set(words) <= _VERB_ALONE


_STOP_PHRASES = {"stop", "stop it", "stop that", "stop now", "stop please", "stop everything", "cancel", "cancel that",
                 "cancel it", "abort", "halt", "never mind", "nevermind", "stop mickey",
                 "mickey stop", "mickey cancel", "stop listening", "quit listening"}


def is_stop(text: str) -> bool:
    """True when what was said is a request to stop. Stop is the one thing that is safe to act on without a wake word:
    hearing it by mistake costs a cancelled task, never a click."""
    bare = re.sub(r"[^\w\s']", "", (text or "").lower()).strip()
    bare = re.sub(r"^(?:hey |ok |okay )?mickey,? ", "", bare) if bare not in _STOP_PHRASES else bare
    return bare in _STOP_PHRASES or bare.replace("mickey ", "").strip() in _STOP_PHRASES


_UNFINISHED_END = {"and", "then", "the", "a", "an", "to", "of", "with", "into", "for", "my", "your", "from", "at", "by",
                   "or", "but", "also", "after", "before"}    # not "in", "on", "all", "next", "that": "zoom in", "select all" end there


def looks_unfinished(text: str) -> bool:
    """True when what was heard stops mid-sentence ("open the", "click save and"): you paused to think, so the
    recording should carry on instead of acting on half a request."""
    t = (text or "").strip()
    if not t:
        return False
    if t.endswith((",", ";", ":", "-", "…")) or t.endswith("..."):
        return True
    last = re.sub(r"[^\w']", "", t.split()[-1].lower())
    return len(t.split()) > 1 and last in _UNFINISHED_END


_MODS = {"control": "ctrl", "ctrl": "ctrl", "shift": "shift", "alt": "alt", "option": "alt", "windows": "super",
         "win": "super", "command": "super", "super": "super"}
_KEYS = {"escape": "esc", "esc": "esc", "return": "enter", "enter": "enter", "tab": "tab", "space": "space",
         "spacebar": "space", "backspace": "backspace", "delete": "delete", "home": "home", "end": "end",
         "up": "up", "down": "down", "left": "left", "right": "right", "minus": "-", "equals": "=", "equal": "="}
_COUNT_HOMOPHONES = {"to": "two", "too": "two", "for": "four", "won": "one", "ate": "eight", "tree": "three"}


_SOUNDS_LIKE = (                      # what a poor microphone or an accent writes for these exact short commands
    (re.compile(r"^(move) that[.!]*$", re.I), r"\1 up"),
    (re.compile(r"^(?:scrolled|scrawl|scrawled|skroll|scrol|scrolling|scroll (?:to|of)(?=\s+(?:up|down)\b))\b", re.I), "scroll"),
    (re.compile(r"^(?:stroll|school|crawl|stand|squirrel|scroll it)(?=\s+(?:up|down)[\s.!]*$)", re.I), "scroll"),
    (re.compile(r"^(?:keeps?|kept)\s+(?:scroll|scrolled|scrolls|strolling|crawling|scrawling|calling|body|on scrolling)[\s.!]*$", re.I), "keep scrolling"),
    (re.compile(r"^(scroll)\s+(?:dawn|doun|downe|dun|town)\b", re.I), r"\1 down"),
    (re.compile(r"^(scroll)\s+(?:app|op|uh|of)[\s.!]*$", re.I), r"\1 up"),
    (re.compile(r"^go\s*(?:bag|bark|bach|buck)[\s.!]*$", re.I), "go back"),
    (re.compile(r"^goback[\s.!]*$", re.I), "go back"),
    (re.compile(r"^(?:pagedown|page (?:dawn|done))[\s.!]*$", re.I), "page down"),
    (re.compile(r"^pageup[\s.!]*$", re.I), "page up"),
    (re.compile(r"\bnote pad\b", re.I), "notepad"), (re.compile(r"\bdown loads\b", re.I), "downloads"),
    (re.compile(r"\bblue tooth\b", re.I), "bluetooth"), (re.compile(r"\byou tube\b", re.I), "youtube"),
    (re.compile(r"\bpower point\b", re.I), "powerpoint"),
    (re.compile(r"^(open(?: up)?|launch|start) (?:cram|crave|crome|chrom|krome|grome|crohn)[\s.!]*$", re.I), r"\1 chrome"),
)


def _heard_as(t: str) -> str:
    """Only the START of a short sentence or the whole of it is rewritten, and only into the same command, so a long
    request that happens to contain these words is left alone."""
    if len(t.split()) > 6:
        return t
    for rx, to in _SOUNDS_LIKE:
        t2 = rx.sub(to, t, count=1)
        if t2 != t:
            t = t2
    return t


_CALLED_AS = {"done": "down", "dawn": "down", "dun": "down", "talk": "top", "top it": "top", "stalk": "stop", "stock": "stop", "move": "more"}


def called_as(text: str) -> str:
    """After "Mickey", a single word that is no command but sounds like one ("Mickey, done." is "down"). Without the name such a
    word is left alone: people say "done" all day."""
    return _CALLED_AS.get(re.sub(r"[^\w\s']", "", (text or "").lower()).strip(), text)


def spoken_to_text(text: str) -> str:
    """Rewrites how people say a command into how the instant-command parser reads it: "press control S" becomes
    "press ctrl+s", "scroll down for" becomes "scroll down four". Anything that is not one of these is returned
    unchanged, so a normal request is never altered."""
    t = " ".join((text or "").split())
    t = _heard_as(t)
    m = re.match(r"^(?:press\s+)?((?:(?:control|ctrl|alt|shift|windows)\s+)+[a-z0-9])$", t, re.I)
    if m:                                                    # "control S" said on its own
        t = "press " + m.group(1)
    m = re.match(r"^(press|hit|push)\s+(.+)$", t, re.I)
    if m:
        words = [w for w in re.split(r"[\s+\-]+|\bplus\b", m.group(2).strip(" .,!?").lower()) if w and w != "plus"]
        words = [w for w in words if w not in ("the", "key", "button")] if len(words) > 1 else words
        if words and len(words) <= 4:
            parts = [_MODS.get(w) or _KEYS.get(w) or (w if (len(w) == 1 and w.isalnum()) or re.fullmatch(r"f\d{1,2}", w)
                                                      else None) for w in words]
            if all(parts):
                return "press " + "+".join(parts)
    m = re.match(r"^(scroll\s+(?:up|down))\s+(to|too|for|won|ate|tree)\b[\s.!]*$", t, re.I)
    if m:
        return f"{m.group(1)} {_COUNT_HOMOPHONES[m.group(2).lower()]}"
    return t


def _wake_heard(text: str, wake=None) -> bool:
    """The wake word, forgiving about how a model mishears it: "Name Mickey", "Mickie", "Mikey", "Hey, Micky".
    A trained profile (see `mickey wake train`) adds the way this person's voice gets written down."""
    if wake is not None:
        return wake.matches(text)
    if re.match(r"^\W*(?:[a-z]{1,6}[\s,.]+)?(?:mickey|mickie|micky|mikey|mikki|mickey's|mic[\s-]key)\b", text or "", re.I):
        return True
    # an accent or a quiet voice writes the name down differently ("Miki", "Mickie's", "Nicky", "Mick"): the first word
    # or the second (after "hey") that sounds close enough, but never a real name that is not ours
    import difflib
    words = re.findall(r"[a-z']+", (text or "").lower())[:2]
    for w in words:
        w = w.rstrip("'s") if w.endswith("'s") else w
        if w in _NOT_MICKEY or not 3 <= len(w) <= 7 or w[0] not in "mn":
            continue
        if difflib.SequenceMatcher(None, w, "mickey").ratio() >= (0.6 if w[:2] in ("mi", "ni") else 0.72):
            return True
    return False


_NOT_MICKEY = {"mike", "mark", "mac", "max", "milk", "make", "mix", "mic", "mini", "nick", "nicole", "mickel", "miguel", "mia",
               "micah", "mica", "michael", "mickael", "mikhail", "mitchell", "mickelson", "nikki", "nicki", "nikita", "mackie", "macky", "mickel", "mikael", "nike", "nice", "nicely", "nine", "night", "mice", "mine", "micro", "name", "now", "next", "more", "move", "might", "mind", "my", "me"}


_PAUSE = re.compile(r"^(?:pause|pause it|pause that|hold on|hold it|hang on|wait|wait a (?:second|sec|moment|minute)|"
                    r"one (?:second|sec|moment)|just a (?:second|sec|moment))$", re.I)
_RESUME = re.compile(r"^(?:continue|resume|go on|carry on|keep going|go ahead|proceed|okay continue|continue please|"
                     r"you can continue)$", re.I)
_STATUS = re.compile(r"^(?:what(?:'s| is| are) you (?:doing|up to)|what are you doing now|what(?:'s| is) happening|"
                     r"where are you|how(?:'s| is) it going|status|progress|what step(?: are you on)?|are you (?:done|finished)|"
                     r"what(?:'s| is) the progress|what did you do)$", re.I)


def _bare(text: str) -> str:
    return re.sub(r"[^\w\s']", "", (text or "").lower()).strip()


def is_pause(text: str) -> bool:
    return bool(_PAUSE.match(_bare(re.sub(r"^(?:hey |ok |okay )?mickey,? ", "", _bare(text)))))


_QUEUE_LIST = re.compile(r"^(?:what(?:'s| is)(?: in)?(?: the)? (?:queue|next|waiting|lined up)|what else is (?:queued|waiting)|"
                         r"what(?:'s| is) after (?:this|that)|how many (?:tasks |things )?(?:are )?(?:left|waiting|queued)|"
                         r"list (?:the )?queue|show (?:the )?queue)$", re.I)
_QUEUE_CLEAR = re.compile(r"^(?:(?:clear|empty|forget|drop|cancel) (?:the |all |everything in the )?"
                          r"(?:queue|rest|other tasks|waiting tasks|queued tasks)|forget the rest|never mind the rest)$", re.I)
_SKIP = re.compile(r"^(?:skip(?: this| that| it| this one| that one| the current(?: task)?)?|next task|move on|"
                   r"go to the next(?: task| one)?)$", re.I)
# Words that mean "change what you are doing now". Anything else you add while it works is a new request for the queue.
_CORRECTION = re.compile(r"^(?:actually|instead|rather|no\b|nope|not\b|don't|do not|wait no|change\b|make (?:it|that|this|the|them)\b|"
                         r"use\b|replace\b|swap\b|switch\b|fix\b|undo\b|leave out|without\b|skip\b|that's wrong|wrong\b|"
                         r"too (?:big|small|large|much|little|many|few|high|low|far|close)|a (?:bit|little) (?:more|less|bigger|smaller))", re.I)
_QUEUE_PREFIX = re.compile(r"^(?:queue(?: up)?|next|then|and then|after that|also|and also|add to (?:the )?queue)[\s,:]+", re.I)


def classify_while_working(text: str) -> str:
    """What someone who says "Mickey, <text>" in the middle of a task means. "resume", "status", "pause", "queue_list",
    "queue_clear", "skip", "interject" (a correction of what it is doing now: "use the blue one", "actually make it
    bigger") or, for anything else, "queue": a new request that runs after the current one, so nothing already under way
    is disturbed. Stop is handled before this."""
    t = _bare(text)
    if _RESUME.match(t):
        return "resume"
    if _STATUS.match(t):
        return "status"
    if _PAUSE.match(t):
        return "pause"
    if _QUEUE_LIST.match(t):
        return "queue_list"
    if _QUEUE_CLEAR.match(t):
        return "queue_clear"
    if _SKIP.match(t):
        return "skip"
    if _CORRECTION.match(t):
        return "interject"
    return "queue"


def queued_text(text: str) -> str:
    """The request without a spoken "queue"/"next"/"after that" in front of it."""
    return _QUEUE_PREFIX.sub("", " ".join((text or "").split()), count=1).strip() or text


class VoiceSession:
    """Always listening, but only acts when you say "Mickey, ...": a wake word, like "Alexa" or "Hey Siri". The model
    stays loaded, so a request starts as soon as you stop talking.

    Idle:    "Mickey, open the report"  -> starts that task.   Just "Mickey" -> "I'm listening", then say the request.
    Working: "stop" (no wake word needed) -> stops.  "pause" -> holds between steps.  "Mickey, continue" -> carries on.
             "Mickey, what are you doing?" -> says where it is.  "Mickey, use the blue one" -> the correction reaches the
             planner on its next step, so a long task can be steered without starting over.

    `on_command(text)` runs the task (on its own thread); `on_stop()` stops it. `on_interject`, `on_pause`, `on_resume` and
    `on_status` are optional: without `on_interject`, something said while busy is refused instead. Nothing is called for
    silence, noise, or speech without the wake word; these are counted in `stats` so you can see why nothing happened.
    The session never acts on its own words, and everything it starts still goes through the safety gate."""

    def __init__(self, transcriber: Transcriber, on_command: Callable[[str], None], on_stop: Callable[[], None],
                 record: Optional[Callable[[float], object]] = None, require_wake: bool = True, max_s: float = 12.0,
                 on_event: Optional[Callable[[str, str], None]] = None,
                 on_interject: Optional[Callable[[str], object]] = None, on_pause: Optional[Callable[[], object]] = None,
                 on_resume: Optional[Callable[[], object]] = None, on_status: Optional[Callable[[], str]] = None,
                 hear: Optional[Callable[[], str]] = None, speaker=None, wake=None,
                 on_queue: Optional[Callable[[str], object]] = None, on_queue_list: Optional[Callable[[], str]] = None,
                 on_queue_clear: Optional[Callable[[], object]] = None, on_skip: Optional[Callable[[], object]] = None,
                 busy_fn: Optional[Callable[[], bool]] = None):
        self.tr, self.on_command, self.on_stop = transcriber, on_command, on_stop
        self.on_interject, self.on_pause, self.on_resume, self.on_status = on_interject, on_pause, on_resume, on_status
        self.record, self.require_wake, self.max_s = record, require_wake, max_s
        self.on_event = on_event or (lambda kind, text: None)
        self._hear_override = hear           # a faster listener (speculative transcription) than record-then-transcribe
        self.speaker, self.wake = speaker, wake
        self.on_queue, self.on_queue_list, self.on_queue_clear, self.on_skip = on_queue, on_queue_list, on_queue_clear, on_skip
        self._busy_fn = busy_fn              # when the app (not this session) starts the tasks, it says whether one is running
        self.stats = {"queued": 0, "skips": 0, "commands": 0, "stops": 0, "noise": 0, "no_wake": 0, "empty": 0, "busy": 0, "continued": 0,
                      "interjections": 0, "pauses": 0, "resumes": 0, "status": 0, "wake_only": 0}
        self._busy = threading.Event()
        self._quit = threading.Event()
        self._muted = threading.Event()      # set while Mickey is speaking: its own voice must never be heard as a request
        self._worker: Optional[threading.Thread] = None

    def quit(self) -> None:
        self._quit.set()

    @property
    def busy(self) -> bool:
        return self._busy.is_set() or bool(self._busy_fn and self._busy_fn())

    def say(self, text: str) -> None:
        """Shows a reply and, if a speaker is set, says it out loud. While it speaks the microphone result is discarded."""
        self.on_event("say", text)
        if self.speaker is not None:
            self._muted.set()
            try:
                self.speaker.say(text)
            finally:
                self._muted.clear()

    def _hear(self) -> str:
        if self._hear_override is not None:
            text = (self._hear_override() or "").strip()
        else:
            audio = self.record(self.max_s) if self.record is not None else record_until_silence(max_s=self.max_s)
            text = "" if audio is None or len(audio) == 0 else (self.tr.transcribe(audio) or "").strip()
        return "" if self._muted.is_set() else text

    def _run_task(self, text: str) -> None:
        try:
            self.on_command(text)
        except Exception as e:  # noqa: BLE001 -- a failed task must not end the session
            self.on_event("error", f"{type(e).__name__}: {e}")
        finally:
            self._busy.clear()

    def _while_working(self, raw: str) -> None:
        """The user spoke in the middle of a task."""
        if is_pause(raw):
            kind, text = "pause", ""
        elif self.require_wake and not _wake_heard(raw, self.wake):
            self.stats["no_wake"] += 1
            return
        else:
            text = clean_command(raw, self.wake)
            kind = classify_while_working(text) if text else "status"
        if kind == "pause" and self.on_pause:
            self.stats["pauses"] += 1
            self.on_pause()
            self.on_event("paused", "Paused. Say \"Mickey, continue\" to carry on, or \"stop\".")
        elif kind == "resume" and self.on_resume:
            self.stats["resumes"] += 1
            self.on_resume()
            self.on_event("resumed", "Carrying on.")
        elif kind == "status" and self.on_status:
            self.stats["status"] += 1
            self.say(self.on_status())
        elif kind == "queue_list" and self.on_queue_list:
            self.say(self.on_queue_list())
        elif kind == "queue_clear" and self.on_queue_clear:
            self.on_queue_clear()
        elif kind == "skip" and self.on_skip:
            self.stats["skips"] += 1
            self.on_skip()
        elif kind == "queue" and self.on_queue:
            self.stats["queued"] += 1
            self.on_queue(spoken_to_text(queued_text(text)))
        elif kind in ("interject", "queue") and self.on_interject:
            self.stats["interjections"] += 1
            self.on_interject(spoken_to_text(text))
            self.on_event("interject", text)
        else:
            self.stats["busy"] += 1
            self.on_event("busy", "I'm working on something. Say \"stop\" to stop it.")

    def step(self) -> None:
        """Listens for one utterance and reacts to it."""
        raw = self._hear()
        if not raw:
            self.stats["empty"] += 1
            return
        if is_noise(raw):
            self.stats["noise"] += 1
            return
        if is_stop(raw):
            if re.search(r"\b(?:stop|quit) listening\b", raw, re.I):
                self.on_event("quit", raw)
                self.on_stop()
                self.quit()
                return
            self.stats["stops"] += 1
            self.on_event("stop", raw)
            self.on_stop()
            return
        if self.busy:
            self._while_working(raw)
            return
        if self.require_wake and not _wake_heard(raw, self.wake):
            self.stats["no_wake"] += 1
            return
        text = clean_command(raw, self.wake)
        if not text:                                         # only the wake word: Alexa-style, listen for the request
            self.stats["wake_only"] += 1
            self.on_event("listening", "I'm listening.")
            raw = self._hear()
            if not raw or is_noise(raw) or is_stop(raw):
                return
            text = clean_command(raw, self.wake)
        for _ in range(2):                                  # you paused mid-sentence: keep listening, up to twice
            if not looks_unfinished(raw) or _is_instant_phrase(text):
                break
            more = self._hear()
            if not more or is_noise(more):
                break
            raw = f"{raw.rstrip(' ,;:-…')} {more}"
            text = clean_command(raw, self.wake)
            self.stats["continued"] += 1
        text = spoken_to_text(text)
        if not text or is_noise(text):
            self.stats["noise"] += 1
            return
        self.stats["commands"] += 1
        self.on_event("heard", text)
        self._busy.set()
        self._worker = threading.Thread(target=self._run_task, args=(text,), name="mickey-voice-task", daemon=True)
        self._worker.start()

    def run(self) -> dict:
        """Listens until `quit()`. Returns the counts."""
        while not self._quit.is_set():
            self.step()
        w = self._worker
        if w is not None:
            w.join(timeout=1.0)
        return dict(self.stats)


# --- fast hearing: transcribe while you are still in the pause after speaking -------------------------------------------

def hear_fast(transcriber: Transcriber, rate: int = SAMPLE_RATE, max_s: float = 12.0,
              on_level: Optional[Callable[[float], None]] = None, stream_factory=None, spec_after_s: float = 0.15,
              instant_after_s: float = 0.3, info: Optional[dict] = None, gate=None) -> str:
    """Listens and returns the cleaned-up text. Normally the wait after you stop talking is the silence timer (0.7 s)
    plus the speech-to-text time (about 0.4 s). Here the speech-to-text starts at `spec_after_s` into the pause, in
    parallel with the silence timer, and is thrown away if you start talking again. If what it heard is a complete
    instant command ("scroll down", "zoom in", "press ctrl+s") the wait ends at `instant_after_s`. `info` (a dict) is
    filled with how it went, for measuring. `gate(audio) -> bool`, if given, is asked before any speech-to-text runs; when
    it says no the recording is dropped untranscribed and "" is returned (see `voice_live.TemplateGate`)."""
    import numpy as np
    from .agent.instant import parse as parse_instant
    try:
        if stream_factory is None:
            import sounddevice as sd
            stream_factory = lambda blocksize: sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=blocksize)  # noqa: E731
    except ImportError as e:
        raise VoiceUnavailable('Voice needs sounddevice. Install it with: pip install -e ".[voice]"') from e
    ep = Endpointer(rate=rate, max_s=max_s)
    block = int(rate * ep.frame_s)
    frames: list = []
    spec: Optional[dict] = None
    gated = False
    last_quiet = 0.0
    verdict = Endpointer.CONTINUE

    def start_spec(snapshot: list) -> dict:
        job = {"text": None, "audio_frames": len(snapshot)}

        def work():
            try:
                job["text"] = (transcriber.transcribe(np.concatenate(snapshot).astype("float32")) or "").strip()
            except Exception:  # noqa: BLE001 -- the normal path below transcribes again and reports the real error
                job["text"] = None
        job["thread"] = threading.Thread(target=work, name="mickey-speculative-stt", daemon=True)
        job["thread"].start()
        return job

    try:
        with stream_factory(block) as st:
            while True:
                data, _overflow = st.read(block)
                frame = data[:, 0] if getattr(data, "ndim", 1) > 1 else data
                frames.append(frame)
                if on_level:
                    on_level(ep.level(frame))
                verdict = ep.feed(frame)
                if verdict == Endpointer.NOTHING:
                    return ""
                if ep.quiet_s < last_quiet:
                    spec = None                              # you started talking again: that guess is stale
                    gated = False
                last_quiet = ep.quiet_s
                if verdict == Endpointer.DONE:
                    break
                if ep.heard and spec is None and ep.quiet_s >= spec_after_s and not gated:
                    snap = list(frames)
                    if gate is not None and not gate(np.concatenate(snap).astype("float32")):
                        gated = True                          # clearly not the name: no speech model for this one
                    else:
                        spec = start_spec(snap)
                if (spec is not None and ep.quiet_s >= instant_after_s and spec["text"] is not None
                        and not is_noise(spec["text"]) and _wake_stripped_is_instant(spec["text"], parse_instant)):
                    verdict = "instant"
                    break
    except VoiceUnavailable:
        raise
    except Exception as e:  # noqa: BLE001 -- no mic, permission denied, busy device: one clear message
        raise VoiceUnavailable(f"I couldn't use the microphone: {e}") from e
    if gated:
        if info is not None:
            info.update(speculative=False, early=False, gated=True, verdict=verdict)
        return ""
    t0 = time.perf_counter()
    used_spec = False
    if spec is not None and verdict in (Endpointer.DONE, "instant"):
        spec["thread"].join()
        if spec["text"] is not None:
            text, used_spec = spec["text"], True
    if not used_spec:
        start = max(0, int(((ep.first_speech_t or 0.0) - 0.3) / ep.frame_s))
        keep = frames[start:]
        audio = np.concatenate(keep).astype("float32") if keep else np.zeros(0, dtype="float32")
        if gate is not None and len(audio) and not gate(audio):
            if info is not None:
                info.update(speculative=False, early=False, gated=True, verdict=verdict)
            return ""
        text = (transcriber.transcribe(audio) or "").strip() if len(audio) else ""
    if info is not None:
        info.update(speculative=used_spec, early=verdict == "instant", quiet_s=round(ep.quiet_s, 2),
                    wait_after_endpoint_s=round(time.perf_counter() - t0, 3), verdict=verdict)
    return text


def _is_instant_phrase(text: str) -> bool:
    from .agent.instant import parse
    return parse(spoken_to_text(text)) is not None


def _wake_stripped_is_instant(text: str, parse_instant) -> bool:
    return parse_instant(spoken_to_text(clean_command(text))) is not None and _wake_heard(text)


# --- other ways to hear and to answer ---------------------------------------------------------------------------------

class ApiTranscriber:
    """Speech-to-text through any server that speaks the OpenAI "audio/transcriptions" protocol: OpenAI, Groq, or a
    local server (whisper.cpp, speaches/faster-whisper-server, LocalAI). **The audio leaves your computer** unless the
    server is yours, so it is opt-in (`mickey listen --stt ...`), and the CLI says where it goes before it starts.
    Not tested against the hosted services; tested against a local stand-in server."""

    PRESETS = {"openai": ("https://api.openai.com/v1", "whisper-1"),
               "groq": ("https://api.groq.com/openai/v1", "whisper-large-v3-turbo")}

    def __init__(self, base_url: str, api_key: str = "", model: str = "whisper-1", language: str = "en",
                 timeout_s: float = 20.0):
        if not re.match(r"^https?://", base_url or ""):
            raise VoiceUnavailable("The speech server address must start with http:// or https://")
        self.base_url, self.api_key, self.model = base_url.rstrip("/"), api_key, model
        self.language, self.timeout_s = language, timeout_s

    @classmethod
    def from_spec(cls, spec: str, api_key: str = "") -> "ApiTranscriber":
        """`openai`, `groq`, or a server address such as http://localhost:8000/v1."""
        key = api_key or os.environ.get("MICKEY_STT_API_KEY", "")
        if spec in cls.PRESETS:
            base, model = cls.PRESETS[spec]
            if not key:
                raise VoiceUnavailable(f"{spec} needs a key: set MICKEY_STT_API_KEY.")
        else:
            base, model = spec, os.environ.get("MICKEY_STT_API_MODEL", "whisper-1")
        return cls(base, key, os.environ.get("MICKEY_STT_API_MODEL", model), os.environ.get("MICKEY_STT_LANG") or "en")

    @property
    def destination(self) -> str:
        from urllib.parse import urlparse
        return urlparse(self.base_url).netloc

    @staticmethod
    def _wav(audio, rate: int) -> bytes:
        import io
        import wave
        import numpy as np
        pcm = (np.clip(np.asarray(audio, dtype="float32"), -1, 1) * 32767).astype("<i2").tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        return buf.getvalue()

    def transcribe(self, audio, sample_rate: int = SAMPLE_RATE) -> str:
        import http.client
        import json
        import uuid
        from urllib.parse import urlparse
        boundary = uuid.uuid4().hex
        parts = []
        for k, v in (("model", self.model), ("language", self.language), ("response_format", "json"),
                     ("prompt", VOCAB_HINT)):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                      "Content-Type: audio/wav\r\n\r\n").encode() + self._wav(audio, sample_rate) + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        u = urlparse(self.base_url + "/audio/transcriptions")
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}", "Content-Length": str(len(body))}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(
            u.netloc, timeout=self.timeout_s)
        try:
            conn.request("POST", u.path, body, headers)
            r = conn.getresponse()
            raw = r.read(1_000_000)
            if r.status != 200:
                msg = raw[:200].decode("utf-8", "replace").replace(self.api_key, "***") if self.api_key else raw[:200].decode("utf-8", "replace")
                raise VoiceUnavailable(f"The speech server answered {r.status}: {msg}")
            return str(json.loads(raw).get("text", "")).strip()
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise VoiceUnavailable(f"I couldn't reach the speech server: {type(e).__name__}") from e
        finally:
            conn.close()


class Speaker:
    """Says a reply out loud with the computer's own voice (Windows speech, `say` on a Mac, spd-say or espeak-ng on
    Linux). Opt-in. The text is passed to the program in the environment, never put into a command line."""

    def __init__(self):
        import shutil
        import sys
        self.kind = None
        if sys.platform.startswith("win"):
            self.kind = "windows"
        elif sys.platform == "darwin" and shutil.which("say"):
            self.kind = "mac"
        else:
            self.kind = next((n for n in ("spd-say", "espeak-ng", "espeak") if shutil.which(n)), None)

    @property
    def available(self) -> bool:
        return self.kind is not None

    def say(self, text: str) -> bool:
        import subprocess
        text = " ".join((text or "").split())[:300]
        if not text or not self.kind:
            return False
        env = dict(os.environ, MICKEY_SAY=text)
        try:
            if self.kind == "windows":
                cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                       "Add-Type -AssemblyName System.Speech; "
                       "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak($env:MICKEY_SAY)"]
            elif self.kind == "mac":
                cmd = ["sh", "-c", 'say "$MICKEY_SAY"']
            else:
                cmd = ["sh", "-c", f'{self.kind} "$MICKEY_SAY"']
            subprocess.run(cmd, env=env, timeout=30, capture_output=True)
            return True
        except (OSError, subprocess.SubprocessError):
            return False
