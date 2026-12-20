"""`mickey voice-check` (mickey/voicecheck.py) and `mickey update` (mickey/update.py): with synthetic audio and a fake GitHub."""
import io
import json
import math
import unittest
from contextlib import redirect_stdout
from unittest import mock

import numpy as np

from mickey import update, voicecheck

RATE = voicecheck.SAMPLE_RATE


def clip(quiet_before=2.0, speak=2.0, quiet_after=2.0, amp=0.25, room=0.002, seed=1):
    rng = np.random.default_rng(seed)
    n = lambda s: rng.normal(0, room, int(s * RATE))
    t = np.arange(int(speak * RATE)) / RATE
    voice = amp * np.sin(2 * math.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * math.pi * 3 * t)) + rng.normal(0, room, len(t))
    return np.concatenate([n(quiet_before), voice, n(quiet_after)]).astype(np.float32)


class VoiceCheckTest(unittest.TestCase):
    def test_finds_when_speech_starts_and_stops(self):
        r = voicecheck.analyse(clip(), RATE)
        self.assertTrue(r.usable, r.problems)
        self.assertAlmostEqual(r.speech_start_s, 2.0, delta=0.15)
        self.assertAlmostEqual(r.speech_end_s, 4.0, delta=0.15)
        self.assertGreater(r.snr_db, 25)
        self.assertEqual(r.clipped_pct, 0.0)

    def test_silence_and_no_audio_say_what_to_check(self):
        r = voicecheck.analyse(np.zeros(RATE * 4, np.float32), RATE)
        self.assertFalse(r.usable)
        self.assertIn("microphone", " ".join(r.problems).lower())
        e = voicecheck.analyse(np.zeros(0, np.float32), RATE)
        self.assertFalse(e.usable)
        self.assertIsNone(e.speech_start_s)

    def test_clipping_a_noisy_room_and_a_quiet_voice_are_each_named(self):
        loud = voicecheck.analyse(np.clip(clip(amp=3.0), -1, 1), RATE)
        self.assertGreater(loud.clipped_pct, 0.5)
        self.assertTrue(any("clipping" in p for p in loud.problems))
        noisy = voicecheck.analyse(clip(room=0.05, amp=0.3), RATE)
        self.assertTrue(any("noisy" in p for p in noisy.problems), noisy.problems)
        quiet = voicecheck.analyse(clip(amp=0.004, room=0.0004), RATE)
        self.assertTrue(any("quiet" in p or "Almost no sound" in p for p in quiet.problems), quiet.problems)

    def test_a_single_click_is_not_speech(self):
        a = np.zeros(RATE * 4, np.float32); a[RATE * 2: RATE * 2 + 100] = 0.9
        self.assertIsNone(voicecheck.analyse(a, RATE).speech_start_s)

    def test_run_prints_a_report_a_person_can_paste(self):
        out = io.StringIO()
        rep = voicecheck.run(6.0, record=lambda s: clip(), say=lambda s: print(s, file=out), device="Test mic")
        text = out.getvalue()
        self.assertIn("Microphone: Test mic", text)
        self.assertIn("Speech: started at", text)
        self.assertTrue(rep.usable)

    def test_the_command_is_not_a_crash_without_the_voice_libraries(self):
        from mickey import cli
        from mickey.voice import VoiceUnavailable
        out = io.StringIO()
        with mock.patch("mickey.voicecheck.run", side_effect=VoiceUnavailable("Voice needs sounddevice.")), redirect_stdout(out):
            code = cli.main(["voice-check"])
        self.assertEqual(code, 2)
        self.assertIn("sounddevice", out.getvalue())


def fake_release(tag="v0.2.0", pre=False, assets=("SHA256SUMS", "Mickey-Setup.exe")):
    body = {"tag_name": tag, "html_url": f"https://github.com/Shankaraa/mickey/releases/tag/{tag}", "prerelease": pre,
            "assets": [{"name": n, "browser_download_url": f"https://example.invalid/{n}"} for n in assets]}
    return lambda url: json.dumps(body).encode()


class UpdateTest(unittest.TestCase):
    def test_version_order(self):
        v = update.parse_version
        self.assertLess(v("0.1.0"), v("0.1.1"))
        self.assertLess(v("v0.9.9"), v("1.0.0"))
        self.assertLess(v("0.3.0rc1"), v("0.3.0"))
        self.assertLess(v("0.3.0rc1"), v("0.3.0rc2"))
        self.assertEqual(v("v1.2"), v("1.2.0"))
        self.assertEqual(v("nonsense"), (0, 0, 0, 0))

    def test_a_newer_release_is_reported_with_links_and_no_install(self):
        newer, msg = update.check("0.1.0", fake_release())
        self.assertTrue(newer)
        self.assertIn("v0.2.0", msg)
        self.assertIn("releases/tag/v0.2.0", msg)
        self.assertIn("SHA256SUMS", msg)
        self.assertIn("Nothing was downloaded or installed", msg)

    def test_the_same_or_an_older_or_a_pre_release_is_not_news(self):
        self.assertFalse(update.check("0.2.0", fake_release("v0.2.0"))[0])
        self.assertFalse(update.check("0.3.0", fake_release("v0.2.0"))[0])
        self.assertFalse(update.check("0.1.0", fake_release("v0.2.0rc1", pre=True))[0])
        self.assertIn("up to date", update.check("0.2.0", fake_release("v0.2.0"))[1])

    def test_a_failed_check_is_quiet_and_harmless(self):
        def boom(url):
            raise OSError("offline")
        newer, msg = update.check("0.1.0", boom)
        self.assertFalse(newer)
        self.assertIn("Couldn't check", msg)
        self.assertFalse(update.check("0.1.0", lambda u: b"not json")[0])

    def test_it_sends_nothing_but_a_fixed_url_and_a_plain_client_name(self):
        seen = {}

        class R:
            def read(self):
                return fake_release()("")
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def fake_open(req, timeout=None):
            seen["url"], seen["headers"], seen["timeout"] = req.full_url, dict(req.header_items()), timeout
            return R()
        with mock.patch("urllib.request.urlopen", fake_open):
            update.latest_release()
        self.assertEqual(seen["url"], update.API)
        self.assertTrue(seen["url"].startswith("https://api.github.com/repos/"))
        self.assertLessEqual(seen["timeout"], 5)
        self.assertEqual(set(k.lower() for k in seen["headers"]), {"accept", "user-agent"})

    def test_checking_is_off_by_default_and_the_command_prints_the_message(self):
        from mickey import cli
        from mickey.core.config import UIConfig
        self.assertFalse(UIConfig().check_updates)
        out = io.StringIO()
        with mock.patch("mickey.update._fetch", lambda url, timeout=4.0: fake_release("v9.9.9")(url)), redirect_stdout(out):
            self.assertEqual(cli.main(["update"]), 0)
        self.assertIn("v9.9.9", out.getvalue())


if __name__ == "__main__":
    unittest.main()
