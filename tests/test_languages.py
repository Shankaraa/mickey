"""Speaking Mickey's language (mickey/languages.py): model choice, hints, clean-up, and the engine with a fake model.
No audio and no faster-whisper needed. Accuracy with real speakers is NOT tested here."""

import io
import unittest
from contextlib import redirect_stdout

import numpy as np

from mickey import languages as L
from mickey.voice import VoiceUnavailable


class Seg:
    def __init__(self, text):
        self.text = text


class FakeModel:
    def __init__(self, text):
        self.text, self.calls = text, []

    def transcribe(self, audio, **kw):
        self.calls.append(kw)
        return [Seg(self.text)], object()


class CodesTest(unittest.TestCase):
    def test_codes_normalise_and_unknown_ones_list_the_choices(self):
        self.assertEqual(L.check("HI"), "hi")
        self.assertEqual(L.check("hi-IN"), "hi")
        self.assertEqual(L.check("ta_IN"), "ta")
        self.assertEqual(L.check("auto"), "auto")
        self.assertEqual(L.check(""), "en")
        with self.assertRaises(ValueError) as cm:
            L.check("klingon")
        self.assertIn("hi", str(cm.exception))

    def test_every_language_is_complete_enough_to_use(self):
        for code, lang in L.LANGUAGES.items():
            self.assertEqual(code, lang.code)
            self.assertTrue(lang.name and lang.native)
            self.assertIsInstance(L.pick_model(code), str)


class ModelTest(unittest.TestCase):
    def test_english_keeps_the_small_english_model_and_others_get_a_multilingual_one(self):
        self.assertEqual(L.pick_model("en"), "tiny.en")
        for code in ("hi", "ta", "bn", "zh", "ja", "auto"):
            m = L.pick_model(code)
            self.assertFalse(m.endswith(".en"), code)
            self.assertEqual(m, "small", code)
        self.assertEqual(L.pick_model("es"), "base")

    def test_an_explicit_model_wins_but_an_english_only_one_is_refused_for_other_languages(self):
        self.assertEqual(L.pick_model("hi", "medium"), "medium")
        self.assertEqual(L.pick_model("en", "base.en"), "base.en")
        with self.assertRaises(VoiceUnavailable) as cm:
            L.pick_model("hi", "tiny.en")
        self.assertIn("multilingual", str(cm.exception))


class CleanTest(unittest.TestCase):
    def test_english_is_unchanged(self):
        self.assertEqual(L.clean_for("Hey Mickey, please open the File menu.", "en"), "open the File menu")

    def test_hindi_wake_word_filler_and_danda(self):
        self.assertEqual(L.clean_for("मिकी, कृपया फ़ाइल मेनू खोलो।", "hi"), "फ़ाइल मेनू खोलो")
        self.assertEqual(L.clean_for("Mickey सेव बटन पर क्लिक करो", "hi"), "सेव बटन पर क्लिक करो")

    def test_tamil_wake_word(self):
        self.assertEqual(L.clean_for("மிக்கி, ஃபைல் மெனுவைத் திற.", "ta"), "ஃபைல் மெனுவைத் திற")

    def test_a_word_that_merely_starts_like_the_wake_word_is_kept(self):
        self.assertEqual(L.clean_for("மிக்கிரி திற", "ta"), "மிக்கிரி திற")
        self.assertEqual(L.clean_for("Mickeyfoo open", "hi"), "Mickeyfoo open")

    def test_nothing_heard_stays_empty(self):
        for code in ("en", "hi", "ta", "auto"):
            self.assertEqual(L.clean_for("", code), "")
        for code in ("hi", "ta"):
            self.assertEqual(L.clean_for("  ,।. ", code), "")

    def test_japanese_and_chinese_punctuation_is_trimmed(self):
        self.assertEqual(L.clean_for("ミッキー、ファイルメニューを開いて。", "ja"), "ファイルメニューを開いて")
        self.assertEqual(L.clean_for("米奇，打开文件菜单。", "zh"), "打开文件菜单")


class EngineTest(unittest.TestCase):
    audio = np.zeros(16000, dtype=np.float32)

    def make(self, language, text, **kw):
        fm = FakeModel(text)
        made = []

        def factory(name):
            made.append(name)
            return fm
        return L.MultilingualTranscriber(language, model_factory=factory, **kw), fm, made

    def test_hindi_asks_whisper_for_hindi_with_the_hindi_hint_and_returns_a_clean_request(self):
        tr, fm, made = self.make("hi", " मिकी, कृपया फ़ाइल मेनू खोलो।")
        self.assertEqual(made, ["small"])
        self.assertEqual(tr.transcribe(self.audio), "फ़ाइल मेनू खोलो")
        self.assertEqual(fm.calls[0]["language"], "hi")
        self.assertIn("मेनू", fm.calls[0]["initial_prompt"])
        self.assertTrue(fm.calls[0]["vad_filter"])

    def test_auto_lets_whisper_detect_and_sends_no_language_or_hint(self):
        tr, fm, _ = self.make("auto", "open the File menu")
        tr.transcribe(self.audio)
        self.assertNotIn("language", fm.calls[0])
        self.assertNotIn("initial_prompt", fm.calls[0])

    def test_a_language_without_a_hint_sends_none(self):
        tr, fm, _ = self.make("te", "x")
        tr.transcribe(self.audio)
        self.assertEqual(fm.calls[0]["language"], "te")
        self.assertNotIn("initial_prompt", fm.calls[0])

    def test_english_still_gets_the_original_vocabulary_hint(self):
        from mickey.voice import VOCAB_HINT
        tr, fm, made = self.make("en", "Hey Mickey, click Save.")
        self.assertEqual(tr.transcribe(self.audio), "click Save")
        self.assertEqual(fm.calls[0]["initial_prompt"], VOCAB_HINT)
        self.assertEqual(made, ["tiny.en"])

    def test_without_the_library_the_error_says_what_to_install(self):
        import sys
        from unittest import mock
        with mock.patch.dict(sys.modules, {"faster_whisper": None}):
            with self.assertRaises(VoiceUnavailable) as cm:
                L.MultilingualTranscriber("hi")
        self.assertIn("pip install", str(cm.exception))


class ListTest(unittest.TestCase):
    def test_the_command_lists_every_language_and_is_honest_about_accuracy(self):
        from mickey import cli
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["languages"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        for c in L.LANGUAGES:
            self.assertIn(c, text)
        self.assertIn("not been measured", text)

    def test_talk_cleans_what_it_heard_in_the_configured_language(self):
        import threading
        import time
        from mickey import talk
        got = []
        done = threading.Event()

        class STT:
            def transcribe(self, audio, sample_rate=16000):
                return "मिकी, कृपया फ़ाइल मेनू खोलो।"
        tk = talk.Talk(on_state=lambda s, t: None, on_level=lambda v: None,
                       on_text=lambda t: (got.append(t), done.set()), transcriber_factory=lambda: STT(),
                       stream_factory=lambda cb: __import__("tests.test_talk", fromlist=["FakeStream"]).FakeStream(cb),
                       key_down=None, language="hi")
        tk.pressed()
        time.sleep(0.6)
        tk.pressed()
        self.assertTrue(done.wait(3))
        self.assertEqual(got, ["फ़ाइल मेनू खोलो"])


if __name__ == "__main__":
    unittest.main()
