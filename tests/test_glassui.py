"""The overlay's frosted glass (mickey/ui/glassui.py): pure drawing, so it is checked without a display."""
import unittest

from PIL import Image, ImageDraw

from mickey.ui import glassui, iconset


def busy(w, h):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for x in range(0, w, 12):
        d.rectangle([x, 0, x + 5, h], fill=(255, 255, 255))
    return img


class Panel(unittest.TestCase):
    def test_the_panel_has_room_for_its_shadow(self):
        img = glassui.panel(300, 80, "dark", busy(300 + 2 * glassui.SHADOW, 80 + 2 * glassui.SHADOW))
        self.assertEqual(img.size, (300 + 2 * glassui.SHADOW, 80 + 2 * glassui.SHADOW))

    def test_the_glass_frosts_what_is_behind_it(self):
        """Inside the panel the stripes are blurred away; outside the corners they stay sharp (the real desktop)."""
        m = glassui.SHADOW
        img = glassui.panel(300, 80, "dark", busy(300 + 2 * m, 80 + 2 * m)).convert("L")
        inside = [img.getpixel((x, m + 40)) for x in range(m + 40, m + 260)]
        corner = [img.getpixel((x, 1)) for x in range(0, 120)]
        self.assertLess(max(inside) - min(inside), 40, "the glass is frosted")
        self.assertGreater(max(corner) - min(corner), 150, "outside the panel the desktop shows as it is")

    def test_without_a_backdrop_it_still_draws(self):
        for theme in ("dark", "light"):
            img = glassui.panel(200, 60, theme, None)
            self.assertEqual(img.mode, "RGB")

    def test_dark_glass_is_dark_and_light_glass_is_light(self):
        m = glassui.SHADOW
        back = Image.new("RGB", (200 + 2 * m, 60 + 2 * m), (128, 128, 128))
        dark = glassui.panel(200, 60, "dark", back).convert("L").getpixel((m + 100, m + 45))
        light = glassui.panel(200, 60, "light", back).convert("L").getpixel((m + 100, m + 45))
        self.assertLess(dark, 90)
        self.assertGreater(light, 190)

    def test_colour_at_reads_the_glass(self):
        img = Image.new("RGB", (20, 20), (10, 20, 30))
        self.assertEqual(glassui.colour_at(img, (0, 0, 10, 10)), "#0a141e")


class Parts(unittest.TestCase):
    def test_buttons_are_rounded_and_see_through_at_the_corners(self):
        for primary in (True, False):
            b = glassui.pill_button(120, 32, "dark", primary)
            self.assertEqual(b.size, (120, 32))
            self.assertEqual(b.getpixel((0, 0))[3], 0)
            self.assertEqual(b.getpixel((60, 16))[3], 255 if primary else 235)

    def test_number_chip(self):
        self.assertEqual(glassui.number_chip(3, 22, "light").size, (22, 22))


class Motion(unittest.TestCase):
    def test_what_was_heard_flows_in_word_by_word(self):
        s = "open the march report"
        self.assertEqual(glassui.reveal(s, 0), "")
        self.assertEqual(glassui.reveal(s, 2), "open the")
        self.assertEqual(glassui.reveal(s, 99), s)

    def test_the_voice_bars_follow_the_level_and_never_go_flat(self):
        quiet = glassui.wave(0.0, 1.0)
        loud = glassui.wave(1.0, 1.0)
        self.assertEqual(len(quiet), 5)
        self.assertTrue(all(v >= 0.16 for v in quiet))
        self.assertGreater(sum(loud), sum(quiet) * 2)
        self.assertTrue(all(0 <= v <= 1 for v in loud))


class GlassIcons(unittest.TestCase):
    def test_every_state_has_a_glass_pick(self):
        for state, name in iconset.GLASS_FOR_STATE.items():
            for px in iconset.GLASS_SIZES:
                p = iconset.DIR / "glass" / f"{name}_{px}.png"
                self.assertTrue(p.is_file(), p.name)
                with Image.open(p) as im:
                    self.assertEqual(im.size, (px, px))


if __name__ == "__main__":
    unittest.main()
