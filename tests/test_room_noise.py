"""The end of a sentence is when the VOICE stops, not when the room goes silent: a fan, a keyboard or a chair must not keep
Mickey waiting (it once took 15 seconds to act on "Scroll up. Scroll up. Scroll up.")."""
import threading
import time

import numpy as np

from mickey import talk
from mickey.talk import BLOCK, SAMPLE_RATE, Listener, Segmenter, SpeechDetector

PER = SAMPLE_RATE / BLOCK
RNG = np.random.default_rng(3)


def _hiss(level):
    return (RNG.normal(0, 1, BLOCK) * level).astype(np.float32)


def _room():
    """(block, is it a voice): 1 s of quiet, 1 s of voice, then 6 s of a key press every 0.2 s."""
    for _ in range(int(PER)):
        yield _hiss(.0008), 0.02
    for _ in range(int(PER)):
        yield _hiss(.1), 0.95
    for i in range(int(6 * PER)):
        yield _hiss(.08 if i % 7 == 0 else .0008), 0.03


def _first_cut(with_voice):
    seg = Segmenter()
    for i, (b, p) in enumerate(_room()):
        if seg.feed(b, p if with_voice else None) is not None:
            return i / PER - 2.0
    return None


def test_key_presses_do_not_hold_the_sentence_open():
    assert _first_cut(False) is None                        # by loudness alone it would still be waiting after 6 s
    assert 0.6 <= _first_cut(True) <= 1.0


def test_a_short_command_is_offered_after_a_third_of_a_second_of_no_voice():
    seg, at = Segmenter(), None
    for i, (b, p) in enumerate(_room()):
        seg.feed(b, p)
        if at is None and seg.pause() is not None:
            at = i / PER - 2.0
    assert at is not None and at <= 0.45


def test_noise_alone_never_starts_a_sentence():
    seg = Segmenter()
    for i in range(int(8 * PER)):
        assert seg.feed(_hiss(.08 if i % 7 == 0 else .0008), 0.03) is None
        assert not seg._speech


class _Session:
    """Says "voice" for loud input; checks the shapes the real detector needs."""
    def __init__(self):
        self.n = 0

    def run(self, _names, x):
        assert x["input"].shape == (1, 576) and x["h"].shape == x["c"].shape == (1, 1, 128)
        self.n += 1
        return np.array([[float(np.abs(x["input"]).max() > .2)]], dtype=np.float32), x["h"], x["c"]


def test_the_detector_is_fed_in_the_pieces_it_was_made_for_and_a_quiet_microphone_is_lifted():
    s = _Session()
    d = SpeechDetector(s)
    for _ in range(32):
        d(np.zeros(BLOCK, dtype=np.float32))
    assert s.n == 32 * BLOCK // 512 and d.p == 0.0
    for _ in range(4):
        d(np.full(BLOCK, .02, dtype=np.float32))
    assert d.p == 1.0


def _listen(detector):
    put, got, done = [], [], threading.Event()

    class Src:
        def __init__(self, cb):
            put.append(cb)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    lis = Listener(lambda a: "scroll down", lambda t: (got.append(t), done.set()), None, Src, detector=detector)
    for i in range(int(4 * PER)):
        put[0](_hiss(.1 if PER < i < 2 * PER else .0008))
    done.wait(3)
    lis.stop()
    return got


def test_a_detector_that_breaks_or_is_missing_leaves_mickey_listening_by_loudness():
    def broken(_block):
        raise RuntimeError("no")
    assert _listen(lambda: broken) == ["scroll down"]
    assert _listen(lambda: None) == ["scroll down"]


def test_the_detector_is_loaded_away_from_the_window_so_pulling_the_mic_never_freezes_it():
    where = []

    def make():
        where.append(threading.current_thread().name)
        time.sleep(.2)
    t = time.monotonic()
    lis = Listener(lambda a: "", lambda t: None, None, lambda cb: type("S", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: None})(),
                   detector=make)
    assert time.monotonic() - t < .15
    time.sleep(.3)
    lis.stop()
    assert where == ["talk-always"]


def test_only_the_real_microphone_gets_the_detector():
    t = talk.Talk(lambda *a: None, lambda *a: None, lambda t: None, stream_factory=lambda cb: None)
    assert t._detector() is None
    t._stream_factory = None
    assert t._detector() is talk.speech_detector
