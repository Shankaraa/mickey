"""Commands about the thing in front of you, with no language model: what the words mean, and what is refused."""
import types
import unittest

from mickey.agent import direct, instant, phrases
from mickey.core.types import Element, Rect


def el(i, role, name, x=0, y=0, w=100, h=20):
    return Element(id=f"e{i}", role=role, name=name, rect=Rect(x, y, x + w, y + h))


class Words(unittest.TestCase):
    def test_move_moves_the_pointer(self):
        for said, want in (("move right", (150, 0)), ("move the mouse up a little", (0, -40)), ("move left 200", (-200, 0)), ("Move down two steps.", (0, 300))):
            c = direct.parse(said)
            self.assertEqual((c.kind, c.dx, c.dy), ("pointer", *want), said)
            self.assertIsNone(instant.parse(said), said)

    def test_that_and_named_things(self):
        for said, kind, verb, name in (("click that folder", "here", "click", ""), ("go into that folder", "here", "open", ""), ("open the photos folder", "name", "open", "photos"),
                                       ("delete that file", "here", "delete", ""), ("press the save button", "name", "click", "save")):
            c = direct.parse(said, files=True)
            self.assertEqual((c.kind, c.verb, c.name), (kind, verb, name), said)

    def test_type_is_literal_but_writing_something_new_is_not(self):
        self.assertEqual(direct.parse("type hello world").steps, [("type", "hello world")])
        self.assertEqual(direct.parse("type happy birthday and press enter").steps, [("type", "happy birthday"), ("key", "enter")])
        for said in ("write a letter to my boss", "write the numbers 1 to 5", "write me a short poem", "write the total number of fruits", "write the five steps to make tea", "type hello in the search box", "type hello and then click send"):
            self.assertIsNone(direct.parse(said), said)

    def test_a_sentence_about_a_total_is_still_dictation(self):
        self.assertEqual(direct.parse("write the total is 45").steps, [("type", "the total is 45")])

    def test_two_requests_in_one_are_left_to_the_planner(self):
        self.assertIsNone(direct.parse("click photos and then delete it", files=True))

    def test_spreadsheet_words_only_mean_that_in_a_spreadsheet(self):
        self.assertEqual(direct.parse("put 42 in be two", sheet=True).steps, [("cell", "B2"), ("type", "42"), ("key", "enter")])
        self.assertEqual(direct.parse("school fees, 2,500 rupees", sheet=True).steps[:3], [("type", "School fees"), ("key", "right"), ("type", "2500")])
        self.assertEqual(direct.parse("total", sheet=True).steps, [("total", "")])
        for said in ("rent 1200", "total", "add 250", "go to B2"):
            self.assertIsNone(direct.parse(said), said)

    def test_nothing_spoken_becomes_a_formula_or_a_path(self):
        self.assertIsNone(direct.parse("put =cmd|x in A1", sheet=True))
        self.assertIsNone(direct.parse(direct.DICTATE + "=1+1", sheet=True))
        self.assertIsNone(direct.parse("rename it to a/b", files=True))
        self.assertIsNone(direct.parse("new folder called ..\\x", files=True))

    def test_dictation_keeps_the_words_as_they_were_said(self):
        self.assertEqual(direct.parse(direct.DICTATE + "Dear team, it is ready.").steps, [("type", "Dear team, it is ready. ")])
        self.assertEqual(direct.parse(direct.DICTATE + "New paragraph.").steps, [("key", "enter")] * 2)

    def test_what_may_run_without_the_name(self):
        self.assertTrue(direct.is_bare("move right") and direct.is_bare("click that folder") and direct.is_bare("go to B2", sheet=True))
        for said in ("delete that folder", "type hello", "rent 1200", "click send"):
            self.assertFalse(direct.is_bare(said, sheet=True, files=True), said)


class Finding(unittest.TestCase):
    def test_best_match_and_doubt(self):
        els = [el(1, "listitem", "photos"), el(2, "listitem", "apple.txt", y=30), el(3, "listitem", "report 2024.docx", y=60), el(4, "listitem", "report 2025.docx", y=90), el(5, "treeitem", "photos", x=300)]
        self.assertEqual([e.id for e in direct.best("Photos", els, item=True)], ["e1"])
        self.assertEqual([e.id for e in direct.best("apple", els, item=True)], ["e2"])
        self.assertEqual(len(direct.best("report", els, item=True)), 2)            # unclear: nothing is touched
        self.assertEqual(direct.best("invoice", els, item=True), [])

    def test_a_cell_inside_its_row_is_one_thing(self):
        els = [el(1, "listitem", "photos", w=400), el(2, "edit", "photos", w=90)]
        self.assertEqual([e.id for e in direct.best("photos", els)], ["e1"])


class TakingBack(unittest.TestCase):
    def test_erase_counts_exactly_what_was_typed(self):
        win = types.SimpleNamespace(handle=7)
        a = types.SimpleNamespace(_dictated=None)
        direct._remember(a, win, direct.parse(direct.DICTATE + "Have a nice day."))
        self.assertEqual(direct._erase(a._dictated, win, "word"), len("day. "))
        self.assertEqual(direct._erase(a._dictated, win, "all"), len("Have a nice day. "))
        self.assertEqual(direct._erase(a._dictated, types.SimpleNamespace(handle=8), "all"), 0)


class Phrases(unittest.TestCase):
    def test_delete_folder_still_needs_the_code(self):
        for said in ("delete the folder", "delete it", "delete the file"):
            self.assertTrue(phrases.lookup(said).code, said)


if __name__ == "__main__":
    unittest.main()
