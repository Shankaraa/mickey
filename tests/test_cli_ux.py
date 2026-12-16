"""Product polish: first-run guide, memory summary, forget, friendly errors, version."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

Z = np.zeros(4, np.float32)


class _Home(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"MICKEY_HOME": self._td.name})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._td.cleanup()

    def run_cli(self, *argv):
        from mickey import cli
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def seed(self, app="calc", n=2, name=None, ok=True):
        from mickey.memory.cards import CardBook
        from mickey.memory.store import Store
        s = Store()
        CardBook(s)                               # creates the cards table
        for i in range(n):
            e = s.begin_episode(app, "add numbers", "agent", name if i == 0 else None)
            s.add(e, 0, app, "Calc", Z, Z, Z, {"type": "click"}, None, [])
            s.end_episode(e, ok)
        with s._lock:
            s.db.execute("INSERT INTO cards(app, ctrl, ctx, data, updated) VALUES (?,?,?,?,?)", (app, "c", "", "{}", 0))
            s.db.commit()
        s.close()


class TestWelcome(_Home):
    def test_the_guide_shows_once(self):
        from mickey import cli
        buf = io.StringIO()
        self.assertTrue(cli._welcome(buf))
        self.assertIn("hotkey", buf.getvalue())
        self.assertFalse(cli._welcome(io.StringIO()))


class TestMemoryAndForget(_Home):
    def test_memory_when_empty_says_how_to_start(self):
        code, out, _ = self.run_cli("memory")
        self.assertEqual(code, 0)
        self.assertIn("Nothing learned yet", out)

    def test_memory_lists_each_app(self):
        self.seed("calc", 3)
        code, out, _ = self.run_cli("memory")
        self.assertEqual(code, 0)
        self.assertIn("calc", out)
        self.assertIn("3 runs (3 confirmed", out)

    def test_forget_asks_and_no_keeps_everything(self):
        self.seed("calc", 2)
        with mock.patch("builtins.input", return_value="n"):
            code, out, _ = self.run_cli("forget", "calc")
        self.assertEqual(code, 1)
        from mickey.memory.store import Store
        s = Store()
        self.assertEqual(len(s.episodes("calc")), 2)
        s.close()

    def test_forget_removes_runs_cards_and_head_of_that_app_only(self):
        self.seed("calc", 2)
        self.seed("edit", 1)
        from mickey.decide.head import head_path
        hp = head_path("calc")
        hp.parent.mkdir(parents=True, exist_ok=True)
        hp.write_bytes(b"x")
        code, out, _ = self.run_cli("forget", "calc", "-y")
        self.assertEqual(code, 0, out)
        self.assertFalse(hp.exists())
        from mickey.memory.store import Store
        s = Store()
        self.assertEqual(s.episodes("calc"), [])
        self.assertEqual(len(s.episodes("edit")), 1)
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM cards WHERE app='calc'").fetchone()[0], 0)
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM cards WHERE app='edit'").fetchone()[0], 1)
        self.assertEqual(s.count("calc"), 0)
        s.close()

    def test_forget_can_keep_taught_recordings(self):
        self.seed("calc", 3, name="sum")
        code, _, _ = self.run_cli("forget", "calc", "-y", "--keep-recordings")
        self.assertEqual(code, 0)
        from mickey.memory.store import Store
        s = Store()
        eps = s.episodes("calc")
        self.assertEqual([e["name"] for e in eps], ["sum"])
        self.assertEqual(s.count("calc"), 1)
        s.close()

    def test_forget_unknown_app(self):
        self.seed("calc", 1)
        code, out, _ = self.run_cli("forget", "nope", "-y")
        self.assertEqual(code, 1)
        self.assertIn("calc", out)


class TestErrors(_Home):
    def test_unexpected_errors_are_one_clear_line_not_a_trace(self):
        from mickey import cli
        with mock.patch.object(cli, "cmd_memory", side_effect=RuntimeError("disk on fire")):
            code, out, err = self.run_cli("memory")
        self.assertEqual(code, 3)
        self.assertIn("disk on fire", err)
        self.assertIn("mickey.log", err)
        self.assertNotIn("Traceback", err)

    def test_version(self):
        from mickey import __version__
        with self.assertRaises(SystemExit):
            self.run_cli("--version")


class TestPackaging(unittest.TestCase):
    ROOT = Path(__file__).resolve().parent.parent

    def test_versions_agree(self):
        import re
        from mickey import __version__
        toml = (self.ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'^version = "([^"]+)"', toml, re.M).group(1), __version__)

    def test_entry_point_and_build_files_exist(self):
        toml = (self.ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('mickey = "mickey.cli:main"', toml)
        for f in ("packaging/linux/build.sh", "packaging/linux/mickey.desktop", "packaging/windows/build.ps1",
                  "packaging/windows/launcher.py"):
            self.assertTrue((self.ROOT / f).exists(), f)
        desk = (self.ROOT / "packaging/linux/mickey.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=mickey", desk)


if __name__ == "__main__":
    unittest.main()


class TestDemoFromFreshInstall(unittest.TestCase):
    def test_demo_succeeds_offline_on_an_empty_memory_even_if_a_model_is_configured(self):
        """`mickey demo` is the first thing a new user runs. It must teach, repeat from memory, and stop the delete,
        with no memory folder yet and whatever model settings the user has (it never uses or contacts them)."""
        import os
        import subprocess
        import sys
        import tempfile
        home = tempfile.mkdtemp()
        env = dict(os.environ, MICKEY_HOME=home, MICKEY_CONFIG=os.path.join(home, "c.json"), PYTHONIOENCODING="utf-8",
                   DEEPSEEK_API_KEY="not-a-real-key", NO_COLOR="1", MICKEY_PLATFORM="fake")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run([sys.executable, "-m", "mickey", "demo"], cwd=root, env=env, capture_output=True, text=True,
                           encoding="utf-8", timeout=180)
        out = r.stdout
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertIn("from memory", out)
        self.assertIn("success", out)
        self.assertIn("0 LLM calls", out)
        self.assertIn("nothing deleted", out)


class TestReadyNotice(unittest.TestCase):
    def _app(self, ui, p=None):
        from mickey.app import App
        app = App.__new__(App)
        app.ui = ui
        app.p = p
        return app

    def test_overlay_toast_is_shown_over_the_launching_window_without_terminal_text(self):
        from types import SimpleNamespace
        from mickey.core.types import Rect, WindowInfo
        posts = []
        win = WindowInfo(1, "Ghostty", "ghostty", Rect(100, 80, 900, 700), pid=1)
        p = SimpleNamespace(foreground_window=lambda: win)
        app = self._app(SimpleNamespace(root=object(), post=lambda *a: posts.append(a)), p)
        out = io.StringIO()
        with redirect_stdout(out):
            app._announce_ready("Press Ctrl+Shift+Space anywhere.")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(posts, [("toast", {"text": "mickey is ready",
                                           "meta": "Press Ctrl+Shift+Space anywhere.",
                                           "rect": [100, 80, 900, 700]})])

    def test_terminal_shell_still_posts_a_plain_toast(self):
        from types import SimpleNamespace
        posts = []
        app = self._app(SimpleNamespace(post=lambda *a: posts.append(a)))
        app._announce_ready("Press Ctrl+Shift+Space anywhere.")
        self.assertEqual(posts, [("toast", {"text": "mickey is ready",
                                           "meta": "Press Ctrl+Shift+Space anywhere."})])

    def test_toast_xy_uses_the_terminal_rect_and_falls_back_to_screen_corner(self):
        from mickey.core.types import Rect
        from mickey.ui.overlay import _toast_xy
        screen = Rect(0, 0, 1400, 900)
        self.assertEqual(_toast_xy(Rect(100, 100, 700, 500), screen, 300, 80), (376, 396))
        self.assertEqual(_toast_xy(None, screen, 300, 80), (1076, 756))
