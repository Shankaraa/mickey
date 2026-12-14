"""Linux mouse lock: only physical pointers are switched off, everything is put back, and a crash can be repaired."""
import json
import tempfile
import time
import unittest
from pathlib import Path

from mickey.platform.xinput_lock import XInputLock, parse_pointers

LISTING = """\
⎡ Virtual core pointer                    \tid=2\t[master pointer  (3)]
⎜   ↳ Virtual core XTEST pointer              \tid=4\t[slave  pointer  (2)]
⎜   ↳ Logitech USB Optical Mouse              \tid=10\t[slave  pointer  (2)]
⎜   ↳ SynPS/2 Synaptics TouchPad              \tid=11\t[slave  pointer  (2)]
⎣ Virtual core keyboard                   \tid=3\t[master keyboard (2)]
    ↳ Virtual core XTEST keyboard             \tid=5\t[slave  keyboard (3)]
    ↳ Power Button                            \tid=6\t[slave  keyboard (3)]
    ↳ AT Translated Set 2 keyboard            \tid=12\t[slave  keyboard (3)]
    ↳ Logitech K400 Keyboard                  \tid=13\t[slave  pointer  (2)]
"""


class FakeXinput:
    def __init__(self, listing=LISTING, fail_on=None):
        self.listing, self.fail_on = listing, fail_on
        self.disabled: set[int] = set()
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        if args[:3] == ["xinput", "list", "--short"]:
            return 0, self.listing
        dev = int(args[2])
        if args[1] == "disable":
            if dev == self.fail_on:
                return 1, ""
            self.disabled.add(dev)
        elif args[1] == "enable":
            self.disabled.discard(dev)
        return 0, ""


def make(fake, state):
    return XInputLock(run=fake, which=lambda n: "/usr/bin/xinput", state_file=state)


class Parse(unittest.TestCase):
    def test_only_physical_pointers(self):
        got = dict(parse_pointers(LISTING))
        self.assertEqual(set(got), {10, 11, 13})      # mouse, touchpad, and the K400's own pointer half
        self.assertNotIn(4, got)                       # XTEST: that is how Mickey itself clicks

    def test_an_id_listed_as_a_keyboard_too_is_never_disabled(self):
        listing = """\
⎜   ↳ Combo Receiver Keyboard Mouse      \tid=20\t[slave  pointer  (2)]
    ↳ Combo Receiver                       \tid=20\t[slave  keyboard (3)]
"""
        self.assertEqual(parse_pointers(listing), [])  # keys share the id: disabling it would take the keyboard

    def test_empty_and_junk(self):
        self.assertEqual(parse_pointers(""), [])
        self.assertEqual(parse_pointers("garbage\nid=x"), [])


class Lock(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "lock.json"

    def test_lock_and_unlock(self):
        fake = FakeXinput()
        lk = make(fake, self.tmp)
        self.assertTrue(lk.lock(60))
        self.assertEqual(fake.disabled, {10, 11, 13})
        self.assertTrue(lk.locked)
        self.assertTrue(self.tmp.exists())             # state saved so a crash can be repaired
        lk.unlock()
        self.assertEqual(fake.disabled, set())
        self.assertFalse(lk.locked)
        self.assertFalse(self.tmp.exists())

    def test_the_virtual_pointer_is_never_touched(self):
        fake = FakeXinput()
        lk = make(fake, self.tmp)
        lk.lock(60)
        lk.unlock()
        touched = {int(c[2]) for c in fake.calls if c[1] in ("disable", "enable")}
        self.assertNotIn(4, touched)        # XTEST is how Mickey clicks; it has to keep working while locked

    def test_failure_rolls_back(self):
        fake = FakeXinput(fail_on=11)
        lk = make(fake, self.tmp)
        self.assertFalse(lk.lock(60))
        self.assertEqual(fake.disabled, set(), "a half-applied lock must be undone")
        self.assertFalse(lk.locked)
        self.assertFalse(self.tmp.exists())

    def test_no_devices_or_no_xinput(self):
        self.assertFalse(make(FakeXinput(listing=""), self.tmp).lock(60))
        self.assertFalse(XInputLock(run=FakeXinput(), which=lambda n: None, state_file=self.tmp).lock(60))

    def test_second_lock_extends_instead_of_stacking(self):
        fake = FakeXinput()
        lk = make(fake, self.tmp)
        lk.lock(60)
        n = sum(1 for c in fake.calls if c[1] == "disable")
        self.assertTrue(lk.lock(60))
        self.assertEqual(sum(1 for c in fake.calls if c[1] == "disable"), n)
        lk.unlock()

    def test_watchdog_unlocks_by_itself(self):
        import mickey.platform.xinput_lock as mod
        fake = FakeXinput()
        lk = make(fake, self.tmp)
        lk.lock(60)
        lk._arm(0.05)                                   # shorten the watchdog
        time.sleep(0.3)
        self.assertEqual(fake.disabled, set())
        self.assertFalse(lk.locked)
        del mod

    def test_recover_after_a_crash(self):
        fake = FakeXinput()
        fake.disabled = {10, 11}                        # an earlier run died with these off
        self.tmp.write_text(json.dumps({"ids": [10, 11], "pid": 1}), encoding="utf-8")
        lk = make(fake, self.tmp)
        self.assertEqual(lk.recover(), 2)
        self.assertEqual(fake.disabled, set())
        self.assertFalse(self.tmp.exists())
        self.assertEqual(lk.recover(), 0)               # nothing left to do

    def test_recover_ignores_a_corrupt_file(self):
        self.tmp.write_text("{not json", encoding="utf-8")
        self.assertEqual(make(FakeXinput(), self.tmp).recover(), 0)


if __name__ == "__main__":
    unittest.main()
