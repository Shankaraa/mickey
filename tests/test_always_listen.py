"""Always listen (mickey/talk.py): cutting a live microphone into sentences, the spoken yes, and the on/off controls.
No microphone: a fake stream feeds blocks of silence and "speech" (loud noise)."""
import threading
import time
import unittest

import numpy as np

from mickey.talk import BLOCK, Listener, Segmenter, Talk, is_yes


def quiet(n):
    return [np.zeros(BLOCK, dtype=np.float32) + 1e-4 for _ in range(n)]


def loud(n):
    rng = np.random.default_rng(1)
    return [(rng.standard_normal(BLOCK) * 0.3).astype(np.float32) for _ in range(n)]


class FakeStream:
    """A stream factory: when entered, plays `blocks` into the callback from a thread."""

    def __init__(self, blocks, gap=0.0):
        self.blocks, self.gap = blocks, gap
        self.closed = threading.Event()

    def __call__(self, callback):
        self.cb = callback
        return self

    def __enter__(self):
        def play():
            for b in self.blocks:
                if self.closed.is_set():
                    return
                self.cb(b)
                if self.gap:
                    time.sleep(self.gap)
        threading.Thread(target=play, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.closed.set()


class Words(unittest.TestCase):
    def test_only_a_clear_yes_is_yes(self):
        for t in ("Yes", "yeah please", "OK", "sure, keep listening", "Yes, do it."):
            self.assertTrue(is_yes(t), t)
        for t in ("", "no", "not now", "yes no", "hmm", "maybe later", "stop"):
            self.assertFalse(is_yes(t), t)


class Segments(unittest.TestCase):
    def test_a_sentence_between_silences_is_one_utterance(self):
        seg = Segmenter()
        out = [u for b in quiet(30) + loud(40) + quiet(40) if (u := seg.feed(b)) is not None]
        self.assertEqual(len(out), 1)
        self.assertGreaterEqual(len(out[0]), 40 * BLOCK)        # the whole sentence, with the pre-roll

    def test_a_click_is_not_speech(self):
        seg = Segmenter()
        out = [u for b in quiet(30) + loud(3) + quiet(40) if (u := seg.feed(b)) is not None]
        self.assertEqual(out, [])

    def test_two_sentences_are_two(self):
        seg = Segmenter()
        blocks = quiet(30) + loud(30) + quiet(40) + loud(30) + quiet(40)
        self.assertEqual(len([b for b in blocks if seg.feed(b) is not None]), 2)

    def test_a_long_monologue_is_cut(self):
        seg = Segmenter(max_s=2.0)
        out = [u for b in quiet(10) + loud(200) if (u := seg.feed(b)) is not None]
        self.assertGreaterEqual(len(out), 2)


class ListenerTest(unittest.TestCase):
    def test_each_sentence_comes_back_as_text(self):
        got, done = [], threading.Event()
        stream = FakeStream(quiet(20) + loud(30) + quiet(40) + loud(30) + quiet(40), gap=0.003)

        def heard(t):
            got.append(t)
            if len(got) == 2:
                done.set()
        lis = Listener(lambda a: f"sentence {len(got) + 1}", heard, None, stream)
        self.assertTrue(done.wait(5))
        lis.stop()
        self.assertEqual(got, ["sentence 1", "sentence 2"])
        self.assertTrue(stream.closed.is_set(), "stopping closes the microphone")

    def test_paused_drops_what_it_hears(self):
        got = []
        lis = Listener(lambda a: "hi", got.append, None, FakeStream(quiet(20) + loud(30) + quiet(40), gap=0.003))
        lis.paused.set()
        time.sleep(1.0)
        lis.stop()
        self.assertEqual(got, [])

    def test_once_gives_up_after_the_timeout(self):
        got, done = [], threading.Event()
        Listener(lambda a: "yes", lambda t: (got.append(t), done.set()), None, FakeStream(quiet(5)), once=True, timeout=0.3)
        self.assertTrue(done.wait(3))
        self.assertEqual(got, [""])


class TalkControls(unittest.TestCase):
    def make(self, blocks, text="open the report"):
        levels = []
        t = Talk(on_state=lambda s, x: None, on_level=levels.append, on_text=lambda x: None,
                 transcriber_factory=lambda: type("T", (), {"transcribe": lambda self, a: text})(),
                 stream_factory=FakeStream(blocks, gap=0.002))
        return t, levels

    def test_always_on_hears_and_off_stops(self):
        t, levels = self.make(quiet(20) + loud(30) + quiet(40))
        got, done = [], threading.Event()
        self.assertFalse(t.always)
        self.assertTrue(t.always_start(lambda x: (got.append(x), done.set())))
        self.assertTrue(t.always)
        self.assertTrue(done.wait(5))
        t.always_stop()
        self.assertFalse(t.always)
        self.assertEqual(got, ["open the report"])
        self.assertTrue(levels, "the bars get the microphone level")

    def test_a_spoken_yes(self):
        t, _ = self.make(quiet(10) + loud(30) + quiet(40), text="Yes please")
        got, done = [], threading.Event()
        self.assertTrue(t.listen_for_yes(lambda y: (got.append(y), done.set()), timeout=5))
        self.assertTrue(done.wait(5))
        self.assertEqual(got, [True])

    def test_no_microphone_means_no_always_listen(self):
        def broken(cb):
            raise OSError("no microphone")
        t = Talk(on_state=lambda s, x: None, on_level=lambda v: None, on_text=lambda x: None, stream_factory=broken)
        self.assertFalse(t.always_start(lambda x: None))
        self.assertFalse(t.always)


if __name__ == "__main__":
    unittest.main()

