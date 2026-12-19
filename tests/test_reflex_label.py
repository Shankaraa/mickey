"""A reflex whose pixels changed (new theme or scale) may still fire, but only when the text read from the patch is
exactly the control's name, and everything else (place, gate, result check) is unchanged."""

import os
import unittest
from unittest import mock

from PIL import ImageDraw

from mickey.agent import reflex_path
from tests.test_reflex_fire import Base


def recolour(rig):
    """Make the first patch the reflex grabs look different (as a new theme would), and nothing else."""
    real = rig.ag.observer._capture
    calls = {"n": 0}

    def recoloured(rect):
        img = real(rect)
        calls["n"] += 1
        if calls["n"] == 1:
            ImageDraw.Draw(img).rectangle([0, 0, img.width, img.height], fill=(250, 0, 250))
        return img
    return mock.patch.object(rig.ag.observer, "_capture", side_effect=recoloured)


class TestLabelFire(Base):
    def run_with(self, text, conf, env="1"):
        with mock.patch.dict(os.environ, {"MICKEY_REFLEX_LABEL": env}), recolour(self.rig), \
                mock.patch.object(self.rig.ag.observer.ocr, "read_line", return_value=(text, conf)):
            return self.rig.run()

    def test_off_by_default(self):
        with mock.patch.dict(os.environ, {"MICKEY_REFLEX_LABEL": ""}):
            self.assertFalse(reflex_path.label_mode())
        r = self.run_with("Invoices", 0.97, env="")
        self.assertEqual(self.stats.get("mismatch"), 1)
        self.assertNotIn("label_fired", self.stats)

    def test_a_different_look_but_the_same_words_fires(self):
        r = self.run_with("Invoices", 0.97)
        self.assertTrue(r["ok"], r["summary"])
        self.assertIn("muscle memory", r["summary"])
        self.assertEqual(self.stats.get("label_fired"), 1)
        self.assertEqual(self.rig.reads, 0)
        self.assertEqual(self.rig.screen(), self.rig.after_normal)

    def test_other_words_hand_back(self):
        r = self.run_with("Settings", 0.97)
        self.assertEqual(self.stats.get("mismatch"), 1)
        self.assertNotIn("label_fired", self.stats)
        self.assertGreater(self.rig.reads, 0)

    def test_an_unsure_read_hands_back(self):
        self.run_with("Invoices", 0.4)
        self.assertEqual(self.stats.get("mismatch"), 1)

    def test_a_short_name_is_never_trusted_to_a_text_read(self):
        for r in self.rig.ag.reflexes.reflexes(self.rig.sc.app):
            r.label = "Ok"
        self.run_with("Ok", 0.99)
        self.assertNotIn("label_fired", self.stats)

    def test_the_read_failing_hands_back(self):
        with mock.patch.dict(os.environ, {"MICKEY_REFLEX_LABEL": "1"}), recolour(self.rig), \
                mock.patch.object(self.rig.ag.observer.ocr, "read_line", side_effect=RuntimeError("boom")):
            self.rig.run()
        self.assertEqual(self.stats.get("mismatch"), 1)


if __name__ == "__main__":
    unittest.main()
