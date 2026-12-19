"""Hold-to-talk (mickey/talk.py) and spoken replies (mickey/speak.py), with a fake microphone, key and voice."""

import threading
import time
import unittest

import numpy as np

from mickey import speak, talk


class FakeStream:
    """Feeds blocks to the callback from a thread until the context exits, like sounddevice.InputStream."""

    def __init__(self, callback, amp=0.3):
        self.cb, self.amp, self.stop = callback, amp, threading.Event()
        self.t = None

    def __enter__(self):
        def run():
            while not self.stop.is_set():
                self.cb(np.full(talk.BLOCK, self.amp, dtype=np.float32))
                time.sleep(0.005)
        self.t = threading.Thread(target=run, daemon=True)
        self.t.start()
        return self

    def __exit__(self, *a):
        self.stop.set()
        self.t.join(1)


class FakeSTT:
    def __init__(self, text="Hey Mickey, open the File menu."):
        self.text, self.calls = text, 0

    def transcribe(self, audio, sample_rate=16000):
        self.calls += 1
        self.audio_len = len(audio)
        return self.text


def make(text="Hey Mickey, open the File menu.", key_down=None, max_s=30.0, amp=0.3):
    ev = {"states": [], "levels": [], "texts": []}
    tk = talk.Talk(on_state=lambda s, t: ev["states"].append((s, t)), on_level=ev["levels"].append,
                   on_text=ev["texts"].append, transcriber_factory=lambda: FakeSTT(text),
                   stream_factory=lambda cb: FakeStream(cb, amp), key_down=key_down, max_s=max_s, poll_s=0.005)
    return tk, ev


def wait(cond, s=3.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class MeterTest(unittest.TestCase):
    def test_silence_is_zero_and_full_scale_is_one(self):
        self.assertEqual(talk.rms_db(np.zeros(100)), talk.FLOOR_DB)
        self.assertAlmostEqual(talk.rms_db(np.ones(100)), 0.0, places=3)
        self.assertEqual(talk.rms_db([]), talk.FLOOR_DB)

    def test_it_rises_fast_and_falls_slowly(self):
        m = talk.LevelMeter()
        loud, quiet = np.full(480, 0.5), np.zeros(480)
        up = [m.update(loud) for _ in range(3)]
        peak = up[-1]
        down = [m.update(quiet) for _ in range(3)]
        self.assertGreater(up[0], 0.3, "attack is quick")
        self.assertLess(peak - down[0], peak * 0.3, "release is gentle")
        self.assertTrue(all(0.0 <= v <= 1.0 for v in up + down))


class HoldToTalkTest(unittest.TestCase):
    def test_hold_then_release_delivers_the_cleaned_text_and_a_moving_meter(self):
        held = {"v": True}
        tk, ev = make(key_down=lambda: held["v"])
        tk.pressed()
        self.assertEqual(ev["states"][0][0], "listening")
        self.assertIn("release", ev["states"][0][1])
        time.sleep(0.6)
        held["v"] = False
        self.assertTrue(wait(lambda: ev["texts"]), ev)
        self.assertEqual(ev["texts"], ["open the File menu"], "wake word and trailing full stop are cleaned")
        self.assertIn("transcribing", [s for s, _ in ev["states"]])
        self.assertGreater(max(ev["levels"]), 0.5)
        self.assertEqual(ev["levels"][-1], 0.0, "the meter returns to zero")
        self.assertTrue(wait(lambda: not tk.busy.is_set()))

    def test_toggle_mode_without_a_key_probe_stops_on_the_second_press(self):
        tk, ev = make(key_down=None)
        tk.pressed()
        self.assertIn("press again", ev["states"][0][1])
        time.sleep(0.6)
        tk.pressed()
        self.assertTrue(wait(lambda: ev["texts"]), ev)

    def test_a_tap_is_not_speech(self):
        held = {"v": True}
        tk, ev = make(key_down=lambda: held["v"])
        tk.pressed()
        held["v"] = False
        self.assertTrue(wait(lambda: ev["states"][-1][0] == "idle"), ev)
        self.assertEqual(ev["texts"], [])
        self.assertIn("Hold the key", ev["states"][-1][1])

    def test_silence_that_transcribes_to_nothing_says_so(self):
        held = {"v": True}
        tk, ev = make(text="", key_down=lambda: held["v"])
        tk.pressed()
        time.sleep(0.6)
        held["v"] = False
        self.assertTrue(wait(lambda: ev["states"][-1][0] == "idle"), ev)
        self.assertIn("didn't catch", ev["states"][-1][1])

    def test_the_time_cap_stops_a_stuck_key(self):
        tk, ev = make(key_down=lambda: True, max_s=0.5)
        tk.pressed()
        self.assertTrue(wait(lambda: ev["texts"], 4), "recording must end by itself")

    def test_no_microphone_is_one_clear_message_not_a_crash(self):
        ev = {"s": []}

        def broken(cb):
            raise RuntimeError("I couldn't use the microphone: no input device")
        tk = talk.Talk(on_state=lambda s, t: ev["s"].append((s, t)), on_level=lambda v: None, on_text=lambda t: None,
                       stream_factory=broken)
        tk.pressed()
        self.assertEqual(ev["s"], [("idle", "I couldn't use the microphone: no input device")])
        self.assertFalse(tk.busy.is_set())

    def test_a_press_while_transcribing_is_ignored(self):
        tk, ev = make(key_down=lambda: False)
        tk.busy.set()
        tk.pressed()
        self.assertFalse(tk.listening)
        self.assertEqual(ev["states"], [])

    def test_a_failing_speech_model_reports_and_recovers(self):
        ev = {"s": []}
        held = {"v": True}

        class Boom:
            def transcribe(self, a, sample_rate=16000):
                raise RuntimeError("model missing")
        tk = talk.Talk(on_state=lambda s, t: ev["s"].append((s, t)), on_level=lambda v: None, on_text=lambda t: None,
                       transcriber_factory=lambda: Boom(), stream_factory=lambda cb: FakeStream(cb),
                       key_down=lambda: held["v"], poll_s=0.005)
        tk.pressed()
        time.sleep(0.6)
        held["v"] = False
        self.assertTrue(wait(lambda: ev["s"] and ev["s"][-1][0] == "idle"), ev)
        self.assertIn("model missing", ev["s"][-1][1])
        self.assertFalse(tk.busy.is_set())


class SpeakTest(unittest.TestCase):
    def test_tidy_drops_symbols_and_caps_length(self):
        self.assertEqual(speak.tidy("✓ Done → exported INV-1003 · 3 steps"), "Done exported INV-1003 3 steps.")
        long = speak.tidy("word " * 100)
        self.assertLessEqual(len(long), speak.MAX_CHARS + 1)
        self.assertEqual(speak.tidy("Use `mickey doctor` now"), "Use now.")

    def test_only_what_needs_your_ears_is_spoken(self):
        self.assertIsNone(speak.speech_for("step", {"desc": "Click Save"}))
        self.assertIsNone(speak.speech_for("state", {"state": "acting", "text": "Working…"}))
        self.assertIsNone(speak.speech_for("plan", {"steps": ["a"], "risky": False}))
        self.assertIn("OK", speak.speech_for("confirm", {"desc": "Delete invoice"}))
        self.assertEqual(speak.speech_for("done", {"ok": True, "summary": "Exported INV-1003"}), "Exported INV-1003.")
        self.assertEqual(speak.speech_for("state", {"state": "stopped"}), "Stopped.")
        self.assertIn("check the plan", speak.speech_for("plan", {"risky": True}))

    def test_a_repeat_is_not_said_twice_and_a_dead_voice_goes_quiet(self):
        said = []

        class V:
            def say(self, t):
                said.append(t)

            def close(self):
                pass
        sp = speak.Speaker(V())
        sp.event("error", {"text": "Nope"})
        sp.event("error", {"text": "Nope"})
        self.assertEqual(said, ["Nope."])

        class Dead(V):
            def say(self, t):
                raise OSError("gone")
        sp2 = speak.Speaker(Dead())
        sp2.event("error", {"text": "x"})
        self.assertFalse(sp2.available)
        sp2.event("error", {"text": "y"})      # must not raise

    def test_opt_in_by_config_or_env_and_env_wins(self):
        import os
        from unittest import mock
        from mickey.core.config import UIConfig
        with mock.patch.dict(os.environ, {"MICKEY_SPEAK": ""}):
            self.assertFalse(speak.wanted(UIConfig()))
            self.assertTrue(speak.wanted(UIConfig(narrate_voice=True)))
        with mock.patch.dict(os.environ, {"MICKEY_SPEAK": "1"}):
            self.assertTrue(speak.wanted(UIConfig()))
        with mock.patch.dict(os.environ, {"MICKEY_SPEAK": "0"}):
            self.assertFalse(speak.wanted(UIConfig(narrate_voice=True)))


if __name__ == "__main__":
    unittest.main()
