"""The MCP server carries Mickey's latest abilities: muscle memory as a `command` tool, hover and drag, the adaptive
settle instead of a fixed wait, tool annotations, and the client's own protocol version."""
import io
import time
import unittest

from mickey.core.config import Config
from mickey.mcp.server import McpServer, TOOLS
from mickey.platform.fake import FakeApp, FakePlatform, Screen, Widget as W


def _server(apps):
    p = FakePlatform(apps)
    p.hover_s = p.press_s = p.multi_s = 0
    cfg = Config()
    cfg.platform = "fake"
    return McpServer(platform=p, cfg=cfg, out=io.StringIO()), p


def notes():
    return FakeApp("notepad", {
        "main": Screen("main", "Notes", [W("edit", "Text", (20, 60, 500, 300)),
                                         W("button", "Help", (520, 60, 600, 90)),
                                         W("listitem", "Draft", (20, 320, 200, 340)),
                                         W("listitem", "Archive", (20, 360, 200, 380))])}, "main", rect=(100, 80, 800, 500))


def text(r):
    return r["content"][0]["text"]


class Tools(unittest.TestCase):
    def test_every_tool_is_listed_with_annotations(self):
        names = [t["name"] for t in TOOLS]
        self.assertEqual(names, ["observe", "find", "act", "command", "do"])
        ann = {t["name"]: t["annotations"] for t in TOOLS}
        self.assertTrue(ann["observe"]["readOnlyHint"] and ann["find"]["readOnlyHint"])
        for n in ("act", "command", "do"):
            self.assertFalse(ann[n]["readOnlyHint"])
            self.assertTrue(ann[n]["destructiveHint"])
        act = next(t for t in TOOLS if t["name"] == "act")
        self.assertIn("move", act["inputSchema"]["properties"]["type"]["enum"])
        self.assertIn("drag", act["inputSchema"]["properties"]["type"]["enum"])

    def test_the_clients_protocol_version_is_answered_when_supported(self):
        s, _p = _server([])
        for asked, want in (("2025-06-18", "2025-06-18"), ("2025-03-26", "2025-03-26"), ("1999-01-01", "2024-11-05"),
                            (None, "2024-11-05")):
            r = s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": asked}})
            self.assertEqual(r["result"]["protocolVersion"], want)


class Command(unittest.TestCase):
    def test_copy_presses_the_shortcut_for_it(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        r = s._call("command", {"text": "copy"})
        self.assertFalse(r["isError"], text(r))
        self.assertIn({"kind": "key", "combo": "ctrl+c"}, p.events)
        self.assertTrue(text(r).lower().startswith("copy"))

    def test_scroll_down_scrolls(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._call("command", {"text": "scroll down"})
        self.assertTrue(any(e["kind"] == "scroll" and e["dy"] < 0 for e in p.events))

    def test_an_unknown_phrase_is_refused_and_nothing_happens(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        r = s._call("command", {"text": "export the invoice to pdf and email it"})
        self.assertTrue(r["isError"])
        self.assertIn("observe + act", text(r))
        self.assertFalse(any(e["kind"] in ("key", "click", "scroll") for e in p.events))

    def test_a_key_that_could_answer_a_dialog_needs_the_human(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        r = s._call("command", {"text": "press alt+y"})            # Alt+letter can answer a dialog ("Yes")
        self.assertTrue(r["isError"])
        self.assertIn("Needs the human", text(r))
        self.assertFalse(any(e["kind"] == "key" for e in p.events))

    def test_a_stopped_session_runs_no_command(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._on_trip("you moved the mouse")
        r = s._call("command", {"text": "copy"})
        self.assertIn("Stopped by the user", text(r))
        self.assertFalse(any(e["kind"] == "key" for e in p.events))


class HoverAndDrag(unittest.TestCase):
    def test_move_hovers_over_the_element_without_clicking(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._call("observe", {})
        eid = next(e.id for e in s.last.elements if e.name == "Help")
        r = s._call("act", {"type": "move", "target": eid})
        self.assertFalse(any(e["kind"] == "click" for e in p.events), text(r))
        el = next(e for e in s.last.elements if e.name == "Help")
        self.assertEqual(p.cursor_pos(), el.center)

    def test_drag_goes_from_one_element_to_another(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._call("observe", {})
        a = next(e for e in s.last.elements if e.name == "Draft")
        b = next(e for e in s.last.elements if e.name == "Archive")
        s._call("act", {"type": "drag", "target": a.id, "to_target": b.id})
        self.assertEqual(p.cursor_pos(), b.center)

    def test_drag_without_a_drop_target_is_refused(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._call("observe", {})
        a = next(e for e in s.last.elements if e.name == "Draft")
        r = s._call("act", {"type": "drag", "target": a.id})
        self.assertTrue(r["isError"])
        self.assertIn("to_target", text(r))


class Settle(unittest.TestCase):
    def test_an_action_with_no_visible_effect_waits_about_the_old_time_not_longer(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._call("observe", {})
        eid = next(e.id for e in s.last.elements if e.name == "Help")
        t = time.monotonic()
        s._call("act", {"type": "click", "target": eid})
        self.assertLess(time.monotonic() - t, 1.5)


if __name__ == "__main__":
    unittest.main()


class Reuse(unittest.TestCase):
    def _count_reads(self, s):
        n = {"reads": 0}
        orig = s.observer.observe
        def counting(*a, **k):
            n["reads"] += 1
            return orig(*a, **k)
        s.observer.observe = counting
        return n

    def test_an_act_right_after_observe_does_not_read_the_window_again_first(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._call("observe", {})
        eid = next(e.id for e in s.last.elements if e.name == "Help")
        n = self._count_reads(s)
        s._call("act", {"type": "click", "target": eid})
        self.assertEqual(n["reads"], 1)          # only the read after the click

    def test_an_older_read_is_read_again_before_acting(self):
        s, p = _server([notes()])
        p.focus_app = "notepad"
        s._call("observe", {})
        eid = next(e.id for e in s.last.elements if e.name == "Help")
        s._last_ts -= 1.0                        # as if Claude had thought for a second
        n = self._count_reads(s)
        s._call("act", {"type": "click", "target": eid})
        self.assertEqual(n["reads"], 2)          # before and after
