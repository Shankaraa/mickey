"""The fixes from the real Gmail run (20 Dec 2026): no needless approvals, an `open` step, a window to start from,
and no retyping a search that found nothing."""
import unittest

from mickey.agent import launch
from mickey.agent.planner import validate
from mickey.agent.safety import ALLOW, CONFIRM, Gate, GateContext, asked_to_send
from mickey.core.config import SafetyConfig
from mickey.core.types import Action, Element, Observation, Rect, WindowInfo


def _obs(app="chrome.exe", elements=(), title="Inbox - Gmail"):
    win = WindowInfo(handle=1, title=title, app=app, rect=Rect(0, 0, 1000, 800), pid=1, wclass="c")
    return Observation(window=win, elements=list(elements), cursor=(0, 0))


SEARCH = Element(id="e1", role="edit", name="Search mail", rect=Rect(10, 10, 300, 40))
SEND = Element(id="e2", role="button", name="Send", rect=Rect(10, 700, 80, 730))
DELETE = Element(id="e3", role="button", name="Delete", rect=Rect(90, 700, 160, 730))


class TestFewerApprovals(unittest.TestCase):
    def setUp(self):
        self.g = Gate(SafetyConfig())

    def test_enter_in_a_search_box_of_a_new_app_just_runs(self):
        ctx = GateContext(task="reply hi to flipkart mail", user_text="reply hi to flipkart mail", app_known=False,
                          last_action=Action(type="type", target="e1", text="flipkart"))
        self.assertEqual(self.g.check(Action(type="key", text="enter"), _obs(elements=[SEARCH]), ctx).decision, ALLOW)

    def test_typing_a_search_the_model_wrote_just_runs(self):
        ctx = GateContext(task="sorry its flipkart", user_text="sorry its flipkart")
        v = self.g.check(Action(type="type", target="e1", text="from:flipkart order"), _obs(elements=[SEARCH]), ctx)
        self.assertEqual(v.decision, ALLOW)

    def test_send_is_the_task_when_the_user_asked_to_reply(self):
        ctx = GateContext(task="reply hi to the latest mail", user_text="reply hi to the latest mail")
        self.assertEqual(self.g.check(Action(type="click", target="e2"), _obs(elements=[SEND]), ctx).decision, ALLOW)
        self.assertEqual(self.g.check(Action(type="key", text="ctrl+enter"), _obs(elements=[SEND]), ctx).decision,
                         ALLOW)

    def test_send_still_asks_when_nobody_asked_to_send(self):
        ctx = GateContext(task="open the latest mail", user_text="open the latest mail")
        self.assertEqual(self.g.check(Action(type="click", target="e2"), _obs(elements=[SEND]), ctx).decision, CONFIRM)

    def test_delete_always_asks(self):
        ctx = GateContext(task="reply to the mail", user_text="reply to the mail")
        self.assertEqual(self.g.check(Action(type="click", target="e3"), _obs(elements=[DELETE]), ctx).decision,
                         CONFIRM)

    def test_closing_keys_always_ask(self):
        ctx = GateContext(task="reply", user_text="reply", app_known=True)
        self.assertEqual(self.g.check(Action(type="key", text="ctrl+w"), _obs(), ctx).decision, CONFIRM)

    def test_asked_to_send(self):
        self.assertTrue(asked_to_send("reply hi to my amazon delivery mail"))
        self.assertFalse(asked_to_send("open the calculator"))


class TestOpen(unittest.TestCase):
    def test_urls_and_known_apps_only(self):
        self.assertEqual(launch.normalize_url("mail.google.com/mail/u/0/#search/flipkart"),
                         "https://mail.google.com/mail/u/0/#search/flipkart")
        for bad in ("file:///C:/Windows/System32/cmd.exe", "javascript:alert(1)", "cmd /c del x", "C:\\x.exe",
                    "https://a.b/ x"):
            self.assertIsNone(launch.normalize_url(bad), bad)
        self.assertEqual(launch.check_target("notepad"), "")
        self.assertNotEqual(launch.check_target("powershell -c rm"), "")

    def test_planner_accepts_open_without_an_element(self):
        a = validate({"type": "open", "text": "https://mail.google.com/mail/u/0/#search/flipkart"}, _obs())
        self.assertEqual(a.type, "open")
        with self.assertRaises(ValueError):
            validate({"type": "open", "text": "file:///etc/passwd"}, _obs())

    def test_browser_the_user_named_wins(self):
        self.assertEqual(launch.browser_for("reply via my chrome gmail", None)[0], "chrome.exe")
        cur = WindowInfo(handle=1, title="x", app="msedge.exe", rect=Rect(0, 0, 1, 1), pid=1, wclass="c")
        self.assertEqual(launch.browser_for("reply to my mail", cur)[0], "msedge.exe")
        self.assertIsNone(launch.browser_for("reply to my mail", None))

    def test_fallback_window_skips_mickey_and_tiny_windows(self):
        import os

        class P:
            def list_windows(self):
                mk = lambda h, t, pid, w=800: WindowInfo(handle=h, title=t, app="a", rect=Rect(0, 0, w, 600), pid=pid,
                                                         wclass="c")
                return [mk(1, "Mickey", os.getpid()), mk(2, "tip", 5, w=50), mk(3, "Inbox - Gmail", 7)]
        self.assertEqual(launch.fallback_window(P()).handle, 3)


if __name__ == "__main__":
    unittest.main()


class TestOpenAliases(unittest.TestCase):
    def test_planner_program_names_are_accepted(self):
        from mickey.agent import launch
        for name in ("mspaint", "ms-settings:", "winword", "msedge", "wt", "Calc.exe", "Microsoft Paint"):
            self.assertEqual(launch.check_target(name), "", name)
        self.assertNotEqual(launch.check_target("cmd"), "")
        self.assertNotEqual(launch.check_target("C:\\Windows\\system32\\cmd.exe"), "")
