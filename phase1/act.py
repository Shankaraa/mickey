"""
Act Mode -- real click/drag execution, not just hovering. Deliberately cut
from v1 in the original design plan section 6 ("Act Mode and its whole safety layer...
None belongs in the six weeks that decide whether this exists"); pulled
forward at the user's explicit request, scoped narrowly to drawing in Paint
for now, with the preview/confirm gate the doc's own Act Mode design calls
for in section 4.1 ("Requires preview, confirm-before-destructive").

Given a free-text drawing task, asks DeepSeek to design a simple line
drawing as a list of strokes in NORMALIZED (0.0-1.0) canvas coordinates --
the model decides the shape/proportions, this code handles reliable pixel
mapping and execution. Deliberately not asking the model for exact pixel
coordinates on a screenshot: vision models are notoriously imprecise at
that, whereas relative proportions ("roof peak at the horizontal center,
about a third of the way down") are something a text model can reason about
reliably without even needing to see an image.
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).parent / ".env")

_MODEL = "deepseek-v4-flash"  # planning is text-only reasoning, no image needed
_BASE_URL = "https://api.deepseek.com"

_SYSTEM_PROMPT = """You design simple line drawings for a drawing app, made of straight-line \
strokes only. Given a task (e.g. "draw a house"), output a list of strokes, each a list of \
[x, y] points in NORMALIZED coordinates from 0.0 to 1.0 (0,0 = top-left of the canvas, 1,1 = \
bottom-right). Each stroke is drawn as a single continuous pen-down path -- list points in the \
order the pen should travel; a straight line between two listed points is drawn automatically, \
so add more points for angles (e.g. a triangle roof is one stroke: peak -> bottom-right -> \
bottom-left -> peak, back to the start to close the shape).

Keep it simple and recognizable. Use 4-10 strokes total. Stay within 0.1-0.9 on both axes so \
the drawing isn't cut off at the canvas edge.

Reply with ONLY a JSON object, no other text, in this exact shape:
{"description": "<one short sentence describing what you'll draw>", \
"strokes": [[[x,y], [x,y], ...], [[x,y], [x,y], ...], ...]}
"""


class ActError(Exception):
    pass


def _client():
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise ActError("DEEPSEEK_API_KEY is not set.")
    return OpenAI(api_key=api_key, base_url=_BASE_URL)


def plan_drawing(task):
    """Returns {"description": str, "strokes": [[[x,y],...], ...]} with
    normalized (0-1) coordinates, or raises ActError."""
    client = _client()
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]

    # deepseek-v4-flash reasons internally before answering (visible as
    # reasoning_tokens in usage) -- can still exhaust a generous max_tokens
    # and return empty content even at 4000. One retry absorbs that.
    last_error = None
    plan = None
    for attempt in range(2):
        try:
            response = client.chat.completions.create(
                model=_MODEL,
                max_tokens=4000,
                response_format={"type": "json_object"},
                messages=messages,
            )
        except Exception as e:
            last_error = ActError(f"DeepSeek API call failed: {e}")
            continue

        raw_text = (response.choices[0].message.content or "").strip()
        try:
            candidate = json.loads(raw_text)
        except json.JSONDecodeError:
            last_error = ActError(f"Model did not return valid JSON: {raw_text!r}")
            continue

        if "strokes" not in candidate or not isinstance(candidate["strokes"], list) or not candidate["strokes"]:
            last_error = ActError(f"Model response missing a valid 'strokes' list: {candidate!r}")
            continue

        plan = candidate
        break

    if plan is None:
        raise last_error

    return plan


def strokes_to_pixels(strokes, canvas_rect, margin=0.08):
    """
    Maps normalized (0-1) stroke coordinates onto real screen pixels within
    canvas_rect (left, top, right, bottom). `margin` shrinks the usable area
    slightly so a model that ignores the 0.1-0.9 guidance doesn't draw right
    on the canvas edge.
    """
    left, top, right, bottom = canvas_rect
    width = right - left
    height = bottom - top
    inset_x = width * margin
    inset_y = height * margin
    usable_left, usable_top = left + inset_x, top + inset_y
    usable_w, usable_h = width - 2 * inset_x, height - 2 * inset_y

    pixel_strokes = []
    for stroke in strokes:
        pixel_strokes.append([
            (round(usable_left + nx * usable_w), round(usable_top + ny * usable_h))
            for nx, ny in stroke
        ])
    return pixel_strokes
