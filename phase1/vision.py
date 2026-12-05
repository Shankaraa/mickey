"""
Tier 2 vision fallback -- only called when Tier 1 (intent.py's text-only UI
tree matching) comes up empty. Sends a screenshot of the target window plus
the question to DeepSeek's vision-capable model (confirmed working via a
direct test: deepseek-chat rejects images outright, deepseek-v4-flash-vision-exp
does not -- checked empirically against this account's actual model list,
not assumed).

Unlike Tier 1, this can answer real content/screen-awareness questions
("what does this say", "what's on my screen") directly, not just navigation
questions -- that's the whole point of pulling Tier 2 in now instead of
Phase 2 : Tier-0/1-only didn't feel intelligent enough
in live testing.
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).parent / ".env")

_VISION_MODEL = "deepseek-v4-flash-vision-exp"
_BASE_URL = "https://api.deepseek.com"

_SYSTEM_PROMPT = """You are looking at a screenshot of an application window and answering a \
user's question about it. You can see the actual screen content, not just labels -- so you can \
answer questions about text, layout, or anything visible, not only "how do I click X" questions.

You are also given a list of named UI elements from this window's accessibility tree (index, \
name, control type). If your answer involves clicking/navigating to a specific element that \
appears in this list, include its index so the cursor can move there. If your answer is just \
information (reading text, describing something visible) with no specific element to click, use \
index -1.

Reply with ONLY a JSON object, no other text, in this exact shape:
{"index": <int index from the element list, or -1 if this is an informational answer with no click target>, \
"narration": "<your answer to the user's question, one or two short sentences>"}
"""


class VisionError(Exception):
    pass


def _client():
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise VisionError("DEEPSEEK_API_KEY is not set.")
    return OpenAI(api_key=api_key, base_url=_BASE_URL)


def answer(question, image_b64, elements):
    """
    question: str
    image_b64: base64-encoded PNG (from platform_win.capture_screen())
    elements: list of dicts from platform_win.read_ui_tree() -- may be empty

    Returns (element_dict_or_None, narration_str).
    """
    element_list_text = "\n".join(
        f'{e["index"]}: name="{e["name"]}" type={e["control_type"]}'
        for e in elements
    ) or "(no named elements found)"

    client = _client()
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"Elements:\n{element_list_text}\n\nQuestion: {question}"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
            ],
        },
    ]

    # Root cause found later (act.py): DeepSeek's v4 models reason
    # internally before answering, and a small max_tokens can be entirely
    # consumed by that reasoning, leaving finish_reason=length and zero
    # content for the actual JSON. Sized generously here for the same
    # reason; the retry stays as a safety net for whatever's left over.
    last_error = None
    for attempt in range(2):
        try:
            response = client.chat.completions.create(
                model=_VISION_MODEL,
                max_tokens=1500,
                response_format={"type": "json_object"},
                messages=messages,
            )
        except Exception as e:
            last_error = VisionError(f"DeepSeek vision API call failed: {e}")
            continue

        raw_text = (response.choices[0].message.content or "").strip()
        try:
            parsed = json.loads(raw_text)
            break
        except json.JSONDecodeError as e:
            last_error = VisionError(f"Model did not return valid JSON: {raw_text!r}")
    else:
        raise last_error

    index = parsed.get("index", -1)
    narration = parsed.get("narration", "")

    if index is None or index < 0 or index >= len(elements):
        return None, narration or "I looked at the screen but couldn't find a clear answer."

    return elements[index], narration
