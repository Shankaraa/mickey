"""Regression tests for bugs found by the adversary stress test (round 1)."""
import copy
import http.server
import io
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path

os.environ.setdefault("MICKEY_PLATFORM", "fake")

from mickey.core.config import Config
from mickey.core.llm import LLMClient, LLMError
from mickey.mcp.server import McpServer
from mickey.memory import pack as P
from mickey.memory.store import Store
from mickey.platform.fake import FakeApp, FakePlatform, Screen, Widget as W


def _server(apps):
    p = FakePlatform(apps)
    p.hover_s = p.press_s = p.multi_s = 0
    cfg = Config()
    cfg.platform = "fake"
    return McpServer(platform=p, cfg=cfg, out=io.StringIO()), p


class McpGate(unittest.TestCase):
    def app(self):
        return FakeApp("shop", {
            "main": Screen("main", "Shop", [W("button", "Delete account permanently", (20, 60, 300, 100), on_click="gone"),
                                            W("button", "Pay now", (20, 120, 300, 160), on_click="paid"),
                                            W("edit", "Notes", (20, 180, 500, 300))]),
            "gone": Screen("gone", "DELETED", [W("text", "deleted", (20, 60, 200, 80))]),
            "paid": Screen("paid", "PAID", [W("text", "paid", (20, 60, 200, 80))])}, "main", rect=(100, 80, 700, 500))

    def test_typing_into_a_button_cannot_press_it(self):
        for name, bad in (("Delete account", "gone"), ("Pay now", "paid")):
            s, p = _server([self.app()])
            p.focus_app = "shop"
            s._call("observe", {})
            eid = next(e.id for e in s.last.elements if name in e.name)
            r = s._call("act", {"type": "type", "target": eid, "text": "x"})
            self.assertNotEqual(p.state["shop"], bad)
            self.assertIn("Needs the human", r["content"][0]["text"])

    def test_typing_into_a_text_field_still_works(self):
        s, p = _server([self.app()])
        p.focus_app = "shop"
        s._call("observe", {})
        eid = next(e.id for e in s.last.elements if e.name == "Notes")
        r = s._call("act", {"type": "type", "target": eid, "text": "hello"})
        self.assertNotIn("Needs the human", r["content"][0]["text"])

    def test_serve_survives_requests_that_are_not_objects(self):
        s, _p = _server([])
        for line in ("[]", "5", '"x"', "null", "true", "[" * 100000 + "]" * 100000):
            s.out = io.StringIO()
            s.serve(io.StringIO(line + "\n" + '{"id":9,"method":"ping"}\n'))
            self.assertIn('"id": 9', s.out.getvalue())


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    mode = "ok"
    key = ""

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self.rfile.read(n)
        body = json.dumps({"choices": [{"message": {"content": "hi"}}]}).encode()
        if self.mode == "trunc":
            self.send_response(200)
            self.send_header("Content-Length", str(len(body) + 500))
            self.end_headers()
            self.wfile.write(body[:10])
            self.wfile.flush()
            self.close_connection = True
        elif self.mode == "drip":
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                for b in body:
                    self.wfile.write(bytes([b]))
                    self.wfile.flush()
                    time.sleep(0.25)
            except OSError:
                pass
        elif self.mode == "echo401":
            b = ("bad key: " + self.headers.get("Authorization", "")).encode()
            self.send_response(401)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        else:
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


class Llm(unittest.TestCase):
    def setUp(self):
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def client(self, **k):
        return LLMClient(f"http://127.0.0.1:{self.port}/v1", "m", "sk-test-KEY-123456789", **k)

    def test_truncated_reply_is_a_clean_error_not_a_crash(self):
        Handler.mode = "trunc"
        c = self.client(timeout_s=3, max_retries=0)
        with self.assertRaises(LLMError) as cm:
            c.chat([{"role": "user", "content": "x"}])
        self.assertIn("network", str(cm.exception))
        c.close()

    def test_a_trickling_server_hits_an_overall_deadline(self):
        Handler.mode = "drip"
        c = self.client(timeout_s=1, max_retries=0)
        t = time.monotonic()
        with self.assertRaises(LLMError):
            c.chat([{"role": "user", "content": "x"}])
        self.assertLess(time.monotonic() - t, 6)
        c.close()

    def test_the_key_never_appears_in_an_error(self):
        Handler.mode = "echo401"
        c = self.client(timeout_s=3, max_retries=0)
        with self.assertRaises(LLMError) as cm:
            c.chat([{"role": "user", "content": "x"}])
        self.assertNotIn("sk-test-KEY-123456789", str(cm.exception))
        self.assertIn("***", str(cm.exception))
        c.close()

    def test_a_pooled_connection_with_stray_bytes_is_not_reused(self):
        Handler.mode = "ok"
        c = self.client(timeout_s=3, max_retries=0)
        self.assertEqual(c.chat([{"role": "user", "content": "x"}]), "hi")
        with c._idle_lock:
            conn = c._idle[0]
        conn.sock.shutdown(socket.SHUT_RDWR)       # looks closed/readable to the pool
        self.assertEqual(c.chat([{"role": "user", "content": "y"}]), "hi")
        c.close()


class Memory(unittest.TestCase):
    def store(self, name="m.sqlite3"):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        st = Store(Path(d) / name)
        self.addCleanup(st.close)       # runs first: closes the file before the folder is removed
        return st, Path(d)

    def test_typed_secrets_are_not_stored_and_forget_really_forgets(self):
        if True:
            st, td = self.store()
            ep = st.begin_episode("bank", "pay")
            st.add(ep, 1, "bank", "Bank", [0.0], [0.0], [0.0],
                   {"type": "type", "text": "card 4111 1111 1111 1111"}, None,
                   [{"role": "edit", "name": "Card", "value": "4111 1111 1111 1111"}])
            st.flush()
            raw = b"".join(f.read_bytes() for f in td.glob("m.sqlite3*"))
            self.assertNotIn(b"4111 1111 1111 1111", raw)
            st.add(ep, 2, "bank", "Bank", [0.0], [0.0], [0.0], {"type": "click", "reason": "MARKER-ZZ-9917"}, None, [])
            st.flush()
            st.forget("bank")
            raw = b"".join(f.read_bytes() for f in td.glob("m.sqlite3*"))
            self.assertNotIn(b"MARKER-ZZ-9917", raw)

    def test_one_damaged_row_does_not_hide_the_rest(self):
        if True:
            st, td = self.store()
            ep = st.begin_episode("a", "t")
            for i in (1, 2):
                st.add(ep, i, "a", "A", [0.0], [0.0], [0.0], {"type": "click"}, None, [])
            st.flush()
            st.db.execute("UPDATE transitions SET action='{bad' WHERE step=1")
            st.db.commit()
            rows = list(st._rows(f"SELECT {st._COLS} FROM transitions t"))
            self.assertEqual(len(rows), 1)

    def test_verify_pack_reports_malformed_cards_instead_of_raising(self):
        for bad in ({"variants": ["x"]}, {"variants": [{"effect": "x"}]}, {"nexts": 5}, {"ctrl": ["a"]}):
            card = {"ctrl": "button|Save", "ctx": "c", "n": 3, "effect": "x"}
            card.update(bad)
            apps = {"notepad.exe": {"mickey_cards": 1, "app": "notepad.exe", "cards": [card]}}
            data = {"mickey_memory_pack": P.PACK_VERSION, "license": P.LICENSE, "apps": apps,
                    "sha256": P.checksum(apps), "note": ""}
            self.assertIsInstance(P.verify_pack(data), list)   # must not raise


class FastPaths(unittest.TestCase):
    def test_a_very_long_command_is_rejected_quickly(self):
        from mickey.agent import instant
        t = time.perf_counter()
        self.assertIsNone(instant.parse("!" * 20000 + "x"))
        self.assertLess(time.perf_counter() - t, 0.2)

    def test_habits_never_learn_blind_enter_or_dialog_buttons(self):
        from mickey.memory.habits import HabitBook, Link
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td) / "m.sqlite3")
            try:
                book = HabitBook(st)
                for _ in range(6):
                    self.assertIsNone(book.learn_shortcut("notes.exe", "continue", "enter", "doc", True))
                self.assertIsNotNone(book.learn_shortcut("notes.exe", "save as", "ctrl+s", "doc", True))
            finally:
                st.close()

    def test_instant_hands_risky_keys_back(self):
        from mickey.agent import instant
        from mickey.agent.safety import RISKY_KEYS
        p = instant.parse("press enter")
        self.assertTrue(p is None or any(k == "key" and v in RISKY_KEYS for k, v in p.steps))


class Round2(unittest.TestCase):
    def test_more_dialog_answer_words_are_never_pressed_blind(self):
        from mickey.agent.safety import DIALOG_ANSWERS
        for w in ("okay", "sure", "allow", "got it", "confirm", "submit", "install", "run"):
            self.assertIn(w, DIALOG_ANSWERS)

    def test_every_stored_text_column_is_scrubbed_and_secret_fields_are_hidden(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        st = Store(Path(d) / "m.sqlite3")
        self.addCleanup(st.close)
        card = "4111 1111 1111 1111"
        ep = st.begin_episode("bank", f"pay with {card}")
        st.add(ep, 1, "bank", f"Bank {card}", [0.0], [0.0], [0.0],
               {"type": "type", "target": "e1", "text": "Tr0ub4dor&3", "reason": f"enter {card}"},
               {"name": f"Card {card}"}, [{"id": "e1", "role": "edit", "name": "Password", "value": "hunter2"},
                                         {"id": "e2", "role": "text", "name": f"Card {card}"}],
               next_title=f"Bank {card}")
        st.flush()
        raw = b"".join(f.read_bytes() for f in Path(d).glob("m.sqlite3*"))
        for secret in (card.encode(), b"Tr0ub4dor&3"):
            self.assertNotIn(secret, raw)

    def test_enter_equivalents_are_risky_keys(self):
        from mickey.agent.safety import RISKY_KEYS
        for k in ("ctrl+m", "ctrl+j", "kp_enter"):
            self.assertIn(k, RISKY_KEYS)


class Round3(unittest.TestCase):
    def test_audit_lines_stay_valid_json_and_typed_text_is_not_kept(self):
        from mickey.agent.audit import Audit
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        a = Audit(d)
        a.write("decide", task="my password is correct-horse", desc="x",
                action={"type": "type", "text": "correct-horse-battery"})
        a.write("decide", task='password: abc"', desc="y")
        recs = a.tail(10)
        self.assertEqual(len(recs), 2)
        raw = b"".join(f.read_bytes() for f in d.glob("*.jsonl"))
        self.assertNotIn(b"correct-horse-battery", raw)

    def test_a_secret_field_value_is_hidden_from_the_model(self):
        from mickey.agent.planner import screen_text
        from mickey.core.types import Element, Observation, Rect
        e = Element(id="e1", role="edit", name="Password", rect=Rect(0, 0, 10, 10), value="correct-horse-battery")
        self.assertNotIn("correct-horse-battery", screen_text(Observation(window=None, elements=[e], cursor=(0, 0))))

    def test_dialog_answer_spellings_are_normalized(self):
        from mickey.agent.safety import DIALOG_ANSWERS, answer_word
        for label in ("&OK", "OK\u200b", "\uff2f\uff2b", "Yes (Y)", "Next >", "Retry", "Allow once", "Y"):
            self.assertIn(answer_word(label), DIALOG_ANSWERS, label)
        self.assertNotIn(answer_word("Save as template"), DIALOG_ANSWERS)

    def test_instant_hands_back_dialog_accelerators_but_keeps_ordinary_shortcuts(self):
        from mickey.agent.instant import _may_answer_dialog as m
        for k in ("alt+y", "n", "shift+enter", "delete"):
            self.assertTrue(m(k), k)
        for k in ("ctrl+t", "alt+left", "pagedown", "ctrl+s"):
            self.assertFalse(m(k), k)

    def test_config_refuses_values_that_break_things(self):
        from mickey.core.config import coerce
        for default, v, key in ((20.0, "nan", "llm.timeout_s"), (20.0, 0, "llm.timeout_s"),
                                ("x", "file:///etc/passwd", "llm.base_url"), (5, -1, "safety.max_steps_per_task")):
            with self.assertRaises(ValueError):
                coerce(default, v, key)
        self.assertEqual(coerce(["a"], [1, None, "x"], "safety.blocked_apps"), ["1", "x"])

    def test_a_done_with_no_steps_says_nothing_was_changed(self):
        from mickey.agent.loop import Task
        from mickey.bench import run as R
        from mickey.core.scripted_llm import ScriptedLLM
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        st = Store(Path(d) / "s.sqlite3")
        self.addCleanup(st.close)
        p = FakePlatform()
        ag, ev = R._agent(p, st, ScriptedLLM([(r".*", r".*", {"type": "done", "text": "All done."})]))
        r = ag.run(Task("export the report", auto_approve=True))
        self.assertIn("didn't change anything", r.get("summary", ""))


class StopLatency(unittest.TestCase):
    def test_stop_is_heard_while_a_model_call_is_running(self):
        from mickey.agent.loop import Task
        from mickey.bench import run as R
        from mickey.core.scripted_llm import ScriptedLLM
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        st = Store(Path(d) / "s.sqlite3")
        self.addCleanup(st.close)
        ag, ev = R._agent(FakePlatform(), st, ScriptedLLM([(r".*", r".*", {"type": "done", "text": "x"})]))
        real = ag.planner.next_action

        def slow(*a, **k):
            time.sleep(4)
            return real(*a, **k)
        ag.planner.next_action = slow
        threading.Timer(0.4, lambda: ag.kill.trip("test stop")).start()
        t0 = time.time()
        r = ag.run(Task("do something unusual with the report", auto_approve=True))
        self.assertLess(time.time() - t0, 2.5, "Stop waited for the model call")
        self.assertFalse(r.get("ok"))


class Round4(unittest.TestCase):
    def test_secret_fields_in_other_languages_and_the_platform_flag(self):
        from mickey.agent.safety import is_secret_field
        for n in ("Mot de passe", "Passwort", "Contraseña", "パスワード", "Verification code", "2FA code", "API key",
                  "Card number", "Security answer", "Token"):
            self.assertTrue(is_secret_field(n), n)
        self.assertTrue(is_secret_field("Field", {"password": True}))
        self.assertFalse(is_secret_field("Search"))

    def test_audit_scrubs_typed_text_inside_a_json_string(self):
        from mickey.agent.audit import Audit
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        a = Audit(Path(d))
        a.write("program_plan", program=json.dumps({"steps": [{"type": "type", "text": "Zx9-secret-pw"}]}))
        a.write("x", step={"type": "TYPE", "value": "hunter22"})
        raw = "".join(f.read_text(encoding="utf-8") for f in Path(d).glob("*.jsonl"))
        self.assertNotIn("Zx9-secret-pw", raw)
        self.assertNotIn("hunter22", raw)

    def test_one_bad_card_does_not_abort_the_import(self):
        from mickey.memory.cards import CardBook
        good = {"app": "x", "ctrl": "button|ok", "label": "Ok", "ctx": "c", "n": 3}
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        st = Store(Path(d) / "s.sqlite3")
        self.addCleanup(st.close)
        book = CardBook(st)
        try:
            n = book.import_({"mickey_cards": book.EXPORT_VERSION, "app": "x",
                              "cards": [dict(good, ctrl=5), dict(good, n=-5), dict(good, ctrl="x" * 600), good]})
        except TypeError:
            self.fail("a card with a non-text field aborted the whole import")
        self.assertEqual(n, 1)

    def test_program_demo_will_not_overwrite_a_file(self):
        from mickey import cli
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = Path(d) / "keep.png"
        f.write_bytes(b"mine")
        self.assertTrue(cli._exists(f))
        self.assertEqual(f.read_bytes(), b"mine")

    def test_a_null_json_file_says_so(self):
        from mickey import cli
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = Path(d) / "n.json"
        f.write_text("null")
        buf = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(buf):
            self.assertIsNone(cli._read_json(f))
        self.assertIn("nothing to read", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
