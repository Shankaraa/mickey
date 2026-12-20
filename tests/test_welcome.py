"""The welcome window's saving logic (no display needed) and its first-run rules."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mickey.ui import welcome
from mickey.core.config import file_config


class TestWelcome(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.cfg = Path(self.d.name) / "config.json"
        env = mock.patch.dict(os.environ, {"MICKEY_HOME": self.d.name}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("MICKEY_NO_WELCOME", None)
        os.environ.pop("MICKEY_PLATFORM", None)

    def test_hosted_model_saves_the_key_for_the_user_only(self):
        msg = welcome.apply_choice(welcome.Choice("deepseek", "sk-test-1234567890abcdef"), self.cfg)
        self.assertIn("DeepSeek", msg)
        self.assertNotIn("sk-test", msg)
        self.assertIn("sk-test-1234567890abcdef", (self.cfg.parent / ".env").read_text())
        self.assertIn("deepseek", file_config(self.cfg).llm.base_url)

    def test_local_model_needs_no_key(self):
        msg = welcome.apply_choice(welcome.Choice("ollama"), self.cfg)
        self.assertNotIn("key", msg.lower())
        self.assertFalse((self.cfg.parent / ".env").exists())

    def test_deciding_later_and_voice_off_by_default(self):
        msg = welcome.apply_choice(welcome.Choice(), self.cfg)
        self.assertIn("demo", msg)
        self.assertFalse(file_config(self.cfg).voice.listen_while_working)

    def test_voice_only_when_ticked(self):
        welcome.apply_choice(welcome.Choice("", "", True), self.cfg)
        self.assertTrue(file_config(self.cfg).voice.listen_while_working)

    def test_shown_once(self):
        self.assertTrue(welcome.needs_welcome())
        welcome.mark_done()
        self.assertFalse(welcome.needs_welcome())

    def test_never_in_tests_or_when_switched_off(self):
        with mock.patch.dict(os.environ, {"MICKEY_NO_WELCOME": "1"}):
            self.assertFalse(welcome.needs_welcome())

    def test_no_display_returns_false(self):
        with mock.patch("tkinter.Tk", side_effect=RuntimeError("no display")):
            self.assertFalse(welcome.show())


if __name__ == "__main__":
    unittest.main()
