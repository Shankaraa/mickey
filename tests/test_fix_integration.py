"""Cross-module fixes from the 2026-10-31 review: kill switch keeps stops, forget clears world/calibration files,
MCP resume is local-only, bench grants trust bound to a model."""

import os
import tempfile
import time
import unittest
from unittest import mock


class _Home(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"MICKEY_HOME": self._td.name})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._td.cleanup()


class TestKillSwitchKeepsStops(unittest.TestCase):
    def test_arm_never_clears_a_trip_only_reset_does(self):
        from mickey.agent.killswitch import KillSwitch, Stopped
        from mickey.platform.fake import FakePlatform
        k = KillSwitch(FakePlatform())
        k.arm()
        k.trip("You pressed Esc.")
        k.disarm()
        k.arm()                                  # e.g. after the user answered a question
        with self.assertRaises(Stopped):
            k.guard()
        k.reset()
        k.guard()

    def test_arm_forgets_the_last_synthetic_position(self):
        from mickey.agent.killswitch import KillSwitch
        from mickey.platform.fake import FakePlatform
        p = FakePlatform()
        p.note_synthetic(5, 5)
        KillSwitch(p).arm()
        self.assertIsNone(p.last_synthetic_pos)


class TestForgetClearsLearnedFiles(_Home):
    def test_world_model_and_trust_entry_go(self):
        from mickey.world import planner as wp
        mp = wp.model_path("calc")
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_bytes(b"x")
        wp.save_trust({"calc": {"trusted": True}, "edit": {"trusted": True}})
        self.assertTrue(wp.forget_app_files("calc"))
        self.assertFalse(mp.exists())
        self.assertEqual(set(wp.load_trust()), {"edit"})
        self.assertFalse(wp.forget_app_files("calc"))

    def test_world_planner_drop(self):
        from mickey.memory.store import Store
        from mickey.world.planner import WorldPlanner
        s = Store()
        w = WorldPlanner(s)
        w._models["calc"] = object()
        w.trust["calc"] = {"trusted": True}
        w.drop("calc")
        self.assertNotIn("calc", w._models)
        self.assertNotIn("calc", w.trust)
        s.close()

    def test_cli_forget_removes_world_files_too(self):
        from mickey import cli
        from mickey.memory.store import Store
        from mickey.world import planner as wp
        import numpy as np
        s = Store()
        z = np.zeros(4, np.float32)
        e = s.begin_episode("calc", "t", "agent")
        s.add(e, 0, "calc", "Calc", z, z, z, {"type": "click"}, None, [])
        s.end_episode(e, True)
        s.close()
        mp = wp.model_path("calc")
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_bytes(b"x")
        with mock.patch("mickey.app.send_control", return_value=None), mock.patch("builtins.print"):
            self.assertEqual(cli.main(["forget", "calc", "-y"]), 0)
        self.assertFalse(mp.exists())


class TestMcpResume(_Home):
    def test_resume_only_counts_when_written_after_the_stop(self):
        from mickey.mcp import server
        server.request_resume()
        time.sleep(0.01)
        self.assertFalse(server.resume_requested_after(time.time()))     # an old resume can't pre-clear a new stop
        t = time.time() - 5
        self.assertTrue(server.resume_requested_after(t))
        self.assertFalse(server.resume_requested_after(0))

    def test_cli_command_exists(self):
        from mickey import cli
        with mock.patch("builtins.print"):
            self.assertEqual(cli.main(["mcp-resume"]), 0)


class TestBenchGrant(unittest.TestCase):
    def test_bench_no_longer_writes_an_unbound_trust_flag(self):
        import inspect
        from mickey.bench import run
        src = inspect.getsource(run.bench_e2e)
        self.assertNotIn('{"trusted": True}', src)
        self.assertIn("grant(", src)


if __name__ == "__main__":
    unittest.main()
