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
            self.assertIn("invoice", seen["initial_prompt"])
            self.assertEqual(voice.FasterWhisperTranscriber("tiny.en") and seen["model"], "tiny.en")

