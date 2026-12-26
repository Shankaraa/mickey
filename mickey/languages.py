"""Talk to Mickey in your own language.

    mickey config ui.language=hi          Hindi        (or ta, te, bn, mr, gu, kn, ml, es, fr, de, pt, zh, ja, auto)
    mickey languages                      the list, and what to install

What changes when you pick a language, and what doesn't:

  * The speech model. The default English models ("tiny.en", "base.en") only know English, so any other language
    uses a multilingual one. Whisper's smallest multilingual models are poor on Indian languages, so the default
    for them is "small" (about 460 MB, downloaded once). `MICKEY_STT_MODEL` still wins if you set it.
  * The vocabulary hint, the wake word ("Mickey" is also taken in the language's own script) and the polite filler
    that is dropped ("please", "कृपया").
  * What does NOT change: your request goes to the model you chose (`mickey use`), which reads many languages. The
    instant commands ("scroll down", "next tab") and the question detector that decides "point, don't click" are
    still English only, so in another language a question like "where is Save?" is handled as a request and shows its
    plan first instead of just pointing. Nothing acts without the safety gate, whatever the language.
  * Accuracy is NOT measured here. The speech engine is Whisper; Mickey has not been tested with real speakers of these
    languages yet. `auto` lets Whisper detect the language per request, which is less accurate than naming it.
    Tell us how it went for your voice and accent (see docs/LANGUAGES.md).

Everything runs on this computer. Pure functions and an injectable model keep it unit tested without audio.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Callable, Optional

from .voice import SAMPLE_RATE, VOCAB_HINT, VoiceUnavailable, clean_command

log = logging.getLogger("mickey.languages")


@dataclass(frozen=True)
class Language:
    code: str                    # Whisper's language code
    name: str
    native: str
    hint: str = ""               # a short sentence of the words Mickey hears most, in this language (biases spelling only)
    wake: tuple[str, ...] = ()   # extra spellings of "Mickey" in this language's script
    filler: tuple[str, ...] = () # polite openers that are not part of the request


LANGUAGES: dict[str, Language] = {l.code: l for l in [
    Language("en", "English", "English", VOCAB_HINT),
    Language("hi", "Hindi", "हिन्दी", "मिकी, फ़ाइल मेनू खोलो। सेव बटन पर क्लिक करो। अपना नाम लिखो।",
             ("मिकी", "मिक्की", "मिकि"), ("कृपया", "ज़रा", "जरा", "प्लीज़", "प्लीज")),
    Language("ta", "Tamil", "தமிழ்", "மிக்கி, ஃபைல் மெனுவைத் திற. சேமி பொத்தானை அழுத்து. உன் பெயரை எழுது.",
             ("மிக்கி", "மிக்கே"), ("தயவுசெய்து", "ப்ளீஸ்")),
    Language("te", "Telugu", "తెలుగు", "", ("మిక్కీ", "మిక్కి"), ("దయచేసి", "ప్లీజ్")),
    Language("bn", "Bengali", "বাংলা", "", ("মিকি", "মিকী"), ("দয়া করে", "প্লিজ")),
    Language("mr", "Marathi", "मराठी", "", ("मिकी", "मिक्की"), ("कृपया", "प्लीज")),
    Language("gu", "Gujarati", "ગુજરાતી", "", ("મિકી",), ("મહેરબાની કરીને", "પ્લીઝ")),
    Language("kn", "Kannada", "ಕನ್ನಡ", "", ("ಮಿಕ್ಕಿ", "ಮಿಕಿ"), ("ದಯವಿಟ್ಟು", "ಪ್ಲೀಸ್")),
    Language("ml", "Malayalam", "മലയാളം", "", ("മിക്കി",), ("ദയവായി", "പ്ലീസ്")),
    Language("es", "Spanish", "Español", "", (), ("por favor",)),
    Language("fr", "French", "Français", "", (), ("s'il te plaît", "s'il vous plaît")),
    Language("de", "German", "Deutsch", "", (), ("bitte",)),
    Language("pt", "Portuguese", "Português", "", (), ("por favor",)),
    Language("zh", "Chinese", "中文", "", ("米奇",), ("请", "請")),
    Language("ja", "Japanese", "日本語", "", ("ミッキー",), ("お願いします", "ください")),
]}

AUTO = "auto"
INDIC = {"hi", "ta", "te", "bn", "mr", "gu", "kn", "ml"}


def resolve(code: str) -> Optional[Language]:
    """The Language for a code like "hi" or "HI " or "hi-IN"; None for "auto"/"" or an unknown one."""
    c = (code or "").strip().lower().replace("_", "-").split("-")[0]
    return LANGUAGES.get(c)


def check(code: str) -> str:
    """A normalised code (a known one, or "auto"). Raises ValueError with the list when it isn't supported."""
    c = (code or "en").strip().lower()
    if c in ("", AUTO):
        return AUTO if c == AUTO else "en"
    lang = resolve(c)
    if lang is None:
        raise ValueError(f"unknown language {code!r}. Supported: auto, " + ", ".join(LANGUAGES))
    return lang.code


def pick_model(code: str, env_model: str = "") -> str:
    """Which Whisper model to load. An explicit MICKEY_STT_MODEL wins, unless it is English-only for another language."""
    code = check(code)
    explicit = (env_model or "").strip()
    if explicit:
        if explicit.endswith(".en") and code != "en":
            raise VoiceUnavailable(
                f"The speech model {explicit!r} only knows English. For {code!r} use a multilingual model, for example "
                f"MICKEY_STT_MODEL=small (about 460 MB, downloaded once).")
        return explicit
    if code == "en":
        return "tiny.en"
    return "small" if code in INDIC or code in ("zh", "ja", AUTO) else "base"


def hint_for(code: str) -> str:
    lang = resolve(code)
    return lang.hint if lang is not None else ""


# ------------------------------------------------------------------------------------------------ text clean-up
def clean_for(text: str, code: str) -> str:
    """`voice.clean_command` plus this language's own wake spelling and polite filler."""
    lang = resolve(code)
    t = (text or "").strip()
    if lang is not None and lang.code != "en":
        if lang.wake:
            alts = "|".join(re.escape(w) for w in lang.wake)
            # only as a whole word: "மிக்கிரி" is not "மிக்கி" + "ரி"
            t = re.sub(rf"^\s*(?:(?:{alts})|mickey)(?:[\s,:.!\-।、，]+|$)", "", t, count=1, flags=re.I)
        if lang.filler:
            fal = "|".join(re.escape(w) for w in lang.filler)
            for _ in range(3):
                t2 = re.sub(rf"^\s*(?:{fal})[\s,।、，]+", "", t, count=1, flags=re.I)
                if t2 == t:
                    break
                t = t2
        t = t.strip(" \t\r\n.,;!?।、，。！？")
        return t
    return clean_command(t)


# ------------------------------------------------------------------------------------------------ the engine
class MultilingualTranscriber:
    """faster-whisper on the CPU for `language` (or "auto"). `model_factory(name)` is injectable for tests."""

    def __init__(self, language: str = "en", model: Optional[str] = None,
                 model_factory: Optional[Callable[[str], object]] = None):
        self.language = check(language)
        self.model_name = pick_model(self.language, model if model is not None else os.environ.get("MICKEY_STT_MODEL", ""))
        if model_factory is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:
                raise VoiceUnavailable('Voice needs faster-whisper. Install it with: pip install -e ".[voice]"') from e

            def model_factory(name):
                return WhisperModel(name, device="cpu", compute_type="int8")
        self._model = model_factory(self.model_name)

    def transcribe(self, audio, sample_rate: int = SAMPLE_RATE, clean: bool = True, hint: Optional[str] = None) -> str:
        """`clean=False` keeps the wake word in the text (always-listen has to see it to know it was called)."""
        kw = dict(beam_size=1, vad_filter=True, temperature=0.0, condition_on_previous_text=False)
        if self.language != AUTO:
            kw["language"] = self.language
            if hint and self.language != "en":
                return ""                          # the command words are English: no second try in another language
            other = hint_for(self.language)
            if self.language == "en":
                kw["initial_prompt"] = hint or VOCAB_HINT  # helps spelling a lot; an echo of it in a noisy room is thrown away below
            elif other:
                kw["initial_prompt"] = other
        # Decoding is lazy (errors surface while the segments are read), and the model can choke on odd audio. The sentence
        # is already cut by us, so a failure retries without the speech detector, then without the vocabulary hint.
        attempts = [dict(kw), {**kw, "vad_filter": False}, {k: v for k, v in kw.items() if k not in ("vad_filter", "initial_prompt", "hotwords")}]
        for i, k in enumerate(attempts):
            try:
                segments, _info = self._model.transcribe(audio, **k)
                segments = list(segments)
                break
            except (IndexError, ValueError, AssertionError, RuntimeError) as e:
                log.warning("transcription attempt %d failed: %r", i + 1, e, exc_info=(i == 0))
                if i == len(attempts) - 1:
                    raise
        from .voice import _is_speech_segment
        words = " ".join(s.text.strip() for s in segments if _is_speech_segment(s)).strip()
        words = _collapse_repeats(words)
        return clean_for(words, self.language) if clean else words


def _collapse_repeats(text: str) -> str:
    """A model that is unsure sometimes says one sentence over and over ("Click the Save button. Click the Save button. …").
    Three or more in a row is that, not you: nothing was said. "Down. Down. Down." is you."""
    from .agent.instant import only_looks
    parts = [p.strip().lower() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
    run = 1
    for a, b in zip(parts, parts[1:]):
        run = run + 1 if a == b else 1
        if run >= 3 and ("mickey" in a or not only_looks(a)):
            return ""
    return text


def make_transcriber(language: str = "en"):
    """The transcriber for `ui.language`: the plain English one for "en", the multilingual one otherwise."""
    return MultilingualTranscriber(check(language))


def describe() -> list[str]:
    lines = ["Languages (set with: mickey config ui.language=<code>):", ""]
    for l in LANGUAGES.values():
        model = pick_model(l.code)
        note = "" if l.hint or l.code == "en" else "  no vocabulary hint yet"
        lines.append(f"  {l.code:<5} {l.name:<11} {l.native:<10} model {model}{note}")
    lines += ["  auto  detect the language of each request (less accurate than naming it)", "",
              "Needs the voice extras: pip install -e \".[voice]\". Accuracy has not been measured with real speakers yet;",
              "see docs/LANGUAGES.md and tell us how it works for your voice."]
    return lines
