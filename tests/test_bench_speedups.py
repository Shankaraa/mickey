"""The speed-ups benchmark runs, keeps simulated and real numbers apart, and never invents real ones."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mickey.bench import speedups


class TestSpeedups(unittest.TestCase):
    def test_runs_and_every_run_succeeds(self):
        r = speedups.run(2)
        self.assertEqual(r["kind"], "simulated")
        self.assertEqual(len(r["cases"]), 2)
        for c in r["cases"]:
            self.assertTrue(c["careful"]["ok"] and c["fast"]["ok"], c)
            self.assertEqual(c["fast"]["reads"], 0)
            self.assertGreater(c["careful"]["reads"], 0)
        text = speedups.format_report(r)
        self.assertIn("SIMULATED", text)
        self.assertIn("none recorded yet", text)

    def test_real_numbers_only_come_from_files_people_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "x.json").write_text(json.dumps({"machine": "m", "app": "a", "task": "t", "path": "fast",
                                                      "ms": [100, 200, 300]}), encoding="utf-8")
            Path(td, "bad.json").write_text("{", encoding="utf-8")
            with mock.patch.object(speedups, "REAL_DIR", Path(td)):
                real = speedups.load_real()
                self.assertEqual(len(real), 1)
                self.assertIn("median 200 ms", speedups.format_report({"cases": [], "real": real}))
        with mock.patch.object(speedups, "REAL_DIR", Path("does-not-exist")):
            self.assertEqual(speedups.load_real(), [])


if __name__ == "__main__":
    unittest.main()
