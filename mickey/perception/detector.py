"""Finds UI elements from pixels alone, for apps with no accessibility tree.

The default backend is a heuristic that needs only numpy (and scipy.ndimage if available). It finds:
  * boxed controls: closed rectangular outlines or filled panels that differ from the background
    (buttons, edits, list rows, checkboxes)
  * text blobs: compact clusters of high-contrast strokes (labels, menu items, links)
The roles are guesses from shape: wide and short with a light fill → edit; a small square → checkbox; a medium box → button.

An optional ONNX backend (`detector: "onnx:<path>"`) accepts any YOLO-style UI detector with output
[N, 6] = x1,y1,x2,y2,score,class. Check the license of the model you supply. OmniParser's detector is AGPL.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from ..core.log import get_logger
from ..core.types import Element, Rect

log = get_logger("detector")

try:  # optional, much faster component labeling
    from scipy import ndimage as _ndi  # type: ignore
except Exception:  # noqa: BLE001
    _ndi = None


def _label(mask: np.ndarray):
    if _ndi is not None:
        lab, n = _ndi.label(mask)
        objs = _ndi.find_objects(lab)
        return [(s[0].start, s[1].start, s[0].stop, s[1].stop) for s in objs if s is not None]
    return _label_numpy(mask)


def _label_numpy(mask: np.ndarray):
    """Two-pass union-find labeling (4-connectivity) without scipy. Fine at downscaled sizes."""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    parent = [0]

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    nxt = 1
    for y in range(h):
        row = mask[y]
        for x in range(w):
            if not row[x]:
                continue
            up = labels[y - 1, x] if y else 0
            left = labels[y, x - 1] if x else 0
            if up and left:
                a, b = find(up), find(left)
                labels[y, x] = min(a, b)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            elif up or left:
                labels[y, x] = up or left
            else:
                parent.append(nxt)
                labels[y, x] = nxt
                nxt += 1
    boxes: dict[int, list[int]] = {}
    ys, xs = np.nonzero(labels)
    for y, x in zip(ys.tolist(), xs.tolist()):
        r = find(labels[y, x])
        b = boxes.get(r)
        if b is None:
            boxes[r] = [y, x, y + 1, x + 1]
        else:
            b[0] = min(b[0], y); b[1] = min(b[1], x); b[2] = max(b[2], y + 1); b[3] = max(b[3], x + 1)
    return [tuple(b) for b in boxes.values()]


class HeuristicDetector:
    name = "heuristic"

    def detect(self, image, origin: tuple[int, int] = (0, 0), scale: float = 1.0) -> list[Element]:
        """image: a PIL image of a window region; origin: its top-left corner in screen coordinates."""
        gray = np.asarray(image.convert("L"), dtype=np.int16)
        if gray.size == 0:
            return []
        h, w = gray.shape
        out: list[Element] = []

        # 1) boxed controls: strong horizontal and vertical edges forming closed outlines
        gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
        gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
        edges = (gx > 40) | (gy > 40)
        # fill regions enclosed by edges: label the non-edge areas and keep the components that don't touch the border
        regions = _label(~edges)
        bg = int(np.median(gray))
        for (y0, x0, y1, x1) in regions:
            bw, bh = x1 - x0, y1 - y0
            if bw < 10 or bh < 10 or bw > w * 0.95 or bh > h * 0.6:
                continue
            if y0 <= 1 or x0 <= 1 or y1 >= h - 1 or x1 >= w - 1:
                continue
            fill = gray[y0:y1, x0:x1]
            mean = float(fill.mean())
            role = _guess_box_role(bw, bh, mean, bg)
            if role is None:
                continue
            r = Rect(origin[0] + int(x0 / scale) - 1, origin[1] + int(y0 / scale) - 1,
                     origin[0] + int(x1 / scale) + 1, origin[1] + int(y1 / scale) + 1)
            out.append(Element(id="", role=role, name="", rect=r, source="detector", confidence=0.55))

        # 2) text blobs: dilate the dark (or light, on dark themes) strokes horizontally, then label them
        dark_on_light = bg > 128
        ink = (gray < bg - 60) if dark_on_light else (gray > bg + 60)
        ink = ink & ~_long_lines(edges)
        k = 6
        dil = ink.copy()
        for s in range(1, k):
            dil[:, s:] |= ink[:, :-s]
            dil[:, :-s] |= ink[:, s:]
        dil[1:, :] |= dil[:-1, :]
        for (y0, x0, y1, x1) in _label(dil):
            bw, bh = x1 - x0, y1 - y0
            if bh < 6 or bh > 40 or bw < 8 or bw > w * 0.9:
                continue
            r = Rect(origin[0] + int(x0 / scale), origin[1] + int(y0 / scale),
                     origin[0] + int(x1 / scale), origin[1] + int(y1 / scale))
            out.append(Element(id="", role="text", name="", rect=r, source="detector", confidence=0.4))
        return _nms(out)


def _long_lines(edges: np.ndarray) -> np.ndarray:
    """A mask of long straight edge runs (box borders), so that they aren't mistaken for text ink."""
    m = np.zeros_like(edges)
    run = 25
    if edges.shape[1] > run:
        csum = np.cumsum(edges, axis=1, dtype=np.int32)
        horiz = (csum[:, run:] - csum[:, :-run]) >= run - 1
        m[:, run:] |= horiz
    if edges.shape[0] > run:
        csum = np.cumsum(edges, axis=0, dtype=np.int32)
        vert = (csum[run:, :] - csum[:-run, :]) >= run - 1
        m[run:, :] |= vert
    return m


def _guess_box_role(bw: int, bh: int, mean: float, bg: int) -> Optional[str]:
    if 10 <= bw <= 22 and 10 <= bh <= 22 and abs(bw - bh) <= 4:
        return "checkbox"
    if bh <= 44 and bw >= 3 * bh and mean > bg + 8:
        return "edit"
    if bh <= 44 and bw >= 40 and bw >= 6 * bh:
        return "listitem"
    if 16 <= bh <= 60 and 30 <= bw <= 320:
        return "button"
    return None


def _nms(els: list[Element], thr: float = 0.7) -> list[Element]:
    """Removes near-duplicate boxes. When boxes overlap heavily, the higher-confidence (boxed) detection is kept."""
    els = sorted(els, key=lambda e: (-e.confidence, -e.rect.area))
    keep: list[Element] = []
    for e in els:
        if all(e.rect.iou(k.rect) < thr for k in keep):
            keep.append(e)
    return keep


class OnnxDetector:
    name = "onnx"

    def __init__(self, path: str, classes: Optional[list[str]] = None, size: int = 640, score: float = 0.3):
        import onnxruntime as ort  # type: ignore  # optional
        self.sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        self.inp = self.sess.get_inputs()[0].name
        self.size = size
        self.score = score
        self.classes = classes or ["button", "edit", "checkbox", "icon", "text", "listitem", "menuitem", "combobox"]

    def detect(self, image, origin=(0, 0), scale: float = 1.0) -> list[Element]:
        img = image.convert("RGB")
        sx, sy = img.width / self.size, img.height / self.size
        arr = np.asarray(img.resize((self.size, self.size)), dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        raw = np.asarray(self.sess.run(None, {self.inp: arr})[0]).reshape(-1, 6)
        out = []
        for x1, y1, x2, y2, s, c in raw:
            if s < self.score:
                continue
            role = self.classes[int(c)] if int(c) < len(self.classes) else "other"
            r = Rect(origin[0] + int(x1 * sx / scale), origin[1] + int(y1 * sy / scale),
                     origin[0] + int(x2 * sx / scale), origin[1] + int(y2 * sy / scale))
            out.append(Element(id="", role=role, name="", rect=r, source="detector", confidence=float(s)))
        return _nms(out)


def make_detector(spec: str):
    if spec == "off":
        return None
    if spec.startswith("onnx:"):
        try:
            return OnnxDetector(spec[5:])
        except Exception as e:  # noqa: BLE001
            log.error("ONNX detector unavailable (%s); falling back to the heuristic detector", e)
    return HeuristicDetector()
