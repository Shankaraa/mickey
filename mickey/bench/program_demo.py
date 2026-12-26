"""A *generic program* on a simulated two-window desktop: image viewer + drawing app.

This is not a Paint-specific agent, mode or adapter. The same interpreter (agent/program.py) runs any validated
sequence of capture, compute, pointer and keyboard operations. The fake drawing app below gives us a reproducible,
non-destructive way to exercise thousands of mouse points, two-window capture and verification without a real desktop.

The reference is a stylised *synthetic portrait silhouette*, not a Gandhi photograph. This harness checks the plumbing;
it does not prove that Mickey understands Gandhi's face, works in Windows Paint, or produces convincing watercolour.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from ..agent.audit import Audit
from ..agent.killswitch import KillSwitch
from ..agent.loop import Agent, Task
from ..agent.planner import Planner
from ..agent.safety import Gate
from ..memory.store import Store
from ..perception.observer import Observer
from ..platform.fake import FakeApp, FakePlatform, Screen, Widget


class TwoWindowDesktop(FakePlatform):
    """Two generic fake apps. The image viewer presents pixels; the drawing app records continuous mouse strokes."""

    def __init__(self, size=(320, 240)):
        self.size = size
        w, h = size
        drawing = FakeApp("draw.exe", {"main": Screen("main", "Drawing - Untitled", [
            Widget("canvas", "Canvas", (16, 44, 16 + w, 44 + h)),
            Widget("button", "Pencil", (18, 26, 72, 42)),
        ])}, "main", rect=(40, 40, 400, 340))
        viewer = FakeApp("viewer.exe", {"main": Screen("main", "Reference portrait - Image Viewer", [
            Widget("image", "Portrait", (16, 44, 16 + w, 44 + h)),
        ])}, "main", rect=(420, 40, 780, 340))
        super().__init__(apps=[drawing, viewer], screen_size=(840, 380))
        self.focus_app = drawing.app
        self.reference = portrait(size)
        self.canvas = Image.new("RGB", size, "white")
        self._last_draw = None
        self._stroke_count = 0
        self._pixel_count = 0
        self.events = []

    def _draw_app(self, img, app):
        super()._draw_app(img, app)
        widget = "Canvas" if app.app == "draw.exe" else "Portrait"
        r = self.widget_rect(widget, app.app)
        im = self.canvas if app.app == "draw.exe" else self.reference
        img.paste(im, (r.left, r.top))

    def _button(self, button, down):
        if button == "left" and down:
            self._last_draw = None
        was = button in self._buttons_down
        super()._button(button, down)
        if button == "left" and was and not down and self._last_draw is not None:
            self._stroke_count += 1
            self._last_draw = None

    def _move(self, x, y):
        super()._move(x, y)
        if "left" not in self._buttons_down or self.focus_app != "draw.exe":
            return
        r = self.widget_rect("Canvas", "draw.exe")
        if not r.contains(x, y):
            self._last_draw = None
            return
        pt = (x - r.left, y - r.top)
        if self._last_draw is not None:
            ImageDraw.Draw(self.canvas).line((self._last_draw, pt), fill=(23, 23, 28), width=1)
            self._pixel_count += 1
        self._last_draw = pt


def portrait(size=(320, 240)) -> Image.Image:
    """An original, simple silhouette that is generated in memory (no stock art, no external download)."""
    w, h = size
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    # shoulders, head, glasses, moustache and outline
    d.ellipse((w * .14, h * .71, w * .86, h * 1.24), outline="#19191c", width=3)
    d.ellipse((w * .31, h * .14, w * .69, h * .78), outline="#19191c", width=3)
    d.arc((w * .34, h * .13, w * .65, h * .43), 195, 345, fill="#19191c", width=3)
    for cx in (.41, .59):
        d.ellipse((w * (cx - .075), h * .42, w * (cx + .075), h * .54), outline="#19191c", width=3)
    d.line((w * .485, h * .48, w * .515, h * .48), fill="#19191c", width=2)
    d.line((w * .49, h * .52, w * .46, h * .61, w * .51, h * .62), fill="#19191c", width=2)
    d.arc((w * .43, h * .59, w * .59, h * .69), 5, 170, fill="#19191c", width=2)
    return im


def is_plan_request(msgs) -> bool:
    """The plan preview, as opposed to a request for the next action. Stand-in models answer by what was asked, not by
    call order: the first step can be worked out while the plan is on screen, so the two may arrive in either order."""
    first = msgs[0].get("content") if msgs else ""
    return isinstance(first, str) and first.startswith("You break a user's computer task")


class ProgramTeacher:
    """A deterministic stand-in for a planner: this script uses no app-specific code or pixel coordinates."""
    available = True

    def __init__(self):
        self.calls = 0          # next-action requests (the plan preview isn't counted)

    def chat_json(self, msgs, max_tokens=0):
        if is_plan_request(msgs):
            return {"steps": ["Look at the reference", "Trace it on the canvas", "Check the result"],
                    "summary": "Draw an outline using the visible canvas", "risky": False}
        self.calls += 1
        if self.calls == 1:
            return {"type": "program", "reason": "Trace the portrait on the canvas", "program": {
                "steps": [
                    {"op": "capture", "window": "Reference portrait", "on": "Portrait", "as": "photo"},
                    {"op": "edges", "image": "photo", "as": "outline", "detail": .55},
                    {"op": "say", "text": "Tracing the reference"},
                    {"op": "draw", "paths": "outline", "on": "Canvas", "point_delay": .001,
                     "margin": 0, "label": "Outlines"},
                    {"op": "compare", "a": "photo", "on": "Canvas", "as": "likeness", "metric": "edges"},
                ]}}
        return {"type": "done", "text": "Outline finished. Inspect it before calling this a likeness."}


WATERCOLOR_PROGRAM = {"steps": [
    {"op": "capture", "window": "Reference portrait", "on": "Portrait", "as": "photo"},
    # soften the colours: lighter and a little less saturated, laid down lightest first like washes
    {"op": "palette", "image": "photo", "k": 4, "lighten": 0.35, "saturate": 0.8, "as": "colors"},
    {"op": "quantize", "image": "photo", "palette": "colors", "smooth": 5, "as": "regions"},
    {"op": "say", "text": "Laying down the washes"},
    {"op": "for_each", "in": "colors", "as": "c", "limit": 4, "do": [
        # a real app would click its own colour control here, e.g. {"op": "click", "on": "Edit colors"} then pick {c.hex}
        {"op": "fill", "labels": "regions", "index": "{c.index}", "style": "scribble", "spacing": 6, "jitter": 0.4,
         "seed": 3, "as": "wash"},
        {"op": "draw", "paths": "wash", "on": "Canvas", "point_delay": 0.001, "margin": 0,
         "label": "Wash"},
    ]},
    {"op": "edges", "image": "photo", "detail": 0.35, "min_length": 12, "as": "lines"},
    {"op": "say", "text": "Adding light linework"},
    {"op": "draw", "paths": "lines", "on": "Canvas", "point_delay": 0.001, "margin": 0, "label": "Linework"},
    {"op": "compare", "a": "photo", "on": "Canvas", "as": "likeness", "metric": "edges"},
]}


class WatercolorTeacher(ProgramTeacher):
    """The same stand-in planner, answering with the washes-then-linework program."""

    def chat_json(self, msgs, max_tokens=0):
        if is_plan_request(msgs):
            return {"steps": ["Look at the reference", "Lay soft colour washes light to dark", "Add light linework"],
                    "summary": "Paint a soft wash version of the reference", "risky": False}
        self.calls += 1
        if self.calls == 1:
            return {"type": "program", "reason": "Wash then linework", "program": WATERCOLOR_PROGRAM}
        return {"type": "done", "text": "Painted. Compare it with the reference before calling it a likeness."}


def run(output: Path | None = None, style: str = "outline") -> dict:
    """Runs one approved generic program; saves the simulated canvas only when `output` is specified.
    style: "outline" (edges only) or "watercolor" (soft washes, then light linework)."""
    p = TwoWindowDesktop()
    folder = Path(tempfile.mkdtemp(prefix="mickey-program-"))
    store = Store(folder / "memory.sqlite3")
    events = []
    teacher = WatercolorTeacher() if style == "watercolor" else ProgramTeacher()
    observer = Observer(p)

    def on_event(kind, data):
        events.append((kind, data))
        if kind in ("plan", "confirm"):
            agent.respond(True, data.get("prompt"))

    agent = Agent(p, observer, Planner(teacher), store, Gate(), KillSwitch(p), Audit(folder / "audit"), emit=on_event)
    agent.motion_ms = lambda distance: 0
    t0 = time.perf_counter()
    result = agent.run(Task("Paint a soft watercolour version of the portrait from the image viewer in the drawing app"
                            if style == "watercolor" else
                            "Draw a line-art portrait from the image viewer in the drawing app"))
    ms = int((time.perf_counter() - t0) * 1000)
    scores = [d["how"] for k, d in events if k == "result"]
    if output is not None:
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        p.canvas.save(output)
    store.close()
    return {"ok": result["ok"], "steps": result.get("steps", 0), "strokes": p._stroke_count,
            "points": p._pixel_count, "ms": ms, "result": scores[-1] if scores else "",
            "nonwhite": int(np.any(np.asarray(p.canvas) != 255, axis=2).sum()),
            "output": str(output) if output is not None else "not saved"}
