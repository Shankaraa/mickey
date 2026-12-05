"""
Tier 0 (cursor shape) + Tier 1 (UI Automation) resolution.

Ported from phase0/measure.py, unchanged in behavior -- just repackaged as
importable functions instead of a standalone poll loop, so phase1/app.py can
call them on-demand (hover prefetch, per-query resolution) instead of on a
fixed timer.
"""

import time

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
        return None, None, None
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
    return proc_name, title, root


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


def resolve(x, y):
    """One-shot Tier 0 + Tier 1 resolution at a point. Returns a dict ready to log."""
    shape_label, shape_category = get_cursor_shape()
    proc_name, window_title, _hwnd = get_window_info(x, y)
    uia_ms, control_type, name, automation_id, is_enabled, resolved = query_uia(x, y)

    return {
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
        "tier_reached": 1 if resolved else 2,
    }
