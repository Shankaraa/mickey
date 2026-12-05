"""Frozen feature extractors for states and actions. These are the "encoder" side of the JEPA-style world model.

Following the adversarial review (#12, #13), the state vector is built mostly from the merged element list rather
than raw pixels, because pixel statistics are dominated by wallpaper, document content and clocks:
  * a hashed bag of (role, normalized name) tokens            512 dims
  * a hashed bag of (role, coarse position cell)               128 dims
  * focused element role and name, the dialog flag, and a window title hash   64 dims
  * a coarse 8x8 greyscale thumbnail (layout cue)              64 dims
The features are fixed (nothing is learned here), so the predictor's target stays fixed and can't collapse.
"""

from __future__ import annotations

import hashlib
import re

import numpy as np

from ..core.types import ACTION_TYPES, Action, Element, Observation
from ..perception.ids import normalize_name

D_NAMES, D_LAYOUT, D_META, D_THUMB = 512, 128, 64, 64
STATE_DIM = D_NAMES + D_LAYOUT + D_META + D_THUMB
_ROLE_LIST = ("button", "edit", "text", "menuitem", "checkbox", "radio", "combobox", "listitem", "tab", "link",
              "treeitem", "cell", "icon", "document", "slider", "other")
ACTION_DIM = len(ACTION_TYPES) + len(_ROLE_LIST) + 64 + 4 + 2
_word = re.compile(r"\w+", re.UNICODE)


def _h(s: str, mod: int) -> tuple[int, float]:
    d = hashlib.blake2s(s.encode("utf-8"), digest_size=8).digest()
    v = int.from_bytes(d, "little")
    return v % mod, (1.0 if (v >> 40) & 1 else -1.0)


def _tokens(name: str) -> list[str]:
    return [w for w in _word.findall(normalize_name(name)) if len(w) > 1][:8]


def state_vector(obs: Observation) -> np.ndarray:
    v = np.zeros(STATE_DIM, dtype=np.float32)
    names = v[:D_NAMES]
    layout = v[D_NAMES:D_NAMES + D_LAYOUT]
    meta = v[D_NAMES + D_LAYOUT:D_NAMES + D_LAYOUT + D_META]
    thumb = v[D_NAMES + D_LAYOUT + D_META:]
    w = obs.window.rect if obs.window else None
    for e in obs.elements:
        for tok in _tokens(e.name) or ["_"]:
            i, s = _h(f"{e.role}|{tok}", D_NAMES)
            names[i] += s
        if w and w.width and w.height:
            cx, cy = e.center
            cell = (int(6 * (cx - w.left) / w.width), int(6 * (cy - w.top) / w.height))
            i, s = _h(f"{e.role}|{cell}", D_LAYOUT)
            layout[i] += s
        if e.focused:
            for tok in _tokens(e.name) or ["_"]:
                i, s = _h(f"focus|{e.role}|{tok}", D_META)
                meta[i] += 2 * s
    if obs.window:
        title = re.sub(r"\d+", "0", obs.window.title.lower())
        for tok in _tokens(title):
            i, s = _h(f"title|{tok}", D_META)
            meta[i] += s
    if any(e.role == "dialog" for e in obs.elements):
        meta[0] += 3.0
    # sublinear scaling so that long lists don't dominate, then L2-normalise each block
    for block in (names, layout, meta):
        np.copyto(block, np.sign(block) * np.sqrt(np.abs(block)))
        n = np.linalg.norm(block)
        if n > 0:
            block /= n
    if obs.screenshot is not None:
        t = np.asarray(obs.screenshot.convert("L").resize((8, 8)), dtype=np.float32).flatten() / 255.0
        t = t - t.mean()
        n = np.linalg.norm(t)
        thumb[:] = (t / n if n > 0 else t) * 0.5
    return v


def action_vector(action: Action, obs: Observation) -> np.ndarray:
    v = np.zeros(ACTION_DIM, dtype=np.float32)
    o = 0
    if action.type in ACTION_TYPES:
        v[ACTION_TYPES.index(action.type)] = 1.0
    o += len(ACTION_TYPES)
    el = obs.by_id(action.target) if action.target else None
    if el is not None:
        r = el.role if el.role in _ROLE_LIST else "other"
        v[o + _ROLE_LIST.index(r)] = 1.0
    o += len(_ROLE_LIST)
    words = _tokens(el.name) if el is not None else []
    if action.type == "key":
        words = words + [f"key:{action.text.lower()}"]
    for tok in words:
        i, s = _h(tok, 64)
        v[o + i] += s
    nrm = np.linalg.norm(v[o:o + 64])
    if nrm > 0:
        v[o:o + 64] /= nrm
    o += 64
    w = obs.window.rect if obs.window else None
    if el is not None and w and w.width and w.height:
        cx, cy = el.center
        v[o] = (cx - w.left) / w.width
        v[o + 1] = (cy - w.top) / w.height
        v[o + 2] = el.rect.width / w.width
        v[o + 3] = el.rect.height / w.height
    o += 4
    v[o] = min(1.0, len(action.text) / 50.0)
    v[o + 1] = float(np.sign(action.dy))
    return v


def element_key(el: Element) -> str:
    return f"{el.role}|{normalize_name(el.name)}"
