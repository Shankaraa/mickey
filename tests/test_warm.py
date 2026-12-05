"""L1: resident warm-up. Best effort, never acts, never raises."""

import tempfile
import threading
import unittest
from pathlib import Path

from mickey.agent import warm as W
from mickey.bench import latency
from mickey.memory.store import Store
from mickey.platform.fake import FakePlatform


class TestWarm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.store = Store(Path(cls._td.name) / "s.sqlite3")
        latency.teach(cls.store, 1)             # one pass is enough to have an app with history
        cls.store.flush()

    @classmethod
    def tearDownClass(cls):
        cls.store.close()
        cls._td.cleanup()

    def setUp(self):
        self.p = FakePlatform()
        self.p.focus_app = "acmeerp.exe"
        self.ag, _ = latency._agent(self.p, self.store, True)

    def test_warm_reports_every_step_and_builds_the_app_state(self):
        rep = W.warm(self.ag)
        for k in ("numerics", "bridge", "engines", "total_ms"):
            self.assertIn(k, rep)
        self.assertIn("app:acmeerp.exe", rep)
        self.assertTrue(all(not str(v).startswith("skipped") for k, v in rep.items() if k != "stopped"), rep)
        self.assertIn("acmeerp.exe", self.ag._built)

    def test_warming_does_not_touch_the_desktop(self):
        before = len(self.p.events)
        W.warm(self.ag)
        self.assertEqual(len(self.p.events), before)

    def test_a_failing_step_is_skipped_not_raised(self):
        self.ag.observer.detector = type("D", (), {"detect": lambda *a, **k: 1 / 0})()
        rep = W.warm(self.ag)
        self.assertTrue(str(rep["engines"]).startswith("skipped"))
        self.assertIn("app:acmeerp.exe", rep)

    def test_stop_cuts_it_short(self):
        ev = threading.Event()
        ev.set()
        rep = W.warm(self.ag, stop=ev)
        self.assertNotIn("app:acmeerp.exe", rep)

    def test_background_warm_finishes_and_leaves_a_report(self):
        t, stop = W.warm_in_background(self.ag)
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertIn("total_ms", self.ag.warm_report)

    def test_cold_warm_bench_runs(self):
        r = latency.bench_cold_warm(1)      # builds its own store: slow, so only once
        self.assertGreater(r["cold_first_task_ms"], 0)
        self.assertGreater(r["warm_first_task_ms"], 0)


if __name__ == "__main__":
    unittest.main()
