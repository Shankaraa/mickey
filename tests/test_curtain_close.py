"""The chat history: the arrow, the small x, a click anywhere outside, and the small lock that keeps it as it is."""
import ctypes
import sys
import unittest
from unittest import mock

from tests.test_mic_toggle import _overlay


class TestCurtainClose(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ov = _overlay()                      # one window for the whole class: Tk dislikes being created over and over

    @classmethod
    def tearDownClass(cls):
        try:
            cls.ov.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def setUp(self):
        self.cu = self.ov.curtain
        self.cu.close()
        self.cu.locked = False
        self.cu.messages.clear()
        self.cu.add("you", "open paint")
        self.cu.add("mickey", "On it.")
        self.cu.open()
        self.ov.root.update()

    def test_the_x_and_the_arrow_close_it(self):
        self.assertTrue(self.cu.is_open)
        self.cu.close()
        self.assertFalse(self.cu.is_open)
        self.cu.open()
        self.cu.toggle()
        self.assertFalse(self.cu.is_open)

    def test_the_panel_has_a_small_x_and_a_small_lock(self):
        c = self.cu.g.c
        self.assertTrue(c.find_withtag("cx_close"))
        self.assertTrue(c.find_withtag("cx_lock"))

    def test_a_press_outside_closes_it_but_the_lock_keeps_it(self):
        user32 = ctypes.windll.user32
        with mock.patch.object(self.cu, "_inside", return_value=False), \
                mock.patch.object(user32, "GetAsyncKeyState", return_value=0x8000):
            self.cu._was_down = False
            self.cu.toggle_lock()
            self.assertTrue(self.cu.locked)
            self.cu._watch()                                  # pressed, but locked: stays
            self.assertTrue(self.cu.is_open)
            self.cu.toggle_lock()
            self.assertFalse(self.cu.locked)
            self.cu._was_down = False
            self.cu._watch()                                  # pressed outside, not locked: closes
            self.assertFalse(self.cu.is_open)

    def test_a_press_on_the_chat_or_the_bar_does_not_close_it(self):
        user32 = ctypes.windll.user32
        with mock.patch.object(self.cu, "_inside", return_value=True), mock.patch.object(user32, "GetAsyncKeyState", return_value=0x8000):
            self.cu._was_down = False
            self.cu._watch()
            self.assertTrue(self.cu.is_open)

    def test_an_explicit_close_lets_go_of_the_lock_and_a_locked_chat_never_closes_by_itself(self):
        self.cu.auto = True
        self.cu.toggle_lock()
        self.cu.close_soon(1)
        self.ov.root.after(30, self.ov.root.quit)
        self.ov.root.mainloop()
        self.assertTrue(self.cu.is_open)
        self.cu.close()
        self.assertFalse(self.cu.locked)


if __name__ == "__main__":
    unittest.main()
