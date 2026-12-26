"""The batched accessibility read (platform/uia_batch.py): the cached values become the same Elements the walk made."""

import sys
import time
import unittest

from mickey.platform import uia_batch as ub

TYPES = {50000: "ButtonControl", 50004: "EditControl", 50002: "CheckBoxControl", 50033: "PaneControl",
         50030: "DocumentControl"}
ROLES = {"button": "button", "edit": "edit", "checkbox": "checkbox", "pane": "pane", "document": "document"}
NOT_SUPPORTED = object()     # UIA hands back a sentinel object for a property the element doesn't have


def vals(kw):
    base = {ub.NAME: "OK", ub.CONTROL_TYPE: 50000, ub.BOUNDING_RECT: (10.0, 20.0, 80.0, 30.0), ub.IS_OFFSCREEN: False,
            ub.IS_PASSWORD: False, ub.IS_ENABLED: True, ub.HAS_FOCUS: False, ub.AUTOMATION_ID: "okBtn",
            ub.VALUE: NOT_SUPPORTED, ub.TOGGLE_STATE: NOT_SUPPORTED}
    base.update(kw)
    return base


def el(kw=None):
    return ub.element_from_values(vals(kw or {}), TYPES, ROLES)


class TestElementFromValues(unittest.TestCase):
    def test_a_button(self):
        e = el()
        self.assertEqual((e.role, e.name, e.automation_id, e.native_role), ("button", "OK", "okBtn", "button"))
        self.assertEqual((e.rect.left, e.rect.top, e.rect.right, e.rect.bottom), (10, 20, 90, 50))
        self.assertTrue(e.enabled)
        self.assertFalse(e.focused)
        self.assertEqual(e.value, "")
        self.assertEqual(e.source, "a11y")

    def test_no_size_or_offscreen_is_left_out(self):
        self.assertIsNone(el({ub.BOUNDING_RECT: (10.0, 20.0, 0.0, 30.0)}))
        self.assertIsNone(el({ub.BOUNDING_RECT: (10.0, 20.0, 5.0, -1.0)}))
        self.assertIsNone(el({ub.IS_OFFSCREEN: True}))
        self.assertIsNone(el({ub.BOUNDING_RECT: NOT_SUPPORTED}))

    def test_a_password_field_never_carries_its_value(self):
        e = el({ub.CONTROL_TYPE: 50004, ub.IS_PASSWORD: True, ub.VALUE: "hunter2", ub.NAME: "Password"})
        self.assertEqual(e.value, "")
        self.assertEqual(e.extra, {"password": True})

    def test_values_only_for_text_roles(self):
        self.assertEqual(el({ub.CONTROL_TYPE: 50004, ub.VALUE: "hello"}).value, "hello")
        self.assertEqual(el({ub.VALUE: "button text"}).value, "")
        self.assertEqual(len(el({ub.CONTROL_TYPE: 50030, ub.VALUE: "x" * 500}).value), 200)

    def test_checkbox_state(self):
        self.assertEqual(el({ub.CONTROL_TYPE: 50002, ub.TOGGLE_STATE: 1}).value, "on")
        self.assertEqual(el({ub.CONTROL_TYPE: 50002, ub.TOGGLE_STATE: 0}).value, "")
        self.assertEqual(el({ub.CONTROL_TYPE: 50002, ub.TOGGLE_STATE: NOT_SUPPORTED}).value, "")

    def test_unnamed_empty_containers_are_left_out(self):
        self.assertIsNone(el({ub.CONTROL_TYPE: 50033, ub.NAME: ""}))
        self.assertIsNotNone(el({ub.CONTROL_TYPE: 50033, ub.NAME: "Sidebar"}))
        self.assertIsNone(el({ub.CONTROL_TYPE: 99999, ub.NAME: ""}))        # unknown type -> "other", unnamed

    def test_missing_properties_get_safe_defaults(self):
        e = el({ub.NAME: NOT_SUPPORTED, ub.IS_ENABLED: NOT_SUPPORTED, ub.HAS_FOCUS: None,
                  ub.AUTOMATION_ID: NOT_SUPPORTED})
        self.assertEqual((e.name, e.enabled, e.focused, e.automation_id), ("", True, False, ""))


@unittest.skipUnless(sys.platform == "win32", "needs Windows UI Automation")
class TestBatchedMatchesWalk(unittest.TestCase):
    """On a real window, the batched read and the walk return the same elements (the measured case in uia_batch.py)."""

    def test_same_elements_as_the_walk(self):
        try:
            import uiautomation  # noqa: F401
        except ImportError:
            self.skipTest("uiautomation is not installed")
        from mickey.platform.windows import WindowsPlatform
        p = WindowsPlatform()
        wins = [w for w in p.list_windows() if w.app in ("explorer.exe",) and "program manager" not in w.title.lower()]
        if not wins:
            self.skipTest("no File Explorer window to compare on")
        w = wins[0]

        def key(e):
            return (e.role, e.name, e.rect.left, e.rect.top, e.rect.right, e.rect.bottom, e.value, e.enabled)
        p.batched_reads = False
        walk = p.read_tree(w, timeout_ms=5000)
        p.batched_reads = True
        t0 = time.perf_counter()
        bat = p.read_tree(w, timeout_ms=5000)
        self.assertLess(time.perf_counter() - t0, 5.5)
        if not walk:
            self.skipTest("the window had no accessible elements")
        self.assertEqual({key(e) for e in walk}, {key(e) for e in bat})


if __name__ == "__main__":
    unittest.main()
