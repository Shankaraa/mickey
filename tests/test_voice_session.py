"""Voice session: wake word, noise filtering, stop, mid-sentence pauses, and the spoken-command rewrites. Fake microphone
and fake speech-to-text only: this proves the logic, not how well a real microphone and model hear you."""
import threading
import time
import unittest

from mickey.voice import (Endpointer, VoiceSession, is_noise, is_stop, looks_unfinished, spoken_to_text)


class Script:
    """A fake speech model that "hears" a list of utterances, one per recording."""

    def __init__(self, *lines):
        self.lines = list(lines)

    def transcribe(self, audio, sample_rate=16000):
        return self.lines.pop(0) if self.lines else ""


def _session(lines, **kw):
    ran, stops, events = [], [], []
    gate = threading.Event()

    def on_command(text):
        ran.append(text)
        gate.wait(kw.pop("hold", 0) or 0)

    s = VoiceSession(Script(*lines), on_command, lambda: stops.append(1), record=lambda sec: [0.1] * 160,
                     on_event=lambda k, t: events.append((k, t)), **kw)
    return s, ran, stops, events


class TestSession(unittest.TestCase):
    def drain(self, s, n):
        for _ in range(n):
            s.step()
        if s._worker:
            s._worker.join(2)

    def test_a_request_with_the_wake_word_runs(self):
        s, ran, stops, ev = _session(["Hey Mickey, please open Notepad."])
        self.drain(s, 1)
        self.assertEqual(ran, ["open Notepad"])

    def test_speech_without_the_wake_word_is_ignored(self):
        s, ran, *_ = _session(["so I told him to delete the whole folder", "open notepad"])
        self.drain(s, 2)
        self.assertEqual(ran, [])
        self.assertEqual(s.stats["no_wake"], 2)

    def test_silence_hallucinations_never_run(self):
        s, ran, *_ = _session(["Thank you.", "[BLANK_AUDIO]", "(music)", "you", "Mickey"])
        self.drain(s, 5)
        self.assertEqual(ran, [])

    def test_stop_works_without_the_wake_word_and_while_busy(self):
        import threading
        release = threading.Event()
        ran, stops = [], []
        s = VoiceSession(Script("Mickey, open the report", "stop"), lambda t: (ran.append(t), release.wait(3)),
                         lambda: (stops.append(1), release.set()), record=lambda sec: [0.1] * 10)
        s.step()
        time.sleep(0.1)
        self.assertTrue(s.busy)
        s.step()                                   # "stop"
        s._worker.join(2)
        self.assertEqual(stops, [1])
        self.assertFalse(s.busy)

    def test_a_second_request_while_busy_is_refused_not_queued(self):
        import threading
        release = threading.Event()
        ran = []
        ev = []
        s = VoiceSession(Script("Mickey, open the report", "Mickey, delete everything"),
                         lambda t: (ran.append(t), release.wait(3)), lambda: None, record=lambda sec: [0.1] * 10,
                         on_event=lambda k, t: ev.append(k))
        s.step()
        time.sleep(0.1)
        s.step()
        release.set()
        s._worker.join(2)
        self.assertEqual(ran, ["open the report"])
        self.assertIn("busy", ev)

    def test_a_pause_mid_sentence_keeps_listening(self):
        s, ran, *_ = _session(["Mickey, open the", "export report"])
        self.drain(s, 1)
        self.assertEqual(ran, ["open the export report"])
        self.assertEqual(s.stats["continued"], 1)

    def test_stop_listening_ends_the_session(self):
        s, ran, stops, ev = _session(["Mickey, stop listening"])
        s.step()
        self.assertTrue(s._quit.is_set())
        self.assertEqual(ran, [])

    def test_a_crashing_task_does_not_end_the_session(self):
        def boom(t):
            raise RuntimeError("x")
        ev = []
        s = VoiceSession(Script("Mickey, open it", "Mickey, open that"), boom, lambda: None,
                         record=lambda sec: [0.1] * 10, on_event=lambda k, t: ev.append(k))
        s.step()
        s._worker.join(2)
        s.step()
        s._worker.join(2)
        self.assertEqual(ev.count("error"), 2)


class TestHelpers(unittest.TestCase):
    def test_noise(self):
        for t in ("Thank you.", "Thanks for watching!", "[BLANK_AUDIO]", "♪", "the the the the", ""):
            self.assertTrue(is_noise(t), t)
        for t in ("open notepad", "click save", "scroll down"):
            self.assertFalse(is_noise(t), t)

    def test_stop_phrases_are_exact(self):
        for t in ("stop", "Stop!", "Hey Mickey, stop", "never mind", "cancel that"):
            self.assertTrue(is_stop(t), t)
        for t in ("stop the music player", "stopwatch", "don't stop", "open the stop sign"):
            self.assertFalse(is_stop(t), t)

    def test_complete_commands_ending_in_a_small_word_are_not_half_sentences(self):
        for t in ("zoom in", "select all", "turn it on", "go to the next tab", "undo that"):
            self.assertFalse(looks_unfinished(t), t)
        s, ran, *_ = _session(["Mickey, zoom in"])
        s.step()
        s._worker.join(2)
        self.assertEqual(ran, ["zoom in"])
        self.assertEqual(s.stats["continued"], 0)

    def test_unfinished(self):
        for t in ("open the", "click save and", "type hello,"):
            self.assertTrue(looks_unfinished(t), t)
        for t in ("open notepad", "open", "scroll down"):
            self.assertFalse(looks_unfinished(t), t)

    def test_spoken_commands_become_what_the_instant_parser_reads(self):
        from mickey.agent.instant import parse
        cases = {"press control S": "ctrl+s", "Press Control Shift Escape": "ctrl+shift+esc", "press alt f4": "alt+f4"}
        for said, combo in cases.items():
            self.assertEqual(spoken_to_text(said), "press " + combo)
            self.assertIsNotNone(parse(spoken_to_text(said)), said)
        self.assertEqual(spoken_to_text("scroll down for"), "scroll down four")
        self.assertEqual(parse(spoken_to_text("scroll down for")).scroll, -4)

    def test_normal_requests_are_not_rewritten(self):
        for t in ("press the save button", "scroll down to the invoices", "open notepad", "export invoice 1003"):
            self.assertEqual(spoken_to_text(t), t)


class TestEndpointerRobustness(unittest.TestCase):
    @staticmethod
    def frames(spec, frame_s=0.03):
        for lvl, secs in spec:
            for _ in range(int(secs / frame_s)):
                yield [lvl] * 480

    def run_ep(self, spec):
        ep = Endpointer()
        for fr in self.frames(spec):
            v = ep.feed(fr)
            if v != Endpointer.CONTINUE:
                return v, ep
        return Endpointer.CONTINUE, ep

    def test_speaking_straight_away_still_ends(self):
        # no quiet lead-in at all: talking starts inside the calibration window
        v, ep = self.run_ep([(0.002, 0.06), (0.2, 1.2), (0.002, 1.0)])
        self.assertEqual(v, Endpointer.DONE)

    def test_a_loud_click_does_not_raise_the_floor(self):
        v, ep = self.run_ep([(0.002, 0.1), (0.5, 0.03), (0.002, 0.2), (0.2, 1.0), (0.002, 1.0)])
        self.assertEqual(v, Endpointer.DONE)
        self.assertLess(ep.noise, 0.02)

    def test_a_soft_word_ending_does_not_end_early_or_late(self):
        v, ep = self.run_ep([(0.002, 0.4), (0.2, 0.8), (0.1, 0.2), (0.002, 1.0)])
        self.assertEqual(v, Endpointer.DONE)
        self.assertLess(ep.t, 3.0)


if __name__ == "__main__":
    unittest.main()


class TestSpeakingUpMidTask(unittest.TestCase):
    """The agent side of "Mickey, ..." in the middle of a long task."""

    def setUp(self):
        import shutil
        import tempfile
        from pathlib import Path
        from mickey.agent.loop import Task
        from mickey.bench import run as R
        from mickey.core.scripted_llm import ScriptedLLM
        from mickey.core.types import Action
        from mickey.memory.store import Store
        from mickey.platform.fake import FakePlatform
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        st = Store(Path(d) / "s.sqlite3")
        self.addCleanup(st.close)
        self.ag, _ = R._agent(FakePlatform(), st, ScriptedLLM([(r".*", r".*", {"type": "done", "text": "x"})]))
        self.ctxs, self.calls = [], []

        def planner(task, obs, history, context="", use_vision=False):
            self.ctxs.append(context)
            self.calls.append(time.time())
            if len(self.calls) >= 4:
                return Action("done", text="finished")
            return Action("wait", ms=120, reason="working", confidence=0.9)
        self.ag.planner.next_action = planner
        self.Task = Task
        self.result = {}

    def start(self):
        t = threading.Thread(target=lambda: self.result.update(self.ag.run(self.Task("do the long thing", auto_approve=True))))
        t.start()
        self.addCleanup(t.join, 10)
        for _ in range(100):
            if self.calls:
                break
            time.sleep(0.02)
        return t

    def test_a_correction_reaches_the_planner_on_its_next_step(self):
        t = self.start()
        self.assertTrue(self.ag.interject("use the blue one"))
        t.join(10)
        self.assertTrue(any("use the blue one" in c for c in self.ctxs[1:]), self.ctxs)
        self.assertNotIn("use the blue one", self.ctxs[0])

    def test_pause_holds_the_task_and_continue_carries_on(self):
        t = self.start()
        self.assertTrue(self.ag.pause())
        time.sleep(0.4)
        n = len(self.calls)
        time.sleep(0.5)
        self.assertEqual(len(self.calls), n, "the task kept working while paused")
        self.assertTrue(self.ag.paused)
        self.assertTrue(self.ag.resume())
        t.join(10)
        self.assertGreaterEqual(len(self.calls), 4)

    def test_stop_works_while_paused(self):
        t = self.start()
        self.ag.pause()
        time.sleep(0.3)
        t0 = time.time()
        self.ag.kill.trip("you said stop")
        t.join(5)
        self.assertLess(time.time() - t0, 2)
        self.assertFalse(t.is_alive())

    def test_pause_also_holds_a_long_program_between_its_inputs(self):
        from mickey.agent.killswitch import Stopped
        done = []

        def inside_program():
            try:
                for _ in range(40):
                    self.ag._program_guard()
                    done.append(1)
                    time.sleep(0.02)
            except Stopped:
                done.append("stopped")
        self.ag._busy.acquire()
        self.addCleanup(self.ag._busy.release)
        self.ag.pause()
        t = threading.Thread(target=inside_program)
        t.start()
        time.sleep(0.3)
        self.assertEqual(done, [])                    # held
        self.ag.resume()
        time.sleep(0.2)
        self.assertGreater(len(done), 0)
        self.ag._paused.set()
        time.sleep(0.1)
        self.ag.kill.trip("stop")
        t.join(3)
        self.assertEqual(done[-1], "stopped")

    def test_status_says_what_it_is_doing_and_idle_says_nothing_is_running(self):
        t = self.start()
        self.assertIn("do the long thing", self.ag.status_text())
        t.join(10)
        self.assertIn("not working", self.ag.status_text())
        self.assertFalse(self.ag.interject("too late"))
        self.assertFalse(self.ag.pause())


class TestSessionWhileWorking(unittest.TestCase):
    def make(self, lines, **cbs):
        import threading as th
        self.rel = th.Event()
        self.log = []
        s = VoiceSession(Script(*lines), lambda t: (self.log.append(("run", t)), self.rel.wait(3)),
                         lambda: (self.log.append(("stop",)), self.rel.set()), record=lambda sec: [0.1] * 10,
                         on_event=lambda k, t: self.log.append((k, t)),
                         on_interject=lambda t: self.log.append(("interject", t)),
                         on_pause=lambda: self.log.append(("pause",)), on_resume=lambda: self.log.append(("resume",)),
                         on_status=lambda: "I'm on step 2.", **cbs)
        return s

    def go(self, s, n):
        for _ in range(n):
            s.step()
            time.sleep(0.05)

    def test_correction_pause_continue_status(self):
        s = self.make(["Mickey, export the report", "Mickey, use the blue one", "pause", "Mickey, continue",
                       "Mickey, what are you doing?"])
        self.go(s, 5)
        self.rel.set()
        kinds = [e[0] for e in self.log]
        self.assertEqual(kinds.count("run"), 1)
        for k in ("interject", "pause", "resume"):
            self.assertIn(k, kinds)
        self.assertIn(("interject", "use the blue one"), self.log)
        self.assertIn(("say", "I'm on step 2."), self.log)

    def test_talking_in_the_room_while_working_changes_nothing(self):
        s = self.make(["Mickey, export the report", "did you see the game last night", "yeah it was great"])
        self.go(s, 3)
        self.rel.set()
        self.assertEqual([e[0] for e in self.log if e[0] in ("interject", "pause", "resume", "stop")], [])

    def test_only_the_wake_word_then_the_request(self):
        s = self.make(["Mickey", "open the calculator"])
        self.go(s, 1)
        self.rel.set()
        self.assertIn(("listening", "I'm listening."), self.log)
        self.assertIn(("run", "open the calculator"), self.log)

    def test_its_own_voice_is_never_taken_as_a_request(self):
        class Talker:
            def __init__(self):
                self.said = []

            def say(self, t):
                self.said.append(t)
        spk = Talker()
        s = self.make(["Mickey, open notepad"], speaker=spk)
        s._muted.set()                               # it is speaking right now
        s.step()
        s._muted.clear()
        self.assertEqual([e for e in self.log if e[0] == "run"], [])


class TestFastHearing(unittest.TestCase):
    """Speculative transcription: the text is ready while the silence timer is still running."""

    class Stream:
        def __init__(self, lvls, frame=480, realtime=True):
            self.lvls, self.i, self.frame, self.rt = lvls, 0, frame, realtime

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            import numpy as np
            if self.rt:
                time.sleep(0.03)
            lvl = self.lvls[self.i] if self.i < len(self.lvls) else 0.0
            self.i += 1
            return np.full((n, 1), lvl, dtype="float32"), False

    class SlowSTT:
        def __init__(self, text, delay=0.3):
            self.text, self.delay, self.calls = text, delay, 0

        def transcribe(self, audio, sample_rate=16000):
            self.calls += 1
            time.sleep(self.delay)
            return self.text

    def levels(self, speech_s=1.0, tail_s=1.5):
        return [0.002] * 15 + [0.2] * int(speech_s / 0.03) + [0.002] * int(tail_s / 0.03)

    def test_text_is_ready_without_waiting_for_the_speech_model_afterwards(self):
        from mickey.voice import hear_fast
        stt, info = self.SlowSTT("Mickey, open the file menu", delay=0.3), {}
        text = hear_fast(stt, stream_factory=lambda b: self.Stream(self.levels()), info=info)
        self.assertEqual(text, "Mickey, open the file menu")
        self.assertTrue(info["speculative"])
        self.assertLess(info["wait_after_endpoint_s"], 0.15)      # it was already transcribed during the pause
        self.assertEqual(stt.calls, 1)

    def test_a_clear_instant_command_does_not_wait_for_the_full_pause(self):
        from mickey.voice import hear_fast
        stt, info = self.SlowSTT("Mickey, scroll down", delay=0.05), {}
        hear_fast(stt, stream_factory=lambda b: self.Stream(self.levels()), info=info)
        self.assertTrue(info["early"])
        self.assertLess(info["quiet_s"], 0.5)

    def test_talking_again_during_the_pause_throws_the_guess_away(self):
        from mickey.voice import hear_fast
        lv = [0.002] * 15 + [0.2] * 20 + [0.002] * 12 + [0.2] * 20 + [0.002] * 40     # a pause, then more speech
        outputs = ["Mickey, open the", "Mickey, open the file menu"]

        class STT:
            n = 0

            def transcribe(self, audio, sample_rate=16000):
                STT.n += 1
                time.sleep(0.05)
                return outputs[min(STT.n - 1, 1)]
        info = {}
        text = hear_fast(STT(), stream_factory=lambda b: self.Stream(lv), info=info)
        self.assertEqual(text, "Mickey, open the file menu")

    def test_silence_returns_nothing(self):
        from mickey.voice import hear_fast
        self.assertEqual(hear_fast(self.SlowSTT("x"), stream_factory=lambda b: self.Stream([0.001] * 200, realtime=False)), "")


class TestApiTranscriber(unittest.TestCase):
    def serve(self, status=200, body=b'{"text": " Mickey, open notepad. "}'):
        import http.server
        seen = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                seen["body"], seen["auth"], seen["path"] = self.rfile.read(n), self.headers.get("Authorization"), self.path
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv, seen

    def test_sends_wav_and_returns_text(self):
        import numpy as np
        from mickey.voice import ApiTranscriber
        srv, seen = self.serve()
        tr = ApiTranscriber(f"http://127.0.0.1:{srv.server_port}/v1", "k123", "m")
        self.assertEqual(tr.transcribe(np.zeros(1600, dtype="float32")), "Mickey, open notepad.")
        self.assertEqual(seen["path"], "/v1/audio/transcriptions")
        self.assertEqual(seen["auth"], "Bearer k123")
        self.assertIn(b"RIFF", seen["body"])

    def test_errors_are_plain_and_never_echo_the_key(self):
        import numpy as np
        from mickey.voice import ApiTranscriber, VoiceUnavailable
        srv, _ = self.serve(401, b'{"error":"bad key k123"}')
        tr = ApiTranscriber(f"http://127.0.0.1:{srv.server_port}/v1", "k123")
        with self.assertRaises(VoiceUnavailable) as cm:
            tr.transcribe(np.zeros(1600, dtype="float32"))
        self.assertNotIn("k123", str(cm.exception))
        self.assertIn("401", str(cm.exception))

    def test_hosted_presets_need_a_key_and_bad_addresses_are_refused(self):
        import os
        from unittest import mock
        from mickey.voice import ApiTranscriber, VoiceUnavailable
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MICKEY_STT_API_KEY", None)
            with self.assertRaises(VoiceUnavailable):
                ApiTranscriber.from_spec("openai")
        with self.assertRaises(VoiceUnavailable):
            ApiTranscriber("file:///etc/passwd")

    def test_unreachable_server_is_one_plain_message(self):
        import numpy as np
        from mickey.voice import ApiTranscriber, VoiceUnavailable
        with self.assertRaises(VoiceUnavailable):
            ApiTranscriber("http://127.0.0.1:1/v1", timeout_s=1).transcribe(np.zeros(160, dtype="float32"))
