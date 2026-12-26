"""The chat above the bar opens for one thing by itself: your own words, while they are too long for the bar."""
import gc
import unittest

LONG = ("open the browser and find the cheapest train from here to the coast on friday evening and then write the times and "
        "the prices into a new document and save it with the name of the town")


def tearDownModule():
    gc.collect()


class TestChatStaysShut(unittest.TestCase):
    def setUp(self):
        from tests.test_mic_toggle import _overlay
        self.ov = _overlay()
        self.sent = []
        self.ov.on_submit = self.sent.append

    def tearDown(self):
        try:
            self.ov.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def _do(self, kind, **d):
        self.ov._handle(kind, d)
        self.ov.root.update()

    def test_nothing_mickey_says_opens_it(self):
        self._do("done", summary="Done: scroll up, then scroll down. (instant, 615.9 ms)", ok=True, ms=799)
        self.assertEqual(self.ov.entry.get(), "Scroll up, then scroll down.")
        self._do("done", summary=LONG, ok=True, ms=90000)
        self._do("error", text=LONG)
        self._do("toast", text=LONG, ok=False)
        self._do("state", state="acting", text=LONG)
        self._do("step", desc=LONG)
        self._do("confirm", desc="Delete the file", reason=LONG)
        self._do("plan", summary=LONG, steps=[1, 2, 3])
        self.assertFalse(self.ov.curtain.is_open)
        self.assertIn(("mickey", LONG), self.ov.curtain.messages)            # it is all there when you open it

    def test_a_question_keeps_the_keys_that_answer_it_in_sight(self):
        self._do("confirm", desc="Delete the file called quarterly numbers", reason=LONG)
        shown = self.ov.entry.get()
        self.assertTrue(shown.startswith("Delete the file"), shown)
        self.assertTrue(shown.endswith("Enter = do it · Esc = no"), shown)
        self.assertLessEqual(self.ov._measure(self.ov.f_bar, shown), self.ov.entry.winfo_width())

    def test_short_words_stay_in_the_bar(self):
        self._do("words", text="open the calculator")
        self._do("heard", text="open the calculator and add them", run=False)
        self.assertFalse(self.ov.curtain.is_open)

    def test_a_huge_sentence_opens_it_with_only_that_sentence(self):
        self._do("done", summary="Something from before", ok=True, ms=10)
        words = LONG.split()
        opened = []
        for n in range(3, len(words) + 1, 3):
            self._do("words", text=" ".join(words[:n]))
            opened.append(self.ov.curtain.is_open)
        self.assertFalse(opened[0])
        self.assertTrue(opened[-1])
        self.assertEqual(self.ov.curtain._lines(), [("draft", " ".join(words[:n]))])
        self._do("heard", text=LONG, run=False)
        self.ov._submit()
        self.assertEqual(self.sent, [LONG])
        self.assertEqual(self.ov.curtain._lines(), [("you", LONG)])
        self.assertIsNotNone(self.ov.curtain._close_after)                    # and it goes away again

    def test_opened_by_you_it_has_everything(self):
        self._do("done", summary="Something from before", ok=True, ms=10)
        self.ov.curtain.toggle()
        self.assertTrue(self.ov.curtain.is_open)
        self.assertEqual(self.ov.curtain._lines(), [("mickey", "Something from before")])


if __name__ == "__main__":
    unittest.main()
