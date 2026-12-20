"""The icon set: every app state has an icon, the files are real RGBA pixel art, and a missing icon never breaks the UI."""
import unittest
from pathlib import Path

from PIL import Image

from mickey.ui import iconset, theme


class IconFiles(unittest.TestCase):
    def test_every_state_maps_to_a_real_icon(self):
        for state in theme.STATES:
            name = iconset.FOR_STATE.get(state)
            self.assertIn(name, iconset.NAMES, f"state {state!r} has no icon mapping")
        for name in iconset.NAMES:
            for px in iconset.SIZES:
                p = iconset.path(name, px)
                self.assertIsNotNone(p, f"missing icon {name} at {px}px")
                with Image.open(p) as im:
                    self.assertEqual(im.mode, "RGBA")
                    self.assertEqual(im.size, (px, px))
                    self.assertIsNotNone(im.getbbox(), f"{name}_{px} is empty")

    def test_app_icon_files(self):
        self.assertTrue(iconset.app_icon_ico().is_file())
        with Image.open(iconset.DIR / "mickey_256.png") as im:
            self.assertEqual(im.size, (256, 256))

    def test_the_pointer_sprites_and_app_icon_are_the_pick(self):
        from mickey.ui import companion
        for mood in ("busy", "ask", "done"):
            with Image.open(iconset.DIR / f"cursor_{mood}.png") as im:
                self.assertEqual(im.size, (companion.SIZE, companion.SIZE), mood)
                self.assertEqual(im.mode, "RGBA")
        with Image.open(iconset.app_icon_ico()) as ico:
            self.assertTrue({(16, 16), (32, 32), (256, 256)} <= set(ico.info.get("sizes", {(256, 256)})))

    def test_the_brand_sources_the_build_script_needs_are_in_the_repo(self):
        root = Path(__file__).resolve().parents[1]
        for rel in ("assets/brand/pick.svg", "assets/brand/m-source.png", "assets/build/make_brand.py", "docs/BRAND.md"):
            self.assertTrue((root / rel).is_file(), rel)

    def test_unknown_names_are_safe(self):
        self.assertIsNone(iconset.path("nope", 32))
        self.assertIsNone(iconset.load("nope", 32))

    def test_icons_are_shipped_with_the_package(self):
        text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("icons/*.png", text)
        self.assertIn("icons/*.ico", text)


class IconsInTk(unittest.TestCase):
    def test_photoimages_load(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as e:  # no display on this machine
            self.skipTest(f"no Tk display: {e}")
        try:
            iconset._cache.clear()
            for name in iconset.NAMES:
                img = iconset.load(name, 32)
                self.assertIsNotNone(img, name)
                self.assertEqual(img.width(), 32)
        finally:
            root.destroy()
            iconset._cache.clear()


if __name__ == "__main__":
    unittest.main()


class IconCacheAcrossRoots(unittest.TestCase):
    def test_new_root_gets_fresh_images(self):
        try:
            import tkinter as tk
            r1 = tk.Tk()
        except Exception as e:
            self.skipTest(f"no Tk display: {e}")
        a = iconset.load("idle", 32)
        r1.destroy()
        r2 = tk.Tk()
        try:
            b = iconset.load("idle", 32)
            lab = tk.Label(r2, image=b)       # would raise "image pyimageN doesn't exist" with a stale cache
            lab.pack()
            r2.update()
            self.assertIsNot(a, b)
        finally:
            r2.destroy()
