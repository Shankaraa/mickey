"""
Phase 1 Guide Mode skeleton -- wires the pieces together:

  Ctrl+Space --> AI mode toggle (cursor swaps shape, overlay shows near cursor)
             --> type a question --> read_ui_tree() the foreground window
             --> intent.resolve_target() picks an element via Claude
             --> platform_win.send_input() hovers the OS cursor there (never clicks)
             --> narration shown in the overlay

Every resolution is logged to logs/ in the same JSONL schema phase0/analyze.py
already reads, so pointing this at real apps produces the Tier 0/1-vs-Tier-2
numbers Phase 0 wanted, as a byproduct of using the actual product.

Run: python app.py   (needs ANTHROPIC_API_KEY set in the environment)
"""

import json
import sys
import threading
import time
import traceback
from pathlib import Path

import psutil
import win32api
import win32gui
import win32process

import act
import cursor_fx
import intent
import platform_win
import screen_cache
import tier_resolver
import vision
from overlay import Overlay
from tray import Tray

HOTKEY = "ctrl+space"
FOLLOW_POLL_S = 0.016  # ~60Hz -- snappier tracking
OVERLAY_OFFSET = (10, 10)  # offset from the cursor so the box doesn't sit under it

# Act Mode is scoped narrowly to these processes for now -- see act.py's
# module docstring for why this is deliberately not general-purpose yet.
ACT_MODE_PROCESSES = {"mspaint.exe"}
ACT_CONFIRM_WORDS = {"", "yes", "y", "go", "confirm", "ok", "okay", "do it", "draw it"}
ACT_CANCEL_WORDS = {"no", "n", "cancel", "stop", "nope", "nevermind", "never mind"}


def _get_process_name(hwnd):
    try:
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        return psutil.Process(pid).name()
    except Exception:
        return None

_DEBUG_LOG_PATH = Path(__file__).parent / "logs" / "debug.log"


def _debug_log(msg):
    with open(_DEBUG_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")


class App:
    def __init__(self):
        self._ai_mode = False
        self._target_hwnd = None  # the app window AI mode was turned on over -- captured before the overlay steals focus
        self._pending_plan = None  # an act.py drawing plan awaiting user confirmation
        self._follow_stop = threading.Event()
        self._follow_thread = None
        self._overlay = Overlay(on_submit=self._on_question)
        self._tray = Tray(on_toggle=self._on_tray_toggle, on_quit=self._on_quit)

        log_dir = Path(__file__).parent / "logs"
        log_dir.mkdir(exist_ok=True)
        self._log_path = log_dir / f"session-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"

    def _log(self, record):
        with open(self._log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")

    # --- AI mode toggle ---------------------------------------------------

    def _follow_cursor_loop(self):
        while not self._follow_stop.is_set():
            x, y = win32api.GetCursorPos()
            self._overlay.move_to(x + OVERLAY_OFFSET[0], y + OVERLAY_OFFSET[1])
            time.sleep(FOLLOW_POLL_S)

    def _set_ai_mode(self, on):
        _debug_log(f"_set_ai_mode({on}) -- current self._ai_mode={self._ai_mode}")
        if on == self._ai_mode:
            return
        self._ai_mode = on
        if on:
            # Capture the currently-focused window BEFORE the overlay steals
            # focus for typing -- otherwise read_ui_tree() below would end up
            # inspecting the overlay itself instead of the app underneath.
            # Race condition found in testing: on a fast off->on retoggle,
            # focus doesn't always finish returning to the real app before
            # this fires, so GetForegroundWindow() can still return the
            # overlay's own hwnd -- guard against that explicitly rather
            # than silently pointing read_ui_tree() at ourselves.
            candidate = win32gui.GetForegroundWindow()
            if candidate != self._overlay.get_hwnd():
                self._target_hwnd = candidate
            else:
                _debug_log("toggle-on captured the overlay's own hwnd -- keeping previous target_hwnd")
            cursor_fx.enable_ai_cursor()
            x, y = win32api.GetCursorPos()
            self._overlay.move_to(x + OVERLAY_OFFSET[0], y + OVERLAY_OFFSET[1])
            self._overlay.show()
            self._overlay.set_narration("AI mode on. Ask a question about this app.")
            self._follow_stop.clear()
            self._follow_thread = threading.Thread(target=self._follow_cursor_loop, daemon=True)
            self._follow_thread.start()
        else:
            self._follow_stop.set()
            self._pending_plan = None  # don't let a stale confirm-gate leak into the next session
            cursor_fx.restore_cursor()
            self._overlay.hide()
            # Explicitly hand focus back to the app AI mode was pointed at --
            # otherwise where focus lands next is unpredictable, which is
            # exactly what causes the race condition guarded against above.
            if self._target_hwnd:
                try:
                    win32gui.SetForegroundWindow(self._target_hwnd)
                except Exception:
                    pass

    def _on_tray_toggle(self, is_on):
        self._set_ai_mode(is_on)

    def _on_hotkey(self):
        _debug_log("hotkey fired")
        # If AI mode is already on but the overlay isn't focused -- e.g. an
        # imprecise click near the small input box (the round AI-mode cursor
        # makes it easy to miss it and click the app underneath instead)
        # sent focus to the wrong window -- refocus the box instead of
        # toggling off. Makes the same hotkey reliably "get me typing" no
        # matter what happened to focus, and only closes AI mode when
        # pressed while the box already has focus.
        if self._ai_mode and win32gui.GetForegroundWindow() != self._overlay.get_hwnd():
            _debug_log("hotkey refocusing overlay instead of toggling off")
            self._overlay.show()
            return
        self._tray.toggle()  # drives _on_tray_toggle -> _set_ai_mode, single source of truth

    def _on_quit(self):
        cursor_fx.restore_cursor()
        sys.exit(0)

    def _should_intercept_right_click(self):
        # Only take over right-click while AI mode is actually on -- when
        # it's off, the hook still sees every right-click (that's how a
        # low-level hook works) but must let all of them straight through
        # so normal OS behavior (file copy/paste menus etc.) is untouched.
        return self._ai_mode

    def _on_right_click(self):
        _debug_log("right-click intercepted -- opening the type box")
        self._overlay.show()

    # --- question handling ---------------------------------------------------

    def _on_question(self, question):
        # Sub-100ms acknowledgment, per the doc's own §3.2 speed-stack
        # priority #2 ("the single highest-leverage UX decision"): react the
        # instant input is heard, before any real result exists. This was
        # already happening for the Tier 2 / Act Mode fallback paths further
        # down but not for the common case (a Tier 1 question) -- nothing
        # was shown at all until the LLM call returned.
        self._overlay.set_narration("Thinking...")

        x, y = win32api.GetCursorPos()
        base_record = tier_resolver.resolve(x, y)  # Tier 0 + Tier 1 at the point -- same schema as phase0

        if _get_process_name(self._target_hwnd) in ACT_MODE_PROCESSES:
            self._handle_act_question(question, base_record)
            return

        elements, cache_hit, tree_ms = screen_cache.get_ui_tree(self._target_hwnd, platform_win.read_ui_tree)
        base_record.update({"ui_tree_cache_hit": cache_hit, "ui_tree_ms": tree_ms})

        # Tier 1: fast, cheap, text-only. Try this first, per the tiered-ladder design.
        try:
            target, narration = intent.resolve_target(question, elements)
            intent_tier = 1
        except intent.IntentError as e:
            self._overlay.set_narration(str(e))
            base_record.update({"question": question, "intent_error": str(e)})
            self._log(base_record)
            return

        # Tier 2: only when Tier 1 came up empty. Slower, costs more, but can
        # actually see the screen -- answers content questions Tier 1 never could.
        if target is None:
            self._overlay.set_narration("Let me look at the screen...")
            try:
                image_b64 = platform_win.capture_screen(hwnd=self._target_hwnd)
                target, narration = vision.answer(question, image_b64, elements)
                intent_tier = 2
            except vision.VisionError as e:
                self._overlay.set_narration(str(e))
                base_record.update({"question": question, "intent_tier": 1, "intent_error": str(e)})
                self._log(base_record)
                return

        if target is None:
            self._overlay.set_narration(narration or "Couldn't find an answer.")
            base_record.update({
                "question": question, "intent_tier": intent_tier,
                "intent_resolved": False, "narration": narration,
            })
            self._log(base_record)
            return

        tx, ty = target["center"]
        platform_win.send_input(tx, ty)
        self._overlay.set_narration(narration)

        base_record.update({
            "question": question,
            "intent_tier": intent_tier,
            "intent_resolved": True,
            "target_name": target["name"],
            "target_control_type": target["control_type"],
            "target_automation_id": target["automation_id"],
            "narration": narration,
        })
        self._log(base_record)

    # --- Act Mode (scoped to Paint) ---------------------------------------------------

    def _handle_act_question(self, question, base_record):
        if self._pending_plan is not None:
            plan = self._pending_plan
            self._pending_plan = None
            normalized = question.strip().lower()

            if normalized in ACT_CONFIRM_WORDS:
                self._execute_paint_plan(plan, base_record)
                return

            if normalized in ACT_CANCEL_WORDS:
                self._overlay.set_narration("Cancelled.")
                base_record.update({"question": question, "act_cancelled": True})
                self._log(base_record)
                return

            # Neither confirm nor an explicit cancel word -- treat it as a
            # fresh drawing request rather than silently discarding it.
            # E.g. asked for a house, then typed "draw a tree instead" at
            # the confirm prompt -- that should plan the tree, not vanish.
            base_record.update({"question": question, "act_cancelled": True, "act_replaced_with_new_request": True})
            self._log(base_record)
            self._plan_new_drawing(question, base_record)
            return

        self._plan_new_drawing(question, base_record)

    def _plan_new_drawing(self, question, base_record):
        self._overlay.set_narration("Designing a drawing...")
        try:
            plan = act.plan_drawing(question)
        except act.ActError as e:
            self._overlay.set_narration(str(e))
            base_record.update({"question": question, "act_error": str(e)})
            self._log(base_record)
            return

        self._pending_plan = plan
        n_strokes = len(plan["strokes"])
        self._overlay.set_narration(
            f"{plan.get('description', 'A drawing')} ({n_strokes} strokes). "
            "Press Enter to confirm, or type anything else to cancel."
        )
        base_record.update({
            "question": question,
            "act_plan_description": plan.get("description"),
            "act_stroke_count": n_strokes,
            "act_pending": True,
        })
        self._log(base_record)

    def _execute_paint_plan(self, plan, base_record):
        elements, cache_hit, tree_ms = screen_cache.get_ui_tree(self._target_hwnd, platform_win.read_ui_tree)
        base_record.update({"ui_tree_cache_hit": cache_hit, "ui_tree_ms": tree_ms})
        canvas = next(
            (e for e in elements if e["automation_id"] == "image" or "canvas" in e["name"].lower()), None
        )
        pencil = next(
            (e for e in elements if e["automation_id"] == "PencilTool" or e["name"] == "Pencil"), None
        )

        if canvas is None or pencil is None:
            missing = "canvas" if canvas is None else "Pencil tool"
            self._overlay.set_narration(f"Couldn't find the {missing} in this window.")
            base_record.update({"act_executed": False, "act_error": f"{missing} not found"})
            self._log(base_record)
            return

        # Pause cursor-following while we're actively driving the mouse --
        # otherwise the overlay races the drawing itself every frame.
        self._follow_stop.set()
        try:
            self._overlay.set_narration(f"Drawing: {plan.get('description', '')}")
            platform_win.mouse_click(*pencil["center"])
            time.sleep(0.15)

            pixel_strokes = act.strokes_to_pixels(plan["strokes"], canvas["rect"])
            for stroke in pixel_strokes:
                platform_win.draw_stroke(stroke)
                time.sleep(0.05)
        finally:
            if self._ai_mode:
                self._follow_stop.clear()
                self._follow_thread = threading.Thread(target=self._follow_cursor_loop, daemon=True)
                self._follow_thread.start()

        self._overlay.set_narration("Done.")
        base_record.update({
            "act_executed": True,
            "act_plan_description": plan.get("description"),
            "act_stroke_count": len(pixel_strokes),
        })
        self._log(base_record)

    # --- lifecycle ---------------------------------------------------

    def run(self):
        self._overlay.create()

        def _after_ready():
            self._overlay.calibrate()
            self._tray.run_in_background()
            try:
                platform_win.register_hotkey(HOTKEY, self._on_hotkey)
                print(f"Ready. Press {HOTKEY} to toggle AI mode. Logging to {self._log_path}", flush=True)
            except OSError as e:
                print(f"Hotkey registration failed: {e}", flush=True)
                print("AI mode can still be toggled from the tray icon menu.", flush=True)
            try:
                platform_win.register_right_click_interceptor(
                    self._should_intercept_right_click, self._on_right_click
                )
                print("Right-click opens the type box while AI mode is on.", flush=True)
            except OSError as e:
                print(f"Right-click interceptor failed: {e}", flush=True)
                print("Right-click will behave normally even in AI mode.", flush=True)

        self._overlay.run_forever(ready_callback=_after_ready)


def main():
    if sys.platform != "win32":
        sys.exit("Phase 1 only runs on Windows (uses UI Automation + Win32 APIs).")

    # Defensive baseline: a forcefully-killed previous instance (TerminateProcess,
    # e.g. Task Manager or `Stop-Process -Force`) skips the try/finally below
    # entirely -- no Python cleanup code runs on a hard kill. If that happened
    # while AI mode was on, the system cursor scheme would stay swapped
    # indefinitely. Restoring unconditionally at startup is cheap, idempotent,
    # and closes that gap regardless of how the last instance ended.
    cursor_fx.restore_cursor()

    app = App()
    try:
        app.run()
    except Exception:
        traceback.print_exc()
    finally:
        cursor_fx.restore_cursor()


if __name__ == "__main__":
    main()
