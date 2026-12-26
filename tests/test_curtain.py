"""The curtain's message log and line counting (no window needed)."""
from mickey.ui.curtain import Curtain


class _Ov:
    reduce_motion = True
    _placeholder = False
    BAR_W_SMALL = 440

    def _paint_bar(self, w):
        pass

    def _measure(self, font, s):
        return 10 * len(s)


def _curtain():
    c = Curtain.__new__(Curtain)
    c.ov = _Ov()
    c.messages, c.draft, c.is_open, c.auto = [], "", False, False
    return c


def test_messages_are_kept_in_order_and_repeats_are_dropped():
    c = _curtain()
    c.add("you", "open the calculator")
    c.add("you", "open the calculator")
    c.add("mickey", "  Done.  ")
    c.add("mickey", "")
    assert c.messages == [("you", "open the calculator"), ("mickey", "Done.")]


def test_history_is_capped():
    c = _curtain()
    for i in range(300):
        c.add("you", f"task {i}")
    assert len(c.messages) == 200 and c.messages[-1] == ("you", "task 299")


def test_the_draft_is_the_last_line_while_typing():
    c = _curtain()
    c.add("you", "hi")
    c.draft = "half a sent"
    assert c._lines()[-1] == ("draft", "half a sent")
    c.draft = "   "
    assert c._lines() == [("you", "hi")]


def test_wrapping_counts_lines_at_the_width():
    c = _curtain()
    assert c._wrapped("one two three", None, 1000) == 1
    assert c._wrapped("one two three", None, 60) == 3        # 10 px a letter: each word is on its own line
    assert c._wrapped("abcdefghijkl", None, 50) >= 2          # one long word still breaks


def load_tests(loader, tests, pattern):                     # plain functions: without this `python -m unittest` (and CI) skips them
    import unittest
    tests.addTests(unittest.FunctionTestCase(f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f))
    return tests
