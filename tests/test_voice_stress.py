"""Found by stress-testing the voice path with bad microphones, noisy rooms and mis-heard words. Each one failed before."""
import numpy as np

from mickey.agent import phrases
from mickey.talk import BLOCK, SAMPLE_RATE, Segmenter
from mickey.voice import _heard_as, _wake_heard, clean_command, spoken_to_text

rng = np.random.default_rng(3)


def _speech(sec, rms):
    n = int(sec * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    x = np.convolve(rng.standard_normal(n) * (0.55 + 0.45 * np.sin(2 * np.pi * 3.5 * t)) ** 1.5, np.ones(4) / 4, "same")
    return (x / np.sqrt((x ** 2).mean()) * rms).astype("float32")


def _noise(sec, rms, hum=0.0):
    n = int(sec * SAMPLE_RATE)
    return (rng.standard_normal(n) * rms + hum * np.sin(2 * np.pi * 50 * np.arange(n) / SAMPLE_RATE)).astype("float32")


def _cut(*parts):
    sig, seg, out = np.concatenate(parts), Segmenter(), []
    for i in range(0, len(sig) - BLOCK, BLOCK):
        a = seg.feed(sig[i:i + BLOCK])
        if a is not None:
            out.append(a)
    return out


def test_a_weak_microphone_is_still_heard():
    n = _noise(2, 0.0004)
    assert len(_cut(_noise(3, 0.0004), _speech(2, 0.003)[:len(n) or None] + _noise(2, 0.0004)[:len(_speech(2, 0.003))], _noise(2, 0.0004))) == 1


def test_a_fan_is_never_taken_for_a_voice():
    assert _cut(_noise(30, 0.008, hum=0.02)) == []


def test_speech_over_a_loud_steady_room_is_one_sentence_not_two():
    room = lambda s: _noise(s, 0.03, hum=0.05)          # noqa: E731
    sp = _speech(2, 0.15)
    assert len(_cut(room(6), sp + room(2)[:len(sp)], room(3))) == 1


def test_mis_heard_short_commands_are_put_right():
    for heard, want in (("scrolled down", "scroll down"), ("scrawl down", "scroll down"), ("go bag", "go back"),
                        ("goback", "go back"), ("pagedown", "page down"), ("scroll dawn", "scroll down")):
        assert _heard_as(heard) == want
    assert _heard_as("scrolled through the whole long document and then closed it") .startswith("scrolled through")


def test_control_s_on_its_own_is_a_key_press():
    assert spoken_to_text("control s") == "press ctrl+s"


def test_the_name_is_stripped_whatever_short_word_came_before_it():
    assert clean_command("Play Mickey open paint") == "open paint"
    assert clean_command("Hey Mickey open notepad thank you") == "open notepad"
    assert _wake_heard("Mic key, open paint") and clean_command("Mic key, open paint") == "open paint"


def test_other_people_called_something_like_mickey_do_not_wake_it():
    assert not any(_wake_heard(t) for t in ("Hey Michael open paint", "Hey Mickael open paint", "Hey Mitchell open paint"))


def test_the_main_words_run_without_the_name_and_the_risky_ones_do_not():
    for t in ("scroll down", "Scroll up.", "go back", "page down", "blue tooth"):
        assert phrases.is_bare_command(_heard_as(t)), t
    for t in ("submit", "confirm", "yes", "send", "pay"):
        assert not phrases.is_bare_command(t), t


def test_a_poor_mic_writing_the_digits_down_wrong_still_matches_the_code():
    assert phrases.spoken_digits("for eight to won") == "4821"
    assert phrases.spoken_digits("four eight two") != "4821"


def load_tests(loader, tests, pattern):                     # plain functions: without this `python -m unittest` (and CI) skips them
    import unittest
    tests.addTests(unittest.FunctionTestCase(f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f))
    return tests
