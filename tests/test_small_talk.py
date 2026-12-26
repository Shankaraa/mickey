"""Small talk right after the name is not a job, and every way of saying "minimize" works."""
import time
import unittest

from mickey.agent import instant
from mickey.app import App
from tests.test_always_listen import _app


class TestSmallTalk(unittest.TestCase):
    def test_small_talk_right_after_the_name_is_never_given_to_the_ai(self):
        app, posted = _app()
        app._awake_until = time.monotonic() + 8                      # the live words had "Mickey" in them, the last ones did not
        App._always_heard(app, "Hello, you guys.")
        self.assertFalse(any(k == "heard" for k, _ in posted))       # it once began typing a greeting into the terminal
        self.assertIn("once more", posted[-1][1])
        App._always_heard(app, "what is the weather in Chennai")
        self.assertEqual([d["text"] for k, d in posted if k == "heard"], ["what is the weather in Chennai"])

    def test_every_way_of_saying_minimize_runs_without_the_name(self):
        for t in ("minimize", "minimise this", "minimize the window", "minimize window", "minimize it", "hide this", "maximize the window"):
            self.assertTrue(instant.is_bare(t), t)


if __name__ == "__main__":
    unittest.main()
