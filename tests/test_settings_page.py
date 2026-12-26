"""The settings page's saving (mickey/ui/settings.py apply), the brand type, and the save-folder note. No display needed."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mickey.ui import settings


class Apply(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.cfg = Path(self.d.name) / "config.json"
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.d.cleanup()

    def saved(self):
        return json.loads(self.cfg.read_text(encoding="utf-8"))

    def test_values_are_saved_with_their_types(self):
        msg = settings.apply({"llm.model": " gpt-4o ", "ui.double_tap_ctrl": False, "files.save_dir": "D:/Mickey",
                              "safety.blocked_apps": "a.exe, b.exe", "key": "", "provider": "custom"}, self.cfg)
        s = self.saved()
        self.assertEqual(s["llm"]["model"], "gpt-4o")
        self.assertIs(s["ui"]["double_tap_ctrl"], False)
        self.assertEqual(s["files"]["save_dir"], "D:/Mickey")
        self.assertEqual(s["safety"]["blocked_apps"], ["a.exe", "b.exe"])
        self.assertIn("next time Mickey starts", msg)

    def test_the_key_goes_to_env_only_never_the_config(self):
        settings.apply({"provider": "openai", "llm.base_url": "https://api.openai.com/v1", "key": "sk-test-123"}, self.cfg)
        self.assertNotIn("sk-test-123", self.cfg.read_text(encoding="utf-8"))
        env = (self.cfg.parent / ".env").read_text(encoding="utf-8")
        self.assertIn("OPENAI_API_KEY=sk-test-123", env)
        self.assertEqual(self.saved()["llm"]["api_key_env"], "OPENAI_API_KEY")

    def test_a_failed_test_never_shows_the_key(self):
        from mickey.core.llm import LLMError
        with mock.patch("mickey.core.llm.LLMClient.list_models", side_effect=LLMError("401 bad key sk-secret-9")):
            msg = settings.test_connection("https://example.invalid/v1", "m", "sk-secret-9")
        self.assertNotIn("sk-secret-9", msg)
        self.assertTrue(msg.startswith("Couldn't connect"))

    def test_provider_is_recognised_from_the_address(self):
        self.assertEqual(settings.provider_of("https://api.deepseek.com/"), "deepseek")
        self.assertEqual(settings.provider_of("http://my-box:9000/v1"), "custom")

    def test_every_field_names_a_real_setting(self):
        from mickey.core.config import Config
        cfg = Config()
        for rows in settings.FIELDS.values():
            for key, _l, _h, kind in rows:
                if key == "key":
                    continue
                if kind in settings.ENV_KINDS:
                    self.assertTrue(key.startswith("env:MICKEY_"), key)     # a switch read from the environment
                    continue
                node = cfg
                for p in key.split("."):
                    node = getattr(node, p)


class NewSections(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.cfg = Path(self.d.name) / "config.json"
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        for n in ("MICKEY_REFLEX", "MICKEY_SPECULATE"):
            os.environ.pop(n, None)

    def tearDown(self):
        self.env.stop()
        self.d.cleanup()

    def test_every_section_has_something_to_show(self):
        for name in settings.SECTIONS:
            self.assertTrue(name == "Home" or settings.FIELDS.get(name) or settings.PAGES.get(name), name)      # Home draws itself

    def test_env_switches_go_to_the_env_file_only_when_changed(self):
        self.assertFalse(settings.env_value("MICKEY_REFLEX", "env_off"))
        self.assertTrue(settings.env_value("MICKEY_SPECULATE", "env_on"))
        msg = settings.apply({"env:MICKEY_REFLEX": True, "env:MICKEY_SPECULATE": True}, self.cfg)
        env = (self.cfg.parent / ".env").read_text(encoding="utf-8")
        self.assertIn("MICKEY_REFLEX=1", env)
        self.assertNotIn("MICKEY_SPECULATE", env)                  # unchanged: nothing written
        self.assertNotIn("MICKEY_REFLEX", self.cfg.read_text(encoding="utf-8"))
        self.assertIn("next time Mickey starts", msg)
        settings.apply({"env:MICKEY_SPECULATE": False}, self.cfg)
        self.assertIn("MICKEY_SPECULATE=0", (self.cfg.parent / ".env").read_text(encoding="utf-8"))

    def test_the_connector_commands_start_mickeys_mcp_server(self):
        import json
        self.assertTrue(settings.mcp_command().endswith("-m mickey mcp"))
        self.assertEqual(json.loads(settings.mcp_desktop_json())["mcpServers"]["mickey"]["args"], ["-m", "mickey", "mcp"])

    def test_redoing_calibration_keeps_the_old_one_aside(self):
        p = Path(self.d.name) / "eye-calibration.json"
        p.write_text("{}", encoding="utf-8")
        with mock.patch("mickey.eye.calibration_path", return_value=p):
            self.assertIn("Calibrated", settings.calibration_note())
            self.assertIn("nine dots", settings.forget_calibration())
            self.assertFalse(p.exists())
            self.assertTrue(p.with_suffix(".old.json").exists())
            self.assertIn("Not calibrated", settings.calibration_note())

    def test_links_are_the_projects_own(self):
        for blocks in settings.PAGES.values():
            for b in blocks:
                if b[0] == "links":
                    for _label, target in b[1]:
                        self.assertTrue(target in ("calibrate", "memory", "coffee") or target.startswith(
                            ("https://github.com/Shankaraa/mickey", "copy:https://shankaraa.github.io/mickey/")), target)
        self.assertEqual(settings.SUPPORT_URL, "https://buymeacoffee.com/shankara")


class SaveFolder(unittest.TestCase):
    def test_the_planner_is_told_where_new_files_go(self):
        from mickey.agent.planner import Planner
        from mickey.core.llm import LLMClient
        p = Planner(LLMClient("", "", ""))
        self.assertEqual(p.notes(), "")
        p.save_dir = r"D:\Work"
        self.assertIn(r"D:\Work", p.notes())


class BrandType(unittest.TestCase):
    def test_the_name_is_the_lettering_and_see_through(self):
        from mickey.ui import brandtype
        w = brandtype.wordmark(40)
        self.assertEqual(w.height, 40)
        self.assertEqual(w.mode, "RGBA")
        self.assertEqual(w.getpixel((0, 0))[3], 0)
        t = brandtype.text("Tap Ctrl twice", 20, "#1f1f1f", halo="#ffffff")
        self.assertLess(t.getpixel((0, 0))[3], 8, "no box behind the words, only a soft glow round the letters")


if __name__ == "__main__":
    unittest.main()
