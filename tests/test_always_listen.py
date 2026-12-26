"""Always-listening (the bar's lock) acts only on sentences that start with "Hey Mickey"."""
from types import SimpleNamespace

from mickey.app import App


def _app(require=True):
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
    app._dictation = lambda t: False          # here dictation never claims a sentence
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
    assert ("heard", {"text": "open the calculator", "run": True}) in posted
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
    assert ("heard", {"text": "open the calculator", "run": True}) in posted
    assert ("pointer", "On it.") in posted                  # the pointer answers in the first person


# ---- the bar's lock: the microphone stays open and the mouse is held until Esc ----
import threading


class _Talk:
    def __init__(self, ok=True):
        self.ok, self.always, self.stopped = ok, False, False

    def always_start(self, cb):
        self.always = self.ok
        return self.ok

    def always_stop(self):
        self.always, self.stopped = False, True


def _lock_app(talk, lockable=True):
    posted, calls = [], []
    app = SimpleNamespace(talk=talk, _always_declined=False, _mouse_locked=False,
                          ui=SimpleNamespace(post=lambda kind, d=None: posted.append((kind, d))),
                          _always_heard=lambda t: None)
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
    assert posted == [("pointer", "Yes?")]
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


def test_a_short_command_needs_no_wake_word_but_a_chat_sentence_still_does():
    app, posted = _app()
    _hear(app, "down")
    assert ("heard", {"text": "down", "run": True}) in posted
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
