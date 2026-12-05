"""Merges accessibility, OCR and detector elements into one list.

Rules (from the adversarial review, item 44):
* a11y elements always win.
* An OCR box names an unnamed a11y element only if that element is a leaf-sized box (area under 6x the OCR box),
  so big container panes don't swallow every label.
* Detector boxes that overlap an a11y element are dropped. An OCR box inside a detector box names it. A label
  just left of or above an unnamed detector box (within 1.5x line height) names it, matched one-to-one.
* Leftover OCR text becomes `text` elements, which are clickable (menus and links in legacy apps are often just text).
* Detector "text" blobs are only kept if no OCR ran, as anonymous text regions.
"""

from __future__ import annotations

from ..core.types import Element


def _inside(inner, outer, slack=3) -> bool:
    return outer.rect.contains_rect(inner.rect, slack)


def merge(a11y: list[Element], ocr: list[Element], det: list[Element]) -> list[Element]:
    out: list[Element] = list(a11y)
    used_ocr: set[int] = set()

    # 1) OCR names unnamed leaf-sized a11y elements
    for el in a11y:
        if el.name.strip():
            continue
        best = None
        for i, o in enumerate(ocr):
            if i in used_ocr or not _inside(o, el):
                continue
            if el.rect.area > 6 * max(1, o.rect.area):
                continue
            if best is None or o.rect.area > ocr[best].rect.area:
                best = i
        if best is not None:
            el.name = ocr[best].name
            el.extra["named_by"] = "ocr"
            used_ocr.add(best)

    # an OCR box that duplicates an a11y element's name inside its rect is redundant
    for i, o in enumerate(ocr):
        if i in used_ocr:
            continue
        for el in a11y:
            if el.rect.intersect(o.rect).area >= 0.6 * max(1, o.rect.area) and \
                    o.name.strip().lower() in (el.name or "").lower():
                used_ocr.add(i)
                break

    # 2) detector boxes not covered by a11y
    boxes = [d for d in det if d.role != "text"
             and not any(d.rect.iou(a.rect) > 0.5 or a.rect.contains_rect(d.rect, 2) and a.rect.area < 4 * d.rect.area
                         for a in a11y)]
    for b in boxes:
        inside = [(i, o) for i, o in enumerate(ocr) if i not in used_ocr and _inside(o, b)]
        if inside:
            inside.sort(key=lambda t: (t[1].rect.top, t[1].rect.left))
            text = " ".join(o.name for _, o in inside)
            if b.role in ("edit", "combobox", "spin"):
                b.value = text      # text inside a field is its content; its name comes from the adjacent label
            else:
                b.name = text
            b.confidence = min(0.9, b.confidence + 0.25)
            used_ocr.update(i for i, _ in inside)
    # labels next to unnamed boxes (edits and checkboxes are usually labelled from the left or above)
    for b in boxes:
        if b.name:
            continue
        lh = max(12, b.rect.height)
        best, best_d = None, 1e9
        for i, o in enumerate(ocr):
            if i in used_ocr:
                continue
            left_of = (o.rect.right <= b.rect.left + 4 and b.rect.left - o.rect.right < 3 * lh
                       and abs(o.rect.center[1] - b.rect.center[1]) < 0.75 * lh)
            above = (o.rect.bottom <= b.rect.top + 4 and b.rect.top - o.rect.bottom < 1.5 * lh
                     and o.rect.left >= b.rect.left - lh and o.rect.left < b.rect.right)
            right_of = (b.role == "checkbox" and o.rect.left >= b.rect.right - 2 and o.rect.left - b.rect.right < 2 * lh
                        and abs(o.rect.center[1] - b.rect.center[1]) < 0.75 * lh)
            if left_of or above or right_of:
                dist = b.rect.distance_to(*o.rect.center)
                if dist < best_d:
                    best, best_d = i, dist
        if best is None and b.value and b.role in ("edit", "combobox", "spin"):
            b.name, b.value = b.value, ""   # no label anywhere: the visible text is the best handle we have
        if best is not None:
            b.name = ocr[best].name
            b.extra["label"] = "adjacent"
            # the label stays visible as text too, but it's linked so the scorer prefers the control
            b.extra["label_rect"] = ocr[best].rect.to_list()
            used_ocr.add(best)
    out.extend(boxes)

    # 3) leftover OCR text
    for i, o in enumerate(ocr):
        if i not in used_ocr and o.name.strip():
            out.append(o)

    # 4) anonymous text regions only when there was no OCR at all
    if not ocr:
        out.extend(d for d in det if d.role == "text"
                   and not any(a.rect.contains_rect(d.rect, 2) for a in out))
    return out
