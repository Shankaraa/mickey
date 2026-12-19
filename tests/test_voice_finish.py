"""Start at login, the voice on/off switch, the microphone signal, log redaction and the "window is gone" message."""
import io
import json
import logging
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("MICKEY_PLATFORM", "fake")

from mickey import autostart
from tests.test_fix_app import _AppCase


class TestAutostart(unittest.TestCase):
    def test_linux_entry_is_written_and_removed_in_the_users_own_folder(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(autostart.sys, "platform", "linux"), mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": d}):
            self.assertFalse(autostart.status())
            msg = autostart.enable()
            f = Path(d) / "autostart" / "mickey.desktop"
            self.assertTrue(f.exists() and autostart.status())
            text = f.read_text()
            self.assertIn("-m mickey", text)
            self.assertNotIn("sudo", text)
            self.assertIn(str(f), msg)
            autostart.disable()
            self.assertFalse(f.exists())
            self.assertIn("not set", autostart.disable())

    def test_mac_is_refused_plainly(self):
        with mock.patch.object(autostart.sys, "platform", "darwin"):
            with self.assertRaises(RuntimeError):
                autostart.enable()

    def test_the_command_runs_this_python_with_spaces_quoted(self):
        with mock.patch.object(autostart.sys, "executable", "/opt/my python/bin/python"):
            self.assertTrue(autostart._quote(autostart.command()).startswith('"/opt/my python/bin/python"'))


class TestVoiceSwitch(_AppCase):
    def test_turning_it_off_closes_the_feature_and_says_so(self):
        app, posts = self.make_app()
        app.companion, app._voice_ready = object(), ("s", "t")
        app.set_voice(False)
        self.assertIsNone(app.companion)
        self.assertFalse(app.cfg.voice.listen_while_working)
        self.assertTrue(any("off" in d.get("text", "").lower() for k, d in posts if k == "toast"))

    def test_the_microphone_signal_reaches_the_ui(self):
        app, posts = self.make_app()
        app._on_voice_event("mic_on", "Microphone is open while I work.")
        app._on_voice_event("mic_off", "Microphone is closed.")
        self.assertEqual([d["open"] for k, d in posts if k == "mic"], [True, False])

    def test_the_control_socket_can_flip_it(self):
        app, posts = self.make_app()
        app.set_voice = lambda on: setattr(app, "_flipped", on)
        self.assertTrue(app._control({"op": "voice", "on": True})["ok"])
        self.assertTrue(app._flipped)

    def test_it_is_off_by_default(self):
        from mickey.core.config import Config
        self.assertFalse(Config().voice.listen_while_working)
        self.assertEqual(Config().voice.stt, "local")


class TestCliVoice(unittest.TestCase):
    def test_on_and_off_are_saved_and_status_tells_the_truth(self):
        from mickey import cli
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        cfg = Path(d) / "config.json"
        with mock.patch.dict(os.environ, {"MICKEY_CONFIG": str(cfg)}), mock.patch("mickey.app.send_control", return_value=None):
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                cli.cmd_voice(type("A", (), {"action": "on"})())
                cli.cmd_voice(type("A", (), {"action": "status"})())
            self.assertTrue(json.loads(cfg.read_text())["voice"]["listen_while_working"])
            self.assertIn("ON", buf.getvalue())
            with mock.patch("sys.stdout", io.StringIO()):
                cli.cmd_voice(type("A", (), {"action": "off"})())
            self.assertFalse(json.loads(cfg.read_text())["voice"]["listen_while_working"])


class TestLogRedaction(unittest.TestCase):
    def test_keys_and_card_numbers_never_reach_the_log(self):
        from mickey.core.log import _RedactFilter
        stream = io.StringIO()
        h = logging.StreamHandler(stream)
        h.addFilter(_RedactFilter())
        lg = logging.getLogger("mickey.test_redact")
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        self.addCleanup(lg.removeHandler, h)
        lg.warning("call failed with key %s for card %s", "sk-abcdefghijklmnopqrstuvwxyz123456", "4111 1111 1111 1111")
        out = stream.getvalue()
        self.assertNotIn("sk-abcdef", out)
        self.assertNotIn("4111", out)
        self.assertIn("call failed", out)

    def test_the_log_file_rotates(self):
        import inspect
        from mickey.core import log
        self.assertIn("RotatingFileHandler", inspect.getsource(log.setup_logging))


class TestWindowGone(unittest.TestCase):
    def test_tells_a_closed_window_from_a_stuck_one(self):
        from mickey.agent.loop import Agent
        from mickey.core.types import Rect, WindowInfo
        from mickey.platform.fake import FakePlatform
        p = FakePlatform()
        ag = type("A", (), {"p": p})()
        here = p.foreground_window()
        gone = WindowInfo(handle=999999, title="x", app="x.exe", rect=Rect(0, 0, 1, 1), pid=1)
        self.assertFalse(Agent._window_gone(ag, here))
        self.assertTrue(Agent._window_gone(ag, gone))
        self.assertFalse(Agent._window_gone(ag, None))


if __name__ == "__main__":
    unittest.main()
