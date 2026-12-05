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
from typing import Callable, Optional, Protocol

SAMPLE_RATE = 16000

# A short hint of the words Mickey hears most. Without it the small model heard "export in Voice 1003"; with it,
# "export invoice 1003" (tested on a real machine). It only biases spelling; it never adds words.
VOCAB_HINT = "Mickey, export invoice 1003 as a PDF. Click the Save button. Open the File menu. Type your name."

_WAKE = re.compile(r"^\s*(?:hey|hi|ok|okay)?[\s,]*mickey[\s,:.!-]*", re.I)
_FILLER = re.compile(r"^\s*(?:please|um+|uh+|so|can you|could you|i want you to|i'd like you to)[\s,]+", re.I)


class Transcriber(Protocol):
    def transcribe(self, audio, sample_rate: int = SAMPLE_RATE) -> str:      # audio: mono float32 numpy array
        ...


class VoiceUnavailable(RuntimeError):
    """The optional voice libraries (or a microphone) aren't there; the message says what to install."""


class FasterWhisperTranscriber:
    """Local speech-to-text on CPU. The model downloads on first use (about 75 MB for "tiny.en")."""

    def __init__(self, model: Optional[str] = None) -> None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise VoiceUnavailable('Voice needs faster-whisper. Install it with: pip install -e ".[voice]"') from e
        # tiny.en is small and quick; base.en (~145 MB) is more accurate. MICKEY_STT_MODEL picks one.
        self._model = WhisperModel(model or os.environ.get("MICKEY_STT_MODEL") or "tiny.en",
                                   device="cpu", compute_type="int8")

    def transcribe(self, audio, sample_rate: int = SAMPLE_RATE) -> str:
        segments, _ = self._model.transcribe(audio, language="en", beam_size=1, vad_filter=True,
                                             initial_prompt=VOCAB_HINT)
        return " ".join(s.text.strip() for s in segments).strip()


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


def clean_command(text: str) -> str:
    """Turns what was heard into a task: drops the wake word ("Hey Mickey,"), polite filler, and trailing noise."""
    t = (text or "").strip()
    t = _WAKE.sub("", t, count=1)
    for _ in range(3):
        t2 = _FILLER.sub("", t, count=1)
        if t2 == t:
            break
        t = t2
    t = t.strip(" \t\r\n.,;!?")
    return (t[:1].lower() + t[1:]) if t else ""


def listen_once(transcriber: Transcriber, record: Optional[Callable[[float], object]] = None,
                seconds: float = 5.0) -> str:
    """Record, transcribe, clean. Returns "" if nothing intelligible was said."""
    audio = (record or record_seconds)(seconds)
    return clean_command(transcriber.transcribe(audio))
