"""Retention: the store stays bounded without losing anything the user taught or confirmed."""

import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from mickey.memory.store import Store

Z = np.zeros(4, np.float32)
DAY = 86400.0


class TestPrune(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._td.name) / "s.sqlite3")

    def tearDown(self):
        self.store.close()
        self._td.cleanup()

    def ep(self, success=None, source="agent", name=None, age_days=0.0, app="a"):
        e = self.store.begin_episode(app, "t", source, name)
        self.store.add(e, 0, app, "T", Z, Z, Z, {"type": "click"}, None, [])
        self.store.end_episode(e, success)
        old = time.time() - age_days * DAY
        with self.store._lock:
            self.store.db.execute("UPDATE episodes SET started=?, ended=? WHERE id=?", (old, old, e))
            self.store.db.commit()
        return e

    def ids(self):
        return {e["id"] for e in self.store.episodes()}

    def test_old_unconfirmed_and_failed_runs_go_but_confirmed_and_taught_stay(self):
        keep = [self.ep(True, age_days=400), self.ep(source="demo", age_days=400), self.ep(name="mine", age_days=400)]
        drop = [self.ep(None, age_days=200), self.ep(False, age_days=200)]
        fresh = self.ep(None, age_days=1)
        r = self.store.prune()
        self.assertEqual(r["episodes"], 2)
        self.assertEqual(r["steps"], 2)
        self.assertEqual(self.ids(), set(keep) | {fresh})
        self.assertEqual(self.store.count(), 4)
        self.assertTrue(set(drop).isdisjoint(self.ids()))

    def test_only_the_newest_unconfirmed_runs_are_kept(self):
        eps = [self.ep(None) for _ in range(10)]
        self.store.prune(max_unconfirmed=4)
        self.assertEqual(self.ids(), set(eps[-4:]))

    def test_the_per_app_cap_drops_the_oldest_confirmed_but_never_taught_runs(self):
        taught = self.ep(name="mine")
        confirmed = [self.ep(True) for _ in range(6)]
        self.store.prune(max_per_app=3)
        self.assertIn(taught, self.ids())
        self.assertEqual(len([i for i in self.ids() if i in confirmed]), 2)   # taught run used one of the 3 slots

    def test_apps_are_counted_separately(self):
        a = [self.ep(None, app="a") for _ in range(3)]
        b = [self.ep(None, app="b") for _ in range(3)]
        self.store.prune(max_unconfirmed=2)
        self.assertEqual(len(self.ids()), 4)

    def test_nothing_to_do_is_cheap_and_safe(self):
        self.assertEqual(self.store.prune(), {"episodes": 0, "steps": 0})
        e = self.ep(True)
        self.assertEqual(self.store.prune()["episodes"], 0)
        self.assertIn(e, self.ids())

    def test_pending_background_writes_are_flushed_first(self):
        e = self.ep(None, age_days=300)
        self.store.defer(lambda: None)
        self.assertEqual(self.store.prune()["episodes"], 1)
        self.assertNotIn(e, self.ids())


if __name__ == "__main__":
    unittest.main()
