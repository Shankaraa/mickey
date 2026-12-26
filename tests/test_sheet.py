"""Spreadsheet requests answered with one model call: only plain cells may come back, and the sheet is read again."""
import types
import unittest

from mickey.agent import direct, sheet


class Check(unittest.TestCase):
    def test_plain_cells_and_simple_formulas_pass(self):
        self.assertEqual(sheet.check({"set": {"b4": "=b3*20%", "A1": "Monday", "A2": -5}, "clear": ["C2"]}, {}), ({"B4": "=B3*20%", "A1": "Monday", "A2": "-5"}, ["C2"]))
        self.assertIsNotNone(sheet.check({"set": {"A4": "=ROUND(AVERAGE(A1:A3), 2)"}}, {}))

    def test_nothing_that_reaches_outside_the_sheet(self):
        for v in ('=HYPERLINK("http://x","y")', "=cmd|'/c calc'!A1", "=Sheet2!A1", "=WEBSERVICE(A1)", "@SUM(A1)", "+cmd", "-cmd|x", "a\tb", "a\nb", "=EXEC(A1)"):
            self.assertIsNone(sheet.check({"set": {"A1": v}}, {}), v)

    def test_bad_cells_and_too_much_at_once(self):
        self.assertIsNone(sheet.check({"set": {"A0": "x"}}, {}))
        self.assertIsNone(sheet.check({"set": {"Sheet1.A1": "x"}}, {}))
        self.assertIsNone(sheet.check({}, {}))
        self.assertIsNone(sheet.check({"set": {f"A{i}": "x" for i in range(1, 200)}}, {}))
        full = {f"A{i}": "x" for i in range(1, 60)}
        self.assertIsNone(sheet.check({"clear": list(full)}, full))             # wiping a full sheet is not done from here

    def test_order_goes_down_each_column(self):
        self.assertEqual(sheet._order(["B2", "A10", "A2", "B1", "AA1"]), ["A2", "A10", "B1", "B2", "AA1"])


class NotASheet(unittest.TestCase):
    def test_other_windows_are_left_alone(self):
        task = types.SimpleNamespace(mode="act", replay_episode=None, text="put the total in B4")
        self.assertIsNone(sheet.try_sheet(None, task, types.SimpleNamespace(app="notepad.exe", title="LibreOffice Calc tips"), 0.0))


class Misheard(unittest.TestCase):
    def test_sound_alikes(self):
        self.assertEqual(direct.parse("At 467.", sheet=True).steps[0], ("type", "467"))
        self.assertEqual(direct.parse("Internet 1100 and 25.", sheet=True).steps[2], ("type", "1125"))
        self.assertEqual(direct.parse("Go to a full.", sheet=True).steps, [("cell", "A4")])

    def test_what_must_be_worked_out_is_not_written_down(self):
        for said in ("put the average of these three numbers in A4", "put 10 percent more than A1 in A2", "type the numbers 1 to 10 down column A", "who tied to Minna 1"):
            self.assertIsNone(direct.parse(said, sheet=True), said)


if __name__ == "__main__":
    unittest.main()
