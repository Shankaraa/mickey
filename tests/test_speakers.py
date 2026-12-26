"""A "Hey Mickey, send it" played by a video or a call must never reach the planner: speech that overlaps with sound from
the computer's own speakers is dropped before it is transcribed."""
import time

from mickey.speakers import SpeakerWatch
from mickey.talk import Listener, Segmenter
from tests.test_tap_listen import _Stream, _STT, _wait


class _Clock:
    t = 100.0

    def __call__(self):
        return self.t


def test_the_watch_remembers_recent_sound_and_forgets_old_sound():
    clk, level = _Clock(), [0.5]
    w = SpeakerWatch(level=lambda: level[0], clock=clk)
    assert w.playing(2.0) is False
    w.sample()
    assert w.playing(2.0) is True
    clk.t += 5
    level[0] = 0.0
    w.sample()
    assert w.playing(2.0) is False and w.playing(10.0) is True


def test_no_meter_means_cant_tell_not_false():
    w = SpeakerWatch(level=None)
    w._level = None
    assert w.playing(2.0) is None and not w.available


def _listener(texts, check):
    return Listener(lambda a: "hey mickey send it", texts.append, stream_factory=lambda put: _Stream(put), speaker_check=check,
                    segmenter=Segmenter(warm_s=0.0))


def test_speech_during_speaker_sound_is_dropped():
    texts = []
    lis = _listener(texts, lambda secs: True)
    time.sleep(2.0)
    lis.stop()
    assert texts == []


def test_speech_in_a_quiet_room_still_gets_through():
    texts = []
    lis = _listener(texts, lambda secs: False)
    assert _wait(lambda: texts)
    lis.stop()
    assert texts == ["hey mickey send it"]


def test_a_meter_that_cant_tell_does_not_block_the_user():
    texts = []
    lis = _listener(texts, lambda secs: None)
    assert _wait(lambda: texts)
    lis.stop()


def load_tests(loader, tests, pattern):                     # plain functions: without this `python -m unittest` (and CI) skips them
    import unittest
    tests.addTests(unittest.FunctionTestCase(f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f))
    return tests
