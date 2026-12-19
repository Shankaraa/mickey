"""The model client keeps one connection open between calls, and still behaves the same when it can't."""

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mickey.core.llm import LLMClient, LLMError


class _Keepalive(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    connections = 0
    fail_next = 0          # answer this many requests with HTTP 500 before working
    drop_after = False     # close the socket after the next reply (an idle timeout on the server side)

    def setup(self):
        super().setup()
        _Keepalive.connections += 1

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        if _Keepalive.drop_after:
            self.send_header("Connection", "close")
            self.close_connection = True
            _Keepalive.drop_after = False
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if _Keepalive.fail_next > 0:
            _Keepalive.fail_next -= 1
            self._send(500, {"error": "boom"})
            return
        self._send(200, {"choices": [{"message": {"content": "hi"}}]})


class TestConnectionReuse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _Keepalive)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        _Keepalive.connections = 0
        _Keepalive.fail_next = 0
        _Keepalive.drop_after = False
        self.c = LLMClient(self.url, "m", "", 5, 0)
        self.c.reuse_connection = True
        self.addCleanup(self.c.close)

    def test_many_calls_share_one_connection(self):
        for _ in range(5):
            self.assertEqual(self.c.chat([{"role": "user", "content": "x"}]), "hi")
        self.assertEqual(_Keepalive.connections, 1)

    def test_switch_off_opens_a_connection_each_time(self):
        self.c.reuse_connection = False
        for _ in range(3):
            self.c.chat([{"role": "user", "content": "x"}])
        self.assertEqual(_Keepalive.connections, 3)

    def test_server_closing_the_connection_is_recovered_from_silently(self):
        self.c.chat([{"role": "user", "content": "x"}])
        _Keepalive.drop_after = True
        self.c.chat([{"role": "user", "content": "x"}])       # reply arrives, then the server hangs up
        self.assertEqual(self.c.chat([{"role": "user", "content": "x"}]), "hi")   # a new one is opened
        self.assertEqual(_Keepalive.connections, 2)

    def test_error_reply_still_raises_and_the_connection_survives(self):
        _Keepalive.fail_next = 1
        with self.assertRaises(LLMError) as cm:
            self.c.chat([{"role": "user", "content": "x"}])
        self.assertIn("HTTP 500", str(cm.exception))
        self.assertEqual(self.c.chat([{"role": "user", "content": "x"}]), "hi")

    def test_retry_after_a_server_error_uses_the_same_connection(self):
        _Keepalive.fail_next = 1
        c = LLMClient(self.url, "m", "", 5, 1)
        self.addCleanup(c.close)
        self.assertEqual(c.chat([{"role": "user", "content": "x"}]), "hi")
        self.assertEqual(_Keepalive.connections, 1)

    def test_warm_opens_the_connection_before_the_first_call(self):
        self.c.warm()
        for _ in range(100):
            if _Keepalive.connections:
                break
            time.sleep(0.02)
        self.assertEqual(_Keepalive.connections, 1)
        # warm() runs on its own thread, so this thread opens its own the first time: a call must still work
        self.assertEqual(self.c.chat([{"role": "user", "content": "x"}]), "hi")

    def test_unreachable_server_is_a_clean_error(self):
        c = LLMClient("http://127.0.0.1:1/v1", "m", "", 1, 0)
        with self.assertRaises(LLMError):
            c.chat([{"role": "user", "content": "x"}])


if __name__ == "__main__":
    unittest.main()
