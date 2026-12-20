"""The brand (docs/BRAND.md): the README's pictures exist, the launch images are the right size, and the pick leans left."""
import re
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class ReadmePictures(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_every_local_image_the_readme_shows_exists(self):
        for src in re.findall(r'<img[^>]*src="([^"]+)"', self.text) + re.findall(r'srcset="([^"]+)"', self.text):
            if src.startswith(("http://", "https://")):
                continue
            self.assertTrue((ROOT / src).is_file(), f"README shows {src}, which is missing")

    def test_the_readme_no_longer_shows_the_old_mascot_art(self):
        for old in ("assets/story.gif", "assets/mascot-states.gif", "assets/mascot/", "assets/banner.svg"):
            self.assertNotIn(old, self.text, old)

    def test_the_header_is_the_hero(self):
        head = self.text.split("</picture>", 1)[0]
        self.assertIn("assets/readme/hero-dark.png", head)
        self.assertIn("assets/readme/hero-light.png", head)

    def test_illustrations_are_labelled_as_illustrations(self):
        self.assertRegex(self.text, r"(?i)illustration.{0,200}not a screen recording")


class LaunchImages(unittest.TestCase):
    def test_sizes(self):
        want = {"hero-light.png": (1600, 290), "hero-dark.png": (1600, 290),
                "how-it-works-light.png": (1600, 800), "how-it-works-dark.png": (1600, 800)}
        for name, size in want.items():
            with Image.open(ROOT / "assets" / "readme" / name) as im:
                self.assertEqual(im.size, size, name)
        with Image.open(ROOT / "assets" / "web" / "social-preview.png") as im:
            self.assertEqual(im.size, (1280, 640), "the social card")

    def test_the_wake_animation_loops_and_stays_light_enough_for_a_readme(self):
        p = ROOT / "assets" / "animation" / "wake.png"
        with Image.open(p) as im:
            self.assertGreater(getattr(im, "n_frames", 1), 40)
            self.assertEqual(im.info.get("loop"), 0)
        self.assertLess(p.stat().st_size, 3_000_000)

    def test_every_clip_and_still_is_there(self):
        clips = ["wake", "wake-up", "listening", "thinking", "sleep"] + [f"to-{s}" for s in
                                                                        ("asking", "done", "error", "stopped", "locked", "fast", "heart")]
        for c in clips:
            for ext in ("png", "webp"):
                p = ROOT / "assets" / "animation" / f"{c}.{ext}"
                self.assertTrue(p.is_file(), p.name)
                with Image.open(p) as im:
                    self.assertGreater(getattr(im, "n_frames", 1), 5, p.name)
        for s in ("off", "awake", "listening", "thinking", "asking", "done", "error", "stopped", "locked", "fast", "heart"):
            with Image.open(ROOT / "assets" / "pick" / f"{s}.png") as im:
                self.assertEqual(im.size, (720, 720), s)
            self.assertTrue((ROOT / "assets" / "pick" / "small" / f"{s}.png").is_file(), s)

    def test_the_old_folders_are_gone(self):
        for rel in ("assets/brand", "assets/demo.gif", "assets/build/src", "assets/build/make_studio.py"):
            self.assertFalse((ROOT / rel).exists(), rel)

    def test_the_build_scripts_and_sources_are_in_the_repo(self):
        for rel in ("assets/build/make_brand.py", "assets/build/glass_pick.py", "assets/build/make_animations.py", "assets/build/make_readme_art.py",
                    "assets/build/make_site_art.py", "assets/build/wordmark.py", "assets/source/pick.svg", "assets/source/m-source.png",
                    "assets/source/pick_shape.png", "assets/source/pick_m.png", "assets/source/mickey-wordmark.png", "assets/README.md", "docs/BRAND.md"):
            self.assertTrue((ROOT / rel).is_file(), rel)


class OldDesignIsGone(unittest.TestCase):
    def test_the_old_mouse_artwork_is_not_in_the_repository(self):
        for rel in ("assets/mascot", "assets/mascot-states.gif", "assets/story.gif", "assets/banner.svg", "assets/icons-contrib",
                    "assets/logo.svg", "assets/linkedin-post.png", "assets/social-preview.svg"):
            self.assertFalse((ROOT / rel).exists(), f"{rel} is old design and should be gone")

    def test_no_source_or_doc_still_describes_the_old_mouse(self):
        words = re.compile(r"pixel mouse|pixel-art mouse|mascot|cocoa fur|chubby little mouse|make_pixel", re.I)
        skip = {"tests/test_brand.py", "docs/BRAND.md"}
        for path in list(ROOT.glob("*.md")) + list((ROOT / "docs").glob("*.md")) + list((ROOT / "mickey").rglob("*.py")) \
                + list((ROOT / ".github").rglob("*.yml")):
            rel = path.relative_to(ROOT).as_posix()
            if rel in skip:
                continue
            self.assertIsNone(words.search(path.read_text(encoding="utf-8", errors="ignore")), rel)


class Wordmark(unittest.TestCase):
    def test_the_word_is_drawn_on_progressively(self):
        import sys
        sys.path.insert(0, str(ROOT / "assets" / "build"))
        import wordmark
        ink = [sum(1 for v in wordmark.word_mask(120, p).getdata() if v > 128) for p in (0.0, 0.3, 0.6, 1.0)]
        self.assertEqual(ink[0], 0)
        self.assertTrue(ink[0] < ink[1] < ink[2] < ink[3], ink)


class PickLeansLeft(unittest.TestCase):
    def test_the_point_of_the_pointer_is_left_of_centre(self):
        from mickey.ui import companion
        self.assertLess(companion.TIP[0], companion.SIZE / 2 - 2)

    def test_the_mark_is_not_clipped_by_the_lean(self):
        from mickey.ui import iconset
        for name in ("mickey_256.png", "idle_80.png"):
            with Image.open(iconset.DIR / name) as im:
                l, t, r, b = im.getchannel("A").getbbox()
                self.assertGreater(l, 0, name); self.assertGreater(t, 0, name)
                self.assertLess(r, im.width + 1, name)


if __name__ == "__main__":
    unittest.main()
