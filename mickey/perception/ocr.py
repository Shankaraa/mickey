"""Tier 1.5: OCR. Reads visible text and its position from pixels, for apps that draw text without exposing it.

Backends, tried in order when `ocr: "auto"`:
  1. rapidocr_onnxruntime (pip install rapidocr_onnxruntime): CPU, fast, good on UI text
  2. the tesseract binary on PATH (via its TSV output): available almost everywhere
  3. none: Tier 1.5 is skipped and the detector boxes stay unnamed
A platform can provide its own `ocr(image, origin)` method (the fake platform does), and that is used first.
"""

from __future__ import annotations

import csv
import io
import shutil
import subprocess
from typing import Optional

from ..core.log import get_logger
from ..core.types import Element, Rect

log = get_logger("ocr")


class OcrEngine:
    name = "none"

    def read(self, image, origin=(0, 0)) -> list[Element]:
        return []

    def read_line(self, image, fit: bool = False) -> tuple[str, float]:
        """Reads one already-cropped box (recognition only, no text detection). Engines without it return ''.
        `fit=True` first scales a tall crop to a height the engine reads quickly (see fit_line_height); leave it off
        for crops that were deliberately enlarged to help tiny glyphs."""
        return "", 0.0


LINE_H = 24          # RapidOCR reads a one-line crop in ~8 ms up to ~30 px high, and in ~300 ms from 32 px up
                     # (measured on one laptop); at 24 px it also read a set of rendered button labels best


def fit_line_height(image):
    """A one-line crop at a height the line reader is quick and accurate at: anything taller than 30 px is scaled
    down to LINE_H px (keeping its shape). Small crops are left alone."""
    if image.height <= 30:
        return image
    from PIL import Image
    w = max(8, round(image.width * LINE_H / image.height))
    return image.convert("RGB").resize((w, LINE_H), Image.LANCZOS)


class RapidOcr(OcrEngine):
    name = "rapidocr"

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
        self._eng = RapidOCR()

    def read(self, image, origin=(0, 0)):
        import numpy as np
        res, _ = self._eng(np.asarray(image.convert("RGB")))
        out = []
        for box, text, score in res or []:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            r = Rect(origin[0] + int(min(xs)), origin[1] + int(min(ys)), origin[0] + int(max(xs)), origin[1] + int(max(ys)))
            out.append(Element(id="", role="text", name=str(text).strip(), rect=r, source="ocr", confidence=float(score)))
        return out

    def read_line(self, image, fit: bool = False):
        import numpy as np
        if fit:
            image = fit_line_height(image)
        res, _ = self._eng(np.asarray(image.convert("RGB")), use_det=False, use_cls=False)
        if not res:
            return "", 0.0
        first = res[0]
        # Older versions return (text, score); newer ones return (box, text, score) even without detection.
        text, score = (first[-2], first[-1]) if len(first) >= 3 else first
        return str(text).strip(), float(score)


class TesseractOcr(OcrEngine):
    name = "tesseract"

    def __init__(self, exe: str):
        self.exe = exe

    def read(self, image, origin=(0, 0)):
        # upscaling helps tesseract a lot on 9-11 px UI fonts
        img = image.convert("L")
        scale = 2 if max(img.size) < 2000 else 1
        if scale > 1:
            img = img.resize((img.width * scale, img.height * scale))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        try:
            p = subprocess.run([self.exe, "stdin", "stdout", "--psm", "11", "tsv"], input=buf.getvalue(),
                               capture_output=True, timeout=8)
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning("tesseract failed: %s", e)
            return []
        rows = list(csv.DictReader(io.StringIO(p.stdout.decode("utf-8", "replace")), delimiter="\t",
                                   quoting=csv.QUOTE_NONE))
        # group words into lines by (block, paragraph, line)
        lines: dict[tuple, list[dict]] = {}
        for r in rows:
            try:
                if not r.get("text", "").strip() or float(r.get("conf", -1)) < 40:
                    continue
                lines.setdefault((r["block_num"], r["par_num"], r["line_num"]), []).append(r)
            except (ValueError, KeyError):
                continue
        out = []
        for words in lines.values():
            # split a line at large gaps, since UI rows often hold several separate labels
            words.sort(key=lambda r: int(r["left"]))
            group: list[dict] = []
            for wd in words + [None]:
                if wd is not None and group:
                    prev = group[-1]
                    gap = int(wd["left"]) - (int(prev["left"]) + int(prev["width"]))
                    if gap > 3 * int(prev["height"]):
                        out.append(_tess_group(group, origin, scale)); group = []
                if wd is not None:
                    group.append(wd)
            if group:
                out.append(_tess_group(group, origin, scale))
        return out


def _tess_group(group, origin, scale) -> Element:
    l = min(int(w["left"]) for w in group)
    t = min(int(w["top"]) for w in group)
    r = max(int(w["left"]) + int(w["width"]) for w in group)
    b = max(int(w["top"]) + int(w["height"]) for w in group)
    conf = sum(float(w["conf"]) for w in group) / len(group) / 100.0
    rect = Rect(origin[0] + l // scale, origin[1] + t // scale, origin[0] + r // scale, origin[1] + b // scale)
    return Element(id="", role="text", name=" ".join(w["text"] for w in group), rect=rect, source="ocr",
                   confidence=conf)


def make_ocr(spec: str) -> OcrEngine:
    if spec == "off":
        return OcrEngine()
    if spec in ("auto", "rapidocr"):
        try:
            return RapidOcr()
        except Exception as e:  # noqa: BLE001
            if spec == "rapidocr":
                log.error("rapidocr unavailable: %s", e)
    if spec in ("auto", "tesseract"):
        exe = shutil.which("tesseract")
        if exe:
            return TesseractOcr(exe)
        if spec == "tesseract":
            log.error("tesseract was not found on PATH")
    log.info("no OCR backend available, so Tier 1.5 is disabled")
    return OcrEngine()


def platform_or_engine(platform, engine: OcrEngine):
    fn: Optional[object] = getattr(platform, "ocr", None)
    if callable(fn):
        class _P(OcrEngine):
            name = f"{platform.name}-ocr"

            def read(self, image, origin=(0, 0)):
                return fn(image, origin)

            def read_line(self, image, fit: bool = False):
                return engine.read_line(image, fit)
        return _P()
    return engine
