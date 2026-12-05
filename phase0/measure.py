"""
Phase 0 measurement script (see the original design plan section 5, Phase 0).

Not a product -- a logger. While you use this machine normally, it polls the
cursor position/shape and asks UI Automation what's under the cursor, timing
every lookup. The exit criteria is a real number: what % of interactions
resolve at Tier 0/1 (cursor shape + accessibility tree) vs would need Tier 2
(vision), and the latency distribution of the Tier 1 lookup.

Usage:
    python measure.py
    (use your machine normally for a while, across ~10 apps incl. 2 ugly ones)
    Ctrl+C to stop

Then:
    python analyze.py
"""

import json
import sys
import time
from pathlib import Path

import win32api
import win32con
import win32gui
import win32process
import psutil
import uiautomation as auto

# --- cursor shape classification (Tier 0) -----------------------------------
#
# Heuristic: LoadCursor(0, IDC_XXX) returns a shared system handle that, for
# unmodified apps, equals the handle GetCursorInfo() reports. Apps with fully
# custom cursors (games, canvas editors) won't match anything here -- that's
# expected and is itself a useful signal (logged as "custom").

_STANDARD_CURSORS = {
    win32con.IDC_ARROW: "arrow",
    win32con.IDC_IBEAM: "ibeam",
    win32con.IDC_WAIT: "wait",
    win32con.IDC_CROSS: "crosshair",
    win32con.IDC_UPARROW: "uparrow",
    win32con.IDC_SIZENWSE: "resize_nwse",
    win32con.IDC_SIZENESW: "resize_nesw",
    win32con.IDC_SIZEWE: "resize_we",
    win32con.IDC_SIZENS: "resize_ns",
    win32con.IDC_SIZEALL: "resize_all",
    win32con.IDC_NO: "no",
    win32con.IDC_HAND: "hand",
    win32con.IDC_APPSTARTING: "wait",
    win32con.IDC_HELP: "help",
}

# Maps raw shape label -> coarse category from the plan's Tier 0 table.
_SHAPE_TO_CATEGORY = {
    "ibeam": "text_edit",
    "hand": "clickable",
    "arrow": "non_interactive",
    "resize_nwse": "resize",
    "resize_nesw": "resize",
    "resize_we": "resize",
    "resize_ns": "resize",
    "resize_all": "resize",
    "wait": "busy",
    "crosshair": "canvas",
    "no": "blocked",
    "help": "help",
    "uparrow": "other",
}


def _build_cursor_handle_map():
    handle_map = {}
    for idc, label in _STANDARD_CURSORS.items():
        try:
            handle_map[win32gui.LoadCursor(0, idc)] = label
        except Exception:
            pass
    return handle_map


_CURSOR_HANDLE_MAP = _build_cursor_handle_map()


def get_cursor_shape():
    """Return (raw_label, category) for the current system cursor."""
    _flags, hcursor, _pos = win32gui.GetCursorInfo()
    if not hcursor:
        return "hidden", "other"
    label = _CURSOR_HANDLE_MAP.get(hcursor)
    if label is None:
        return f"custom:{hcursor}", "custom"
    return label, _SHAPE_TO_CATEGORY.get(label, "other")


# --- window / process at point -----------------------------------------------

def get_window_info(x, y):
    hwnd = win32gui.WindowFromPoint((x, y))
    if not hwnd:
        return None, None
    try:
        root = win32gui.GetAncestor(hwnd, 2)  # GA_ROOT
    except Exception:
        root = hwnd
    try:
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        proc_name = psutil.Process(pid).name()
    except Exception:
        proc_name = None
    try:
        title = win32gui.GetWindowText(root)
    except Exception:
        title = None
    return proc_name, title


# --- UIA lookup (Tier 1), timed ------------------------------------------------

# Control types / empty names that mean "UIA gave us nothing usable" -- in the
# real product this is exactly what falls through to Tier 2 vision.
_UNRESOLVED_CONTROL_TYPES = {"PaneControl", "WindowControl", "CustomControl", "GroupControl", ""}


def query_uia(x, y):
    """Returns (elapsed_ms, control_type, name, automation_id, is_enabled, resolved)."""
    t0 = time.perf_counter()
    try:
        ctrl = auto.ControlFromPoint(x, y)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        if ctrl is None:
            return elapsed_ms, None, None, None, None, False
        control_type = ctrl.ControlTypeName
        name = ctrl.Name
        automation_id = ctrl.AutomationId
        try:
            is_enabled = ctrl.IsEnabled
        except Exception:
            is_enabled = None
        resolved = bool(name) and control_type not in _UNRESOLVED_CONTROL_TYPES
        return elapsed_ms, control_type, name, automation_id, is_enabled, resolved
    except Exception:
        elapsed_ms = (time.perf_counter() - t0) * 1000
        return elapsed_ms, None, None, None, None, False


# --- main loop -------------------------------------------------------------------

POLL_INTERVAL_S = 0.05   # 20Hz cursor-position polling
POS_BUCKET_PX = 4        # only re-query UIA once the cursor has moved this far


def main():
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    session_path = log_dir / f"session-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"

    print(f"Logging to {session_path}")
    print("Use your machine normally. Ctrl+C to stop.\n")

    last_pos = None
    last_shape_label = None
    counts = {"tier1_resolved": 0, "tier2_needed": 0}
    n_events = 0

    with open(session_path, "a", encoding="utf-8") as f:
        try:
            while True:
                x, y = win32api.GetCursorPos()
                shape_label, shape_category = get_cursor_shape()

                moved_enough = (
                    last_pos is None
                    or abs(x - last_pos[0]) > POS_BUCKET_PX
                    or abs(y - last_pos[1]) > POS_BUCKET_PX
                )
                shape_changed = shape_label != last_shape_label

                if moved_enough or shape_changed:
                    proc_name, window_title = get_window_info(x, y)
                    uia_ms, control_type, name, automation_id, is_enabled, resolved = query_uia(x, y)

                    tier_reached = 1 if resolved else 2
                    counts["tier1_resolved" if resolved else "tier2_needed"] += 1
                    n_events += 1

                    record = {
                        "ts": time.time(),
                        "x": x, "y": y,
                        "cursor_shape": shape_label,
                        "cursor_category": shape_category,
                        "process": proc_name,
                        "window_title": window_title,
                        "uia_ms": round(uia_ms, 3),
                        "uia_control_type": control_type,
                        "uia_name": name,
                        "uia_automation_id": automation_id,
                        "uia_is_enabled": is_enabled,
                        "tier_reached": tier_reached,
                    }
                    f.write(json.dumps(record) + "\n")
                    f.flush()

                    if n_events % 20 == 0:
                        total = counts["tier1_resolved"] + counts["tier2_needed"]
                        pct = 100 * counts["tier1_resolved"] / total if total else 0
                        print(f"\r{n_events} events | Tier0+1 resolved: {pct:.1f}%", end="", flush=True)

                    last_pos = (x, y)
                    last_shape_label = shape_label

                time.sleep(POLL_INTERVAL_S)
        except KeyboardInterrupt:
            pass

    total = counts["tier1_resolved"] + counts["tier2_needed"]
    pct = 100 * counts["tier1_resolved"] / total if total else 0
    print(f"\n\nStopped. {total} events logged, {pct:.1f}% resolved at Tier 0/1.")
    print(f"Log: {session_path}")
    print(f'Run: python analyze.py "{session_path}"')


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.exit("This script only runs on Windows (uses UI Automation + Win32 cursor APIs).")
    main()
