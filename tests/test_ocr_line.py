"""Line reads are kept at a height the OCR engine is quick at."""

import unittest

from PIL import Image

from mickey.perception.ocr import LINE_H, fit_line_height


class TestFitLineHeight(unittest.TestCase):
    def test_small_crops_are_left_alone(self):
        im = Image.new("RGB", (60, 28))
        self.assertIs(fit_line_height(im), im)

    def test_tall_crops_are_scaled_down_keeping_their_shape(self):
        out = fit_line_height(Image.new("RGB", (160, 48)))
        self.assertEqual(out.size, (round(160 * LINE_H / 48), LINE_H))

    def test_very_thin_result_is_never_empty(self):
        out = fit_line_height(Image.new("RGB", (4, 100)))
        self.assertGreaterEqual(out.width, 8)


class TestEngineIfInstalled(unittest.TestCase):
    def test_a_tall_label_is_still_read_and_quickly(self):
        try:
            from mickey.perception.ocr import RapidOcr
            eng = RapidOcr()
        except Exception:
            self.skipTest("rapidocr is not installed")
        import time
        from PIL import ImageDraw, ImageFont
        try:
            font = ImageFont.truetype("segoeui.ttf", 30)
        except OSError:
            self.skipTest("no test font")
        im = Image.new("RGB", (200, 60), (240, 240, 240))
        ImageDraw.Draw(im).text((10, 10), "Settings", fill=(20, 20, 20), font=font)
        eng.read_line(im, fit=True)
        t0 = time.perf_counter()
        text, _ = eng.read_line(im, fit=True)
        self.assertTrue(text.lower().startswith("se"), text)      # accuracy is measured in the research, not here
        self.assertLess((time.perf_counter() - t0) * 1000, 150)      # the slow path would be ~300 ms


if __name__ == "__main__":
    unittest.main()
