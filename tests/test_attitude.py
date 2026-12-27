"""The pick's personalities (mickey/ui/attitude.py): the tone changes, the meaning doesn't, and the bar never hears of it."""
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from mickey.app import App
from mickey.core.config import Config
from mickey.ui import attitude, settings

ROOT = Path(__file__).resolve().parent.parent / "mickey"
SAY_BACK = {"sure": "yes", "bye": "Mickey", "dictate": "top dictation"}


def app_with(style):
    cfg = Config()
    cfg.ui.pick_style = style
    posted = []
    app = SimpleNamespace(tk_ui=True, cfg=cfg, ui=SimpleNamespace(post=lambda k, d=None: posted.append((k, d))))
    app._say_at_pointer = lambda *a, **k: App._say_at_pointer(app, *a, **k)
    return app, posted


class Lines(unittest.TestCase):
    def test_every_style_has_every_line_and_they_fit_beside_the_pointer(self):
        known = set(attitude.PLAIN.values()) | {n for _p, n in attitude.HEARD} | {"done", "failed"}
        self.assertEqual(set(attitude.LINES) | {attitude.DEFAULT}, set(attitude.STYLES))
        for style, lines in attitude.LINES.items():
            self.assertEqual(set(lines), known, style)
            for which, options in lines.items():
                for text in options:
                    if which != "hello":                   # that one is in the introduction, where there is room
                        self.assertLessEqual(len(text), attitude.ROOM, text)
                    if which in SAY_BACK:
                        self.assertIn(SAY_BACK[which], text)

    def test_every_plain_line_the_app_says_is_known(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        said = re.findall(r'_say_at_pointer\("([^"]+)"', src) + list(App._GREETINGS)
        self.assertGreater(len(said), 8)
        for text in said:
            self.assertIn(text, attitude.PLAIN)

    def test_friendly_is_exactly_what_it_was(self):
        for text in list(attitude.PLAIN) + ["“open paint”? Say yes and I'll do it.", "anything else"]:
            self.assertEqual(attitude.say("friendly", text), text)

    def test_what_was_heard_is_shortened_but_never_the_ask(self):
        for style in attitude.LINES:
            for plain in ("“{}”? Say yes and I'll do it.", "I heard “{}”. Say it once more?"):
                text = attitude.say(style, plain.format("open the spreadsheet with the numbers from last week"))
                self.assertIn("“op", text)
                self.assertLessEqual(len(text), attitude.ROOM, text)
        self.assertIn("yes", attitude.say("genz", "“" + "word " * 12 + "”? Say yes and I'll do it."))

    def test_unknown_words_and_unknown_styles_pass_through(self):
        self.assertEqual(attitude.say("genz", "The microphone is off."), "The microphone is off.")
        self.assertEqual(attitude.say("pirate", "On it."), "On it.")

    def test_it_does_not_repeat_itself(self):
        self.assertNotEqual(attitude.say("genz", "On it."), attitude.say("genz", "On it."))


class InTheApp(unittest.TestCase):
    def test_only_the_pick_changes(self):
        app, posted = app_with("genz")
        app._say_at_pointer("On it.", "acting", ms=1500)
        kind, d = posted[0]
        self.assertEqual((kind, d["state"], d["ms"]), ("pointer", "acting", 1500))
        self.assertIn(d["text"], attitude.LINES["genz"]["go"])
        users = [p.name for p in ROOT.rglob("*.py") if re.search(r"import .*\battitude\b", p.read_text(encoding="utf-8"))]
        self.assertEqual(sorted(users), ["app.py", "settings.py"])       # not the bar, the chat, the safety gate or the voice

    def test_the_end_of_a_job(self):
        def ends(style, **r):
            app, posted = app_with(style)
            App._pick_ends(app, {"ok": True, "steps": 3, "ms": 5000, "summary": "Opened it", **r})
            return [d["state"] for _k, d in posted]
        self.assertEqual(ends("cheeky"), ["done"])
        self.assertEqual(ends("cheeky", ok=False), ["error"])      # it never cheers for something that failed
        self.assertEqual(ends("cheeky", ms=300), [])               # a scroll needs no applause
        self.assertEqual(ends("cheeky", ok=False, summary="Stopped. You pressed Esc"), [])
        self.assertEqual(ends("friendly"), [])

    def test_it_is_chosen_in_settings_and_needs_no_restart(self):
        self.assertIn("Personality", settings.SECTIONS)
        self.assertNotIn("ui.pick_style", settings.NEEDS_RESTART)


if __name__ == "__main__":
    unittest.main()
