"""The NOCA backend, against a recorded fake of the computer controller's HTTP API (no network, any OS)."""

from __future__ import annotations

import sys
import unittest

from mickey.core.types import Element, Rect
from mickey.platform import PlatformError
from mickey.platform.fake import FakePlatform, demo_legacy_app
from mickey.platform.noca import NocaClient, NocaError, NocaPlatform, _match_node

DISPLAY = {"display_id": "\\\\.\\DISPLAY1", "bounds_desktop_px": {"x": 0, "y": 0, "width": 1280, "height": 800},
           "scale": 1.0, "primary": True}


class FakeNoca:
    """Answers like the v0.0.1 computer controller. `script` can override the result of each /actions call."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.states = 0
        self.action_results: list = []      # queue of per-transaction overrides: list of (status, cleanup)
        self.delegated_during: list[bool] = []
        self.native = None

    def __call__(self, method, path, body, params):
        self.calls.append((method, path, body, params))
        if self.native is not None and path == "/actions":
            self.delegated_during.append(self.native.delegated)
        if path == "/health/ready":
            return {"ok": True, "data": {"ready": True}}
        if path == "/screenshot/screen":
            return {"ok": True, "data": {"displays": [DISPLAY]}}
        if path == "/screenshot/":
            self.states += 1
            return {"ok": True, "data": {"state": {"header": {"state_id": f"state_{self.states:04d}"}}}}
        if path == "/actions":
            outcome = self.action_results.pop(0) if self.action_results else None
            if isinstance(outcome, dict):
                return outcome
            res = []
            for i, _ in enumerate(body["actions"]):
                st, cl = outcome[i] if outcome else ("dispatched", "not_needed")
                res.append({"index": i, "execution": {"status": st}, "cleanup": {"status": cl}})
            return {"ok": True, "data": {"results": res}}
        return {"ok": False, "error": {"code": "not_found", "message": path}}

    def actions(self):
        return [c for c in self.calls if c[1] == "/actions"]


class RecordingFake(FakePlatform):
    """The simulated desktop, recording which input went native and whether NOCA delegation was on."""

    def __init__(self):
        super().__init__([demo_legacy_app()])
        self.delegated = False
        self.native_typed: list[str] = []
        self.native_strokes = 0

    def set_delegated_input(self, on, max_s=60.0):
        self.delegated = on

    def type_text(self, text, guard=None, secret=False):
        self.native_typed.append(text)

    def path(self, points, step_delay=0.008, guard=None):
        self.native_strokes += 1


def make():
    fake = FakeNoca()
    native = RecordingFake()
    fake.native = native
    p = NocaPlatform(native=native, client=NocaClient(transport=fake), key_interval_ms=30, semantic=False)
    return p, fake, native


class TestNocaInput(unittest.TestCase):
    def test_click_observes_fresh_then_acts_in_desktop_px(self):
        p, fake, native = make()
        p.click(100, 200, duration_ms=0)
        p.click(110, 210, button="right", count=2, duration_ms=0)
        acts = fake.actions()
        self.assertEqual(len(acts), 2)
        # a new observation per action: NOCA states go stale in ~30 s, longer than an LLM plan can take
        self.assertNotEqual(acts[0][2]["state_id"], acts[1][2]["state_id"])
        a = acts[1][2]["actions"][0]
        self.assertEqual(a["action"], "click")
        self.assertEqual(a["target"], {"point": {"space": "desktop_px", "x": 110.0, "y": 210.0}})
        self.assertEqual((a["button"], a["count"]), ("right", 2))
        self.assertEqual(p.last_synthetic_pos, (110, 210))     # the kill switch's drift check still has a record

    def test_each_transaction_has_its_own_idempotency_key(self):
        p, fake, _ = make()
        p.key("enter")
        p.key("enter")
        keys = {c[2]["idempotency_key"] for c in fake.actions()}
        self.assertEqual(len(keys), 2)

    def test_delegation_is_on_only_during_the_request(self):
        p, fake, native = make()
        p.click(5, 5, duration_ms=0)
        self.assertEqual(fake.delegated_during, [True])
        self.assertFalse(native.delegated)

    def test_delegation_is_cleared_when_noca_refuses(self):
        p, fake, native = make()
        fake.action_results.append([("refused", "not_needed")])
        with self.assertRaises(NocaError):
            p.click(5, 5, duration_ms=0)
        self.assertFalse(native.delegated)

    def test_ok_envelope_with_refused_action_is_an_error(self):
        p, fake, _ = make()
        fake.action_results.append([("refused", "not_needed")])
        with self.assertRaises(NocaError) as cm:
            p.click(1, 1, duration_ms=0)
        self.assertIn("refused", str(cm.exception))

    def test_unknown_dispatch_is_an_error_not_success(self):
        p, fake, _ = make()
        fake.action_results.append([("unknown", "not_needed")])
        with self.assertRaises(NocaError):
            p.key("ctrl+s")

    def test_unfinished_cleanup_is_an_error(self):
        p, fake, _ = make()
        fake.action_results.append([("dispatched", "partial")])
        with self.assertRaises(NocaError) as cm:
            p.drag(1, 1, 50, 50)
        self.assertTrue(cm.exception.code.startswith("cleanup_"))

    def test_stale_state_error_envelope_raises(self):
        p, fake, _ = make()
        fake.action_results.append({"ok": False, "error": {"code": "state_expired", "message": "too old"}})
        with self.assertRaises(NocaError) as cm:
            p.click(1, 1, duration_ms=0)
        self.assertEqual(cm.exception.code, "state_expired")
        self.assertIsInstance(cm.exception, PlatformError)

    def test_a_failed_observation_is_retried_once_but_actions_never_are(self):
        p, fake, _ = make()
        orig = fake.__call__
        fails = {"shots": 1}

        def flaky(method, path, body, params):
            if path == "/screenshot/" and fails["shots"]:
                fails["shots"] -= 1
                return {"ok": False, "error": {"code": "internal_error", "message": "scheduler deadline"}}
            return orig(method, path, body, params)
        p.client._transport = flaky
        p.click(1, 1, duration_ms=0)                       # recovered by the one retry
        self.assertEqual(len(fake.actions()), 1)
        fake.action_results.append({"ok": False, "error": {"code": "internal_error", "message": "x"}})
        with self.assertRaises(NocaError):
            p.click(1, 1, duration_ms=0)                   # an action error is not retried
        self.assertEqual(len(fake.actions()), 2)

    def test_type_uses_a_key_interval_and_chunks(self):
        p, fake, native = make()
        p.type_text("x" * 130)
        acts = fake.actions()
        self.assertEqual([len(c[2]["actions"][0]["text"]) for c in acts], [64, 64, 2])
        self.assertTrue(all(c[2]["actions"][0]["interval_ms"] == 30 for c in acts))
        self.assertEqual(native.native_typed, [])

    def test_secret_text_never_goes_over_http(self):
        p, fake, native = make()
        p.type_text("hunter2", secret=True)
        self.assertEqual(fake.actions(), [])
        self.assertEqual(native.native_typed, ["hunter2"])

    def test_key_combos(self):
        p, fake, _ = make()
        p.key("Enter")
        p.key("Ctrl+Shift+S")
        a1, a2 = (c[2]["actions"][0] for c in fake.actions())
        self.assertEqual((a1["action"], a1["key"]), ("key_press", "enter"))
        self.assertEqual((a2["action"], a2["keys"]), ("hotkey", ["ctrl", "shift", "s"]))

    def test_scroll_direction_matches_mickey(self):
        p, fake, _ = make()
        p.scroll(10, 10, 0, 3)
        p.scroll(10, 10, -2, -1)
        a = [c[2]["actions"] for c in fake.actions()]
        self.assertEqual([(x["direction"], x["amount"]) for x in a[0]], [("up", 3)])
        self.assertEqual([(x["direction"], x["amount"]) for x in a[1]], [("down", 1), ("left", 2)])

    def test_drawing_strokes_stay_native(self):
        # a held stroke can't be split across NOCA's 20-action batches, so drawing uses mickey's own input
        p, fake, native = make()
        p.path([(0, 0), (40, 30)], step_delay=0)
        self.assertEqual(fake.actions(), [])
        self.assertEqual(native.cursor_pos(), (40, 30))

    def test_drift_check_doesnt_trip_on_nocas_own_pointer_move(self):
        from mickey.agent.killswitch import KillSwitch
        p, fake, native = make()
        ks = KillSwitch(p)
        self.assertTrue(ks.cursor_reliable)       # decided from the native platform, not the "noca" name
        ks.arm()
        orig = fake.__call__

        def moves_pointer(method, path, body, params):   # NOCA moves the real cursor to the click point
            if path == "/actions":
                native._move(300, 400)
            return orig(method, path, body, params)
        p.client._transport = moves_pointer
        import time
        p.note_synthetic(0, 0)                    # mickey last put the pointer elsewhere
        native._move(0, 0)
        time.sleep(0.05)
        p.click(300, 400, duration_ms=0, guard=ks.guard)
        time.sleep(0.05)
        ks.guard()
        self.assertIsNone(ks.tripped)

    def test_guard_stops_before_noca_is_called(self):
        p, fake, _ = make()

        class Stop(Exception):
            pass

        def guard():
            raise Stop()
        with self.assertRaises(Stop):
            p.click(1, 1, duration_ms=0, guard=guard)
        self.assertEqual(fake.actions(), [])


class TestNocaDelegation(unittest.TestCase):
    def test_hotkeys_lock_and_monitor_are_native(self):
        p, fake, native = make()
        hits = []
        self.assertTrue(p.register_hotkey("ctrl+alt+m", lambda: hits.append(1)))
        native.press_hotkey("ctrl+alt+m")
        self.assertEqual(hits, [1])
        self.assertEqual(p.capture().size, native.capture().size)
        self.assertEqual(p.foreground_window().title, native.foreground_window().title)
        self.assertIs(p.excluded_windows, native.excluded_windows)
        self.assertEqual([c for c in fake.calls if c[1] != "/health/ready"], [])

    def test_unreachable_controller_says_how_to_fix(self):
        def down(*_a):
            raise PlatformError("Can't reach the NOCA controller at https://127.0.0.1:8000. See docs/noca.md.")
        with self.assertRaises(PlatformError) as cm:
            NocaPlatform(native=RecordingFake(), client=NocaClient(transport=down))
        self.assertIn("docs/noca.md", str(cm.exception))

    def test_display_picked_by_point(self):
        other = dict(DISPLAY, display_id="D2", primary=False, bounds_desktop_px={"x": 1280, "y": 0, "width": 800,
                                                                                    "height": 600})

        def t(method, path, body, params):
            if path == "/screenshot/screen":
                return {"ok": True, "data": {"displays": [DISPLAY, other]}}
            return {"ok": True, "data": {}}
        c = NocaClient(transport=t)
        self.assertEqual(c.display_for(1500, 100), "D2")
        self.assertEqual(c.display_for(100, 100), DISPLAY["display_id"])
        self.assertEqual(c.display_for(), DISPLAY["display_id"])


@unittest.skipUnless(sys.platform == "win32", "the Windows input hooks only load on Windows")
class TestWindowsHookDelegation(unittest.TestCase):
    def test_delegated_injected_input_is_mickeys_but_physical_still_stops(self):
        from mickey.platform import windows as w
        self.assertIsNone(w._hook_event("click", True, 0, delegated=True))       # NOCA acting for mickey
        self.assertIsNotNone(w._hook_event("click", False, 0, delegated=True))   # a human hand: always reaches the kill switch
        self.assertIsNotNone(w._hook_event("click", True, 0))                    # someone else's injection, not delegated


class TestSemanticMatch(unittest.TestCase):
    def test_match_needs_same_name_and_overlap(self):
        el = Element(id="", role="button", name="Save", rect=Rect(100, 100, 180, 130))
        nodes = [
            {"ref": "@a", "name": {"status": "present", "value": "Save"}, "bounds": {"x": 500, "y": 500, "width": 80, "height": 30}},
            {"ref": "@b", "name": {"status": "present", "value": "Save"}, "bounds": {"x": 101, "y": 100, "width": 80, "height": 30}},
            {"ref": "@c", "name": {"status": "present", "value": "Cancel"}, "bounds": {"x": 100, "y": 100, "width": 80, "height": 30}},
        ]
        self.assertEqual(_match_node(nodes, el)["ref"], "@b")
        self.assertIsNone(_match_node(nodes[:1], el))


if __name__ == "__main__":
    unittest.main()
