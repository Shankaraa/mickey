"""Always-listening (the bar's lock) acts only on sentences that start with "Hey Mickey"."""
from types import SimpleNamespace

import time

import numpy as np

from mickey.app import App


def _app(require=True, session=True):
    posted = []
    app = SimpleNamespace(
        busy=lambda: False,
        agent=SimpleNamespace(_code_wait=None, respond=lambda a: posted.append(("answer", a))),
        cfg=SimpleNamespace(voice=SimpleNamespace(require_wake_word=require)),
        observer=SimpleNamespace(snapshot_context=lambda: {}),
        ui=SimpleNamespace(post=lambda kind, d=None: posted.append((kind, d))),
        _context={},
        _say_at_pointer=lambda text, state="listening", ms=0: posted.append(("pointer", text)),
    )
    app._bare_ok = lambda t: App._bare_ok(app, t)
    app._dictation = lambda t: App._dictation(app, t)
    app._awake = lambda: App._awake(app)
    app.AWAKE_S = App.AWAKE_S
    app._set_awake = lambda on: App._set_awake(app, on)
    app._session_until = time.monotonic() + (300 if session else 0)        # the five minutes after you called it
    app._session_t = None
    return app, posted


def _hear(app, text):
    App._always_heard(app, text)


def test_a_sentence_without_the_wake_word_is_ignored():
    app, posted = _app()
    _hear(app, "can you pass the salt")
    assert posted == []


def test_hey_mickey_runs_what_follows():
    app, posted = _app()
    _hear(app, "Hey Mickey, open the calculator")
    assert ("heard", {"text": "open the calculator", "run": True, "fast": True}) in posted
    assert ("pointer", "On it.") in posted                  # the pointer answers in the first person


def test_the_wake_word_alone_just_asks_what_to_do():
    app, posted = _app()
    _hear(app, "Hey Mickey")
    assert posted and posted[0][0] == "pointer" and "listening" in posted[0][1] and not any(k == "heard" for k, _ in posted)


def test_while_busy_nothing_is_taken():
    app, posted = _app()
    app.busy = lambda: True
    _hear(app, "Hey Mickey, open the calculator")
    assert posted == []


def test_just_mickey_is_enough_to_wake_it():
    app, posted = _app()
    _hear(app, "Mickey, open the calculator")
    assert ("heard", {"text": "open the calculator", "run": True, "fast": True}) in posted
    assert ("pointer", "On it.") in posted                  # the pointer answers in the first person


# ---- the bar's lock: the microphone stays open and the mouse is held until Esc ----
import threading


class _Talk:
    def __init__(self, ok=True):
        self.ok, self.always, self.stopped = ok, False, False

    def always_start(self, cb, quick=None, on_busy=None):
        self.always = self.ok
        return self.ok

    def always_stop(self):
        self.always, self.stopped = False, True


def _lock_app(talk, lockable=True):
    posted, calls = [], []
    app = SimpleNamespace(talk=talk, _always_declined=False, _mouse_locked=False,
                          ui=SimpleNamespace(post=lambda kind, d=None: posted.append((kind, d))),
                          _always_heard=lambda t: None, _quick_ok=lambda t: False, _heard_busy=lambda t: False)
    app._mouse_lock = lambda on: (calls.append(on), lockable if on else True)[1]
    app._always_answer = lambda on, mode=None: App._always_answer(app, on, mode)
    return app, posted, calls


def test_the_full_lock_holds_the_mouse_and_listens():
    app, posted, calls = _lock_app(_Talk())
    App._always_answer(app, True, "full")
    assert calls == [True] and posted[-1] == ("always", {"on": True, "mode": "full"})


def test_the_mic_dragged_up_listens_without_holding_the_mouse():
    app, posted, calls = _lock_app(_Talk())
    App._always_answer(app, True, "listen")
    assert calls == [] and posted[-1] == ("always", {"on": True, "mode": "listen"})


def test_no_lock_when_nothing_could_hear_esc():
    talk = _Talk()
    app, posted, calls = _lock_app(talk, lockable=False)
    App._always_answer(app, True, "full")
    assert talk.stopped and posted[-1] == ("always", {"on": False, "mode": "off"})
    assert any(k == "toast" for k, _ in posted)


def test_without_voice_the_lock_springs_back_and_never_holds_the_mouse():
    app, posted, calls = _lock_app(None)
    App._lock_pressed(app, "full")
    assert posted[0] == ("always", {"on": False, "mode": "off"}) and calls == []


def test_esc_from_the_real_keyboard_unlocks_everything():
    app, posted, calls = _lock_app(_Talk())
    done = threading.Event()
    app._always_answer = lambda on, mode=None: done.set() if not on else None
    App._lock_key(app, {"kind": "move"})
    App._lock_key(app, {"kind": "key", "key": "a"})
    assert not done.wait(0.2)
    App._lock_key(app, {"kind": "key", "key": "esc"})
    assert done.wait(2)


def test_turning_it_off_releases_the_mouse_and_the_microphone():
    talk = _Talk()
    talk.always = True
    app, posted, calls = _lock_app(talk)
    App._always_answer(app, False)
    assert calls == [False] and talk.stopped and posted[-1] == ("always", {"on": False, "mode": "off"})


def test_the_pointer_says_yes_the_moment_the_name_is_heard_not_when_the_sentence_ends():
    app, posted = _app()
    app._woke = False
    App._GREETINGS = ("Yes?", "Hi, I'm here.")
    app._GREETINGS = App._GREETINGS
    App._words_so_far(app, "Mickey", True)
    assert [p for p in posted if p[0] != "awake"] == [("pointer", "Yes?")]
    assert ("awake", {"on": True, "ms": 8000}) in posted     # and the bar glows
    App._words_so_far(app, "Mickey, open the cal", True)
    # what YOU say is written in the bar; the pointer only says "Yes?" (once), because only Mickey talks there
    assert posted[-1] == ("words", {"text": "open the cal"}) and posted.count(("pointer", "Yes?")) == 1
    assert not any(k == "pointer" and "open the cal" in str(v) for k, v in posted)


def test_room_chatter_never_wakes_the_pointer():
    app, posted = _app()
    app._woke = False
    App._words_so_far(app, "can you pass the salt", True)
    assert posted == []


def test_a_mis_spelt_name_still_wakes_it():
    from mickey.voice import _wake_heard
    assert all(_wake_heard(t) for t in ("Mikey open it", "Hey Miki, open it", "Micky.", "Nicky, open the calculator"))
    assert not any(_wake_heard(t) for t in ("Mike open it", "nice work", "mind the gap", "pass the salt"))


# ---- the engine must not strip the name before the wake check sees it (the bug that made "Mickey" never wake it) ----
class _Seg:
    def __init__(self, text):
        self.text, self.no_speech_prob, self.avg_logprob, self.compression_ratio = text, 0.0, -0.2, 1.0


class _Model:
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio, **kw):
        return [_Seg(self.text)], None


def _talk_with(text):
    import numpy as np
    from mickey.languages import MultilingualTranscriber
    from mickey.talk import Talk
    tr = MultilingualTranscriber("en", model_factory=lambda name: _Model(text))
    return Talk(on_state=lambda *a: None, on_level=lambda *a: None, on_text=lambda t: None,
                transcriber_factory=lambda: tr), np.ones(16000, dtype="float32") * 0.3


def test_always_listen_text_keeps_the_wake_word_so_it_can_wake():
    from mickey.voice import _wake_heard
    talk, audio = _talk_with("Mickey, open the calculator")
    heard = talk._stt_raw(audio)
    assert "Mickey" in heard and _wake_heard(heard)
    assert "Mickey" not in talk._stt(audio)                 # the single tap path still hands over a clean request


def test_a_sentence_the_model_repeats_is_not_speech():
    talk, audio = _talk_with("Click the Save button. Click the Save button. Click the Save button. Click the Save button.")
    assert talk._stt_raw(audio) == ""


def test_quiet_speech_is_brought_up_before_the_model_hears_it():
    import numpy as np
    from mickey.talk import lift_quiet
    a = np.ones(1600, dtype="float32") * 0.02
    assert abs(float(lift_quiet(a).max()) - 0.6) < 0.02 or float(lift_quiet(a).max()) > 0.5
    assert float(lift_quiet(np.zeros(10, dtype="float32")).max()) == 0.0


def test_wake_word_said_twice_is_only_a_wake_word():
    from mickey.voice import clean_command
    assert clean_command("Okay, Mickey. Mickey.", None) == ""
    assert clean_command("Mickey, Mickey, open paint", None) == "open paint"


def test_after_its_name_alone_the_next_sentence_is_for_mickey():
    app, posted = _app()
    _hear(app, "Mickey.")
    assert posted[-1] == ("awake", {"on": True, "ms": 8000})
    _hear(app, "Thank you.")                                # what the model writes for a noise: still waiting
    assert app._awake()
    _hear(app, "open the calculator")
    assert ("heard", {"text": "open the calculator", "run": True, "fast": True}) in posted and posted[-1][0] == "heard"
    assert not app._awake() and ("awake", {"on": False, "ms": 8000}) in posted
    _hear(app, "can you pass the salt")                     # one request, then it needs its name again
    assert posted[-1][1]["text"] == "open the calculator"


def test_the_glow_runs_out():
    app, posted = _app()
    _hear(app, "Mickey")
    app._awake_until = 1.0
    _hear(app, "can you pass the salt")
    assert not any(k == "heard" for k, _ in posted)


def test_several_short_commands_in_one_breath():
    for said in ("Up, up, down, down.", "Scroll up, scroll down.", "Okay, no. Scroll down."):
        app, posted = _app()
        _hear(app, said)
        assert posted == [("heard", {"text": said, "run": True, "fast": True})], said
    for said in ("back up", "okay so up", "the sales went up and down", "app, done", "no okay", "history", "go home", "bookmarks"):
        app, posted = _app()
        _hear(app, said)
        assert posted == [], said


def test_a_command_said_while_the_last_one_finishes_is_not_lost():
    app, posted = _app()
    left = [3]
    app.busy = lambda: (left.__setitem__(0, left[0] - 1), left[0] > 0)[1]
    _hear(app, "down")
    assert posted and posted[-1][0] == "heard"


def _listen(words, quick):
    """Plays (text, loud seconds, quiet seconds) into a Listener whose "model" knows what was said from how loud it is."""
    import time as _t

    from mickey import talk
    got, put = [], []
    names = [w for w, _, _ in words]

    class Src:
        def __enter__(self): return self
        def __exit__(self, *a): pass

    def stt(audio):
        _t.sleep(0.05)
        a = np.abs(np.asarray(audio)).reshape(-1)
        return ", ".join(n for i, n in enumerate(names) if ((a > 0.1 * (i + 1) - 0.02) & (a < 0.1 * (i + 1) + 0.02)).sum() > 1000)
    lis = talk.Listener(stt, got.append, None, lambda cb: (put.append(cb), Src())[1], quick=quick)
    b = lambda v, s: [np.full(480, v, dtype="float32")] * int(s * 1000 / 30)  # noqa: E731
    for blk in b(0.0001, 1.0) + [x for i, (_, loud, quiet) in enumerate(words) for x in b(0.1 * (i + 1), loud) + b(0.0001, quiet)] + b(0.0001, 1.2):
        put[0](blk)
    end = _t.monotonic() + 5
    while _t.monotonic() < end and (lis._q.qsize() or len(got) < 1):
        _t.sleep(0.02)
    _t.sleep(0.2)
    lis.stop()
    return got


def test_a_short_pause_is_enough_after_a_command_and_nothing_said_meanwhile_is_dropped():
    said = [("up", 0.4, 0.45), ("up", 0.4, 0.45), ("down", 0.4, 0.45)]
    assert _listen(said, lambda t: True) == ["up", "up", "down"]


def test_saying_a_command_three_times_is_not_a_stuck_model():
    from mickey.languages import _collapse_repeats
    assert _collapse_repeats("Down. Down. Down.") == "Down. Down. Down."
    assert _collapse_repeats("Mickey, scroll down. " * 4) == "" and _collapse_repeats("Click the Save button. " * 3) == ""


def test_only_looking_around_gets_a_second_try():
    from mickey.talk import Talk
    said = {"text": "Top."}
    tr = SimpleNamespace(transcribe=lambda audio, hint=None: said["text"])
    talk = SimpleNamespace(_transcriber=lambda: tr)
    a = np.ones(1600, dtype="float32") * 0.1
    assert Talk._stt_command(talk, a) == "Top."
    for t in ("Cut.", "Go back.", "Close tab.", "Mickey, close tab.", "Lunch."):
        said["text"] = t
        assert Talk._stt_command(talk, a) == "", t


def test_a_pause_inside_a_sentence_does_not_cut_it():
    assert _listen([("open the", 0.4, 0.45), ("calculator", 0.4, 0.45)], lambda t: False) == ["open the, calculator"]


def test_a_short_command_needs_no_wake_word_but_a_chat_sentence_still_does():
    app, posted = _app()
    _hear(app, "down")
    assert ("heard", {"text": "down", "run": True, "fast": True}) in posted
    app, posted = _app()
    _hear(app, "yes")                                       # too easy to say in conversation: not a bare command
    _hear(app, "go down and pay the bill")
    assert posted == []


def test_the_code_said_aloud_answers_a_waiting_delete_even_while_busy():
    app, posted = _app()
    app.busy = lambda: True
    app.agent._code_wait = "4821"
    _hear(app, "four eight two one")
    _hear(app, "seven seven seven seven")
    assert posted == [("answer", "4821")]


def load_tests(loader, tests, pattern):                     # plain functions: without this `python -m unittest` (and CI) skips them
    import unittest
    tests.addTests(unittest.FunctionTestCase(f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f))
    return tests


# ---- the five minutes: call it once, then no name is needed until it has been quiet for that long ----
def _ran(posted):
    return [d["text"] for k, d in posted if k == "heard"]


def test_asleep_nothing_runs_without_the_name():
    app, posted = _app(session=False)
    for t in ("Scroll down.", "open the calculator", "find cheap flights to Delhi", "yes", "go to sleep"):
        _hear(app, t)
    assert posted == []
    assert App._quick_ok(app, "Scroll down.") is False


def test_called_once_the_next_commands_need_no_name():
    app, posted = _app(session=False)
    _hear(app, "Mickey, scroll down")
    assert ("session", {"on": True}) in posted
    app._awake_until = 0.0
    for t in ("Scroll up.", "open the calculator"):
        _hear(app, t)
    assert _ran(posted) == ["scroll down", "Scroll up.", "open the calculator"]
    assert [p for p in posted if p[0] == "session"] == [("session", {"on": True})]       # told once, not at every command
    app._session_until = time.monotonic() - 1                 # five quiet minutes later
    _hear(app, "Scroll up.")
    assert len(_ran(posted)) == 3


def test_every_command_starts_the_five_minutes_again_and_chatter_does_not():
    app, _ = _app()
    app._session_until = time.monotonic() + 10
    _hear(app, "We have to go back to the city.")
    assert app._session_until < time.monotonic() + 11
    _hear(app, "Scroll down.")
    assert app._session_until > time.monotonic() + 290


def test_a_job_for_the_ai_said_without_the_name_waits_for_a_yes():
    app, posted = _app()
    _hear(app, "find cheap flights to Delhi")
    assert _ran(posted) == [] and "Say yes" in posted[-1][1]
    assert App._quick_ok(app, "Yes.") is True
    _hear(app, "Yes.")
    assert _ran(posted) == ["find cheap flights to Delhi"]
    _hear(app, "Yes.")                                        # a yes with nothing waiting is just a word
    assert len(_ran(posted)) == 1
    _hear(app, "write a letter to my landlord")
    _hear(app, "I was talking to you, Priya")                 # something else was said: forgotten
    _hear(app, "yes")
    assert len(_ran(posted)) == 1


def test_what_the_room_said_that_evening_does_nothing_during_the_five_minutes():
    app, posted = _app()
    for t in ("Go ahead.", "Okay, open.", "Alright, let's go.", "We have to go back to the city.", "I just want to go to the bottom of the top of the left.",
              "Oh, we have a room in the floor. We should open up again.", "You can go and hand it.", "Right, right, right.", "Thank you.",
              "I'm going to go open Settings.", "Scroll later, that's good.", "What's up?", "Good. Okay. Okay. Good."):
        _hear(app, t)
    assert posted == []


def test_go_to_sleep_ends_it_at_once():
    app, posted = _app()
    _hear(app, "Mickey, go to sleep")
    assert ("session", {"on": False}) in posted and not App._in_session(app)
    _hear(app, "Scroll down.")
    assert _ran(posted) == []


def test_zero_minutes_means_the_name_every_time():
    app, posted = _app(session=False)
    app.cfg.voice.awake_minutes = 0
    _hear(app, "Mickey, scroll down")
    app._awake_until = 0.0
    _hear(app, "Scroll up.")
    assert _ran(posted) == ["scroll down"]


def test_the_five_minutes_end_by_themselves():
    app, posted = _app(session=False)
    app.cfg.voice.awake_minutes = .3 / 60
    _hear(app, "Mickey, scroll down")
    time.sleep(.8)
    assert posted[-1] == ("session", {"on": False})


def test_pulling_the_mic_up_starts_them():
    app, posted, _ = _lock_app(_Talk())
    app.cfg = SimpleNamespace(voice=SimpleNamespace(awake_minutes=5))
    App._always_answer(app, True, "listen")
    assert App._in_session(app) and ("session", {"on": True}) in posted
    App._end_session(app)


def test_the_hint_given_to_the_speech_engine_holds_no_command():
    """It writes its hint down when it hears only a murmur: "Okay Mickey, open Settings." ran 17 times in one evening."""
    from mickey.agent import instant, launch
    from mickey.voice import VOCAB_HINT, clean_command
    rest = clean_command(VOCAB_HINT)
    assert not rest and instant.parse(VOCAB_HINT) is None and launch.split_open(rest) is None


def test_app_names_written_in_two_words_or_nearly_right():
    app, posted = _app()
    for t in ("Mickey, open note pad.", "Open note pad.", "Open Cram."):
        _hear(app, t)
    assert [t.lower().strip(".") for t in _ran(posted)] == ["open notepad", "open notepad", "open chrome"]
    from mickey.voice import _heard_as
    assert _heard_as("open down loads") == "open downloads"       # that folder opens by name on Windows only
