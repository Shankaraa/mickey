"""Provider presets, native function calling with a safe fallback, and the unlimited step setting."""

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from mickey.core.config import Config
from mickey.core.llm import LLMClient, ToolsUnsupported, parse_tool_calls
from mickey.core.providers import PROVIDERS, apply_provider


class _Handler(BaseHTTPRequestHandler):
    mode = "tools"

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(200, {"data": [{"id": "model-a"}, {"id": "model-b"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if "tools" in req and _Handler.mode == "unsupported":
            self._send(400, {"error": {"message": "tools are not supported by this model"}})
        elif "tools" in req:
            call = {"id": "1", "type": "function", "function": {"name": "act", "arguments": json.dumps(
                {"type": "click", "target": "e1", "reason": "test"})}}
            self._send(200, {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}}]})
        else:
            self._send(200, {"choices": [{"message": {"content": json.dumps({"type": "click", "target": "e1"})}}]})


def _obs():
    from mickey.core.types import Element, Observation, Rect, WindowInfo
    win = WindowInfo(handle=1, title="t", app="a.exe", rect=Rect(0, 0, 100, 100), pid=1, wclass="c")
    return Observation(window=win, elements=[Element(id="e1", role="button", name="OK", rect=Rect(0, 0, 10, 10))],
                       cursor=(0, 0))


class TestModelsAndTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        _Handler.mode = "tools"

    def test_presets_cover_local_servers_and_fill_the_config(self):
        for n in ("vllm", "ollama", "llamacpp", "lmstudio", "deepseek", "openai", "openrouter"):
            self.assertIn(n, PROVIDERS)
        c = Config()
        apply_provider(c, "vllm", model="Qwen/Qwen3-8B-Instruct")
        self.assertEqual((c.llm.base_url, c.llm.model, c.llm.api_key_env),
                         ("http://127.0.0.1:8000/v1", "Qwen/Qwen3-8B-Instruct", ""))
        with self.assertRaises(KeyError):
            apply_provider(c, "nope")

    def test_local_servers_need_no_key(self):
        self.assertTrue(LLMClient("http://127.0.0.1:8000/v1", "m", "").available)

    def test_a_provider_neutral_key_works_for_any_server(self):
        with mock.patch.dict(os.environ, {"MICKEY_LLM_API_KEY": "sk-any", "DEEPSEEK_API_KEY": "sk-ds"}, clear=True):
            self.assertEqual(Config().api_key(), "sk-any")       # the generic name wins over the provider one
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-ds"}, clear=True):
            self.assertEqual(Config().api_key(), "sk-ds")        # the provider-specific name still works
            self.assertEqual(Config().api_key("OPENAI_API_KEY"), "")   # explicit lookups stay exact

    def test_list_models(self):
        self.assertEqual(LLMClient(self.url, "model-a", "").list_models(), ["model-a", "model-b"])

    def test_parse_tool_calls_skips_broken_arguments(self):
        body = {"choices": [{"message": {"tool_calls": [
            {"function": {"name": "act", "arguments": "{not json"}},
            {"function": {"name": "act", "arguments": "{\"type\": \"wait\"}"}}]}}]}
        self.assertEqual(parse_tool_calls(body), [{"name": "act", "arguments": {"type": "wait"}}])

    def test_planner_uses_a_native_call(self):
        from mickey.agent.planner import Planner
        a = Planner(LLMClient(self.url, "m", "", 5, 0)).next_action("click ok", _obs(), [])
        self.assertEqual((a.type, a.target, a.reason), ("click", "e1", "test"))     # "test" only comes from the tool call

    def test_planner_falls_back_to_json_when_tools_are_unsupported(self):
        from mickey.agent.planner import Planner
        _Handler.mode = "unsupported"
        p = Planner(LLMClient(self.url, "m", "", 5, 0))
        a = p.next_action("click ok", _obs(), [])
        self.assertEqual((a.type, a.target, a.reason), ("click", "e1", ""))
        self.assertEqual(len(p._no_tools), 1)                         # and it won't try tools again on this client

    def test_tool_calling_can_be_turned_off(self):
        from mickey.agent.planner import Planner
        off = Planner(LLMClient(self.url, "m", "", 5, 0), tool_calling="off")
        self.assertIsNone(off._act_by_tool(off.llm, []))

    def test_tools_unsupported_is_raised(self):
        _Handler.mode = "unsupported"
        with self.assertRaises(ToolsUnsupported):
            LLMClient(self.url, "m", "", 5, 0).chat_tools([{"role": "user", "content": "x"}], [{"type": "function"}])

    def test_no_step_cap_by_default(self):
        self.assertEqual(Config().safety.max_steps_per_task, 0)
        import inspect
        from mickey.agent import loop
        self.assertIn("itertools.count()", inspect.getsource(loop.Agent))


if __name__ == "__main__":
    unittest.main()
