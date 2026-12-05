"""L5: adaptive settle. A fake clock and scripted frames make every case exact and instant."""

import unittest

from PIL import Image

from mickey.agent.killswitch import Stopped
from mickey.agent.settle import wait_settled


def img(v):
    return Image.new("RGB", (16, 16), (v, v, v))


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def run(frames, before, **kw):
    c = Clock()
    it = iter(frames)
    last = [frames[-1]]

    def grab():
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]
    return wait_settled(grab, before, clock=c.now, sleep=c.sleep, **kw), c


class TestSettle(unittest.TestCase):
    def test_stops_as_soon_as_the_window_changed_and_held_still(self):
        r, c = run([img(1), img(2), img(2), img(2)], img(1), interval_s=0.01)
        self.assertTrue(r.changed and r.stable)
        self.assertEqual(r.reason, "settled")
        self.assertLess(r.waited_ms, 50)

    def test_waits_through_a_redraw_in_progress(self):
        r, _ = run([img(1), img(2), img(3), img(4), img(4)], img(1), interval_s=0.01)
        self.assertEqual(r.reason, "settled")
        self.assertEqual(r.shot.getpixel((0, 0)), (4, 4, 4))     # the finished frame, not a half-drawn one

    def test_no_change_waits_the_quiet_time_then_stops(self):
        r, _ = run([img(1)] * 100, img(1), quiet_s=0.25, interval_s=0.01)
        self.assertFalse(r.changed)
        self.assertEqual(r.reason, "no change")
        self.assertGreaterEqual(r.waited_ms, 250)

    def test_a_late_reaction_inside_the_quiet_time_is_still_caught(self):
        frames = [img(1)] * 10 + [img(2)] * 5
        r, _ = run(frames, img(1), quiet_s=0.25, interval_s=0.01)
        self.assertEqual(r.reason, "settled")
        self.assertEqual(r.shot.getpixel((0, 0)), (2, 2, 2))

    def test_endless_animation_stops_at_the_cap(self):
        r, _ = run([img(i % 200) for i in range(1000)], img(0), max_s=0.5, interval_s=0.01)
        self.assertEqual(r.reason, "still changing")
        self.assertFalse(r.stable)
        self.assertLessEqual(r.waited_ms, 520)

    def test_kill_switch_guard_runs_on_every_poll(self):
        n = [0]

        def guard():
            n[0] += 1
            if n[0] == 3:
                raise Stopped("test")
        with self.assertRaises(Stopped):
            run([img(1)] * 50, img(1), guard=guard)
        self.assertEqual(n[0], 3)

    def test_capture_failure_and_missing_screenshots_end_the_wait(self):
        def boom():
            raise RuntimeError("no display")
        self.assertEqual(wait_settled(boom, img(1)).reason, "capture failed")
        self.assertEqual(wait_settled(lambda: None, img(1)).reason, "no screenshot")

    def test_without_a_before_image_any_stable_frame_counts_as_changed(self):
        r, _ = run([img(5)] * 5, None, interval_s=0.01)
        self.assertTrue(r.changed and r.stable)


class TestMinStill(unittest.TestCase):
    def test_a_screen_must_hold_still_long_enough(self):
        frames = iter(["a", "b", "b", "b", "b", "b", "b"])
        t = [0.0]

        def clock():
            return t[0]

        def sleep(dt):
            t[0] += 0.04
        import mickey.agent.settle as S
        real = S.live.same
        S.live.same = lambda x, y: x == y
        try:
            r = S.wait_settled(lambda: next(frames), "a", quiet_s=1, max_s=2, min_still_s=0.1, clock=clock, sleep=sleep)
        finally:
            S.live.same = real
        self.assertTrue(r.stable)
        self.assertGreaterEqual(r.waited_ms, 100)


class TestAgentAdaptive(unittest.TestCase):
    def test_adaptive_step_is_much_faster_than_the_fixed_wait_and_still_verifies(self):
        import tempfile
        from pathlib import Path
        from mickey.agent.loop import Task
        from mickey.bench import latency
        from mickey.memory.store import Store
        from mickey.platform.fake import FakePlatform
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            p = FakePlatform()
            p.focus_app = "acmeerp.exe"
            p.state["acmeerp.exe"] = "main"
            ag, ev = latency._agent(p, store, "adaptive")
            self.assertTrue(ag.adaptive_settle)
            r = ag.run(Task("click Invoices", auto_approve=True))
            self.assertTrue(r["ok"], r)
            self.assertEqual(p.state["acmeerp.exe"], "invoices")
            step = ag.step_log[0]["ms"]
            # with reuse on, the screen must hold still 100 ms first (late dialogs); still under the old 250 ms sleep
            self.assertLess(step["settle"], 200, step)
            store.close()

    def test_a_click_with_no_effect_is_still_reported_as_a_failure(self):
        import tempfile
        from pathlib import Path
        from mickey.agent.loop import Task
        from mickey.bench import latency
        from mickey.memory.store import Store
        from mickey.platform.fake import FakePlatform
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            p = FakePlatform()
            p.focus_app = "acmeerp.exe"
            p.state["acmeerp.exe"] = "main"
            ag, ev = latency._agent(p, store, "adaptive")
            ag.settle_max_s = 0.3
            real = p._button
            p._button = lambda b, down: None            # the app ignores the click entirely
            r = ag.run(Task("click Invoices", auto_approve=True))
            p._button = real
            self.assertEqual(p.state["acmeerp.exe"], "main")
            self.assertTrue(any(k == "result" and not d["ok"] for k, d in ev), ev)
            store.close()


if __name__ == "__main__":
    unittest.main()
