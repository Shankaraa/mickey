"""Voice input: the text handling and the confirm-first flow, with a fake microphone and fake speech-to-text."""

import unittest

from mickey.voice import VoiceUnavailable, clean_command, listen_once


class FakeSTT:
    def __init__(self, text):
        self.text, self.heard = text, None

    def transcribe(self, audio, sample_rate=16000):
        self.heard = audio
        return self.text


class TestVoice(unittest.TestCase):
    def test_wake_word_and_filler_are_dropped(self):
        self.assertEqual(clean_command("Hey Mickey, please open Notepad."), "open Notepad")
        self.assertEqual(clean_command("Mickey: can you export invoice INV-1003 as PDF?"), "export invoice INV-1003 as PDF")
        self.assertEqual(clean_command("  Open Paint  "), "open Paint")
        self.assertEqual(clean_command(""), "")
        self.assertEqual(clean_command("Hey Mickey"), "")

    def test_listen_once_uses_the_recorder_and_the_transcriber(self):
        stt = FakeSTT("Okay Mickey, open the calculator.")
        text = listen_once(stt, record=lambda s: [0.0] * int(s), seconds=2)
        self.assertEqual(text, "open the calculator")
        self.assertEqual(len(stt.heard), 2)

    def test_missing_libraries_give_one_clear_message(self):
        import sys
        from unittest import mock
        from mickey.voice import FasterWhisperTranscriber
        with mock.patch.dict(sys.modules, {"faster_whisper": None}):
            with self.assertRaises(VoiceUnavailable) as cm:
                FasterWhisperTranscriber()
        self.assertIn("pip install", str(cm.exception))

    def test_cli_registers_listen(self):
        import inspect
        from mickey import cli
        self.assertIn('"listen": cmd_listen', inspect.getsource(cli.main))


if __name__ == "__main__":
    unittest.main()


class TestTranscriberOptions(unittest.TestCase):
    def test_vocabulary_hint_is_sent_and_model_is_configurable(self):
        import os
        import sys
        import types
        from unittest import mock

        seen = {}

        class FakeModel:
            def __init__(self, name, **kw):
                seen["model"] = name

            def transcribe(self, audio, **kw):
                seen.update(kw)
                return [types.SimpleNamespace(text=" export invoice 1003 ")], None

        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = FakeModel
        with mock.patch.dict(sys.modules, {"faster_whisper": fake}):
            from mickey import voice
            with mock.patch.dict(os.environ, {"MICKEY_STT_MODEL": "base.en"}):
                tr = voice.FasterWhisperTranscriber()
            self.assertEqual(seen["model"], "base.en")
            self.assertEqual(tr.transcribe([0.0]), "export invoice 1003")
            self.assertIn("Hey Mickey", seen["initial_prompt"])
            self.assertEqual(voice.FasterWhisperTranscriber("tiny.en") and seen["model"], "tiny.en")



import math
import unittest as _u

from mickey.voice import Endpointer, record_until_silence


def _tone(seconds, amp, rate=16000):
    return [amp * math.sin(2 * math.pi * 220 * i / rate) for i in range(int(seconds * rate))]


def _frames(parts, frame=480):
    """parts: [(seconds, amplitude)] -> a list of frames (480 samples = 30 ms at 16 kHz)."""
    samples = []
    for sec, amp in parts:
        samples += _tone(sec, amp)
    return [samples[i:i + frame] for i in range(0, len(samples) - frame + 1, frame)]


def _run(parts, **kw):
    ep = Endpointer(**kw)
    for i, f in enumerate(_frames(parts)):
        v = ep.feed(f)
        if v != Endpointer.CONTINUE:
            return v, ep.t
    return Endpointer.CONTINUE, ep.t


class TestEndpointer(_u.TestCase):
    def test_ends_shortly_after_you_stop_talking(self):
        v, t = _run([(0.5, 0.002), (1.0, 0.2), (3.0, 0.002)])
        self.assertEqual(v, Endpointer.DONE)
        self.assertLess(t, 0.5 + 1.0 + 0.7 + 0.1)          # about 0.7 s of quiet after the speech, not a fixed 5 s

    def test_a_quiet_room_with_no_speech_is_nothing(self):
        v, t = _run([(6.0, 0.002)])
        self.assertEqual(v, Endpointer.NOTHING)
        self.assertLessEqual(t, 4.1)

    def test_a_short_click_is_not_speech(self):
        v, _ = _run([(0.5, 0.002), (0.06, 0.3), (5.0, 0.002)])
        self.assertEqual(v, Endpointer.NOTHING)

    def test_a_noisy_room_raises_the_bar(self):
        # steady fan noise at 0.02 for the whole time: no speech, and the fan itself must not count as speech
        v, _ = _run([(6.0, 0.02)])
        self.assertEqual(v, Endpointer.NOTHING)
        # speech clearly above that noise still ends normally
        v, _ = _run([(0.5, 0.02), (1.0, 0.4), (2.0, 0.02)])
        self.assertEqual(v, Endpointer.DONE)

    def test_a_pause_inside_a_sentence_does_not_end_it(self):
        v, t = _run([(0.5, 0.002), (0.8, 0.2), (0.4, 0.002), (0.8, 0.2), (2.0, 0.002)])
        self.assertEqual(v, Endpointer.DONE)
        self.assertGreater(t, 0.5 + 0.8 + 0.4 + 0.8)       # it waited through the 0.4 s pause

    def test_the_time_limit_stops_a_long_ramble(self):
        v, t = _run([(0.5, 0.002), (20.0, 0.2)], max_s=5.0)
        self.assertEqual(v, Endpointer.DONE)
        self.assertLessEqual(t, 5.1)


class _FakeStream:
    """Hands out 30 ms frames from a script, like sounddevice.InputStream.read."""

    def __init__(self, parts):
        import numpy as np
        self.np = np
        self.frames = _frames(parts)
        self.i = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        f = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return self.np.array(f, dtype="float32").reshape(-1, 1), False


class TestRecordUntilSilence(_u.TestCase):
    def test_returns_the_speech_with_a_short_lead_in_and_stops_early(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy is not installed")
        fake = _FakeStream([(0.6, 0.002), (1.0, 0.3), (5.0, 0.002)])
        levels = []
        audio = record_until_silence(stream_factory=lambda block: fake, on_level=levels.append)
        seconds = len(audio) / 16000
        self.assertGreater(seconds, 1.0)                    # the whole spoken part, plus a lead-in
        self.assertLess(seconds, 2.6)                       # not the 5 quiet seconds that follow
        self.assertTrue(levels and max(levels) > 0.1)

    def test_nothing_said_gives_empty_audio_and_listen_once_returns_empty_text(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy is not installed")
        audio = record_until_silence(stream_factory=lambda block: _FakeStream([(6.0, 0.002)]))
        self.assertEqual(len(audio), 0)
        stt = type("S", (), {"transcribe": lambda self, a, sample_rate=16000: "should not be called"})()
        self.assertEqual(listen_once(stt, record=lambda s: []), "")
