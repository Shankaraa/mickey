"""
Screen diffing/caching -- Phase 2 item from the original design plan (see the project log
v0.0.19's status checkpoint: "streaming ASR, true Set-of-Mark grounding, and
screen diffing/caching not started").

read_ui_tree() walks the UIA tree (up to platform_win.MAX_TREE_VISITS nodes
via COM calls) on every single question in app.py, even when the target
window hasn't visibly changed since the last question against it (e.g. two
questions in a row about the same static dialog). That's wasted work the
tiered-ladder design (the original design plan section 3.1) is supposed to avoid.

Approach: before doing the real UIA walk, take a cheap downscaled greyscale
thumbnail of the window and compare it to the thumbnail from the last call
against that hwnd. If they match byte-for-byte, the window's visible content
almost certainly hasn't changed, so the previous elements list is reused
as-is. If they differ (or there's no prior entry), do the real walk and
cache its result under the new thumbnail.

This is a heuristic, not a guarantee -- a change confined to a region that
happens to average out identically in a 24x24 greyscale thumbnail would be
missed. Deliberately biased toward "cheap and almost always right" over
"perfectly correct," matching the tiered-ladder design's own Tier 0/1
philosophy of cheap signals before expensive ones.
"""

import time

import win32gui
from PIL import ImageGrab

_THUMB_SIZE = (24, 24)
_MAX_CACHED_WINDOWS = 20  # bound memory growth across a long-running session

_cache = {}  # hwnd -> {"signature": bytes, "elements": list, "ts": float}
_hits = 0
_misses = 0


def _compute_signature(hwnd):
    rect = win32gui.GetWindowRect(hwnd)
    image = ImageGrab.grab(bbox=rect)
    thumb = image.convert("L").resize(_THUMB_SIZE)
    return thumb.tobytes()


def get_ui_tree(hwnd, reader):
    """
    hwnd: the window to read.
    reader: platform_win.read_ui_tree, passed in rather than imported to
        avoid a circular import (platform_win doesn't need to know about
        caching).

    Returns (elements, cache_hit, elapsed_ms) -- the hit flag and timing are
    surfaced so app.py can log real before/after numbers instead of just
    assuming this helps, per this project's habit of verifying rather than
    assuming .
    """
    global _hits, _misses
    t0 = time.perf_counter()

    try:
        signature = _compute_signature(hwnd)
    except Exception:
        signature = None  # can't fingerprint -- fall through to an uncached read

    cached = _cache.get(hwnd)
    if signature is not None and cached is not None and cached["signature"] == signature:
        _hits += 1
        elapsed_ms = (time.perf_counter() - t0) * 1000
        return cached["elements"], True, round(elapsed_ms, 3)

    elements = reader(hwnd=hwnd)
    _misses += 1

    if signature is not None:
        if len(_cache) >= _MAX_CACHED_WINDOWS and hwnd not in _cache:
            oldest_hwnd = min(_cache, key=lambda h: _cache[h]["ts"])
            del _cache[oldest_hwnd]
        _cache[hwnd] = {"signature": signature, "elements": elements, "ts": time.time()}

    elapsed_ms = (time.perf_counter() - t0) * 1000
    return elements, False, round(elapsed_ms, 3)


def stats():
    total = _hits + _misses
    return {
        "hits": _hits,
        "misses": _misses,
        "hit_rate": round(_hits / total, 3) if total else 0.0,
    }
