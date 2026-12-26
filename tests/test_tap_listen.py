"""One tap on the mic: listen to one request, stop when the talking stops, hand the text on. No key to hold."""
import threading
import time

import numpy as np

from mickey.talk import BLOCK, SAMPLE_RATE, Talk


class _Stream:
    """A microphone that speaks for `speech_s` seconds (a tone), then goes quiet."""

    def __init__(self, put, speech_s=0.9, quiet_s=1.6):
        self.put, self.speech_s, self.quiet_s = put, speech_s, quiet_s
        self.stop = threading.Event()

    def __enter__(self):
        def run():
            n = int((self.speech_s + self.quiet_s) * SAMPLE_RATE / BLOCK)
            for i in range(n):
                if self.stop.is_set():
                    return
                t = (np.arange(BLOCK) + i * BLOCK) / SAMPLE_RATE
                loud = i * BLOCK / SAMPLE_RATE < self.speech_s
                self.put((0.3 * np.sin(2 * np.pi * 220 * t) if loud else 0.0005 * np.random.randn(BLOCK)).astype("float32"))
                time.sleep(BLOCK / SAMPLE_RATE / 20)          # 20x real time
        threading.Thread(target=run, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.stop.set()


class _STT:
    def transcribe(self, audio, sample_rate=SAMPLE_RATE):
        return "open the calculator"


def _talk(events, texts):
    return Talk(on_state=lambda s, t: events.append((s, t)), on_level=lambda lv: None, on_text=texts.append,
                transcriber_factory=lambda: _STT(), stream_factory=lambda put: _Stream(put))


def _wait(cond, s=5.0):
    end = time.time() + s
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


def test_a_tap_listens_once_and_stops_when_you_stop_talking():
    events, texts = [], []
    t = _talk(events, texts)
    assert t.tap_start() is True
    assert events[0][0] == "listening"
    assert _wait(lambda: texts)
    assert texts == ["open the calculator"]
    assert not t.tap_listening and not t.busy.is_set()


def test_a_second_tap_while_listening_cancels():
    events, texts = [], []
    t = _talk(events, texts)
    assert t.tap_start()
    t.tap_cancel()
    assert not t.tap_listening and not t.busy.is_set()
    time.sleep(0.3)
    assert texts == []
    assert events[-1][0] == "idle"


def test_silence_says_so_instead_of_hanging():
    events, texts = [], []
    t = Talk(on_state=lambda s, x: events.append((s, x)), on_level=lambda lv: None, on_text=texts.append,
             transcriber_factory=lambda: _STT(), stream_factory=lambda put: _Stream(put, speech_s=0.0, quiet_s=0.5))
    assert t.tap_start(timeout=0.4)
    assert _wait(lambda: any(s == "idle" for s, _ in events))
    assert texts == [] and not t.busy.is_set()


def test_tapping_the_mic_while_always_listening_turns_it_off():
    from types import SimpleNamespace
    from mickey.ui.overlay import Overlay
    seen = []
    ov = SimpleNamespace(_lock_state=lambda: "listen", _request_mode=seen.append, on_mic=lambda: seen.append("talk"))
    Overlay._mic_click(ov)
    assert seen == ["off"]                                # it ends the listening, it doesn't start another recording
    seen.clear()
    ov = SimpleNamespace(_lock_state=lambda: "off", _request_mode=seen.append, on_mic=lambda: seen.append("talk"), docked=True,
                      bar_status=lambda *a, **k: None, _mic_hide_tip_now=lambda: None)
    Overlay._mic_click(ov)
    assert seen == ["talk"]


def test_the_words_stream_in_while_you_are_still_talking():
    events, texts, live = [], [], []
    t = Talk(on_state=lambda s, x: events.append((s, x)), on_level=lambda lv: None, on_text=texts.append,
             transcriber_factory=lambda: _STT(), stream_factory=lambda put: _Stream(put, speech_s=1.6, quiet_s=1.6))
    t.on_partial = lambda text, always: live.append((text, always))
    assert t.tap_start()
    assert _wait(lambda: texts)
    assert live and live[0] == ("open the calculator", False)      # shown before the final text arrived
    assert texts == ["open the calculator"]


def test_a_noisy_room_does_not_keep_the_listener_from_hearing_you_stop():
    """The log showed every utterance running to the 15 s limit: a steady -38 dB room counted as speech for ever."""
    import numpy as np
    from mickey.talk import BLOCK, SAMPLE_RATE, Segmenter
    rng = np.random.default_rng(1)

    def block(db):
        return (rng.standard_normal(BLOCK) * 10 ** (db / 20)).astype("float32")
    per = SAMPLE_RATE / BLOCK
    seg, out, spoke_at = Segmenter(), [], None
    for i in range(int(per * 9)):                      # 3 s of room, 1.5 s of voice, then the room again
        t = i / per
        speaking = 3.0 <= t < 4.5
        if speaking and spoke_at is None:
            spoke_at = t
        a = seg.feed(block(-24 if speaking else -38))
        if a is not None:
            out.append((t, len(a) / SAMPLE_RATE))
    assert out, "the utterance never ended"
    t_end, length = out[0]
    assert t_end < 4.5 + 2.5 and length < 6, (t_end, length)         # it ended soon after you stopped, not at the 15 s limit


def load_tests(loader, tests, pattern):                     # plain functions: without this `python -m unittest` (and CI) skips them
    import unittest
    tests.addTests(unittest.FunctionTestCase(f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f))
    return tests
