"""
Maps a typed question ("how do I make this text bold") to a target element
in the current foreground window's UI Automation tree, using DeepSeek
(OpenAI-compatible API).

Deliberately simple for Phase 1: one synchronous call, no streaming, no
multi-turn. The tree is already filtered/flattened by
platform_win.read_ui_tree() down to named, visible elements before it ever
reaches the model.
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

# Explicit path, not cwd-dependent -- works whether app.py/test_pipeline.py
# is launched from phase1/ or elsewhere. Real env vars still take precedence.
load_dotenv(Path(__file__).parent / ".env")

_MODEL = "deepseek-chat"
_BASE_URL = "https://api.deepseek.com"

_SYSTEM_PROMPT = """You are picking which on-screen UI element answers a user's question about \
how to DO something (navigate, click, find a control) in the application they're looking at. \
You will be given a flattened list of visible, named UI elements (index, name, control type, \
automation id) and the user's question.

You can only see UI element names/types/ids, not document content, not conversation, not \
anything outside this list. If the question isn't asking how to do or find something in this \
app's interface -- small talk ("hey"), vague/unclear input, or a question about content this \
list can't answer -- return index -1 and say so plainly. Do not guess or force-fit an unrelated \
element just to give an answer; an honest "I can't help with that from what I can see" is much \
better than a confident wrong click target.

Reply with ONLY a JSON object, no other text, in this exact shape:
{"index": <int index of the best-matching element, or -1 if none fits or the question isn't answerable this way>, \
"narration": "<one short sentence, spoken to the user -- either the instruction (e.g. 'Click the Bold button in the toolbar.') or, for index -1, a plain, honest reason (e.g. 'I can only help navigate this app's UI -- try asking how to do something, like \\"how do I save this\\".')>"}
"""


class IntentError(Exception):
    pass


def _client():
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise IntentError(
            "DEEPSEEK_API_KEY is not set. Set it in your environment before "
            "asking a question (e.g. `$env:DEEPSEEK_API_KEY = \"...\"` in PowerShell)."
        )
    return OpenAI(api_key=api_key, base_url=_BASE_URL)


def resolve_target(question, elements):
    """
    question: str, the user's typed question
    elements: list of dicts from platform_win.read_ui_tree()

    Returns (element_dict_or_None, narration_str).
    """
    if not elements:
        return None, "I can't see any labeled controls in the current window to point at."

    element_list_text = "\n".join(
        f'{e["index"]}: name="{e["name"]}" type={e["control_type"]} automation_id="{e["automation_id"]}"'
        for e in elements
    )

    client = _client()
    try:
        response = client.chat.completions.create(
            model=_MODEL,
            max_tokens=200,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": f"Elements:\n{element_list_text}\n\nQuestion: {question}"},
            ],
        )
    except Exception as e:
        raise IntentError(f"DeepSeek API call failed: {e}") from e

    raw_text = (response.choices[0].message.content or "").strip()
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise IntentError(f"Model did not return valid JSON: {raw_text!r}") from e

    index = parsed.get("index", -1)
    narration = parsed.get("narration", "")

    if index is None or index < 0 or index >= len(elements):
        return None, narration or "I'm not sure which control answers that in this window."

    return elements[index], narration
