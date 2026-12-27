"""After installing: Home with Launch Mickey, then the bar and the pick introduce themselves, then a note by the clock."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from mickey.app import App
from mickey.ui import bartour, settings
from mickey.ui.tray import SETTINGS, Tray


class Home(unittest.TestCase):
    def test_home_is_what_you_see_first_and_its_shortcuts_lead_somewhere(self):
        self.assertEqual(settings.SECTIONS[0], "Home")
        for _t, _w, section in settings.QUICK:
            self.assertIn(section, settings.SECTIONS)

    def test_it_says_whether_there_is_a_model_to_think_with(self):
        self.assertTrue(settings.brain_ready({"provider": "deepseek"}, True)[0])
        ok, words = settings.brain_ready({"provider": "deepseek"}, False)
        self.assertFalse(ok)
        self.assertIn("add a key", words)
        self.assertTrue(settings.brain_ready({"provider": "ollama"}, False)[0])          # runs here: needs no key


class Bar(unittest.TestCase):
    def test_it_names_itself_first_and_only_points_at_buttons_the_bar_has(self):
        self.assertIn("Mickey bar", bartour.STEPS[0][1])
        self.assertLessEqual({s[0] for s in bartour.STEPS} - {""}, {"mic", "curtain", "lock", "send"})

    def test_there_is_time_to_read_each_line_and_the_whole_is_short(self):
        for s in bartour.STEPS:
            self.assertGreaterEqual(bartour.seconds(s) / len((s[1] + " " + s[2]).split()), 0.3)
        self.assertLess(sum(map(bartour.seconds, bartour.STEPS)), 30)


def _app(needed=True):
    log = []

    def post(kind, d=None):
        log.append(kind)
        if kind == "call":
            d["fn"]()
    ui = SimpleNamespace(root=SimpleNamespace(after=lambda ms, fn: fn()), post=post, dock_show=lambda: log.append("bar up"),
                         bar_places=lambda: ((0, 0, 9, 9), {}), reduce_motion=False)
    app = SimpleNamespace(ui=ui, tour=None, tk_ui=True, tray=SimpleNamespace(notify=lambda t, m: log.append(("note", t, m))), log=log,
                          cfg=SimpleNamespace(ui=SimpleNamespace(pick_style="friendly")))
    for n in ("launch", "show_tour", "_pick_tour", "_where_i_live", "_start_tour"):
        setattr(app, n, (lambda f: lambda *a: f(app, *a))(getattr(App, n)))
    app.show_settings = lambda section="Home": log.append(("window", section))
    app.needed = mock.patch("mickey.ui.intro.needed", return_value=needed)
    return app


class Launch(unittest.TestCase):
    def test_the_first_run_shows_home_and_no_bar_until_launch(self):
        app = _app()
        with app.needed:
            self.assertTrue(app._start_tour())
        self.assertEqual(app.log, [("window", "Home")])

    def _launch(self, app, finished):
        class Bar_:
            def __init__(s, root, box, spots, on_end, still):
                s.on_end = on_end

            def start(s):
                app.log.append("bar speaks")
                s.on_end(finished)

        class Pick:
            def __init__(s, root, on_end, hello=""):
                s.on_end = on_end

            def start(s):
                app.log.append("pick speaks")
                s.on_end()
        with app.needed, mock.patch("mickey.ui.bartour.BarTour", Bar_), mock.patch("mickey.ui.intro.Tour", Pick), \
                mock.patch("mickey.ui.intro.mark_done", lambda: app.log.append("done")):
            app.launch()
        return [x for x in app.log if x != "call"]

    def test_launch_brings_the_bar_then_the_pick_then_the_note(self):
        log = self._launch(_app(), True)
        self.assertEqual(log[:3], ["bar up", "bar speaks", "pick speaks"])
        self.assertEqual(log[3][0], "note")
        self.assertIn("settings", log[3][2])
        self.assertEqual(len(log), 4)

    def test_skip_ends_all_of_it_and_it_does_not_come_back(self):
        log = self._launch(_app(), False)
        self.assertEqual(log[:3], ["bar up", "bar speaks", "done"])
        self.assertEqual(log[3][0], "note")

    def test_later_launch_only_brings_the_bar(self):
        app = _app(needed=False)
        with app.needed:
            app.launch()
        self.assertEqual([x for x in app.log if x != "call"], ["bar up"])

    def test_opening_it_again_while_it_runs_shows_home(self):
        sent = []
        with mock.patch("mickey.app.send_control", side_effect=lambda m, timeout=0: sent.append(m["op"]) or {"ok": True}):
            self.assertEqual(App.run(SimpleNamespace()), 1)
        self.assertEqual(sent, ["status", "settings"])


class Note(unittest.TestCase):
    def test_the_menu_by_the_clock_has_home_and_settings(self):
        t = Tray(on_ask=lambda: None, on_quit=lambda: None, on_settings=lambda: None)
        self.assertIn((SETTINGS, "Home and settings"), t.menu_items())

    def test_without_the_icon_there_is_no_note_and_no_error(self):
        self.assertFalse(Tray(on_ask=lambda: None, on_quit=lambda: None).notify("a", "b"))


class Doctor(unittest.TestCase):
    def test_the_key_it_looks_for_is_a_real_setting(self):
        """`mickey doctor` stopped with an AttributeError on a misspelt setting whenever the general key wasn't set."""
        import re
        from pathlib import Path
        from mickey.core.config import LLMConfig
        src = (Path(__file__).resolve().parents[1] / "mickey" / "cli.py").read_text(encoding="utf-8")
        for name in set(re.findall(r"cfg\.llm\.(\w+)", src)):
            self.assertTrue(hasattr(LLMConfig(), name), name)


if __name__ == "__main__":
    os.environ.setdefault("MICKEY_HOME", tempfile.mkdtemp())
    unittest.main()
