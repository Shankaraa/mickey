"""First run (mickey/firstrun.py): the dry run never acts, and setup asks, explains, and saves safely."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class _Home(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.home = Path(self._td.name)
        self._env = mock.patch.dict(os.environ, {"MICKEY_HOME": self._td.name, "MICKEY_CONFIG": str(self.home / "config.json"),
                                                 "MICKEY_PLATFORM": "fake"})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._td.cleanup()


def _erp(state="main"):
    from mickey.platform.fake import FakePlatform
    p = FakePlatform()
    p.focus_app, p.state["acmeerp.exe"] = "acmeerp.exe", state
    return p


def _agent(platform, rules, make=None):
    from mickey import cli
    from mickey.core.scripted_llm import ScriptedLLM
    agent, store, _, _ = (make or cli._shell_agent)(platform=platform, llm=ScriptedLLM(rules), tweak=cli._offline)
    agent.motion_ms = lambda d: 0
    return agent, store


def _rules(name):
    from mickey.bench.scenarios import scenarios
    return {s.name: s for s in scenarios()}[name].rules


class DryRunTest(_Home):
    def test_plans_and_shows_the_first_action_on_the_real_window_and_changes_nothing(self):
        from mickey.firstrun import DryRunPlatform, dry_run
        real = _erp()
        plat = DryRunPlatform(real)
        agent, store = _agent(plat, _rules("export_INV-1001"))
        try:
            rep = dry_run(agent, plat, "export invoice INV-1001 as pdf", agent.observer.snapshot_context())
        finally:
            store.close()
        self.assertTrue(rep.ok, rep.lines())
        self.assertEqual(real.state["acmeerp.exe"], "main", "the app must be exactly where it was")
        self.assertIsNotNone(rep.first_step["target_rect"])
        self.assertTrue(rep.first_step["desc"])
        self.assertEqual(rep.blocked_input, 0, "the kill switch stops it before any input is even attempted")
        text = "\n".join(rep.lines())
        self.assertIn("Nothing was clicked or typed", text)
        self.assertIn("First action:", text)
        self.assertFalse(agent.kill.tripped, "the dry run leaves the kill switch clear for the next task")

    def test_the_platform_lock_holds_even_if_the_kill_switch_does_not(self):
        from mickey.firstrun import DryRunPlatform, dry_run
        real = _erp()
        plat = DryRunPlatform(real)
        agent, store = _agent(plat, _rules("export_INV-1001"))
        agent.kill.trip = lambda reason: None          # lock 2 fails: the agent goes on to act
        try:
            dry_run(agent, plat, "export invoice INV-1001 as pdf", agent.observer.snapshot_context())
        finally:
            store.close()
        self.assertEqual(real.state["acmeerp.exe"], "main")
        self.assertGreater(len(plat.blocked), 0)
        self.assertTrue(all(name in ("click", "type_text", "key", "scroll", "drag", "path", "move_to",
                                     "act_on_element", "focus_window", "set_input_lock") for name, _, _ in plat.blocked))

    def test_a_risky_first_step_is_reported_as_would_ask_and_declined(self):
        from mickey.firstrun import DryRunPlatform, dry_run
        real = _erp("invoice_1001")
        plat = DryRunPlatform(real)
        rules = [(r"delete", r"Invoice", {"type": "click", "name": r"Delete", "reason": "Delete the invoice"})]
        agent, store = _agent(plat, rules)
        try:
            rep = dry_run(agent, plat, "delete invoice INV-1001", agent.observer.snapshot_context())
        finally:
            store.close()
        self.assertEqual(real.state["acmeerp.exe"], "invoice_1001")
        self.assertTrue(rep.would_ask, rep.lines())
        self.assertIn("Would ask you first", "\n".join(rep.lines()))

    def test_typed_text_is_never_kept_in_the_record(self):
        from mickey.firstrun import DryRunPlatform
        plat = DryRunPlatform(_erp())
        plat.type_text("hunter2", secret=True, guard=lambda: None)
        self.assertEqual(plat.blocked, [("type_text", ("<7 characters>",), {"secret": True})])

    def test_reads_pass_through_to_the_real_platform(self):
        from mickey.firstrun import DryRunPlatform
        real = _erp()
        plat = DryRunPlatform(real)
        self.assertEqual(plat.name, real.name)
        self.assertEqual(plat.foreground_window().app, real.foreground_window().app)

    def test_cli_dry_run_prints_the_report(self):
        from mickey import cli
        real = _erp()
        out = io.StringIO()
        made = {}
        original = cli._shell_agent

        def shell_agent(platform=None, **kw):
            made["agent"] = _agent(platform, _rules("export_INV-1001"), make=original)
            return made["agent"][0], made["agent"][1], platform, None
        with mock.patch("mickey.platform.get_platform", return_value=real), \
                mock.patch.object(cli, "_shell_agent", shell_agent), \
                mock.patch("sys.stdout", out):
            code = cli.main(["dry-run", "--no-show", "export", "invoice", "INV-1001", "as", "pdf"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("First action:", out.getvalue())
        self.assertEqual(real.state["acmeerp.exe"], "main")


class SetupTest(_Home):
    def _run(self, answers, secret="", **kw):
        from mickey.firstrun import setup
        it = iter(answers)
        out = io.StringIO()
        code = setup(ask=lambda prompt: next(it), secret=lambda prompt: secret, out=out, **kw)
        return code, out.getvalue()

    def test_enter_everywhere_runs_the_keyless_demo_and_explains_privacy_first(self):
        ran = []
        code, out = self._run([""], run_demo=lambda: ran.append("demo") or 0)
        self.assertEqual((code, ran), (0, ["demo"]))
        self.assertIn("What leaves this computer", out)
        self.assertFalse((self.home / "config.json").exists(), "the demo changes no settings")

    def test_a_hosted_model_saves_the_key_privately_and_never_prints_it(self):
        from mickey.core.llm import LLMError
        from mickey.core.providers import PROVIDERS
        n = list(PROVIDERS).index("deepseek") + 1
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}), \
                mock.patch("mickey.core.llm.LLMClient.list_models", side_effect=LLMError("offline")):
            code, out = self._run([str(n), "n"], secret="sk-test-123")
            self.assertEqual(os.environ["DEEPSEEK_API_KEY"], "sk-test-123")
        self.assertEqual(code, 0)
        self.assertNotIn("sk-test-123", out)
        env = (self.home / ".env").read_text(encoding="utf-8")
        self.assertIn("DEEPSEEK_API_KEY=sk-test-123", env)
        cfg = json.loads((self.home / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["llm"]["base_url"], PROVIDERS["deepseek"].base_url)

    def test_saving_a_key_again_replaces_it_and_keeps_other_lines(self):
        from mickey.firstrun import save_key
        f = self.home / ".env"
        f.write_text("OTHER=1\nDEEPSEEK_API_KEY=old\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {}):
            save_key("DEEPSEEK_API_KEY", "new", f)
        self.assertEqual(f.read_text(encoding="utf-8"), "OTHER=1\nDEEPSEEK_API_KEY=new\n")

    def test_a_local_model_needs_no_key_and_offers_the_dry_run(self):
        from mickey.core.providers import PROVIDERS
        n = list(PROVIDERS).index("ollama") + 1
        ran = []
        with mock.patch("mickey.core.llm.LLMClient.list_models", return_value=["qwen3:8b"]):
            code, out = self._run([str(n), ""], secret="should-not-be-asked", run_dry=lambda: ran.append("dry") or 0)
        self.assertEqual(ran, ["dry"])
        self.assertIn("No key needed", out)
        self.assertIn("nothing leaves this computer", out)

    def test_a_wrong_answer_falls_back_to_the_demo(self):
        ran = []
        code, out = self._run(["banana"], run_demo=lambda: ran.append("demo") or 0)
        self.assertEqual(ran, ["demo"])


if __name__ == "__main__":
    unittest.main()
