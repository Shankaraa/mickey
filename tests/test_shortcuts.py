"""Built-in muscle memory (agent/shortcuts.py): everyday shortcuts and right-click run at once, only where they mean the
request, and only when the safety gate fully allows them."""

import tempfile
import unittest

from mickey.agent import instant, shortcuts
from mickey.agent.loop import Task
from mickey.agent.safety import ALLOW, DENY_KEYS, RISKY_KEYS, Gate, GateContext
from mickey.core.types import Action, Observation, Rect, WindowInfo
from mickey.platform.base import parse_combo
from pathlib import Path
import ast

PLATFORM = Path(__file__).resolve().parents[1] / "mickey" / "platform"


def _keys(module: str, name: str) -> set:
    """The keys of a key table in a platform adapter, read from its source (each adapter only imports on its own OS)."""
    tree = ast.parse((PLATFORM / module).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(tg, "id", None) == name for tg in node.targets):
            return {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
    raise AssertionError(f"{name} not found in {module}")
from tests.test_instant import Rig


def steps(text, app="notepad.exe", osn="windows", **kw):
    p = instant.parse(text, app=app, osn=osn, **kw)
    return None if p is None else p.steps


class TestBook(unittest.TestCase):
    def test_every_entry_parses_is_pressable_and_is_allowed_by_the_gate(self):
        win_keys, x_keys = _keys("windows.py", "VK"), _keys("linux.py", "_X_KEYSYM")
        gate = Gate()
        win = WindowInfo(handle=1, title="Untitled - Notepad", app="notepad.exe", rect=Rect(0, 0, 800, 600))
        obs = Observation(window=win, elements=[], cursor=(10, 10))
        ctx = GateContext(task="x", user_text="x", app_known=False)
        for scope, combo, caption, rx in shortcuts.BOOK:
            parts = parse_combo(combo)
            norm = "+".join(parts)
            self.assertNotIn(norm, RISKY_KEYS, combo)
            self.assertNotIn(norm, DENY_KEYS, combo)
            for k in parts:
                fkey = k[0] == "f" and k[1:].isdigit()
                plain = len(k) == 1 and k.isalnum()
                if scope != "linux":                      # Windows presses it by virtual-key code
                    self.assertTrue(k in win_keys or plain or fkey, (combo, k))
                if scope != "windows":                    # Linux presses it by X keysym
                    self.assertTrue(k in x_keys or plain or fkey, (combo, k))
            v = gate.check(Action("key", text=combo, source="instant"), obs, ctx)
            self.assertEqual(v.decision, ALLOW, (combo, v.reason))
            self.assertFalse(instant._may_answer_dialog(combo), combo)

    def test_nothing_that_closes_deletes_or_locks_is_in_the_book(self):
        combos = {"+".join(parse_combo(c)) for _, c, _, _ in shortcuts.BOOK}
        for bad in ("alt+f4", "ctrl+w", "delete", "shift+delete", "ctrl+q", "super+l", "super+r", "super+x",
                    "ctrl+shift+esc", "ctrl+d", "ctrl+j", "enter"):
            self.assertNotIn(bad, combos)


class TestMeaning(unittest.TestCase):
    def test_editing(self):
        self.assertEqual(steps("copy"), [("key", "ctrl+c")])
        self.assertEqual(steps("Please copy that."), [("key", "ctrl+c")])
        self.assertEqual(steps("paste it here"), [("key", "ctrl+v")])
        self.assertEqual(steps("select all"), [("key", "ctrl+a")])
        self.assertEqual(steps("save the file"), [("key", "ctrl+s")])
        self.assertEqual(steps("go to the top"), [("key", "ctrl+home")])

    def test_redo_follows_the_platform(self):
        self.assertEqual(steps("redo"), [("key", "ctrl+y")])
        self.assertEqual(steps("redo", osn="linux"), [("key", "ctrl+shift+z")])

    def test_a_shortcut_is_only_used_where_it_means_the_request(self):
        self.assertEqual(steps("bold"), [("key", "ctrl+b")])
        self.assertIsNone(steps("bold", app="chrome.exe"))                         # Ctrl+B is not bold in a browser
        self.assertEqual(steps("new window", app="chrome.exe"), [("key", "ctrl+n")])
        self.assertEqual(steps("new folder", app="explorer.exe"), [("key", "ctrl+shift+n")])
        self.assertIsNone(steps("new folder"))                                    # not in Notepad
        self.assertEqual(steps("rename it", app="explorer.exe"), [("key", "f2")])
        self.assertEqual(steps("go back", app="explorer.exe"), [("key", "alt+left")])
        self.assertEqual(steps("reopen the closed tab", app="msedge.exe"), [("key", "ctrl+shift+t")])

    def test_terminals_never_get_copy_or_paste(self):
        for t in ("copy", "paste", "select all", "save"):
            self.assertIsNone(steps(t, app="WindowsTerminal.exe"), t)
        self.assertEqual(steps("show the desktop", app="WindowsTerminal.exe"), [("key", "super+d")])

    def test_desktop_shortcuts_follow_the_os(self):
        self.assertEqual(steps("show the desktop"), [("key", "super+d")])
        self.assertEqual(steps("snap this window left"), [("key", "super+left")])
        self.assertEqual(steps("take a screenshot"), [("key", "super+shift+s")])
        self.assertEqual(steps("take a screenshot", osn="linux"), [("key", "printscreen")])
        self.assertEqual(steps("minimize this window", osn="linux"), [("key", "super+h")])
        self.assertIsNone(steps("show the desktop", osn="linux"))

    def test_right_click_and_the_menu_after_it(self):
        self.assertEqual(steps("right click"), [("right_click", None)])
        self.assertEqual(steps("right-click here"), [("right_click", None)])
        self.assertEqual(steps("copy", menu_open=True), [("key", "esc"), ("key", "ctrl+c")])
        self.assertEqual(steps("rename", app="explorer.exe", menu_open=True), [("key", "esc"), ("key", "f2")])

    def test_longer_requests_still_go_to_the_model(self):
        for t in ("copy the invoice number into the email", "save it as a PDF", "paste the address into the To field",
                  "right click the Save button", "rename the file to report.txt", "open the settings",
                  "print three copies", "maximize Excel", "bold the second line"):
            self.assertIsNone(steps(t), t)

    def test_table_lists_this_os_only(self):
        rows = shortcuts.table("windows")
        self.assertTrue(any(k == "super+d" for _, k, _ in rows))
        self.assertFalse(any(w == "Linux desktop" for w, _, _ in rows))
        self.assertTrue(any(k == "right-click" for _, k, _ in rows))


class TestRuns(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.rig = Rig(self._td.name)
        self.ag = self.rig.ag

    def tearDown(self):
        self.rig.close()
        self._td.cleanup()

    def test_copy_runs_with_no_screen_read_and_no_model(self):
        r = self.ag.run(Task("copy"))
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.rig.reads, 0)
        self.assertEqual([e["combo"] for e in self.rig.events("key")], ["ctrl+c"])

    def test_right_click_where_the_pointer_is_then_copy_closes_the_menu_first(self):
        win = self.ag.p.foreground_window()
        x, y = win.rect.center
        self.ag.p.move_to(x, y)
        r = self.ag.run(Task("right click here"))
        self.assertTrue(r["ok"], r)
        clicks = [e for e in self.rig.events("click") if e.get("button") == "right"]
        self.assertEqual(len(clicks), 1)
        self.assertEqual(self.rig.reads, 0)
        self.ag.run(Task("copy"))
        self.assertEqual([e["combo"] for e in self.rig.events("key")], ["esc", "ctrl+c"])
        self.ag.run(Task("copy"))                                  # the menu is gone now: no second Esc
        self.assertEqual([e["combo"] for e in self.rig.events("key")], ["esc", "ctrl+c", "ctrl+c"])


if __name__ == "__main__":
    unittest.main()
