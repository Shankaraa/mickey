"""Review fixes (engineer D): observer cache, stable ids, app submit/socket/forget, config, CLI fallbacks, runtime."""

import io
import json
import os
import socket
import stat
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

from mickey.core.types import Element, Rect
from mickey.perception.observer import Observer
from mickey.platform.fake import FakePlatform

Z = np.zeros(4, np.float32)


class _Home(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"MICKEY_HOME": self._td.name, "XDG_RUNTIME_DIR": self._td.name,
                                                 "MICKEY_CONFIG": str(Path(self._td.name) / "config.json")})
        self._env.start()
        # cleanups run last-in-first-out, so anything a test registers (e.g. app.shutdown) closes its files first
        self.addCleanup(self._td.cleanup)
        self.addCleanup(self._release_log_files)
        self.addCleanup(self._env.stop)

    def _release_log_files(self):
        """App construction sets up file logging inside the temp home; Windows can't delete an open file."""
        import logging
        from mickey.core import log as mlog
        root = logging.getLogger("mickey")
        for h in list(root.handlers):
            if isinstance(h, logging.FileHandler) and str(self._td.name) in str(h.baseFilename):
                root.removeHandler(h)
                h.close()
                mlog._CONFIGURED = False


def sig(obs):
    return sorted((e.role, e.name, e.value, tuple(e.rect.to_list())) for e in obs.elements)


def full_read(p):
    o = Observer(p)
    o.incremental = False
    try:
        return o.observe(force=True)
    finally:
        o.close()


# ------------------------------------------------------------------------------------------------ observer (1-3)
class TestObserverCache(unittest.TestCase):
    def setUp(self):
        self.p = FakePlatform()
        self.p.focus_app = "acmeerp.exe"

    def test_fingerprint_shortcut_never_used_with_a_screenshot(self):
        o = Observer(self.p)
        o.observe(force=True)
        self.p.state["acmeerp.exe"] = "invoices"
        with mock.patch("mickey.perception.fingerprint.fingerprint", return_value="same"):
            got = o.observe()                      # not forced, coarse fingerprint "matches": must still re-read
        self.assertEqual(o.stats["cache_hits"], 0)
        self.assertEqual(sig(got), sig(full_read(self.p)))

    def test_no_screenshot_shortcut_checks_rect_and_needs_a_tree(self):
        self.p.focus_app = "notes"
        o = Observer(self.p)
        win = self.p.foreground_window()
        o.observe(win, want_screenshot=False)
        o.observe(win, want_screenshot=False)
        self.assertEqual(o.stats["cache_hits"], 1)
        app = self.p._app("notes")
        l, t, r, b = app.rect
        app.rect = (l + 40, t, r + 40, b)
        moved = o.observe(self.p.foreground_window(), want_screenshot=False)
        self.assertEqual(o.stats["cache_hits"], 1)
        self.assertEqual(moved.window.rect, Rect(l + 40, t, r + 40, b))
        o.invalidate()
        o.observe(self.p.foreground_window(), want_screenshot=False)
        self.assertEqual(o.stats["cache_hits"], 1)  # invalidated by an action: never reused by the shortcut

    def test_empty_tree_without_screenshot_is_not_reused(self):
        o = Observer(self.p)                       # acmeerp has no accessibility: an empty tree proves nothing
        win = self.p.foreground_window()
        o.observe(win, want_screenshot=False)
        o.observe(win, want_screenshot=False)
        self.assertEqual(o.stats["cache_hits"], 0)

    def test_merge_inputs_are_copies(self):
        import mickey.perception.observer as obs_mod
        real = obs_mod.merge

        def evil(a11y, ocr, det):
            for e in ocr + det:
                e.name = "MUTATED"
            return real(a11y, ocr, det)
        o = Observer(self.p)
        with mock.patch.object(obs_mod, "merge", evil):
            o.observe(force=True)
        c = next(iter(o._cache.values()))
        self.assertTrue(c["ocr"] or c["det"])
        self.assertFalse(any(e.name == "MUTATED" for e in c["ocr"] + c["det"]))

    def test_overlay_mask_blocks_the_exact_hit_and_is_reread(self):
        o = Observer(self.p)
        win = self.p.foreground_window()
        over = Rect(win.rect.left + 10, win.rect.top + 30, win.rect.left + 300, win.rect.top + 200)
        self.p.own_window_rects = lambda: [over]
        o.observe(force=True)
        self.p.state["acmeerp.exe"] = "invoices"   # the change is partly under the overlay
        o.observe(force=True)
        self.assertEqual(o.stats["exact_hits"], 0)
        c = next(iter(o._cache.values()))
        self.assertEqual(c["mask"], [over.to_list()])
        self.p.own_window_rects = lambda: []
        got = o.observe(force=True)                # overlay gone: what it hid must be read, not reused
        self.assertEqual(o.stats["exact_hits"], 0)
        self.assertEqual(sig(got), sig(full_read(self.p)))
        o.observe(force=True)                      # no mask now or before: exact hits are allowed again
        self.assertEqual(o.stats["exact_hits"], 1)


# ------------------------------------------------------------------------------------------------ ids (4)
def el(name, rect, role="button", aid=""):
    return Element(id="", role=role, name=name, rect=Rect(*rect), automation_id=aid)


class TestStableIds(unittest.TestCase):
    WIN = Rect(0, 0, 800, 600)

    def test_new_box_does_not_renumber_the_rest(self):
        from mickey.perception.ids import assign_ids, id_table
        a = assign_ids([el("Open", (10, 100, 60, 120)), el("Save", (100, 100, 160, 120)),
                        el("Close", (10, 300, 60, 320))], None, self.WIN)
        before = {e.name: e.id for e in a}
        self.assertEqual(sorted(before.values()), ["e1", "e2", "e3"])
        b = assign_ids([el("Banner", (10, 10, 400, 30)), el("Open", (10, 100, 60, 120)),
                        el("Save", (100, 100, 160, 120)), el("Close", (10, 300, 60, 320))],
                       id_table(a, self.WIN), self.WIN)
        after = {e.name: e.id for e in b}
        for n in ("Open", "Save", "Close"):
            self.assertEqual(after[n], before[n])
        self.assertEqual(after["Banner"], "e4")            # above every id used before
        self.assertEqual([e.name for e in b][0], "Banner")  # still reading order
        self.assertTrue(all(e.mark == int(e.id[1:]) for e in b))

    def test_twins_are_unique_and_vanished_ids_are_not_reused(self):
        from mickey.perception.ids import assign_ids, id_table
        a = assign_ids([el("Row", (10, 100, 60, 120)), el("Row", (10, 104, 60, 118)), el("Gone", (300, 300, 340, 320))],
                       None, self.WIN)
        b = assign_ids([el("Row", (10, 100, 60, 120)), el("Row", (10, 104, 60, 118)), el("New", (300, 300, 340, 320))],
                       id_table(a, self.WIN), self.WIN)
        ids = [e.id for e in b]
        self.assertEqual(len(set(ids)), 3)
        gone = next(e.id for e in a if e.name == "Gone")
        self.assertNotEqual(next(e.id for e in b if e.name == "New"), gone)

    def test_observer_keeps_ids_when_the_screen_gains_an_element(self):
        p = FakePlatform()
        p.focus_app = "notes"
        o = Observer(p)
        a = o.observe(force=True)
        ids_a = {(e.role, e.name): e.id for e in a.elements}
        # one extra element appears at the top of the tree
        real = p.read_tree

        def more(win, *args, **kw):
            els = real(win, *args, **kw)
            return [Element(id="", role="text", name="Saved just now",
                            rect=Rect(win.rect.left + 5, win.rect.top + 26, win.rect.left + 120, win.rect.top + 36))] + els
        p.read_tree = more
        b = o.observe(force=True)
        for e in b.elements:
            if (e.role, e.name) in ids_a:
                self.assertEqual(e.id, ids_a[(e.role, e.name)], e.name)
        from mickey.agent.planner import validate
        any_id = b.elements[-1].id
        self.assertEqual(validate({"type": "click", "target": any_id}, b).target, any_id)


# ------------------------------------------------------------------------------------------------ runtime (13, 14)
class TestRuntime(_Home):
    def test_request_mode_shared_rules(self):
        from mickey.core.config import Config
        from mickey.core.types import WindowInfo
        from mickey.runtime import request_mode
        cfg = Config()
        cfg.safety.guide_only_apps = ["bank.exe"]
        w = lambda app: WindowInfo(handle=1, title="t", app=app, rect=Rect(0, 0, 10, 10))   # noqa: E731
        self.assertEqual(request_mode("where is save", w("calc"), cfg), ("guide", ""))
        self.assertEqual(request_mode("open file", w("calc"), cfg), ("act", ""))
        self.assertEqual(request_mode("open file", w("Bank.exe"), cfg)[0], "guide")
        self.assertIsNone(request_mode("open file", w("keepassxc"), cfg)[0])
        self.assertIsNone(request_mode("x", w("keepassxc"), cfg, mode="guide")[0])

    def test_find_recording_prefers_app_and_skips_failed(self):
        from mickey.memory.store import Store
        from mickey.runtime import find_recording
        s = Store(Path(self._td.name) / "r.sqlite3")
        try:
            e1 = s.begin_episode("a", "task a", "demo", "sum")
            s.add(e1, 0, "a", "A", Z, Z, Z, {"type": "click"}, None, [])
            s.end_episode(e1, None)
            e2 = s.begin_episode("b", "task b", "demo", "sum")
            s.add(e2, 0, "b", "B", Z, Z, Z, {"type": "click"}, None, [])
            s.end_episode(e2, None)
            e3 = s.begin_episode("b", "task bad", "demo", "sum")
            s.add(e3, 0, "b", "B", Z, Z, Z, {"type": "click"}, None, [])
            s.end_episode(e3, False)
            self.assertEqual(find_recording(s, "sum", "a"), (e1, "task a"))
            self.assertEqual(find_recording(s, "sum"), (e2, "task b"))
            self.assertIsNone(find_recording(s, "nope"))
        finally:
            s.close()

    def test_build_agent_is_complete(self):
        from mickey.core.config import Config
        from mickey.runtime import build_agent
        cfg = Config()
        agent = build_agent(cfg, FakePlatform())
        try:
            for a in ("observer", "store", "kill", "audit", "gate", "planner"):
                self.assertIsNotNone(getattr(agent, a), a)
        finally:
            agent.observer.close()
            agent.store.close()


# ------------------------------------------------------------------------------------------------ app (5, 6, 7, 10)
class _Slow:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def __call__(self, task):
        self.calls += 1
        self.started.set()
        self.release.wait(5)
        return {"ok": True}


class _AppCase(_Home):
    def make_app(self):
        from mickey.app import App
        from mickey.core.config import Config
        from mickey.core.scripted_llm import ScriptedLLM
        cfg = Config()
        cfg.platform = "fake"
        app = App(cfg=cfg, platform=FakePlatform(), shell="terminal", llm=ScriptedLLM([]))
        posts = []
        app.ui.post = lambda kind, d=None: posts.append((kind, d or {}))
        self.addCleanup(app.shutdown)
        return app, posts


class TestAppSubmit(_AppCase):
    def test_concurrent_submits_start_one_task(self):
        app, posts = self.make_app()
        slow = _Slow()
        app.agent.run = slow
        ths = [threading.Thread(target=app.submit, args=("open the file",)) for _ in range(6)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        self.assertTrue(slow.started.wait(2))
        slow.release.set()
        app._worker.join(5)
        self.assertEqual(slow.calls, 1)
        self.assertEqual(sum(1 for k, _ in posts if k == "error"), 5)

    def test_busy_result_leaves_state_alone(self):
        from mickey.agent.loop import Task
        app, posts = self.make_app()
        app.agent.run = lambda task: {"ok": False, "summary": "busy"}
        app.state, app._context = "acting", {"window": "w"}
        app._run_task(Task(text="x"))
        self.assertEqual(app.state, "acting")
        self.assertEqual(app._context, {"window": "w"})
        self.assertNotIn("idle", [k for k, _ in posts])

    def test_record_and_replay_respect_busy(self):
        app, posts = self.make_app()
        slow = _Slow()
        app.agent.run = slow
        app.submit("open the file")
        self.assertTrue(slow.started.wait(2))
        with mock.patch.object(app, "start_recording") as rec:
            app.submit("record my thing")
            rec.assert_not_called()
        slow.release.set()
        app._worker.join(5)
        with mock.patch.object(type(app.recorder), "active", new_callable=mock.PropertyMock, return_value=True), \
                mock.patch.object(app, "start_recording") as rec:
            app.submit("record again")
            app.submit("replay something")
            rec.assert_not_called()
        self.assertEqual(slow.calls, 1)

    def test_blocked_app_refused_before_recording(self):
        from mickey.core.types import WindowInfo
        app, posts = self.make_app()
        app._context = {"window": WindowInfo(handle=1, title="v", app="keepassxc", rect=Rect(0, 0, 9, 9))}
        with mock.patch.object(app, "start_recording") as rec:
            app.submit("record vault")
            rec.assert_not_called()
        self.assertEqual(posts[-1][0], "error")


@unittest.skipIf(os.name == "nt", "unix-domain control socket; Windows uses a token-guarded loopback port")
class TestControlSocket(_AppCase):
    def serve(self, app):
        t = threading.Thread(target=app._serve, daemon=True)
        t.start()
        self.assertTrue(app.serving.wait(3))
        return t

    def test_second_instance_does_not_steal_or_unlink(self):
        from mickey.app import control_address, send_control
        a, _ = self.make_app()
        self.serve(a)
        path = control_address()[1]
        self.assertEqual(send_control({"op": "status"})["ok"], True)
        b, posts_b = self.make_app()
        self.serve(b)
        self.assertIsNone(b._sock)
        self.assertTrue(any(k == "error" for k, _ in posts_b))
        b.shutdown()
        self.assertTrue(os.path.exists(path))
        self.assertTrue(send_control({"op": "status"})["ok"])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o077, 0)
        a.shutdown()
        self.assertFalse(os.path.exists(path))

    def test_stale_socket_is_replaced(self):
        from mickey.app import control_address, send_control
        path = control_address()[1]
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(path)
        s.close()                                       # a crashed instance's leftover file
        a, _ = self.make_app()
        self.serve(a)
        self.assertIsNotNone(a._sock)
        self.assertTrue(send_control({"op": "status"})["ok"])

    def test_private_dir_when_no_runtime_dir(self):
        from mickey import app as app_mod
        tmp = tempfile.mkdtemp(dir=self._td.name)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": ""}), mock.patch("tempfile.gettempdir", return_value=tmp):
            kind, path = app_mod.control_address()
            d = Path(path).parent
            self.assertEqual(d.parent, Path(tmp))
            st = os.lstat(d)
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o700)
            self.assertEqual(st.st_uid, os.getuid())
            os.chmod(d, 0o755)                          # loosened by someone: tightened again
            app_mod.control_address()
            self.assertEqual(stat.S_IMODE(os.lstat(d).st_mode), 0o700)
            os.rmdir(d)
            os.symlink(tmp, d)                          # a symlink planted in its place is refused
            self.assertIsNone(app_mod.control_address()[1])
            self.assertIsNone(app_mod.send_control({"op": "status"}))

    def test_client_refuses_a_path_that_is_not_its_socket(self):
        from mickey.app import control_address, send_control
        Path(control_address()[1]).write_text("x")
        self.assertIsNone(send_control({"op": "status"}))


class TestForgetRunning(_AppCase):
    def test_forget_op_deletes_and_drops_caches(self):
        app, _ = self.make_app()
        e = app.store.begin_episode("calc", "add", "agent")
        app.store.add(e, 0, "calc", "Calc", Z, Z, Z, {"type": "click"}, None, [])
        app.store.end_episode(e, True)
        app.agent._built.add("calc")
        calls = []
        app.agent.cards.drop = lambda a: calls.append(("cards", a))
        app.agent.map.drop = lambda a: calls.append(("map", a))
        if app.decider is not None:
            app.decider.forget = lambda a: calls.append(("decider", a))
        r = app._control({"op": "forget", "app": "calc"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(app.store.episodes("calc"), [])
        self.assertIn(("cards", "calc"), calls)
        self.assertIn(("map", "calc"), calls)
        self.assertNotIn("calc", app.agent._built)

    def test_forget_refused_while_busy(self):
        app, _ = self.make_app()
        slow = _Slow()
        app.agent.run = slow
        app.submit("open the file")
        self.assertTrue(slow.started.wait(2))
        r = app.forget_app("calc")
        slow.release.set()
        app._worker.join(5)
        self.assertFalse(r["ok"])


# ------------------------------------------------------------------------------------------------ CLI (7, 12, 13)
class _Cli(_Home):
    def run_cli(self, *argv, inp=None):
        from mickey import cli
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def seed(self, app="calc"):
        from mickey.memory.store import Store
        s = Store()
        e = s.begin_episode(app, "add", "agent")
        s.add(e, 0, app, "Calc", Z, Z, Z, {"type": "click"}, None, [])
        s.end_episode(e, True)
        s.close()
        return e


class TestCliForget(_Cli):
    def test_running_app_does_the_forgetting(self):
        self.seed()
        sent = []

        def fake(msg, timeout=3.0):
            sent.append(msg)
            if msg["op"] == "forget":
                return {"ok": True, "forgot": {"episodes": 1, "steps": 1, "cards": 0}, "head": False}
            return {"ok": True, "state": "idle"}
        with mock.patch("mickey.app.send_control", fake):
            code, out, _ = self.run_cli("forget", "calc", "-y")
        self.assertEqual(code, 0, out)
        self.assertEqual([m["op"] for m in sent], ["status", "forget"])
        from mickey.memory.store import Store
        s = Store()
        self.assertEqual(len(s.episodes("calc")), 1)       # the CLI itself deleted nothing; the app does it
        s.close()

    def test_running_app_refusal_deletes_nothing(self):
        self.seed()
        with mock.patch("mickey.app.send_control",
                        lambda m, timeout=3.0: {"ok": True} if m["op"] == "status" else {"ok": False, "error": "busy."}):
            code, out, _ = self.run_cli("forget", "calc", "-y")
        self.assertEqual(code, 1)
        self.assertIn("Nothing was deleted", out)


class TestCliFallbacks(_Cli):
    def test_feedback_falls_back_quietly(self):
        e = self.seed()
        with mock.patch("mickey.app.send_control", return_value=None):
            code, out, _ = self.run_cli("feedback", str(e), "down")
        self.assertEqual(code, 0)
        self.assertNotIn("isn't running", out)
        from mickey.memory.store import Store
        s = Store()
        self.assertEqual([x["success"] for x in s.episodes("calc", include_failed=True)], [0])
        s.close()

    def test_release_falls_back_quietly(self):
        p = FakePlatform()
        with mock.patch("mickey.app.send_control", return_value=None), \
                mock.patch("mickey.platform.get_platform", return_value=p):
            code, out, _ = self.run_cli("release")
        self.assertEqual(code, 0)
        self.assertNotIn("isn't running", out)

    def test_do_refuses_blocked_app_and_cleans_up(self):
        from mickey import cli
        from mickey.core.types import WindowInfo
        p = FakePlatform()
        closed = []
        real = cli._shell_agent

        def shell(platform=None, llm=None, auto_yes=False):
            agent, store, plat, cfg = real(platform=p, auto_yes=auto_yes)
            agent.observer.snapshot_context = lambda: {"window": WindowInfo(1, "Vault", "keepassxc", Rect(0, 0, 9, 9))}
            agent.run = lambda task: self.fail("must not run")
            oc = agent.observer.close
            agent.observer.close = lambda: (closed.append(1), oc())
            return agent, store, plat, cfg
        with mock.patch.object(cli, "_shell_agent", shell), mock.patch.object(cli, "_welcome", lambda *a: False):
            code, out, _ = self.run_cli("do", "copy", "the", "password")
        self.assertEqual(code, 2)
        self.assertIn("blocked", out)
        self.assertEqual(closed, [1])


# ------------------------------------------------------------------------------------------------ config (8)
class TestConfig(_Home):
    def test_set_rejects_unknown_and_sections_and_coerces(self):
        from mickey.core.config import Config, set_value
        c = Config()
        for bad in ("nope", "safety", "safety.nope", "safety.max_steps_per_task.x", "api_key", "_x", "llm.__class__"):
            with self.assertRaises(KeyError, msg=bad):
                set_value(c, bad, "1")
        self.assertEqual(set_value(c, "safety.max_steps_per_task", "9"), 9)
        self.assertIs(set_value(c, "speed.lean", "off"), False)
        self.assertEqual(set_value(c, "safety.blocked_apps", "a, b"), ["a", "b"])
        with self.assertRaises(ValueError):
            set_value(c, "safety.max_steps_per_task", "lots")

    def test_cli_config_set_saves_file_values_not_env(self):
        with mock.patch.dict(os.environ, {"MICKEY_LLM_MODEL": "from-env", "MICKEY_PLATFORM": "fake"}):
            code = self._cli("config", "ui.hotkey=ctrl+alt+m")
            self.assertEqual(code, 0)
            saved = json.loads(Path(os.environ["MICKEY_CONFIG"]).read_text())
        self.assertEqual(saved["ui"]["hotkey"], "ctrl+alt+m")
        self.assertEqual(saved["llm"]["model"], "deepseek-chat")
        self.assertEqual(saved["platform"], "auto")
        self.assertEqual(self._cli("config", "safety=1"), 1)
        self.assertEqual(self._cli("config", "bogus.key=1"), 1)
        saved = json.loads(Path(os.environ["MICKEY_CONFIG"]).read_text())
        self.assertIsInstance(saved["safety"], dict)

    def _cli(self, *argv):
        from mickey import cli
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return cli.main(list(argv))

    def test_load_coerces_and_survives_bad_shapes(self):
        from mickey.core.config import load_config
        p = Path(os.environ["MICKEY_CONFIG"])
        p.write_text(json.dumps({"speed": {"lean": "false", "settle_ms": "300"}, "safety": 5,
                                 "ui": {"reduce_motion": "yes", "hotkey": ["x"]}, "decide": {"threshold": "high"}}))
        c = load_config()
        self.assertIs(c.speed.lean, False)
        self.assertEqual(c.speed.settle_ms, 300)
        self.assertEqual(c.safety.max_steps_per_task, 0)      # a non-object section keeps its defaults
        self.assertTrue(hasattr(c.safety, "blocked_apps"))
        self.assertIs(c.ui.reduce_motion, True)
        self.assertEqual(c.ui.hotkey, "alt+m")
        self.assertEqual(c.ui.hotkey_also, "ctrl+shift+space")
        self.assertEqual(c.decide.threshold, 0.85)
        p.write_text("[1, 2]")
        self.assertEqual(load_config().safety.max_steps_per_task, 0)


if __name__ == "__main__":
    unittest.main()
