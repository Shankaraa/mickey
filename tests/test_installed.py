"""Every installed app opens by the name people say, and nothing that a misheard word should never bring up."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from mickey.agent import installed, launch

ROWS = [("WhatsApp", "wa!App"), ("Telegram Air", "tg"), ("Camera", "cam!App"), ("Microsoft Store", "store!App"), ("Microsoft Teams", "teams"),
        ("Registry Editor", r"{F38}\regedit.exe"), ("Command Prompt", r"{1AC}\cmd.exe"), ("Windows PowerShell", r"{1AC}\powershell.exe"),
        ("Uninstall Node.js", "un"), ("Node.js documentation", "https://nodejs.org/"), ("Power Automate", "pa"), ("Power Automate Desktop", "pad"),
        ("Photos", "ph!App"), ("VLC media player", "vlc")]


class TestInstalled(unittest.TestCase):
    def setUp(self):
        installed.load(ROWS)
        self.addCleanup(installed.load, [])

    def test_the_names_people_say(self):
        for said, ident in (("whatsapp", "wa!App"), ("what's app", "wa!App"), ("telegram", "tg"), ("camera", "cam!App"), ("store", "store!App"),
                            ("Microsoft Store", "store!App"), ("teams", "teams"), ("photos", "ph!App"), ("whatsap", "wa!App")):
            assert (installed.find(said) or ("nothing",))[0] == ident, said

    def test_what_is_never_opened_by_name(self):
        for said in ("registry editor", "command prompt", "windows powershell", "powershell", "uninstall node.js", "node.js documentation",
                     "the door", "door", "a", "", "power", "what's up", "the report file"):
            assert installed.find(said) is None, said

    def test_open_whatsapp_needs_no_model(self):
        assert launch.split_open("open WhatsApp") == ("app:wa!App", "")
        assert launch.split_open("open the camera and take a photo") == ("app:cam!App", "take a photo")
        assert launch.split_open("open the calculator") == ("calculator", "")          # the known ones as before
        assert launch.split_open("open the door") is None
        assert launch.title_of("app:wa!App") == "WhatsApp" and launch.title_of("calculator") == "calculator"

    def test_without_the_app_its_website_opens(self):
        installed.load([])
        assert launch.split_open("open WhatsApp") == ("https://web.whatsapp.com/", "")

    def test_only_listed_apps_can_be_started(self):
        started = []
        from mickey.platform.fake import FakePlatform
        with mock.patch.object(launch, "_start", lambda *a: started.append(a)):
            win, why = launch.open_target(FakePlatform(), r"app:{1AC}\cmd.exe", wait_s=.2)
        assert win is None and not started and "neither" in why

    def test_linux_names_come_from_the_desktop_files(self):
        tmp_path = Path(tempfile.mkdtemp())
        (tmp_path / "org.gimp.GIMP.desktop").write_text("[Desktop Entry]\nName=GIMP\nExec=gimp\n[Desktop Action x]\nName=New\n", encoding="utf-8")
        (tmp_path / "hidden.desktop").write_text("[Desktop Entry]\nName=Hidden\nNoDisplay=true\n", encoding="utf-8")
        assert installed._linux([str(tmp_path)]) == [("GIMP", "org.gimp.GIMP")]

    def test_reading_that_fails_leaves_the_short_list(self):
        with mock.patch.object(installed, "_windows", lambda: 1 / 0), mock.patch.object(installed, "_linux", lambda: 1 / 0):
            installed.load()
        assert launch.split_open("open notepad") == ("notepad", "")

    @unittest.skipUnless(sys.platform == "win32", "the Windows list")
    def test_the_real_list_can_be_read_on_a_background_thread(self):
        """The installed app reads it there. On the main thread it works without asking Windows first, which hid the mistake."""
        try:
            import comtypes.client  # noqa: F401
        except ImportError:
            self.skipTest("comtypes is not installed")
        got = []

        def go():
            try:
                got.append(len(installed._windows()))
            except Exception as e:  # noqa: BLE001
                got.append(repr(e))
        t = threading.Thread(target=go)
        t.start()
        t.join(30)
        self.assertIsInstance(got[0], int, got)


if __name__ == "__main__":
    unittest.main()
