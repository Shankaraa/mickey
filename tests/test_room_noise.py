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


# ---- the words are written down while the pause is still running ----
def _spoken(blocks, detector):
    """Feeds (loudness, times) in real order; returns what was handed on, and after how many blocks."""
    put, got = [], []

    class Src:
        def __init__(self, cb):
            put.append(cb)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass
    fed = [0]
    lis = Listener(lambda a: "scroll" if len(a) < .9 * SAMPLE_RATE else "scroll down a lot", lambda t: got.append((t, fed[0])), None, Src,
                   quick=lambda t: True, detector=detector)
    for level, n in blocks:
        for _ in range(n):
            put[0](_hiss(level))
            fed[0] += 1
            time.sleep(.004)
    time.sleep(.3)
    lis.stop()
    return [t for t, _ in got]


def _by_level(block):
    return .9 if float(np.abs(block).max()) > .05 else .02


def test_a_tiny_gap_inside_a_command_does_not_cut_it_in_two():
    out = _spoken([(.0008, 40), (.1, 14), (.0008, 7), (.1, 20), (.0008, 40)], lambda: _by_level)      # a gap of 0.2 s
    assert out == ["scroll down a lot"]


def test_with_a_detector_the_words_are_started_on_early_but_the_pause_is_the_same():
    lis = Listener(lambda a: "", lambda t: None, None, lambda cb: type("S", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: None})(),
                   detector=lambda: _by_level)
    time.sleep(.1)
    lis.stop()
    assert lis.seg.quick_n < lis.seg.sure_n == int(.33 * PER)
    assert Segmenter().quick_n == Segmenter().sure_n         # by loudness alone: as careful as before


def test_a_word_that_only_sounds_like_a_command_counts_after_the_name_only():
    from mickey.voice import called_as
    assert called_as("done.") == "down" and called_as("Stalk") == "stop" and called_as("open the door") == "open the door"
    from tests.test_always_listen import _app
    from mickey.app import App
    app, posted = _app()
    App._always_heard(app, "Done.")
    assert posted == []
    App._always_heard(app, "Mickey, done.")
    assert ("heard", {"text": "down", "run": True, "fast": True}) in posted


def test_opening_an_app_by_name_is_quick_and_waits_a_little_longer_for_more():
    from types import SimpleNamespace
    from mickey.app import App
    app = SimpleNamespace(agent=SimpleNamespace(_code_wait=None, glide=None), _bare_ok=lambda t: False)
    q = lambda t: App._quick_ok(app, t)                       # noqa: E731
    assert q("Mickey, open the calculator") == App.OPEN_QUIET_S and q("Mickey.") is True and q("Mickey, scroll down") is True
    assert not q("Mickey, open the calculator and add 7 and 8") and not q("Mickey, find me a flight")
    assert not q("open the calculator")                       # not called
    app._awake_until = time.monotonic() + 5                   # "Mickey" ... "open the calculator"
    assert q("open the calculator") == App.OPEN_QUIET_S and not q("nice weather today")


def test_words_written_down_in_the_pause_are_not_worked_out_twice():
    asked, put, got = [], [], []

    class Src:
        def __init__(self, cb):
            put.append(cb)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass
    lis = Listener(lambda a: asked.append(len(a)) or "find me a flight", got.append, None, Src, quick=lambda t: False, detector=lambda: _by_level,
                   on_partial=lambda t: None, partial_s=99)
    for level, n in ((.0008, 40), (.1, 30), (.0008, 45)):
        for _ in range(n):
            put[0](_hiss(level))
            time.sleep(.002)
    time.sleep(.3)
    lis.stop()
    assert got == ["find me a flight"] and len(asked) <= 2    # once in the pause; at most one live preview while talking
