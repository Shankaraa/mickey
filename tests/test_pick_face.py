"""One pick: the pointer itself changes its face (listening bars, thinking ring), at the same size as the plain pick."""
import sys
import unittest


@unittest.skipUnless(sys.platform == "win32", "Windows pointer")
class TestPickFace(unittest.TestCase):
    def test_faces_are_cursor_sized_and_the_plain_pick_comes_back(self):
        from mickey.ui import pointer
        img = pointer.led_pick("listening", 0.2, 0.5)
        self.assertEqual(img.size, (pointer.FRAME + 2 * pointer.PAD,) * 2)
        try:
            for face in ("listening", "thinking", "done", "idle"):
                self.assertTrue(pointer.set_face(face, 0.3, 0.5, 1.0), face)
            for always in (False, True):                            # the rim LED: blue, or the aurora while it keeps listening
                self.assertTrue(pointer.set_face("listening", 1.1, 0.5, 1.0, always), always)
            self.assertGreater(pointer.led_power(pointer.LED["listening"], 0.0, 1.0), pointer.led_power(pointer.LED["listening"], 0.0, 0.0))
        finally:
            pointer.restore()


if __name__ == "__main__":
    unittest.main()


class TestEyeFace(unittest.TestCase):
    def test_the_third_eye_has_its_own_pick_face_and_it_differs_from_the_others(self):
        from mickey.ui import pickface
        self.assertIn("eye", pickface.FACES)
        eye = pickface.render("eye", 96)
        self.assertNotEqual(eye.tobytes(), pickface.render("listening", 96).tobytes())
        self.assertNotEqual(eye.tobytes(), pickface.render("idle", 96).tobytes())
