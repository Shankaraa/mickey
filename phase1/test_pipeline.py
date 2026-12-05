"""
Fast, no-UI way to exercise the full Phase 1 pipeline against whatever
window has focus, without needing to trigger the global hotkey or type into
the overlay -- built so the pipeline (read_ui_tree -> intent.resolve_target
-> cursor hover) can be iterated on the moment DEEPSEEK_API_KEY is set,
without wiring up a real hotkey-press-and-type interaction each time.

Usage:
    python test_pipeline.py "how do I save this"

Run it from a terminal, then switch focus to the window you want to test
(e.g. Notepad) during the countdown -- it reads whatever window is
foreground when the countdown hits zero, not the terminal it was launched from.
"""

import json
import sys
import time
from pathlib import Path

import win32api
import win32gui

import intent
import platform_win
import tier_resolver

COUNTDOWN_S = 3


def main():
    if len(sys.argv) < 2:
        sys.exit('Usage: python test_pipeline.py "your question"')
    question = " ".join(sys.argv[1:])

    print(f"Switch focus to the target window now -- reading in {COUNTDOWN_S}s...")
    for remaining in range(COUNTDOWN_S, 0, -1):
        print(f"  {remaining}...", flush=True)
        time.sleep(1)

    hwnd = win32gui.GetForegroundWindow()
    x, y = win32api.GetCursorPos()
    record = tier_resolver.resolve(x, y)
    print(f"\nForeground: {record['process']} -- {record['window_title']}")

    elements = platform_win.read_ui_tree(hwnd=hwnd)
    print(f"Found {len(elements)} named elements in the foreground window.")

    try:
        target, narration = intent.resolve_target(question, elements)
    except intent.IntentError as e:
        print(f"IntentError: {e}")
        return

    if target is None:
        print(f"No target resolved. Narration: {narration}")
        record.update({"question": question, "intent_resolved": False, "narration": narration})
    else:
        tx, ty = target["center"]
        print(f"Target: {target['name']} ({target['control_type']}) at ({tx}, {ty})")
        print(f"Narration: {narration}")
        print("Moving cursor there now (hover only, no click)...")
        platform_win.send_input(tx, ty)
        record.update({
            "question": question,
            "intent_resolved": True,
            "target_name": target["name"],
            "target_control_type": target["control_type"],
            "target_automation_id": target["automation_id"],
            "narration": narration,
        })

    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / f"session-{time.strftime('%Y%m%d-%H%M%S')}-cli.jsonl"
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    print(f"Logged to {log_path}")


if __name__ == "__main__":
    main()
