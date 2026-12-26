"""The third eye: the gaze maths, the tracker (with a fake camera), the model download check, and the context hint."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from mickey import eye

SCREEN = (1920, 1080)


def _feats_for(x, y):
    """A fake eye: its 10 features are a simple function of where it looks (what a real eye does, roughly)."""
    u, v = x / SCREEN[0] - 0.5, y / SCREEN[1] - 0.5
    return [0.4 * u, 0.2 * v, 0.1 * v, 0.4 * u + 0.01, 0.2 * v, 0.1 * v, 0.3 * u, 0.2 * v, 0.01 * u, -0.02 * v]


class TestGazeModel(unittest.TestCase):
    def test_nine_dots_teach_it_where_the_eyes_look(self):
        m = eye.GazeModel(SCREEN)
        for (x, y) in eye.calibration_dots(SCREEN):
            m.add(_feats_for(x, y), (x, y))
        self.assertTrue(m.fit())
        err = [np.hypot(*(np.array(m.predict(_feats_for(x, y))) - (x, y))) for x, y in ((400, 300), (1500, 800), (960, 540))]
        self.assertLess(max(err), 120)

    def test_fewer_than_six_points_is_not_a_calibration(self):
        m = eye.GazeModel(SCREEN)
        for (x, y) in eye.calibration_dots(SCREEN)[:4]:
            m.add(_feats_for(x, y), (x, y))
        self.assertFalse(m.fit())

    def test_predictions_stay_on_the_screen(self):
        m = eye.GazeModel(SCREEN)
        for (x, y) in eye.calibration_dots(SCREEN):
            m.add(_feats_for(x, y), (x, y))
        m.fit()
        x, y = m.predict([5.0] * 10)
        self.assertTrue(0 <= x < SCREEN[0] and 0 <= y < SCREEN[1])

    def test_only_numbers_are_saved_and_another_screen_size_means_calibrate_again(self):
        with tempfile.TemporaryDirectory() as d:
            m = eye.GazeModel(SCREEN)
            for (x, y) in eye.calibration_dots(SCREEN):
                m.add(_feats_for(x, y), (x, y))
            p = Path(d) / "c.json"
            m.save(p)
            self.assertNotIn("image", p.read_text().lower())
            self.assertIsNotNone(eye.GazeModel.load(p, SCREEN))
            self.assertIsNone(eye.GazeModel.load(p, (1366, 768)))


class TestTracker(unittest.TestCase):
    def test_it_learns_from_a_fake_camera_and_follows_the_gaze(self):
        gaze = {"xy": (200, 200)}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"MICKEY_HOME": d}):
            t = eye.GazeTracker(SCREEN, source=lambda: _feats_for(*gaze["xy"]))
            t.start()
            for (x, y) in eye.calibration_dots(SCREEN):
                gaze["xy"] = (x, y)
                self.assertTrue(t.look_at(x, y, secs=0.9, skip=0.3))
            self.assertTrue(t.finish_calibration())
            gaze["xy"] = (1500, 800)
            import time
            time.sleep(0.8)
            p = t.point()
            t.stop()
            self.assertIsNotNone(p)
            self.assertLess(abs(p[0] - 1500) + abs(p[1] - 800), 200)
            self.assertIsNone(t.point())                       # stopped: nothing is looked at


class TestModelDownload(unittest.TestCase):
    def test_a_model_that_does_not_match_its_checksum_is_thrown_away(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"MICKEY_HOME": d}):
            with self.assertRaises(eye.EyeUnavailable):
                eye.ensure_model(download=lambda url, dest: dest.write_bytes(b"not the model"))
            self.assertFalse(eye.model_path().exists())
            self.assertFalse(eye.model_path().with_suffix(".part").exists())

    def test_the_pinned_hash_is_the_real_models(self):
        good = b"model"
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"MICKEY_HOME": d}), \
                mock.patch.object(eye, "MODEL_SHA256", hashlib.sha256(good).hexdigest()):
            p = eye.ensure_model(download=lambda url, dest: dest.write_bytes(good))
            self.assertEqual(p.read_bytes(), good)


class TestContext(unittest.TestCase):
    def test_the_context_carries_the_gaze_only_when_the_eye_is_on(self):
        from mickey.perception.observer import Observer
        els = {(960, 540): SimpleNamespace(role="Button", name="Save")}
        p = SimpleNamespace(foreground_window=lambda: None, excluded_windows=set(), cursor_pos=lambda: (5, 5),
                            element_at=lambda x, y: els.get((x, y)))
        o = Observer.__new__(Observer)
        o.p = p
        self.assertIsNone(Observer.snapshot_context(o)["gaze"])
        o.gaze = lambda: (960, 540)
        ctx = Observer.snapshot_context(o)
        self.assertEqual(ctx["gaze"], (960, 540))
        self.assertEqual(ctx["under_gaze"].name, "Save")


@unittest.skipUnless(sys.platform == "win32", "Windows overlay")
class TestEyeInTheBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_mic_toggle import _overlay
        cls.ov = _overlay()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.ov.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def test_the_bar_says_the_camera_is_on_and_off_again(self):
        ov = self.ov
        ov._handle("eye", {"state": "on"})
        self.assertTrue(ov._eye_on)
        self.assertIn("tap to stop", ov._status)
        ov._handle("eye", {"state": "off"})
        self.assertFalse(ov._eye_on)
        self.assertEqual(ov._status, "")
        ov._handle("eye", {"state": "error", "text": "I can't open the camera."})
        self.assertFalse(ov._eye_on)
        self.assertIn("camera", ov._status)

    def test_dragging_the_mic_left_asks_the_app_for_the_eye_and_again_for_off(self):
        ov, calls = self.ov, []
        ov.on_eye = calls.append
        ov._request_eye(True)
        ov._handle("eye", {"state": "on"})
        ov._request_eye(not ov._eye_on)
        ov._handle("eye", {"state": "off"})
        self.assertEqual(calls, [True, False])

    def test_one_tap_on_the_mic_turns_the_third_eye_off(self):
        ov, calls = self.ov, []
        ov.on_eye, ov.on_mic = calls.append, lambda: calls.append("listen")
        ov._handle("eye", {"state": "on"})
        ov._mic_click()
        self.assertEqual(calls, [False])                       # it turned the eye off; it did not start listening
        ov._handle("eye", {"state": "off"})

    def test_without_the_extra_it_says_so_instead_of_doing_nothing(self):
        ov = self.ov
        ov.on_eye = None
        with mock.patch.object(ov, "toast_show") as t:
            ov._request_eye(True)
        self.assertTrue(t.called)


if __name__ == "__main__":
    unittest.main()


class TestSmooth(unittest.TestCase):
    def test_jitter_is_ignored_and_a_real_move_is_followed(self):
        t = eye.GazeTracker(SCREEN, source=lambda: None)
        rng = np.random.default_rng(3)
        cur, seen = (900.0, 500.0), []
        for _ in range(120):                                   # the eyes rest on one place; the estimate wobbles about 20 px
            new = (900 + rng.normal(0, 20), 500 + rng.normal(0, 20))
            cur = t._follow(cur, new, False)
            seen.append(cur)
        seen = np.array(seen)
        self.assertLess(seen.std(axis=0).max(), 12)             # the raw wobble was 20: the dot barely moves
        for _ in range(12):                                     # then the eyes jump across the screen
            cur = t._follow(cur, (1500.0, 800.0), False)
        self.assertLess(abs(cur[0] - 1500) + abs(cur[1] - 800), 200)


class TestLearnFromClicks(unittest.TestCase):
    def _tracker(self, d, gaze):
        t = eye.GazeTracker(SCREEN, source=lambda: _feats_for(*gaze["xy"]))
        t.start()
        for (x, y) in eye.calibration_dots(SCREEN):
            gaze["xy"] = (x, y)
            t.look_at(x, y, secs=0.9, skip=0.3)
        t.finish_calibration()
        return t

    def test_a_click_where_the_eyes_are_teaches_it_and_a_click_elsewhere_does_not(self):
        import time
        gaze = {"xy": (900, 500)}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"MICKEY_HOME": d}):
            t = self._tracker(d, gaze)
            gaze["xy"] = (900, 500)                              # the person now looks at the middle
            time.sleep(1.6)
            self.assertTrue(t.learn_click(910, 510))
            time.sleep(0.5)
            self.assertFalse(t.learn_click(1800, 100))          # the eyes were nowhere near: not learned
            self.assertEqual(len(t.model.learned), 1)
            self.assertEqual(len(t.model.samples), 9)           # the nine dots are untouched
            t.stop()

    def test_the_clicks_are_saved_as_numbers_and_come_back(self):
        import time
        gaze = {"xy": (900, 500)}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"MICKEY_HOME": d}):
            t = self._tracker(d, gaze)
            gaze["xy"] = (900, 500)                              # the person now looks at the middle
            time.sleep(1.6)
            for _ in range(5):
                t._last_learn = 0
                t.learn_click(905, 505)
                time.sleep(0.45)
            t.stop()
            m = eye.GazeModel.load(eye.calibration_path(), SCREEN)
            self.assertGreaterEqual(len(m.learned), 5)
