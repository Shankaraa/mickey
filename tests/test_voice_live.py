"""Spoken tasks that queue behind a running one, corrections, the learned wake word, and the app chain. Fake microphone and
fake speech-to-text; the wake template is tried on synthetic tones, not people."""
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("MICKEY_PLATFORM", "fake")

from mickey.voice import VoiceSession, classify_while_working, queued_text
from mickey.voice_live import Companion, TaskQueue, WakeProfile, WakeTemplate, train_wake
from tests.test_fix_app import _AppCase


class TestClassify(unittest.TestCase):
    def test_a_new_request_while_working_goes_to_the_queue(self):
        for t in ("add this window in this wall itself", "open the calculator", "export the invoice as pdf",
                  "queue up print the report", "after that save it", "also zoom in"):
            self.assertEqual(classify_while_working(t), "queue", t)

    def test_corrections_steer_the_current_task(self):
        for t in ("use the blue one", "actually make it bigger", "no not that one", "instead click the other button",
                  "don't use red", "skip the header", "too small", "a bit more to the left"):
            self.assertEqual(classify_while_working(t), "interject", t)

    def test_controls(self):
        self.assertEqual(classify_while_working("what's next"), "queue_list")
        self.assertEqual(classify_while_working("clear the queue"), "queue_clear")
        self.assertEqual(classify_while_working("skip this"), "skip")
        self.assertEqual(classify_while_working("what are you doing"), "status")
        self.assertEqual(classify_while_working("continue"), "resume")

    def test_queue_words_are_dropped_from_the_task(self):
        self.assertEqual(queued_text("after that, save it"), "save it")
        self.assertEqual(queued_text("queue up print the report"), "print the report")
        self.assertEqual(queued_text("open notepad"), "open notepad")


class TestQueue(unittest.TestCase):
    def test_first_in_first_out_and_bounded(self):
        q = TaskQueue(limit=3)
        self.assertEqual([q.add("a"), q.add("b"), q.add("c"), q.add("d")], [1, 2, 3, 0])
        self.assertEqual(q.pop().text, "a")
        self.assertEqual(len(q), 2)
        self.assertEqual(q.clear(), 2)
        self.assertIsNone(q.pop())

    def test_blank_and_long_text(self):
        q = TaskQueue()
        self.assertEqual(q.add("   "), 0)
        q.add("x" * 1000)
        self.assertEqual(len(q.pop().text), 300)


class TestWakeProfile(unittest.TestCase):
    def test_learns_spellings_that_sound_like_the_name_only(self):
        p = WakeProfile()
        new = p.learn(["Mickay, open notepad", "Mikee scroll down", "Monday, open it"])
        self.assertIn("mickay", new)
        self.assertNotIn("monday", p.aliases)
        self.assertTrue(p.matches("Hey Mickay, open it"))
        self.assertFalse(p.matches("Monday, open it"))
        self.assertEqual(p.strip("Hey Mickay, open it"), "open it")

    def test_round_trip_and_damaged_file(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = Path(d) / "wake.json"
        p = WakeProfile(["mickay"])
        p.save(f)
        self.assertTrue(WakeProfile.load(f).matches("Mickay open it"))
        f.write_text("{not json")
        self.assertTrue(WakeProfile.load(f).matches("Mickey open it"))      # a damaged profile falls back to the default
        self.assertTrue(WakeProfile.load(Path(d) / "none.json").matches("Mikey open it"))

    def test_a_trained_alias_wakes_the_session(self):
        class Script:
            def __init__(self, *l):
                self.l = list(l)

            def transcribe(self, a, sample_rate=16000):
                return self.l.pop(0)
        ran = []
        s = VoiceSession(Script("Mickay, open the report", "Nobody, open the report"), lambda t: ran.append(t), lambda: None,
                         record=lambda sec: [0.1] * 10, wake=WakeProfile(["mickay"]))
        s.step()
        s._worker.join(2)
        s.step()
        self.assertEqual(ran, ["open the report"])
        self.assertEqual(s.stats["no_wake"], 1)

    def test_training_learns_from_three_sentences_and_rejects_wrong_ones(self):
        said = iter(["Mickay, open Notepad", "What time is it", "Hey Mikee, scroll down", "Mickey, what are you doing?"])

        class STT:
            def transcribe(self, a, sample_rate=16000):
                return next(said)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.environ["MICKEY_HOME"] = d
        self.addCleanup(os.environ.pop, "MICKEY_HOME", None)
        msgs = []
        prof = train_wake(STT(), lambda: [0.1] * 800, say=msgs.append, n=3)
        self.assertIn("mickay", prof.aliases)
        self.assertTrue(any("doesn't sound like the name" in m for m in msgs))
        self.assertTrue((Path(d) / "wake.json").exists())


class TestTemplate(unittest.TestCase):
    @staticmethod
    def word(f0, secs=0.5, rate=16000, noise=0.0):
        import numpy as np
        t = np.arange(int(secs * rate)) / rate
        sig = 0.3 * np.sin(2 * np.pi * f0 * t) * np.hanning(t.size) + 0.15 * np.sin(2 * np.pi * 2.3 * f0 * t) * np.hanning(t.size)
        sig = np.concatenate([np.zeros(3200), sig, np.zeros(3200)]).astype("float32")
        return sig + (np.random.default_rng(0).normal(0, noise, sig.size).astype("float32") if noise else 0)

    def test_the_same_sound_matches_and_a_different_one_does_not(self):
        tpl = WakeTemplate.fit([self.word(220), self.word(225), self.word(215)])
        self.assertIsNotNone(tpl)
        self.assertTrue(tpl.matches(self.word(222)))
        self.assertFalse(tpl.matches(self.word(600)))

    def test_silence_and_too_few_samples_give_no_template_or_match(self):
        import numpy as np
        self.assertIsNone(WakeTemplate.fit([self.word(220)]))
        tpl = WakeTemplate.fit([self.word(220), self.word(225)])
        self.assertFalse(tpl.matches(np.zeros(8000, dtype="float32")))

    def test_survives_a_save(self):
        tpl = WakeTemplate.fit([self.word(220), self.word(225), self.word(215)])
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = Path(d) / "w.json"
        WakeProfile(template=tpl).save(f)
        back = WakeProfile.load(f).template
        self.assertTrue(back.matches(self.word(222)))


class FakeAgent:
    def __init__(self):
        self.tripped = []
        self.audits = []
        self._running = True
        self.notes = []
        self.observer = type("O", (), {"snapshot_context": lambda s: {"under_cursor": "the wall", "window": "w"}})()
        self.audit = type("A", (), {"write": lambda s, *a, **k: self.audits.append((a, k))})()
        self.kill = type("K", (), {"trip": lambda s, r: self.tripped.append(r)})()

    def status_text(self):
        return "I'm drawing the house. Step 4."

    def interject(self, t):
        self.notes.append(t)
        return True

    pause = resume = lambda self: True


class TestCompanion(unittest.TestCase):
    def make(self):
        ev = []
        return Companion(FakeAgent(), on_event=lambda k, t: ev.append((k, t))), ev

    def test_queued_tasks_keep_what_this_meant_when_spoken(self):
        c, ev = self.make()
        self.assertEqual(c.enqueue("add the window to this wall"), 1)
        self.assertEqual(c.enqueue("then add a door"), 2)
        nxt = c.after_task({"ok": True})
        self.assertEqual(nxt.text, "add the window to this wall")
        self.assertEqual(nxt.context["under_cursor"], "the wall")

    def test_ten_tasks_and_one_more_makes_eleven(self):
        c, ev = self.make()
        for i in range(9):
            c.enqueue(f"step {i}")
        self.assertEqual(c.enqueue("add the window"), 10)               # 1 running + 10 waiting = 11 in all
        self.assertIn("10 more waiting", c.status_text())

    def test_a_failed_or_stopped_task_drops_the_rest(self):
        c, ev = self.make()
        c.enqueue("a")
        c.enqueue("b")
        self.assertIsNone(c.after_task({"ok": False, "summary": "stopped"}))
        self.assertEqual(len(c.queue), 0)
        self.assertTrue(any(k == "dropped" for k, _ in ev))

    def test_skip_stops_only_the_current_task(self):
        c, ev = self.make()
        c.enqueue("a")
        c.skip()
        self.assertEqual(c.after_task({"ok": False}).text, "a")

    def test_stop_clears_the_queue_and_trips_the_kill_switch(self):
        c, ev = self.make()
        c.enqueue("a")
        c.stop_all()
        self.assertEqual(len(c.queue), 0)
        self.assertEqual(c.agent.tripped, ["you said stop"])

    def test_a_full_queue_says_so(self):
        c, ev = self.make()
        c.queue.limit = 1
        c.enqueue("a")
        self.assertEqual(c.enqueue("b"), 0)
        self.assertTrue(any("full" in t for k, t in ev))

    def test_while_drawing_a_house_the_spoken_window_joins_the_queue(self):
        class Script:
            def __init__(self, *l):
                self.l = list(l)

            def transcribe(self, a, sample_rate=16000):
                return self.l.pop(0)
        c, ev = self.make()
        s = c.wire(VoiceSession, Script("Mickey, add this window in this wall itself", "Mickey, what's next",
                                        "Mickey, actually make it bigger", "Mickey, clear the queue"),
                   on_command=lambda t: None, record=lambda sec: [0.1] * 10, busy_fn=lambda: True)
        for _ in range(4):
            s.step()
        self.assertEqual(c.agent.notes, ["actually make it bigger"])
        self.assertEqual(len(c.queue), 0)                                 # cleared by the last sentence
        self.assertEqual(s.stats["queued"], 1)
        self.assertTrue(any("add this window" in t for k, t in ev if k == "queued"))
        self.assertTrue(any(k == "say" and "add this window" in t for k, t in ev))


class TestAppRunsTheQueue(_AppCase):
    def test_queued_spoken_tasks_run_in_order_after_the_first(self):
        from mickey.agent.loop import Task
        app, posts = self.make_app()
        ran = []

        def run(task):
            ran.append(task.text)
            if task.text == "draw the house":
                app.companion.enqueue("add this window in this wall")
                app.companion.enqueue("then add a door")
            return {"ok": True}
        app.agent.run = run
        app.companion = Companion(app.agent)
        app.companion.agent.observer.snapshot_context = lambda: {"window": None, "under_cursor": "wall"}
        app._run_task(Task(text="draw the house", mode="act"))
        self.assertEqual(ran, ["draw the house", "add this window in this wall", "then add a door"])
        self.assertEqual(app.state, "idle")

    def test_a_failure_stops_the_chain(self):
        from mickey.agent.loop import Task
        app, posts = self.make_app()
        ran = []

        def run(task):
            ran.append(task.text)
            app.companion.enqueue("second")
            return {"ok": False, "summary": "stopped"}
        app.agent.run = run
        app.companion = Companion(app.agent, on_event=lambda k, t: posts.append((k, {"text": t})))
        app.companion.agent.observer.snapshot_context = lambda: {"window": None}
        app._run_task(Task(text="first", mode="act"))
        self.assertEqual(ran, ["first"])
        self.assertTrue(any(k == "dropped" for k, _ in posts))


if __name__ == "__main__":
    unittest.main()


class TestTemplateGate(unittest.TestCase):
    def tpl(self):
        return WakeTemplate.fit([TestTemplate.word(220), TestTemplate.word(225), TestTemplate.word(215)])

    def test_clearly_other_sounds_never_reach_the_speech_model(self):
        from mickey.voice import hear_fast
        from mickey.voice_live import TemplateGate
        from tests.test_voice_session import TestFastHearing as F
        gate = TemplateGate(self.tpl())
        stt = F.SlowSTT("Mickey, open notepad", delay=0.01)
        lv = [0.002] * 15 + [0.2] * 30 + [0.002] * 60
        # the stream carries a 600 Hz tone as "speech" through a level-only fake: use real audio instead
        import numpy as np

        class AudioStream(F.Stream):
            def __init__(self, audio):
                self.audio, self.i, self.rt = audio, 0, False

            def read(self, n):
                c = self.audio[self.i:self.i + n]
                self.i += n
                if len(c) < n:
                    c = np.pad(c, (0, n - len(c)))
                return c.reshape(-1, 1), False
        other = np.concatenate([np.zeros(8000, "float32"), TestTemplate.word(600, 0.9), np.zeros(24000, "float32")])
        info = {}
        self.assertEqual(hear_fast(stt, stream_factory=lambda b: AudioStream(other), gate=gate.allows, info=info), "")
        self.assertTrue(info["gated"])
        self.assertEqual(stt.calls, 0)
        self.assertEqual(gate.stats["dropped"], 1)
        name = np.concatenate([np.zeros(8000, "float32"), TestTemplate.word(222, 0.9), np.zeros(24000, "float32")])
        self.assertEqual(hear_fast(stt, stream_factory=lambda b: AudioStream(name), gate=gate.allows), "Mickey, open notepad")
        self.assertGreaterEqual(stt.calls, 1)

    def test_a_strong_match_with_a_different_first_word_is_taken_as_the_name(self):
        from unittest import mock
        import mickey.voice as V
        from mickey.voice_live import make_hear
        prof = WakeProfile(template=self.tpl())
        with mock.patch.object(V, "hear_fast", return_value="Nikki, open notepad"):
            hear = make_hear(object(), prof, lambda: False)
            hear.gate.last_score = 0.01                        # as if the template had just matched strongly
            hear.gate.allows = lambda audio: True
            self.assertEqual(hear(), "Mickey, open notepad")

    def test_while_a_task_runs_nothing_is_gated(self):
        from unittest import mock
        import mickey.voice as V
        from mickey.voice_live import make_hear
        seen = {}
        with mock.patch.object(V, "hear_fast", side_effect=lambda tr, **kw: seen.update(kw) or "stop"):
            hear = make_hear(object(), WakeProfile(template=self.tpl()), lambda: True)
            self.assertEqual(hear(), "stop")
        self.assertIsNone(seen["gate"])

    def test_no_template_means_no_gate(self):
        from mickey.voice_live import make_hear
        self.assertIsNone(make_hear(object(), WakeProfile(), lambda: False).gate)
