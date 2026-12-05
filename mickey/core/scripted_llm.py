"""A deterministic stand-in for an LLM, used by tests, benchmarks and `mickey demo` when no API key is configured.

It solves tasks on screens it can understand with simple rules: it matches the task's words against element names
and steps through known flows. Real usage goes through core/llm.py. This exists so that the multi-step agent path
(preview → steps → done) can be exercised without the network.
"""

from __future__ import annotations

import json
import re

from .llm import LLMClient


class ScriptedLLM(LLMClient):
    def __init__(self, rules: list[tuple[str, str, dict]] | None = None):
        super().__init__("scripted://", "scripted", "x")
        # (regex on the task, regex on the window title, action template using a name instead of an id)
        self.rules = rules or []
        self.calls = 0

    @property
    def available(self) -> bool:
        return True

    def chat_tools(self, *a, **kw):
        from .llm import ToolsUnsupported
        raise ToolsUnsupported("the scripted model answers in JSON only")

    def chat(self, messages, *, json_mode=False, max_tokens=800, temperature=0.0, model=None) -> str:
        self.calls += 1
        sys_msg = messages[0]["content"] if isinstance(messages[0]["content"], str) else ""
        user = messages[-1]["content"]
        if isinstance(user, list):
            user = " ".join(p.get("text", "") for p in user if isinstance(p, dict))
        if "break a user's computer task" in sys_msg:
            task = re.search(r"TASK: (.*)", user)
            t = task.group(1) if task else "task"
            risky = bool(re.search(r"delete|send|pay|submit", t, re.I))
            return json.dumps({"steps": [s.strip().capitalize() for s in re.split(r",| then | and ", t) if s.strip()],
                               "summary": t, "risky": risky})
        task = re.search(r"TASK: (.*)", user)
        t = task.group(1) if task else ""
        title = re.search(r'title="([^"]*)"', user)
        title_s = title.group(1) if title else ""
        rows = re.findall(r'^(e\d+) (\w+) "([^"]*)"', user, flags=re.M)
        for task_re, title_re, tmpl in self.rules:
            if re.search(task_re, t, re.I) and re.search(title_re, title_s, re.I):
                out = dict(tmpl)
                if_not = out.pop("if_not", None)
                if if_not and re.search(if_not, user, re.I):
                    continue
                name = out.pop("name", None)
                if name is not None:
                    hit = next((r for r in rows if re.fullmatch(name, r[2], re.I)), None)
                    if hit is None:
                        continue
                    out["target"] = hit[0]
                return json.dumps(out)
        return json.dumps({"type": "ask", "text": "I'm not sure what to do here."})
