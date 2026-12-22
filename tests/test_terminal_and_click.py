"""Regression tests for typing/executing in a terminal and for click verification.

The field reports that made these tests: mickey typed a command into gnome-terminal but never ran it (verification
said "nothing was typed", so the agent kept retyping instead of pressing Enter), and a click on a nameless tab-list
container counted as success because a small pixel change anywhere in its huge rectangle passed verification.
"""

from unittest import TestCase

from mickey.agent.verify import verify, _is_big_container
from mickey.core.types import Action, Element, Observation, Rect, WindowInfo
from mickey.platform.atspi_bridge import _ROLE, text_range


def _el(i, role, name, rect, value="", focused=False):
    return Element(id=f"e{i}", role=role, name=name, rect=Rect(*rect), value=value, focused=focused)


def _obs(elements, title="groot@host: ~/mickey", app="gnome-terminal-server"):
    win = WindowInfo(handle=1, title=title, app=app, rect=Rect(0, 0, 1000, 700))
    return Observation(window=win, elements=elements, cursor=(0, 0))


class TestAtspiTerminal(TestCase):
    def test_terminal_role_is_mapped(self):
        self.assertEqual(_ROLE.get("terminal"), "terminal")

    def test_page_tab_list_is_a_container_not_a_tab(self):
        # It used to map to "tab", so the planner clicked the giant strip container thinking it was a tab.
        self.assertEqual(_ROLE.get("page tab list"), "list")

    def test_terminal_text_reads_the_tail(self):
        self.assertEqual(text_range("terminal", 12534), (12534 - 200, 12534))
        self.assertEqual(text_range("terminal", 20), (0, 20))

    def test_field_text_reads_the_start(self):
        self.assertEqual(text_range("edit", 500), (0, 200))


class TestTerminalVerify(TestCase):
    def test_type_into_terminal_verified_by_value_change(self):
        prompt = "(base) groot@host:~/mickey$ "
        b = _obs([_el(1, "terminal", "Terminal", (10, 10, 990, 690), value=prompt, focused=True)])
        a = _obs([_el(1, "terminal", "Terminal", (10, 10, 990, 690), value=prompt + "mickeydemo", focused=True)])
        res = verify(Action(type="type", target="e1", text="mickeydemo"), b, a)
        self.assertTrue(res.ok, res.how)

    def test_type_into_terminal_failure_still_detected(self):
        prompt = "(base) groot@host:~/mickey$ "
        b = _obs([_el(1, "terminal", "Terminal", (10, 10, 990, 690), value=prompt, focused=True)])
        a = _obs([_el(1, "terminal", "Terminal", (10, 10, 990, 690), value=prompt, focused=True)])
        res = verify(Action(type="type", target="e1", text="mickeydemo"), b, a)
        self.assertFalse(res.ok)

    def test_enter_after_typing_verified_by_terminal_change(self):
        b = _obs([_el(1, "terminal", "Terminal", (10, 10, 990, 690),
                       value="groot@host:~/mickey$ mickeydemo", focused=True)])
        a = _obs([_el(1, "terminal", "Terminal", (10, 10, 990, 690),
                       value="groot@host:~/mickey$ mickeydemo\nmickeydemo: command not found", focused=True)])
        res = verify(Action(type="key", text="enter"), b, a)
        self.assertTrue(res.ok, res.how)


class TestClickVerifyContainers(TestCase):
    def test_big_tab_list_container_is_not_proven_by_pixels(self):
        win = Rect(0, 0, 1000, 700)
        container = _el(8, "list", "", (10, 10, 990, 690))
        self.assertTrue(_is_big_container(container, _obs([container])))

    def test_small_button_is_not_a_big_container(self):
        button = _el(1, "button", "New Tab", (72, 32, 108, 78))
        self.assertFalse(_is_big_container(button, _obs([button])))

    def test_container_click_with_only_repaint_does_not_verify(self):
        from PIL import Image
        win = Rect(0, 0, 1000, 700)
        b_img = Image.new("RGB", (1000, 700), (30, 30, 30))
        a_img = Image.new("RGB", (1000, 700), (30, 30, 30))
        # A big block repaints inside the container (would have passed the old region_changed check).
        for x in range(460, 540):
            for y in range(330, 370):
                a_img.putpixel((x, y), (200, 200, 200))
        cont = _el(8, "list", "", (10, 10, 990, 690))
        b = _obs([cont])
        a = _obs([cont])
        b.screenshot, a.screenshot = b_img, a_img
        res = verify(Action(type="click", target="e8"), b, a)
        self.assertFalse(res.ok, res.how)
