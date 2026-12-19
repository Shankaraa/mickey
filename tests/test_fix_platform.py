"""Tests for the platform and MCP review fixes (engineer A). Nothing here touches a real desktop: the MCP server runs on
the fake platform, and the Linux/Windows adapters are exercised with their low-level pieces replaced by fakes."""

import ctypes
import io
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp(prefix="mickey-test-"))

from mickey.agent.killswitch import Stopped  # noqa: E402
from mickey.core.config import Config  # noqa: E402
from mickey.core.types import Action, Element, Rect, WindowInfo  # noqa: E402
from mickey.platform.base import Platform, PlatformError  # noqa: E402
from mickey.platform.fake import FakePlatform  # noqa: E402

LINUX = sys.platform.startswith("linux")


# =====================================================================================================================
# MCP server (findings 1-4), on the fake desktop
# =====================================================================================================================
def _server(store=None):
    from mickey.mcp.server import McpServer
    p = FakePlatform()
    p.focus_app = "notes"            # the modern app has an a11y tree, so ids are stable
    p.hover_s = p.press_s = p.multi_s = 0
    cfg = Config()
    cfg.platform = "fake"
    s = McpServer(platform=p, cfg=cfg, out=io.StringIO(), store=store)
    return s, p


def _text(res) -> str:
    return res["content"][0]["text"]


def _eid(server, name: str) -> str:
    return next(e.id for e in server.last.elements if e.name == name)


class TestMcpForeground(unittest.TestCase):
    def setUp(self):
        self.s, self.p = _server()
        self.s._call("observe", {})

    def test_refuses_when_foreground_changed_since_observe(self):
        target = _eid(self.s, "Bold")
        self.p.focus_app = "acmeerp.exe"           # the user switched windows after observe
        n = len(self.p.events)
        res = self.s._call("act", {"type": "click", "target": target})
        self.assertTrue(res["isError"])
        self.assertIn("The window changed. Observe again.", _text(res))
        self.assertEqual(len(self.p.events), n, "no input may reach the other window")
        self.assertIsNone(self.s.last, "old ids must not be reused against another window")

    def test_refuses_raw_key_into_changed_window(self):
        self.p.focus_app = "acmeerp.exe"
        res = self.s._call("act", {"type": "key", "text": "ctrl+s"})
        self.assertIn("The window changed", _text(res))
        self.assertFalse([e for e in self.p.events if e["kind"] == "key"])

    def test_refuses_when_focus_moves_between_gate_and_injection(self):
        target = _eid(self.s, "Bold")
        real = self.s.gate.check

        def check_then_switch(a, obs, ctx):
            v = real(a, obs, ctx)
            self.p.focus_app = "acmeerp.exe"      # focus is stolen while we decide
            return v
        self.s.gate.check = check_then_switch
        n = len(self.p.events)
        res = self.s._call("act", {"type": "click", "target": target})
        self.assertIn("The window changed", _text(res))
        self.assertEqual(len(self.p.events), n)

    def test_gate_judges_the_real_foreground_window(self):
        seen = []
        real = self.s.gate.check
        self.s.gate.check = lambda a, obs, ctx: (seen.append(obs.window.handle), real(a, obs, ctx))[1]
        self.s._call("act", {"type": "click", "target": _eid(self.s, "Bold")})
        self.assertEqual(seen, [self.p.foreground_window().handle])

    def test_same_window_still_acts(self):
        res = self.s._call("act", {"type": "click", "target": _eid(self.s, "Bold")})
        self.assertNotIn("window changed", _text(res).lower())
        self.assertTrue([e for e in self.p.events if e["kind"] == "click"])


class TestMcpStopStaysStopped(unittest.TestCase):
    def setUp(self):
        self.s, self.p = _server()
        self.s._call("observe", {})

    def test_trip_refuses_all_later_act_and_do(self):
        self.s.kill.trip("You pressed Esc.")
        res = self.s._call("act", {"type": "key", "text": "ctrl+s"})
        self.assertTrue(res["isError"])
        self.assertIn("Stopped by the user", _text(res))
        self.assertIn("You pressed Esc.", _text(res))
        self.s.allow_do = True
        res = self.s._call("do", {"task": "save"})
        self.assertIn("Stopped by the user", _text(res))
        self.assertFalse([e for e in self.p.events if e["kind"] == "key"])

    def test_arm_does_not_clear_and_session_stays_stopped(self):
        self.s.kill.trip("You took control.")
        self.s.kill.arm()
        self.s.kill.disarm()
        for _ in range(2):
            self.assertIn("Stopped", _text(self.s._call("act", {"type": "key", "text": "ctrl+s"})))

    def test_stop_during_act_persists(self):
        def boom(*a, **k):
            raise Stopped("You moved the mouse.")
        self.p.key = boom
        res = self.s._call("act", {"type": "key", "text": "ctrl+b"})
        self.assertIn("You moved the mouse.", _text(res))
        self.assertEqual(self.s.stopped, "You moved the mouse.")
        del self.p.key
        self.s.kill.reset()     # even if something else resets the kill switch, the MCP session stays stopped
        self.s._call("observe", {})
        self.assertIn("Stopped", _text(self.s._call("act", {"type": "key", "text": "ctrl+b"})))

    def test_clear_stop_is_local_only(self):
        from mickey.mcp.server import TOOLS
        self.assertNotIn("clear_stop", [t["name"] for t in TOOLS])
        self.s.kill.trip("x")
        res = self.s._call("clear_stop", {})
        self.assertIn("unknown tool", _text(res))
        resp = self.s.handle({"jsonrpc": "2.0", "id": 1, "method": "clear_stop"})
        self.assertIn("error", resp)
        self.assertTrue(self.s.stopped)
        self.s.clear_stop()      # the local app
        self.assertIsNone(self.s.stopped)
        self.assertIsNone(self.s.kill.tripped)
        self.s._call("observe", {})
        res = self.s._call("act", {"type": "key", "text": "ctrl+b"})
        self.assertNotIn("Stopped", _text(res))
        self.assertTrue([e for e in self.p.events if e["kind"] == "key"])

    def test_reset_called_only_from_clear_stop(self):
        src = (Path(__file__).resolve().parents[1] / "mickey/mcp/server.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("kill.reset()"), 1)
        body = src.split("def clear_stop", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("kill.reset()", body)


class TestMcpRawInput(unittest.TestCase):
    def setUp(self):
        self.s, self.p = _server()
        self.s.kill._monitor_ok = False
        self.s.kill.cursor_reliable = False          # nobody can interrupt raw input
        self.assertFalse(self.s.kill.can_stop_raw_input)
        self.s._call("observe", {})

    def test_raw_key_and_click_refused(self):
        res = self.s._call("act", {"type": "key", "text": "ctrl+s"})
        self.assertTrue(res["isError"])
        self.assertIn("accessibility", _text(res))
        res = self.s._call("act", {"type": "click", "target": _eid(self.s, "Bold")})
        self.assertIn("accessibility", _text(res))
        res = self.s._call("act", {"type": "scroll", "dy": 3})
        self.assertIn("accessibility", _text(res))
        self.assertFalse([e for e in self.p.events if e["kind"] in ("click", "key", "scroll")])

    def test_accessibility_path_still_allowed(self):
        calls = []
        self.p.act_on_element = lambda el, a, g: (calls.append((el.name, a.type)), True)[1]
        res = self.s._call("act", {"type": "click", "target": _eid(self.s, "Bold")})
        self.assertNotIn("accessibility actions", _text(res))
        self.assertEqual(calls, [("Bold", "click")])
        self.assertFalse([e for e in self.p.events if e["kind"] == "click"])

    def test_do_refused(self):
        self.s.allow_do = True
        res = self.s._call("do", {"task": "save"})
        self.assertTrue(res["isError"])
        self.assertIn("interrupt", _text(res))


class _Store:
    def __init__(self, known):
        self.known, self.asked = known, []

    def known_app(self, app):
        self.asked.append(app)
        return self.known


class TestMcpGateContext(unittest.TestCase):
    def _capture(self, s):
        ctxs = []
        real = s.gate.check
        s.gate.check = lambda a, obs, ctx: (ctxs.append(ctx), real(a, obs, ctx))[1]
        return ctxs

    def test_app_known_false_without_store(self):
        s, _p = _server()
        ctxs = self._capture(s)
        s._call("observe", {})
        s._call("act", {"type": "click", "target": _eid(s, "Bold")})
        self.assertFalse(ctxs[0].app_known)

    def test_app_known_from_store(self):
        for known in (True, False):
            st = _Store(known)
            s, _p = _server(store=st)
            ctxs = self._capture(s)
            s._call("observe", {})
            s._call("act", {"type": "click", "target": _eid(s, "Bold")})
            self.assertIs(ctxs[0].app_known, known)
            self.assertEqual(st.asked, ["notes"])

    def test_last_action_tracked_across_calls(self):
        s, _p = _server()
        ctxs = self._capture(s)
        s._call("observe", {})
        s._call("act", {"type": "type", "target": _eid(s, "Document"), "text": "ls"})
        s._call("act", {"type": "key", "text": "enter"})
        self.assertIsNone(ctxs[0].last_action)
        # typing into a field that isn't focused is gated twice now (the click that focuses it, then the typing),
        # so the key press is the last check, not the second
        self.assertEqual(ctxs[-1].last_action.type, "type")
        self.assertEqual(ctxs[-1].last_action.text, "ls")


# =====================================================================================================================
# base.py (finding 16)
# =====================================================================================================================
class TestBase(unittest.TestCase):
    def test_defaults_declared(self):
        self.assertIn("release_all", Platform.__dict__)
        self.assertIn("act_on_element", Platform.__dict__)
        p = FakePlatform()
        self.assertFalse(Platform.act_on_element(p, Element(id="e1", role="button", name="x", rect=Rect(0, 0, 1, 1)),
                                                 Action(type="click"), lambda: None))
        self.assertIsNone(Platform.release_all(p))

    def test_click_releases_button_if_interrupted_while_pressed(self):
        p = FakePlatform()
        p.hover_s, p.press_s = 0, 0.01
        import mickey.platform.base as base

        def interrupted(_s):
            raise KeyboardInterrupt
        with mock.patch.object(base.time, "sleep", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                p.click(10, 10, duration_ms=0)
        self.assertEqual(p._buttons_down, set())

    def test_capabilities_a11y_actions_default(self):
        from mickey.platform.base import Capabilities
        self.assertFalse(Capabilities().a11y_actions)
        self.assertIn("a11y_actions", Capabilities(a11y_actions=True).to_dict())

    def test_type_text_secret_is_accepted_everywhere(self):
        p = FakePlatform()
        p.type_text("hunter2", secret=True)         # the fake's _type_text has no secret param: still works
        self.assertEqual("".join(e["text"] for e in p.events if e["kind"] == "type"), "hunter2")


# =====================================================================================================================
# Windows adapter (findings 5, 8, 14, 15): imported with user32/kernel32 replaced by mocks
# =====================================================================================================================
_WIN = None


def _win():
    global _WIN
    if _WIN is None:
        import importlib
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(ctypes, "WinDLL", lambda *a, **k: mock.MagicMock(), create=True), \
                mock.patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True):
            sys.modules.pop("mickey.platform.windows", None)
            _WIN = importlib.import_module("mickey.platform.windows")
        sys.modules.pop("mickey.platform.windows", None)   # never leave a fake "windows" module around
    return _WIN


class _WinMsgs:
    """A per-thread message queue standing in for GetMessageW / PostThreadMessageW."""

    def __init__(self):
        self.quit: dict[int, threading.Event] = {}
        self.lock = threading.Lock()

    def ev(self, tid):
        with self.lock:
            return self.quit.setdefault(tid, threading.Event())

    def tid(self):
        return threading.get_ident()

    def get(self, *_a):
        self.ev(threading.get_ident()).wait(10)
        return 0

    def post(self, tid, msg, *_a):
        if msg == 0x0012:
            self.ev(tid).set()
        return 1


class TestWindows(unittest.TestCase):
    def setUp(self):
        self.w = _win()
        with mock.patch.object(self.w.WindowsPlatform, "__init__", lambda self: Platform.__init__(self)):
            self.p = self.w.WindowsPlatform()
        p = self.p
        p._down_keys, p._down_buttons, p._hotkeys = set(), set(), {}
        p._hotkey_threads, p._hotkey_tids, p._hk_lock, p._hk_next = {}, {}, threading.Lock(), 0
        self.sent = []
        p._send = lambda *inputs: self.sent.extend(inputs)

    def test_wheel_positive_is_up(self):
        self.p._wheel(0, 2)
        self.p._wheel(0, -1)
        data = [ctypes.c_int32(i.u.mi.mouseData).value for i in self.sent]
        self.assertEqual(data, [240, -120])
        self.assertTrue(all(i.u.mi.dwFlags == self.w.MOUSEEVENTF_WHEEL for i in self.sent))

    def test_hook_marks_synthetic_only_for_mickey_magic(self):
        w = self.w
        self.assertIsNone(w._hook_event("click", True, w.MICKEY_MAGIC))
        rdp = w._hook_event("click", True, 0)      # injected by remote desktop / another tool: a human took over
        self.assertFalse(rdp["synthetic"])
        self.assertTrue(rdp["injected"])
        self.assertFalse(w._hook_event("key", False, 0)["synthetic"])
        # and the kill switch trips on it
        from mickey.agent.killswitch import KillSwitch
        ks = KillSwitch(FakePlatform())
        ks.arm()
        ks._on_input(rdp)
        self.assertEqual(ks.tripped, "You took control.")

    def test_paste_clears_clipboard_when_nothing_was_there(self):
        w = self.w
        calls = []
        with mock.patch.object(w, "_clipboard_get", lambda: None), \
                mock.patch.object(w, "_clipboard_set", lambda t: calls.append(("set", t)) or True), \
                mock.patch.object(w, "_clipboard_clear", lambda: calls.append(("clear",)) or True), \
                mock.patch.object(w.time, "sleep", lambda s: None), \
                mock.patch.object(self.p, "_key_combo", lambda keys: calls.append(("keys", tuple(keys)))):
            self.assertTrue(self.p._paste("x" * 300))
        self.assertEqual(calls, [("set", "x" * 300), ("keys", ("ctrl", "v")), ("clear",)])

    def test_paste_restores_previous_text(self):
        w = self.w
        calls = []
        with mock.patch.object(w, "_clipboard_get", lambda: "mine"), \
                mock.patch.object(w, "_clipboard_set", lambda t: calls.append(("set", t)) or True), \
                mock.patch.object(w, "_clipboard_clear", lambda: calls.append(("clear",)) or True), \
                mock.patch.object(w.time, "sleep", lambda s: None), \
                mock.patch.object(self.p, "_key_combo", lambda keys: None):
            self.p._paste("y" * 300)
        self.assertEqual(calls[-1], ("set", "mine"))
        self.assertNotIn(("clear",), calls)

    def test_secret_text_never_uses_clipboard(self):
        w = self.w
        pasted = []
        with mock.patch.object(self.p, "_paste", lambda t: pasted.append(t) or True), \
                mock.patch.object(w.time, "sleep", lambda s: None):
            self.p._type_text("s" * 300, secret=True)
            self.assertEqual(pasted, [])
            self.assertTrue(self.sent)                 # typed key by key instead
            self.p.type_text("s" * 300, secret=True)   # the public path forwards the flag
            self.assertEqual(pasted, [])
            self.p._type_text("p" * 300)               # default behaviour unchanged
            self.assertEqual(pasted, ["p" * 300])

    def test_hotkeys_all_threads_quit_and_are_cleared(self):
        w = self.w
        q = _WinMsgs()
        u, k = w.user32, w.kernel32
        with mock.patch.object(k, "GetCurrentThreadId", q.tid), \
                mock.patch.object(u, "RegisterHotKey", lambda *a: 1), \
                mock.patch.object(u, "UnregisterHotKey", lambda *a: 1), \
                mock.patch.object(u, "GetMessageW", q.get), \
                mock.patch.object(u, "PostThreadMessageW", q.post):
            self.assertTrue(self.p.register_hotkey("ctrl+shift+space", lambda: None))
            self.assertTrue(self.p.register_hotkey("ctrl+alt+m", lambda: None))
            ths = list(self.p._hotkey_threads.values())
            self.assertEqual(len(ths), 2)
            self.assertEqual(len(set(self.p._hotkey_tids.values())), 2)
            self.p.unregister_hotkeys()
            for th in ths:
                th.join(3)
                self.assertFalse(th.is_alive(), "every hotkey thread gets WM_QUIT")
        self.assertEqual(self.p._hotkeys, {})
        self.assertEqual(self.p._hotkey_tids, {})

    def test_hotkey_ready_timeout_tells_thread_to_exit(self):
        w = self.w
        q = _WinMsgs()
        gate = threading.Event()
        unreg = []

        def slow_register(*a):
            gate.wait(10)
            return 1
        real_wait = threading.Event.wait

        def short_wait(ev, timeout=None):
            return real_wait(ev, 0.05 if timeout == 3 else timeout)
        u, k = w.user32, w.kernel32
        with mock.patch.object(k, "GetCurrentThreadId", q.tid), \
                mock.patch.object(u, "RegisterHotKey", slow_register), \
                mock.patch.object(u, "UnregisterHotKey", lambda *a: unreg.append(a) or 1), \
                mock.patch.object(u, "GetMessageW", q.get), \
                mock.patch.object(u, "PostThreadMessageW", q.post), \
                mock.patch.object(threading.Event, "wait", short_wait):
            self.assertFalse(self.p.register_hotkey("ctrl+shift+space", lambda: None))
            th = next(iter(self.p._hotkey_threads.values()))
            gate.set()          # the registration finally completes...
            th.join(3)
        self.assertFalse(th.is_alive(), "...and the thread undoes it and exits")
        self.assertEqual(len(unreg), 1)
        self.assertEqual(self.p._hotkeys, {})


# =====================================================================================================================
# AT-SPI bridge (findings 9, 10)
# =====================================================================================================================
class TestBridgeEpoch(unittest.TestCase):
    def _tree(self, epoch):
        from mickey.platform import atspi_bridge as b
        t = b.AtspiTree.__new__(b.AtspiTree)
        t._refs, t._win_refs, t._next, t._lock, t.epoch = {}, {}, 1, threading.Lock(), epoch
        return t

    def test_refs_carry_epoch_and_stale_ones_are_rejected(self):
        from mickey.platform.atspi_bridge import REF_EPOCH_SCALE
        old, new = self._tree(5), self._tree(6)
        r_old = old._ref(object())
        r_new = new._ref(object())
        self.assertNotEqual(r_old, r_new, "a restarted bridge never hands out the same numbers")
        self.assertEqual(r_old % REF_EPOCH_SCALE, r_new % REF_EPOCH_SCALE)
        self.assertFalse(new.ref_ok(r_old))
        self.assertTrue(new.ref_ok(r_new))
        resp = new.handle({"op": "act", "ref": r_old, "kind": "click"})
        self.assertFalse(resp["done"])
        self.assertIn("stale", resp["how"])
        self.assertFalse(new.handle({"op": "tree", "window": r_old})["ok"])

    def test_epoch_fits_json_exact_ints(self):
        from mickey.platform.atspi_bridge import REF_EPOCH_SCALE, new_epoch
        for _ in range(50):
            e = new_epoch()
            self.assertTrue(1 <= e < (1 << 20))
            self.assertLess(e * REF_EPOCH_SCALE + 10**6, 2 ** 53)


class _Pipe:
    def __init__(self, lines=()):
        self.lines, self.closed, self.written = list(lines), False, []

    def write(self, s):
        self.written.append(s)

    def flush(self):
        pass

    def readline(self):
        return self.lines.pop(0) if self.lines else ""

    def close(self):
        self.closed = True


class _Proc:
    def __init__(self, hello='{"ok": true, "epoch": 7}\n'):
        self.stdin, self.stdout, self.stderr = _Pipe(), _Pipe([hello]), None
        self.killed, self.waited = False, None

    def kill(self):
        self.killed = True

    def wait(self, t=None):
        self.waited = t
        return 0


@unittest.skipUnless(LINUX, "linux only")
class TestAtspiRestart(unittest.TestCase):
    def _atspi(self):
        from mickey.platform import linux
        a = linux._Atspi.__new__(linux._Atspi)
        a._tree, a._proc, a._lock, a._py, a.how = None, None, threading.Lock(), "/usr/bin/python3", "none"
        a.generation, a.epoch, a._on_restart = 0, None, []
        return a

    def test_timeout_restart_kills_reaps_closes_and_respawns_under_same_lock(self):
        from mickey.platform import linux
        a = self._atspi()
        procs = [_Proc('{"ok": true, "epoch": 7}\n'), _Proc('{"ok": true, "epoch": 8}\n')]
        spawned = []

        def popen(*_a, **_k):
            spawned.append(procs[len(spawned)])
            return spawned[-1]
        with mock.patch.object(linux.subprocess, "Popen", popen):
            def readline(timeout):
                return a._proc.stdout.readline() or None
            a._readline = readline
            self.assertTrue(a._spawn())
            self.assertEqual(a.epoch, 7)
            lock = a._lock
            fired = []
            a.on_restart(lambda: fired.append(a._lock.locked()))
            old = a._proc
            res = a.call({"op": "tree", "window": 1})      # no reply: the bridge hung
        self.assertEqual(res, {"ok": False, "error": "timeout"})
        self.assertTrue(old.killed)
        self.assertEqual(old.waited, 1)
        self.assertTrue(old.stdin.closed and old.stdout.closed)
        self.assertIs(a._proc, procs[1])
        self.assertIs(a._lock, lock, "the restart keeps the same lock (no __init__ under the lock)")
        self.assertEqual(a.generation, 1)
        self.assertEqual(a.epoch, 8)
        self.assertEqual(fired, [True])
        self.assertFalse(a.ref_ok(7 * linux.REF_EPOCH_SCALE + 1))
        self.assertTrue(a.ref_ok(8 * linux.REF_EPOCH_SCALE + 1))

    def test_kill_tolerates_wait_timeout(self):
        a = self._atspi()
        p = _Proc()

        def slow(t=None):
            raise TimeoutError
        p.wait = slow
        a._proc = p
        a._kill()
        self.assertIsNone(a._proc)
        self.assertTrue(p.killed and p.stdout.closed)

    def test_no_init_reentry_in_source(self):
        from mickey.platform import linux
        import inspect
        self.assertNotIn("__init__()", inspect.getsource(linux._Atspi.call))


# =====================================================================================================================
# Linux adapter (findings 6, 7, 9, 11, 12, 13), with AT-SPI / X11 / uinput replaced by fakes
# =====================================================================================================================
class _FakeAtspi:
    def __init__(self, windows=None, available=True, elements=None):
        self.windows = windows or []
        self._available = available
        self.elements = elements or []
        self.calls = []
        self.how = "fake"
        self.epoch = 3
        self._listeners = []

    @property
    def available(self):
        return self._available

    def on_restart(self, fn):
        self._listeners.append(fn)

    def ref_ok(self, ref):
        from mickey.platform.linux import REF_EPOCH_SCALE
        return ref is not None and int(ref) // REF_EPOCH_SCALE == self.epoch

    def restart(self):
        self.epoch += 1
        for fn in self._listeners:
            fn()

    def call(self, req, timeout=3.0):
        self.calls.append(req)
        if req["op"] == "windows":
            return {"ok": True, "windows": self.windows}
        if req["op"] == "tree":
            return {"ok": True, "elements": self.elements}
        if req["op"] == "act":
            return {"ok": True, "done": True}
        return {"ok": False}

    def close(self):
        pass


class _FakeUinput:
    def __init__(self, w, h):
        self.w, self.h, self.events = w, h, []

    def move(self, x, y):
        self.events.append(("move", x, y))

    def key(self, c, d):
        self.events.append(("key", c, d))

    def wheel(self, dx, dy):
        self.events.append(("wheel", dx, dy))

    def release_all(self):
        pass

    def close(self):
        pass


def _ref(n, epoch=3):
    from mickey.platform.linux import REF_EPOCH_SCALE
    return epoch * REF_EPOCH_SCALE + n


@unittest.skipUnless(LINUX, "linux only")
class TestLinux(unittest.TestCase):
    def _make(self, atspi=None, uinput=False):
        from mickey.platform import linux
        fa = atspi or _FakeAtspi()
        real_access = os.access
        with mock.patch.object(linux, "session_type", lambda: "wayland"), \
                mock.patch.object(linux, "_Atspi", lambda: fa), \
                mock.patch.object(linux, "_Uinput", _FakeUinput), \
                mock.patch.object(linux.os, "access",
                                  lambda p, m: True if p == "/dev/uinput" else real_access(p, m)), \
                mock.patch.dict(os.environ, {"MICKEY_XWAYLAND": ""}):
            p = linux.LinuxPlatform(use_uinput=uinput)
        return p, fa

    # --- 11 ---
    def test_capabilities_a11y_only_is_not_input(self):
        p, _ = self._make()
        c = p.capabilities()
        self.assertFalse(c.input)
        self.assertTrue(c.a11y_actions)
        self.assertFalse(c.global_hotkey)

    # --- 12 ---
    def test_uinput_with_guessed_screen_size_refuses_pointing(self):
        p, _ = self._make(_FakeAtspi(windows=[]), uinput=True)
        self.assertIsNotNone(p.uinput)
        self.assertFalse(p._uinput_abs_ok)
        with self.assertRaises(PlatformError):
            p._move(10, 10)
        with self.assertRaises(PlatformError):
            p._button("left", True)
        p._key_combo(["ctrl", "s"])                # keys don't depend on the screen size
        self.assertFalse([e for e in p.uinput.events if e[0] == "move"])
        self.assertTrue(p.capabilities().input)
        self.assertTrue(any("screen size unknown" in n for n in p.capabilities().notes))

    def test_uinput_with_known_screen_size_points(self):
        shell = {"app": "gnome-shell", "rect": [0, 0, 2560, 1440], "pid": 1, "title": "", "ref": _ref(1)}
        p, _ = self._make(_FakeAtspi(windows=[shell]), uinput=True)
        self.assertTrue(p._uinput_abs_ok)
        self.assertEqual((p.uinput.w, p.uinput.h), (2560, 1440))
        p._move(10, 10)
        self.assertIn(("move", 10, 10), p.uinput.events)

    # --- 13 ---
    def test_offset_decided_per_axis(self):
        from mickey.platform.linux import window_relative_offset
        els = [{"rect": [5, 30, 50, 60]}, {"rect": [100, 200, 150, 230]}]
        # window flush with the left edge, 100 px down: y is relative, x needs no shift (the old code skipped both)
        self.assertEqual(window_relative_offset(els, Rect(0, 100, 800, 700)), (0, 100))
        self.assertEqual(window_relative_offset(els, Rect(300, 0, 900, 600)), (300, 0))
        self.assertEqual(window_relative_offset(els, Rect(300, 100, 900, 700)), (300, 100))
        screen = [{"rect": [310, 120, 350, 150]}]
        self.assertEqual(window_relative_offset(screen, Rect(300, 100, 900, 700)), (0, 0))
        self.assertEqual(window_relative_offset(screen, Rect(0, 100, 800, 700)), (0, 0))
        self.assertEqual(window_relative_offset([], Rect(300, 100, 900, 700)), (0, 0))

    def test_offset_not_applied_when_elements_overflow_the_window(self):
        # LibreOffice on X11: a maximised window under a 19 px title bar, screen-coordinate extents, one element above
        # the window top. The status bar ends past the window's height, so these can't be window-relative.
        from mickey.platform.linux import window_relative_offset
        els = [{"rect": [0, 0, 30, 15]}, {"rect": [119, 200, 201, 217]}, {"rect": [0, 970, 1600, 994]}]
        self.assertEqual(window_relative_offset(els, Rect(0, 19, 1600, 1000)), (0, 0))

    def test_read_tree_shifts_at_left_zero(self):
        e = {"ref": _ref(5), "role": "button", "name": "OK", "value": "", "rect": [10, 20, 60, 40], "enabled": True,
             "focused": False}
        fa = _FakeAtspi(elements=[e])
        p, _ = self._make(fa)
        win = WindowInfo(handle="atspi:1:App", title="App", app="app", rect=Rect(0, 200, 800, 800), pid=1)
        p._win_refs[win.handle] = _ref(1)
        out = p.read_tree(win)
        self.assertEqual(out[0].rect, Rect(10, 220, 60, 240))

    # --- 9 ---
    def test_restart_clears_ref_caches_and_stale_refs_rejected(self):
        e = {"ref": _ref(5), "role": "button", "name": "OK", "value": "", "rect": [10, 20, 60, 40], "enabled": True,
             "focused": False}
        fa = _FakeAtspi(elements=[e])
        p, _ = self._make(fa)
        win = WindowInfo(handle="atspi:1:App", title="App", app="app", rect=Rect(0, 0, 800, 600), pid=1)
        p._win_refs[win.handle] = _ref(1)
        els = p.read_tree(win)
        self.assertTrue(p._el_refs)
        fa.restart()
        self.assertEqual(p._win_refs, {})
        self.assertEqual(p._el_refs, {})
        # even if a stale ref were still cached, it is refused before anything is sent to the bridge
        p._el_refs[(win.handle, tuple(els[0].rect.to_list()), "button", "OK")] = _ref(5, epoch=3)
        n = len(fa.calls)
        self.assertFalse(p.act_on_element(els[0], Action(type="click"), lambda: None))
        self.assertEqual(len(fa.calls), n)
        p._win_refs[win.handle] = _ref(1, epoch=3)
        self.assertFalse(p.focus_window(win))

    # --- 6, 7 ---
    def _hotkey_platform(self, grab_ok=True):
        p, _ = self._make()
        made = []

        class FX:
            def __init__(self):
                self.d, self.root, self.closed, self.ungrabbed = 1, 2, False, 0
                lib = mock.MagicMock()
                lib.XPending.return_value = 0
                lib.XCloseDisplay.side_effect = lambda d: setattr(self, "closed", True)
                self.x = lib

            def keycode(self, k):
                return 65, False

            def grab_key(self, kc, mods):
                return grab_ok

            def ungrab_key(self, kc, mods):
                self.ungrabbed += 1

        def new():
            made.append(FX())
            return made[-1]
        p.x11 = mock.MagicMock(fix=None)
        p._new_x11 = new
        return p, made

    def test_register_hotkey_false_when_grab_fails(self):
        p, made = self._hotkey_platform(grab_ok=False)
        self.assertFalse(p.register_hotkey("ctrl+shift+space", lambda: None))
        self.assertTrue(made[0].closed)
        self.assertFalse(p.capabilities().global_hotkey)

    def test_reregister_after_unregister_works(self):
        p, made = self._hotkey_platform()
        self.assertTrue(p.register_hotkey("ctrl+shift+space", lambda: None))
        t1 = p._hotkey_thread
        p.unregister_hotkeys()
        t1.join(2)
        self.assertFalse(t1.is_alive())
        self.assertTrue(made[0].closed and made[0].ungrabbed == 1)
        self.assertTrue(p.register_hotkey("ctrl+shift+space", lambda: None))
        t2 = p._hotkey_thread
        time.sleep(0.1)
        self.assertTrue(t2.is_alive(), "a hotkey registered after unregister keeps running")
        p.unregister_hotkeys()
        t2.join(2)
        self.assertFalse(t2.is_alive())

    def test_grab_key_detects_badaccess_via_error_handler(self):
        from mickey.platform import linux
        x = linux._X11.__new__(linux._X11)
        x.d, x.root, x._lock = 1234, 1, threading.RLock()
        x._err_cb = linux._XErrorHandler(lambda d, e: 0)
        state = {"handler": None, "grabs": 0, "ungrabs": 0, "fail": True}

        class Lib:
            def XSetErrorHandler(self, h):
                prev, state["handler"] = state["handler"], h
                return prev

            def XGrabKey(self, *a):
                state["grabs"] += 1

            def XUngrabKey(self, *a):
                state["ungrabs"] += 1

            def XSync(self, d, discard):
                if state["fail"]:
                    ev = linux._XErrorEvent(error_code=10, request_code=33)   # BadAccess on X_GrabKey
                    cb = ctypes.cast(state["handler"], linux._XErrorHandler)
                    cb(ctypes.c_void_p(1234), ctypes.pointer(ev))
        x.x = Lib()
        self.assertFalse(x.grab_key(65, 5))
        self.assertEqual(state["grabs"], 4)
        self.assertEqual(state["ungrabs"], 4, "partial grabs are undone")
        self.assertIsNotNone(state["handler"], "the permanent handler is restored, never NULL (Xlib would exit)")
        state["fail"] = False
        self.assertTrue(x.grab_key(65, 5))


if __name__ == "__main__":
    unittest.main()
