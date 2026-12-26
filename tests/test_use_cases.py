"""Found by running 100 spoken everyday requests on a real desktop. Each of these failed there before."""
import sys
import unittest

from mickey.agent import arith, instant, launch, phrases, verify
from mickey.agent.loop import Agent, Task
from mickey.agent.planner import screen_text, useful_rows, validate
from mickey.agent.program import ProgramError, sketch_paths, validate_program
from mickey.core.types import Action, Element, Observation, Rect, WindowInfo

WIN = WindowInfo(handle=1, title="Calculator", app="calc", rect=Rect(0, 0, 1000, 800))


def el(i, role, name, x=10, y=10, w=80, h=20, **kw):
    return Element(id=f"e{i}", role=role, name=name, rect=Rect(x, y, x + w, y + h), **kw)


def obs(*els, title="Calculator"):
    return Observation(window=WindowInfo(handle=1, title=title, app="calc", rect=Rect(0, 0, 1000, 800)), elements=list(els), cursor=(0, 0))


def _files(selected):
    return obs(*[el(i, "listitem", n, y=30 * i, focused=n == selected) for i, n in enumerate(("photos", "apple", "banana.png", "report"), 1)],
               el(9, "button", "Delete", y=500), title="Files")


class UseCases(unittest.TestCase):
    def test_spoken_sums(self):
        cases = [
            ("add 25 and 17", "25+17=", 42), ("what is 100 divided by 8?", "100/8=", 12.5), ("subtract 45 from 200", "200-45=", 155),
            ("calculate 15% of 240", "240*15/100=", 36), ("find the square root of 81", "81@", 9), ("add 18% tax to 1250", "1250*118/100=", 1475),
            ("split a bill of 1,200 between four people", "1200/4=", 300), ("what is 25 times for?", "25*4=", 100),
            ("what is 1,20,000 plus 5", "120000+5=", 120005), ("add 2, 3 and 4", "2+3+4=", 9)]
        for said, keys, value in cases:
            with self.subTest(said=said):
                s = arith.parse(said)
                assert (s.keys, s.value, s.fresh) == (keys, value, True)

    def test_carrying_on_from_the_display(self):
        assert arith.parse("add 10 to that").keys == "+10=" and not arith.parse("divide this by 5").fresh

    def test_numbers_called_out_one_by_one(self):
        for said, keys in (("add 45", "+45="), ("plus 1,250", "+1250="), ("minus 5", "-5="), ("times 3", "*3="), ("divide by 4", "/4=")):
            with self.subTest(said=said):
                s = arith.parse(said)
                assert s.keys == keys and not s.fresh

    def test_not_a_sum(self):
        cases = ["2 plus 3 times 4", "add a new line", "add two notebooks to the cart", "what is the time", "10 divided by 0", ""]
        for said in cases:
            with self.subTest(said=said):
                assert arith.parse(said) is None

    def test_open_then_do(self):
        cases = [
            ("open the calculator and add 7 and 8", ("calculator", "add 7 and 8")), ("open Paint and Draw a House", ("paint", "Draw a House")),
            ("open youtube", ("https://www.youtube.com/", "")), ("open notepad, then write hello", ("notepad", "write hello")),
            ("open the photos folder", None), ("start the timer", None), ("open the About page", None)]
        for said, want in cases:
            with self.subTest(said=said):
                assert launch.split_open(said) == want

    @unittest.skipUnless(sys.platform == "win32", "Windows Settings pages")
    def test_settings_pages_however_they_are_asked_for(self):
        for said, page in (("open the Settings", "ms-settings:"), ("show me the Wi-Fi settings", "ms-settings:network-wifi"),
                           ("go to Windows Update", "ms-settings:windowsupdate"), ("open the installed apps list", "ms-settings:appsfeatures"),
                           ("where can I change the wallpaper", "ms-settings:personalization-background"), ("Color settings", "ms-settings:colors"),
                           ("Nightlight", "ms-settings:nightlight")):
            assert instant.parse(said).steps == [("launch", page)], said
        assert instant.parse("where can I find my glasses") is None
        assert launch.check_target("ms-settings:network-wifi") == "" and launch.check_target("ms-settings:made-up") != ""

    def test_find_a_word_is_instant_but_find_a_button_is_not(self):
        assert instant.parse("find the word invoice").steps == [("key", "ctrl+f"), ("type", "invoice")]
        assert instant.parse("find the save button") is None

    def test_short_commands_run_without_the_name_only_where_they_mean_something(self):
        for t in ("scroll down five", "zoom in", "undo", "new tab", "refresh", "scroll to top"):
            assert instant.is_bare(t), t
        assert not instant.is_bare("go back", is_browser=False) and not instant.is_bare("again") and instant.is_bare("again", last_scroll=-3)
        for t in ("yes", "next", "submit", "press alt f4", "send the email"):
            assert not instant.is_bare(t), t

    def test_a_changed_display_counts_as_progress_but_a_clock_does_not(self):
        a = Action("click", target="e2")
        btn = el(2, "button", "Five", y=300)
        assert verify.verify(a, obs(el(1, "text", "Display is 0"), btn), obs(el(1, "text", "Display is 25"), btn)).ok
        assert not verify.verify(a, obs(el(1, "text", "10:41"), btn), obs(el(1, "text", "10:42"), btn)).ok

    def test_keys_that_show_nothing_are_not_failures(self):
        from PIL import Image
        same = obs(el(1, "listitem", "report"))
        same.screenshot = Image.new("RGB", (60, 40), "white")
        assert all(verify.verify(Action("key", text=k), same, same).ok for k in ("ctrl+c", "ctrl+a", "ctrl+s"))
        assert not verify.verify(Action("key", text="f5"), same, same).ok

    def test_a_menu_that_opened_last_is_never_cut_off_the_list(self):
        rows = [el(i, "text", f"cell {i}", y=i * 3) for i in range(1, 400)] + [el(500, "menuitem", "Text Document", y=790)]
        kept = useful_rows(rows, 220)
        assert len(kept) <= 220 and kept[-1].name == "Text Document"
        assert "Text Document" in screen_text(obs(*rows))

    def test_a_label_drawn_on_its_own_button_is_not_a_second_row(self):
        kept = useful_rows([el(1, "button", "Five"), el(2, "text", "5"), el(3, "text", "", y=90)], 50)
        assert [e.id for e in kept] == ["e1"]

    def test_drag_inside_a_canvas_and_a_sum_sent_as_a_key(self):
        o = obs(el(1, "image", "Canvas", x=100, y=100, w=400, h=200), el(2, "text", "Display is 0", y=500, focused=True))
        a = validate({"type": "drag", "target": "e1", "from": [0.25, 0.5], "to": [0.75, 1]}, o)
        assert a.point == (200, 200) and a.to_point == (400, 298)
        a = validate({"type": "key", "text": "1000-1="}, o)
        assert (a.type, a.target) == ("type", "e2")
        assert validate({"type": "key", "text": "ctrl+s"}, o).type == "key"

    def test_circle_and_square_come_out_even(self):
        a = Agent._even(Action("drag", point=(100, 100), to_point=(500, 300)), obs(), "draw a red circle")
        assert a.to_point == (300, 300)
        assert Agent._even(Action("drag", point=(0, 0), to_point=(500, 300)), obs(), "draw a rectangle").to_point == (500, 300)

    def test_sketch_programs_are_checked(self):
        validate_program({"steps": [{"op": "sketch", "on": "Canvas", "shapes": [{"line": [[0, 0], [1, 1]]}, {"square": [.5, .5, .2]}]}]})
        for bad in ([], [{"line": [[0, 0]]}], [{"circle": [1, 2]}], [{"blob": 1}], "x"):
            with self.assertRaises(ProgramError):
                sketch_paths(bad)

    def test_the_wrong_file_is_never_deleted(self):
        """ "delete the apple file" once deleted the banana, because that was what happened to be selected."""
        a = Agent.__new__(Agent)
        delete = Action("click", target="e9")
        assert "apple" in a._wrong_item(delete, _files("banana.png"), Task("delete the Apple file"))
        assert "apple" in a._wrong_item(Action("key", text="delete"), _files("photos"), Task("delete the Apple file"))
        assert a._wrong_item(delete, _files("apple"), Task("delete the Apple file")) is None
        assert "banana" in a._wrong_item(Action("key", text="ctrl+c"), _files("photos"), Task("copy the banana file into the photos folder"))
        assert a._wrong_item(delete, _files("report"), Task("delete this")) is None

    def test_table_has_no_phrase_that_folding_makes_ambiguous(self):
        assert phrases.find("printer settings") is not None and phrases.find("the") is None and phrases.find("") is None


if __name__ == "__main__":
    unittest.main()
