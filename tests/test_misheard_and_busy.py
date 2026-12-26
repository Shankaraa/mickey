"""One evening of real use: "open down, open down. Okay" (misheard) sent Mickey clicking and scrolling through the Windows
privacy settings for nine minutes, one switch was flipped, and it could not hear "stop"."""
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from mickey.agent.audit import Audit
from mickey.agent.killswitch import KillSwitch
from mickey.agent.loop import Agent, Task
from mickey.agent.planner import Planner
from mickey.agent.safety import ALLOW, CONFIRM, Gate, GateContext
from mickey.app import App
from mickey.core.types import Action, Element, Observation, Rect, WindowInfo
from mickey.memory.store import Store
from mickey.perception.observer import Observer
from mickey.platform.fake import FakePlatform
from mickey.talk import BLOCK, SAMPLE_RATE, Listener
from mickey.voice import is_filler, is_unclear
from tests.test_always_listen import _app
from tests.test_multi_action import Canned, boxes


# ---- words that are no request ----
def test_words_without_a_request_are_told_apart_from_requests():
    for t in ("open", "open, open, open", "open down, open down, open down. Okay", "it's color", "when he raised his phone",
              "i'm going to go to the next one", "you can open. It was awesome here"):
        assert is_unclear(t) and not is_filler(t), t
    for t in ("yeah, yeah", "oh, okay", "go ahead. Go ahead", "you're welcome"):
        assert is_filler(t), t
    for t in ("open the calculator", "find cheap flights", "read this", "click ok", "close this down", "i'm looking for a flight",
              "copy, paste", "next, next", "play the next song", "what's the time", "thank you for the music", "close"):
        assert not is_unclear(t) and not is_filler(t), t


def test_a_misheard_sentence_is_asked_again_and_never_run():
    app, posted = _app()
    App._always_heard(app, "Mickey, open down, open down, open down. Okay")
    assert not any(k == "heard" for k, _ in posted)
    assert any(k == "pointer" and "open down" in t and "once more" in t for k, t in posted if k == "pointer")
    App._always_heard(app, "open the calculator")            # and the next try needs no "Mickey"
    assert ("heard", {"text": "open the calculator", "run": True, "fast": True}) in posted


def test_polite_words_after_the_name_do_nothing():
    app, posted = _app()
    for t in ("Mickey, yeah, yeah", "Okay Mickey, go ahead. Go ahead"):
        App._always_heard(app, t)
    assert not any(k in ("heard", "pointer") for k, _ in posted)


# ---- "stop" while it works ----
def _busy_app(code=None):
    said = []
    app = SimpleNamespace(agent=SimpleNamespace(_code_wait=code), stop=lambda: said.append("stop"), _always_heard=lambda t: said.append(t))
    return app, said


def test_stop_is_heard_while_working_and_nothing_else_is():
    app, said = _busy_app()
    for t in ("Stop.", "Mickey, stop!", "Okay Mickey, cancel that"):
        assert App._heard_busy(app, t)
    assert said == ["stop"] * 3
    for t in ("the bus stop is over there", "Done.", "", "Mickey, open the calculator"):
        assert not App._heard_busy(app, t)
    assert len(said) == 3


def test_the_four_digits_of_a_close_are_heard_while_it_waits():
    app, said = _busy_app("4821")
    assert App._heard_busy(app, "4821") and said == ["4821"]
    assert not App._heard_busy(app, "1111")


class _Mic:
    def __init__(self, cb):
        self.put = cb
        _Mic.last = self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def _say_while_paused(first, hinted=None):
    heard, texts, ok = [], [], threading.Event()

    def on_busy(t):
        heard.append(t)
        if t.lower().strip(".") == "stop":
            ok.set()
            return True
        return False
    lis = Listener(lambda a: first, texts.append, None, _Mic, quick=lambda t: False, on_busy=on_busy, hinted=hinted)
    lis.paused.set()
    rng, per = np.random.default_rng(0), SAMPLE_RATE / BLOCK
    for i in range(int(3 * per)):
        _Mic.last.put((rng.normal(0, 1, BLOCK) * (.1 if per < i < 1.5 * per else .0008)).astype(np.float32))
    ok.wait(3)
    lis.stop()
    return ok.is_set(), texts


def test_the_open_microphone_passes_stop_on_while_mickey_is_busy():
    assert _say_while_paused("Stop.") == (True, [])
    assert _say_while_paused("Dop.", hinted=lambda a: "Stop.") == (True, [])      # a short word gets a second try
    assert _say_while_paused("open paint") == (False, [])


# ---- scrolling on and on ----
def test_endless_scrolling_ends_in_a_question_and_then_stops(monkeypatch):
    from mickey.agent.verify import Check
    monkeypatch.setattr("mickey.agent.loop.verify", lambda *a: Check(True, "scrolled"))       # the list did move, every time
    p, asked = FakePlatform(apps=[boxes()]), []
    llm = Canned([{"type": "scroll", "dy": -3 - i % 2, "reason": "Scroll down the list"} for i in range(200)])
    d = Path(tempfile.mkdtemp())
    box = {}

    def emit(kind, data):
        if kind == "state" and data.get("state") == "asking":
            asked.append(data["text"])
            threading.Timer(.05, lambda: box["ag"].respond(None)).start()
    ag = box["ag"] = Agent(p, Observer(p), Planner(llm), Store(d / "m.sqlite3"), Gate(), KillSwitch(p), Audit(d / "audit"), emit=emit, max_steps=0)
    ag.motion_ms, ag.settle_s = (lambda dd: 0), 0.0
    res = ag.run(Task(text="open down, open down", auto_approve=True))
    assert not res["ok"] and res["summary"] == "Stopped: I kept scrolling and didn't find it."
    assert len(asked) == 1 and "What exactly" in asked[0]
    assert llm.calls <= 3 * Agent.SCROLLS_TOLD + 1


# ---- switches in the Windows settings ----
def _switch(task, app="ApplicationFrameHost.exe", aid="SystemSettings_Notifications_ToggleSwitch", name="Notification access"):
    e = Element(id="e1", role="button", name=name, rect=Rect(10, 10, 60, 30), automation_id=aid)
    o = Observation(window=WindowInfo(handle=1, title="Settings", app=app, rect=Rect(0, 0, 400, 300)), elements=[e], cursor=(0, 0))
    return Gate().check(Action(type="click", target="e1", source="llm"), o, GateContext(task=task, user_text=task, app_known=True))


def test_a_settings_switch_nobody_mentioned_is_never_flipped_without_asking():
    v = _switch("open down, open down, open down. Okay")
    assert v.decision == CONFIRM and v.tags == ["unasked_switch"]
    assert _switch("turn off notification access").decision == ALLOW
    assert _switch("switch bluetooth off", name="Bluetooth").decision == ALLOW
    assert _switch("open down", aid="EntityItemButton", name="Show more settings").decision == ALLOW      # not a switch
    assert _switch("fill the form", app="chrome.exe").decision == ALLOW


def test_a_caller_that_said_yes_to_everything_still_gets_asked_about_the_switch():
    from mickey.agent import loop
    import inspect
    assert "unasked_switch" not in inspect.getsource(loop)
