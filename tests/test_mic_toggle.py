"""The bar's mic turns blue the moment listening starts and plain again the moment it stops: tap, tap again, drag-up, tap off."""
import gc
import ctypes
import sys
import unittest


def _overlay():
    if sys.platform != "win32":
        raise unittest.SkipTest("needs the Windows overlay")
    ctypes.windll.user32.SetWindowDisplayAffinity = lambda *a: 1
    try:
        from mickey.core.config import UIConfig
        from mickey.platform import get_platform
        from mickey.ui.overlay import Overlay
        ov = Overlay(UIConfig(), get_platform())
        ov.dock_show()
        ov.root.update()
        return ov
    except Exception as e:  # noqa: BLE001 -- no display
        raise unittest.SkipTest(f"no display: {e}")


# The windows made here leave Tk objects behind. If Python frees them on another thread, each one can block it for a second.
def tearDownModule():
    gc.collect()


class TestMicToggle(unittest.TestCase):
    def setUp(self):
        self.ov = _overlay()
        self.calls = []
        self.ov.on_mic = lambda: self.calls.append("mic")
        self.ov.on_lock = lambda m: self.calls.append(m)

    def tearDown(self):
        try:
            self.ov.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def test_tap_turns_blue_at_once_and_a_second_tap_turns_it_off_at_once(self):
        self.ov._mic_click()
        self.assertEqual(self.ov._bar_icon, "listening")
        self.ov._mic_click()
        self.assertEqual(self.ov._bar_icon, "idle")
        self.assertEqual(self.calls, ["mic", "mic"])

    def test_hearing_its_name_makes_the_bar_glow_until_it_is_told_or_the_time_is_up(self):
        self.ov._handle("always", {"on": True, "mode": "listen"})
        self.assertIsNone(self.ov.bar_g._glow)
        self.ov._handle("awake", {"on": True, "ms": 60000})
        self.assertIsNotNone(self.ov.bar_g._glow)
        self.ov._handle("words", {"text": "open the calculator and then add all of these long numbers together please"})
        self.ov._paint_bar(self.ov.BAR_W_WIDE)
        self.assertIsNotNone(self.ov.bar_g._glow)
        self.ov._handle("awake", {"on": False, "ms": 0})
        self.assertIsNone(self.ov.bar_g._glow)
        self.ov._handle("awake", {"on": True, "ms": 1})
        import time
        time.sleep(0.05)
        self.ov.root.update()
        self.assertIsNone(self.ov.bar_g._glow)

    def test_alt_f4_puts_the_bar_away_and_it_comes_back(self):
        hwnd = int(self.ov.bar.wm_frame(), 16)
        ctypes.windll.user32.SendMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)          # WM_CLOSE, what Alt+F4 sends
        self.ov.root.update()
        self.assertTrue(self.ov.bar.winfo_exists())
        self.assertFalse(self.ov.docked)
        self.ov._handle("bar", {"at": (0, 0)})
        self.assertTrue(self.ov.docked)

    def test_listening_that_ends_by_itself_turns_the_blue_off(self):
        self.ov._handle("state", {"state": "listening", "text": "Listening"})
        self.ov.root.update()
        self.assertEqual(self.ov._bar_icon, "listening")
        self.ov._handle("idle", {})
        self.ov.root.update()
        self.assertEqual(self.ov._bar_icon, "idle")

    def test_drag_up_listening_is_turned_off_by_one_tap(self):
        self.ov._request_mode("listen")
        self.assertEqual(self.ov._lock_state(), "listen")
        self.ov._handle("state", {"state": "listening", "text": "Listening"})
        self.ov.root.update()
        self.ov._mic_click()
        self.assertEqual(self.ov._lock_state(), "off")
        self.assertEqual(self.ov._bar_icon, "idle")
        self.assertEqual(self.calls[-1], "off")


if __name__ == "__main__":
    unittest.main()
