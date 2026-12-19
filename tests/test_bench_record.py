"""The real-app recorder, exercised on the simulated desktop: it writes what it measured and leaves the agent as it found it."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mickey.bench import record, speedups
from mickey.bench.speedups import CHAIN, _Rig


class TestRecord(unittest.TestCase):
    def test_two_entries_and_the_flags_are_restored(self):
        with tempfile.TemporaryDirectory() as td:
            rig = _Rig(td, CHAIN, "open save as", learn_runs=1)
            try:
                rig.ag.habit_enabled = False

                def reset():
                    rig.p.focus_app = "notes"
                    rig.p.state["notes"] = "doc"
                entries = record.record(rig.ag, "open save as", "notes", runs=3, learn=4, reset=reset)
                self.assertEqual([e["path"] for e in entries], ["careful", "fast"])
                self.assertEqual(entries[0]["runs"], 3)
                self.assertEqual(entries[1]["ok_runs"], 3)
                self.assertGreater(entries[0]["screen_reads_median"], entries[1]["screen_reads_median"])
                self.assertFalse(rig.ag.habit_enabled)                 # as it was found
                out = record.save(entries, str(Path(td) / "t.json"))
                self.assertIn("machine", json.loads(out.read_text()) [0])
                with mock.patch.object(speedups, "REAL_DIR", Path(td)):
                    self.assertEqual(len(speedups.load_real()), 2)
            finally:
                rig.close()

    def test_nothing_personal_is_stored(self):
        import platform
        with tempfile.TemporaryDirectory() as td:
            rig = _Rig(td, CHAIN, "open save as", learn_runs=1)
            try:
                e = record.record(rig.ag, "open save as", "notes", runs=1, learn=1,
                                  reset=lambda: rig.p.state.__setitem__("notes", "doc"))
                self.assertNotIn(platform.node().lower(), json.dumps(e).lower())
            finally:
                rig.close()


if __name__ == "__main__":
    unittest.main()
