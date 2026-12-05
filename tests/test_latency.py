"""Latency work (phase L0/L3): the timing instrumentation, the lean profile, and the hot-path budget."""

import tempfile
import time
import unittest
from pathlib import Path

from mickey.bench import latency
from mickey.memory.store import Store


class TestStoreBackgroundWrites(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.td.name) / "s.sqlite3")

    def tearDown(self):
        self.store.close()
        self.td.cleanup()

    def test_deferred_writes_are_visible_to_readers_without_sleeping(self):
        ep = self.store.begin_episode("app", "task")
        self.store.defer(lambda: (time.sleep(0.05), self.store.mark(ep, True)))
        # a reader must wait for the queued write instead of seeing the old state
        self.assertEqual(self.store.episodes()[0]["success"], 1)

    def test_a_failing_background_write_does_not_stop_later_ones(self):
        ep = self.store.begin_episode("app", "task")

        def boom():
            raise RuntimeError("disk full")
        self.store.defer(boom)
        self.store.defer(lambda: self.store.mark(ep, True))
        self.assertEqual(self.store.episodes()[0]["success"], 1)

    def test_a_queued_write_can_read_the_store_without_deadlock(self):
        out = []
        self.store.defer(lambda: out.append(self.store.count()))
        self.store.flush()
        self.assertEqual(out, [0])

    def test_writes_keep_their_order(self):
        seen = []
        for i in range(50):
            self.store.defer(lambda i=i: seen.append(i))
        self.store.flush()
        self.assertEqual(seen, list(range(50)))


class TestLeanProfile(unittest.TestCase):
    def test_micro_hot_path_is_inside_the_budget(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            micro = latency.bench_micro(store)
            store.close()
        budget = latency.check_budget(micro)
        self.assertTrue(budget["ok"], budget)
        self.assertLess(micro["gate.check"]["p95"], 1.0)

    def test_lean_step_has_no_fixed_waits_and_shipped_keeps_them(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            lean = latency.bench_stages(store, lean=True, rounds=1)
            shipped = latency.bench_stages(store, lean=False, rounds=1)
            store.close()
        self.assertLess(lean["stages"]["settle"]["median"], 5)
        self.assertGreaterEqual(shipped["stages"]["settle"]["median"], 240)   # old apps still get their settle time
        self.assertLess(lean["step_total"]["median"], shipped["step_total"]["median"] / 4)

    def test_every_stage_is_timed(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            r = latency.bench_stages(store, lean=True, rounds=1)
            store.close()
        for stage in ("gate", "act", "settle", "verify", "store"):
            self.assertIn(stage, r["stages"])


class TestSpeedConfig(unittest.TestCase):
    def test_default_keeps_the_safe_shipped_settings(self):
        from mickey.core.config import SpeedConfig
        s = SpeedConfig()
        self.assertFalse(s.lean)
        self.assertEqual(s.settle_ms, 250)

    def test_apply_speed_switches_the_agent_and_back(self):
        from mickey.core.config import SpeedConfig
        from mickey.platform.fake import FakePlatform
        p = FakePlatform()
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s.sqlite3")
            ag, _ = latency._agent(p, store, lean=False)
            ag.apply_speed(SpeedConfig(lean=True, pacing_ms=2, settle_ms=250))
            self.assertEqual(ag.motion_ms(500), 0)
            self.assertTrue(ag.background_writes)
            self.assertAlmostEqual(p.press_s, 0.002)
            self.assertEqual(ag.settle_s, 0.25)     # lean never shortens the settle by itself
            ag.apply_speed(SpeedConfig(lean=False))
            self.assertGreaterEqual(ag.motion_ms(500), 120)
            self.assertFalse(ag.background_writes)
            self.assertEqual(p.press_s, 0.03)
            store.close()


if __name__ == "__main__":
    unittest.main()
