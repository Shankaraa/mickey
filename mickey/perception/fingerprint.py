"""Cheap screen fingerprints, used for caching, verifying an action had an effect, and matching screens in replay and memory.

* `fingerprint(img)`: an exact-ish signature (a 32x32 greyscale image quantized to 16 levels), as a hex string
* `dhash(img)`: a 64-bit difference hash. Its Hamming distance measures how similar two screens look
* `changed(a, b)`: the fraction of 32x32 cells that differ noticeably, used to verify that something happened
"""

from __future__ import annotations

import hashlib

import numpy as np


def _small(img, size=32) -> np.ndarray:
    return np.asarray(img.convert("L").resize((size, size)), dtype=np.int16)


def fingerprint(img) -> str:
    if img is None:
        return ""
    q = (_small(img) // 16).astype(np.uint8)
    return hashlib.blake2s(q.tobytes(), digest_size=8).hexdigest()


def dhash(img, size: int = 8) -> int:
    if img is None:
        return 0
    a = np.asarray(img.convert("L").resize((size + 1, size)), dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def change_ratio(a, b) -> float:
    """The fraction of 32x32 cells whose brightness changed by more than 6 levels."""
    if a is None or b is None:
        return 1.0
    if a.size != b.size:
        return 1.0
    return float((np.abs(_small(a) - _small(b)) > 6).mean())


def region_changed(a, b, rect_rel) -> bool:
    """Whether the region (left, top, right, bottom, relative to the image) differs between the two images."""
    if a is None or b is None or a.size != b.size:
        return True
    l, t, r, btm = [int(v) for v in rect_rel]
    l, t = max(0, l), max(0, t)
    r, btm = min(a.width, r), min(a.height, btm)
    if r - l < 2 or btm - t < 2:
        return False
    ca = np.asarray(a.crop((l, t, r, btm)).convert("L"), dtype=np.int16)
    cb = np.asarray(b.crop((l, t, r, btm)).convert("L"), dtype=np.int16)
    return bool((np.abs(ca - cb) > 24).mean() > 0.01)
