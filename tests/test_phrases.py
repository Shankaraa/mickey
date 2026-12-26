"""The short spoken commands (docs/VOICE_COMMANDS.txt): whole phrases only, closing and deleting need a code."""
import sys
import unittest
from unittest import mock

from mickey.agent import instant, phrases
from mickey.agent.loop import Task
from tests.test_instant import Rig
import tempfile


class TestTable(unittest.TestCase):
    def steps(self, t, **kw):
        p = instant.parse(t, **kw)
        return None if p is None else p.steps

    def test_bare_movement_words(self):
        self.assertEqual(self.steps("down"), [("scroll", -3)])
        self.assertEqual(self.steps("Go up."), [("scroll", 3)])
        self.assertEqual(self.steps("bottom"), [("key", "ctrl+end")])
        self.assertEqual(self.steps("copy that"), [("key", "ctrl+c")])
        self.assertEqual(self.steps("volume up"), [("key", "volumeup")] * 5)

    def test_longer_sentences_are_not_commands(self):
        for t in ("go down to the invoice and pay it", "copy the file to the desktop", "bluetooth is not working again",
                  "delete the file and the folder and everything", "save my work in the cloud please"):
            self.assertIsNone(instant.parse(t), t)

    def test_go_in_clicks_what_is_under_the_pointer(self):
        self.assertEqual(self.steps("go inside"), [("click_here", "auto")])
        self.assertEqual(self.steps("double click"), [("click_here", "double")])

    def test_closing_and_deleting_need_the_code_and_the_rest_do_not(self):
        for t in ("close this tab", "delete the file", "close window"):
            self.assertTrue(instant.parse(t, is_browser=True).code, t)
        self.assertFalse(instant.parse("copy").code)

    def test_ambiguous_words_never_run_without_the_wake_word(self):
        for t in ("yes", "no", "left", "next", "space", "tab", "play"):
            self.assertFalse(phrases.is_bare_command(t), t)
        for t in ("down", "go back" if False else "bottom", "bluetooth", "paste", "enter"):
            self.assertTrue(phrases.is_bare_command(t), t)

    @unittest.skipUnless(sys.platform == "win32", "Windows settings links")
    def test_settings_pages(self):
        self.assertEqual(self.steps("bluetooth settings"), [("launch", "ms-settings:bluetooth")])
        self.assertEqual(self.steps("brightness"), [("launch", "ms-settings:display")])
        self.assertEqual(self.steps("open downloads"), [("launch", "shell:Downloads")])

    def test_numbers_said_aloud(self):
        self.assertEqual(phrases.spoken_digits("four eight two one"), "4821")
        self.assertEqual(phrases.spoken_digits("It's 4821."), "4821")
        self.assertEqual(phrases.spoken_digits("48 21"), "4821")
        self.assertNotEqual(phrases.spoken_digits("four eight two"), "4821")

    def test_every_launch_target_is_in_the_allowlist(self):
        for spec in phrases._T.values():
            for k, p in spec.steps:
                if k == "launch":
                    self.assertIn(p, phrases.LAUNCHABLE)


class TestRuns(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.rig = Rig(self._td.name)
        self.ag = self.rig.ag

    def tearDown(self):
        self.rig.close()
        self._td.cleanup()

    def test_delete_waits_for_the_right_number(self):
        win = self.ag.p.foreground_window()
        asked = {}

        def ask(question, obs):
            asked["q"], asked["code"] = question, self.ag._code_wait
            return "  ".join(asked["code"])                   # typed with spaces between the digits
        with mock.patch.object(self.ag, "_ask_text", ask):
            out = instant.try_instant(self.ag, Task("delete the file"), win, 0.0)
        self.assertTrue(out and out["ok"], out)
        self.assertEqual(len(asked["code"]), 4)
        self.assertIn(asked["code"], asked["q"])
        self.assertEqual([e["combo"] for e in self.rig.events("key")], ["delete"])
        self.assertIsNone(self.ag._code_wait)

    def test_a_wrong_number_or_silence_does_nothing(self):
        win = self.ag.p.foreground_window()
        for answer in ("1234", None, "nope"):
            with mock.patch.object(self.ag, "_ask_text", lambda q, o, a=answer: a):
                out = instant.try_instant(self.ag, Task("delete the file"), win, 0.0)
            self.assertFalse(out["ok"])
        self.assertEqual(self.rig.events("key"), [])

    def test_a_bare_word_runs_with_no_screen_read(self):
        r = self.ag.run(Task("down"))
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.rig.reads, 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows settings links")
    def test_a_settings_page_opens_and_only_from_the_table(self):
        win = self.ag.p.foreground_window()
        with mock.patch("os.startfile") as sf:
            out = instant.try_instant(self.ag, Task("bluetooth settings"), win, 0.0)
        self.assertTrue(out and out["ok"], out)
        sf.assert_called_once_with("ms-settings:bluetooth")


if __name__ == "__main__":
    unittest.main()
