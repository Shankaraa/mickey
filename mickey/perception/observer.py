"""The observer runs the tier ladder and produces one Observation for the target window.

    Tier 0   cursor shape (microseconds; not available on Wayland)
    Tier 1   accessibility tree (ms)
    Tier 1.5 OCR, only when the a11y tree is thin (legacy apps)
    Tier 2   the pixel detector, plus cloud vision later in grounding (only if enabled)

The accessibility tree and the screenshot are read in parallel. OCR and the detector only run when the a11y result
looks thin, meaning too few named interactive elements for the window size. That decision is logged per observation,
so the published "how often vision was needed" number stays honest.
Caching: a read is reused whole only when the screenshot is pixel-identical (outside mickey's own overlay) and the
accessibility tree is unchanged; otherwise only the changed regions are re-read. Without a screenshot, an unchanged
non-empty accessibility tree is reused until the next mickey action invalidates it (review #30).
"""

from __future__ import annotations

import concurrent.futures as cf
import time
from collections import OrderedDict
from typing import Optional

from ..core.config import PerceptionConfig
from ..core.log import Timings, get_logger
from ..core.types import Element, Observation, Rect, WindowInfo
from . import fingerprint as fp
from . import live
from .detector import make_detector
from .ids import assign_ids, id_table
from .merge import merge
from .ocr import make_ocr, platform_or_engine

log = get_logger("observer")


def _cjk(text: str) -> bool:
    return any("\u3000" <= ch <= "\u9fff" or "\uff00" <= ch <= "\uffef" for ch in text)


class Observer:
    def __init__(self, platform, cfg: Optional[PerceptionConfig] = None):
        self.p = platform
        self.cfg = cfg or PerceptionConfig()
        self.ocr = platform_or_engine(platform, make_ocr(self.cfg.ocr))
        self.detector = make_detector(self.cfg.detector)
        self._pool = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="observe")
        self._cache: OrderedDict = OrderedDict()   # window key -> (fingerprint, elements, tiers)
        self.stats = {"observations": 0, "cache_hits": 0, "tier_counts": {"0": 0, "1": 0, "1.5": 0, "2": 0},
                      "exact_hits": 0, "incremental": 0, "full_reads": 0}
        self.incremental = True      # re-read only the regions whose pixels changed (perception/live.py)
        import threading
        self.pixel_lock = threading.Lock()   # OCR and detector engines are not assumed to be thread-safe
        self._px_ok = False
        self._px_fail = False
        self.max_dirty = 0.4         # above this share of the window changed, a full read is cheaper and safer

    def invalidate(self, window: Optional[WindowInfo] = None) -> None:
        """After an action, the coarse fingerprint shortcut must not be trusted (review #30). The last screenshot and
        what was read from it are kept: they are only ever reused through an exact pixel comparison, which can't be fooled."""
        for k in ([self._wkey(window)] if window is not None else list(self._cache)):
            c = self._cache.get(k)
            if c is not None:
                c["sig"] = ""
                c["valid"] = False

    @staticmethod
    def _wkey(w: WindowInfo) -> str:
        return f"{w.app}|{w.handle}"

    def _is_thin(self, a11y: list[Element], win: WindowInfo) -> bool:
        named = [e for e in a11y if e.name.strip() and e.interactive]
        need = max(3, min(12, (win.rect.area // 120_000)))
        return len(named) < need

    def observe(self, window: Optional[WindowInfo] = None, *, want_screenshot: bool = True,
                force: bool = False, timings: Optional[Timings] = None, shot=None,
                shot_rect: Optional[Rect] = None) -> Observation:
        """`shot` is a screenshot of the window the caller has just taken (the settle loop does), so it isn't captured twice."""
        t = timings or Timings()
        win = self.p.refresh_window(window) if window is not None else self.p.foreground_window()
        cursor = self.p.cursor_pos()
        with t.stage("tier0"):
            shape = self.p.cursor_shape()
        if win is None:
            return Observation(window=None, elements=[], cursor=cursor, cursor_shape=shape, tiers=dict(t.ms))

        caps = self.p.capabilities()
        if shot is not None and (shot.size != (win.rect.width, win.rect.height)
                                 or (shot_rect is not None and shot_rect != win.rect)):
            shot = None                      # the window moved or resized since: the hint is useless
        shot_f = (self._pool.submit(self._capture, win.rect)
                  if (shot is None and want_screenshot and caps.screenshot) else None)
        with t.stage("tier1"):
            try:
                a11y = self.p.read_tree(win, self.cfg.max_elements, self.cfg.max_tree_visits, self.cfg.tree_timeout_ms)
            except Exception as e:  # noqa: BLE001 -- logged, the ladder continues to the pixel tiers
                log.warning("a11y read failed for %s: %s", win.app, e)
                a11y = []
        if shot_f is not None:
            with t.stage("capture"):
                try:
                    shot = shot_f.result(timeout=5)
                except Exception as e:  # noqa: BLE001
                    log.warning("capture failed: %s", e)
        sig = fp.fingerprint(shot) if shot is not None else ""

        key = self._wkey(win)
        cached = self._cache.get(key)
        mask = self._mask_rects(win.rect)    # mickey's own overlay windows painted over in this screenshot
        # every property the gate or the planner reads; a state change with no visible pixels must still invalidate
        a11y_sig = "|".join(f"{e.role}:{e.name}:{e.value}:{e.rect.to_list()}:{int(e.enabled)}:{int(e.focused)}:"
                            f"{getattr(e, 'checked', '')}:{getattr(e, 'selected', '')}" for e in a11y)
        elements = None
        tier = "0"
        need_px = shot is not None and self._is_thin(a11y, win)
        px_ok = cached is not None and (cached.get("px") or not need_px)   # what was cached covers what's needed now
        same_rect = cached is not None and cached["rect"] == win.rect
        # Anything under mickey's overlay is invisible in both screenshots, so "no pixel changed" proves nothing there.
        mask_clear = cached is not None and not mask and not cached.get("mask")
        if cached is not None and px_ok and same_rect and mask_clear and shot is not None \
                and cached["shot"] is not None and cached["a11y_sig"] == a11y_sig and live.same(cached["shot"], shot):
            # Not one pixel and not one accessible property changed: everything read last time is still true.
            # (force only means "don't trust a stale cache"; an exact comparison isn't stale.)
            self.stats["exact_hits"] += 1
            elements = [Element.from_dict(d) for d in cached["elements"]]
            tier = cached["tier"]
            ocr_els, det_els = self._copies(cached["ocr"]), self._copies(cached["det"])
        elif (not force and shot is None and cached is not None and px_ok and same_rect and cached.get("valid")
              and cached["shot"] is None and a11y_sig and cached["a11y_sig"] == a11y_sig):
            # No screenshot at all (none wanted, or none possible): the accessibility tree is the whole read, so an
            # identical non-empty tree in an unmoved window, with no mickey action since, is the same screen. With a
            # screenshot the coarse fingerprint is never trusted: the exact comparison above or the incremental
            # dirty-region read below decides.
            self.stats["cache_hits"] += 1
            elements = [Element.from_dict(d) for d in cached["elements"]]
            tier = cached["tier"]
            ocr_els, det_els = self._copies(cached["ocr"]), self._copies(cached["det"])
        if elements is None:
            prev = cached if (self.incremental and cached is not None and cached.get("px") and shot is not None
                              and cached["shot"] is not None and same_rect) else None
            self._px_ok = False
            force_boxes = self._mask_boxes(mask, (cached or {}).get("mask") or [], win.rect) if prev is not None else []
            elements, tier, ocr_els, det_els = self._build(a11y, shot, win, t, prev, force_boxes,
                                                           ids=(cached or {}).get("ids") if same_rect else None)
            px_read = self._px_ok
        else:
            px_read = bool(cached.get("px"))
        self._cache[key] = {"sig": sig, "a11y_sig": a11y_sig, "elements": [e.to_dict() for e in elements],
                            "tier": tier, "shot": shot, "rect": win.rect, "px": px_read, "valid": True,
                            "mask": [r.to_list() for r in mask], "ids": id_table(elements, win.rect),
                            "ocr": self._copies(ocr_els), "det": self._copies(det_els)}
        self._cache.move_to_end(key)
        while len(self._cache) > self.cfg.cache_windows:
            self._cache.popitem(last=False)

        self.stats["observations"] += 1
        self.stats["tier_counts"][tier] = self.stats["tier_counts"].get(tier, 0) + 1
        pointed = self._pointed(elements, cursor)
        obs = Observation(window=win, elements=elements, cursor=cursor, cursor_shape=shape, screenshot=shot,
                          fingerprint=sig, tiers=dict(t.ms), pointed=pointed)
        obs.tiers["reached"] = tier
        return obs

    def grab(self, window: WindowInfo):
        """One masked screenshot of the window's last known rectangle, nothing else (the settle loop polls this)."""
        return self._capture(window.rect)

    def _capture(self, rect: Rect):
        img = self.p.capture(rect)
        return self._mask_own_windows(img, rect)

    def _mask_rects(self, rect: Rect) -> list:
        """mickey's own windows that overlap `rect` (they are painted over in every capture of it)."""
        own = getattr(self.p, "own_window_rects", None)
        if not callable(own):
            return []
        try:
            return [r for r in (own() or []) if r.intersect(rect).area > 0]
        except Exception as e:  # noqa: BLE001
            log.debug("own_window_rects failed: %s", e)
            return []

    @staticmethod
    def _mask_boxes(mask: list, old_mask: list, rect: Rect) -> list:
        """The masked regions (now and in the cached read) as image boxes: they must be re-read, never kept."""
        out = []
        for r in list(mask) + [Rect(*m) for m in old_mask]:
            i = r.intersect(rect)
            if i.area > 0:
                out.append((i.left - rect.left, i.top - rect.top, i.right - rect.left, i.bottom - rect.top))
        return out

    def _mask_own_windows(self, img, rect: Rect):
        """Paints over mickey's own overlay windows so they never get into OCR, diffs or prompts (review #6)."""
        own = getattr(self.p, "own_window_rects", None)
        if img is None or not callable(own):
            return img
        rects = own()
        if not rects:
            return img
        from PIL import ImageDraw
        img = img.copy()
        d = ImageDraw.Draw(img)
        for r in rects:
            i = r.intersect(rect)
            if i.area > 0:
                d.rectangle((i.left - rect.left, i.top - rect.top, i.right - rect.left, i.bottom - rect.top),
                            fill=(127, 127, 127))
        return img

    def _build(self, a11y: list[Element], shot, win: WindowInfo, t: Timings, prev=None, force_boxes=(), ids=None):
        tier = "1" if a11y else "0"
        ocr_els: list[Element] = []
        det_els: list[Element] = []
        if shot is not None and self._is_thin(a11y, win):
            self._px_fail = False
            origin = (win.rect.left, win.rect.top)
            boxes = None
            if prev is not None:
                boxes = live.dirty_boxes(prev["shot"], shot)
                if boxes is not None and force_boxes:
                    boxes = live.merge_boxes(boxes + [live.clamp(b, *shot.size) for b in force_boxes])
                if boxes is not None:
                    boxes = self._expand(boxes, prev["ocr"] + prev["det"], origin, shot.size)
                    if live.coverage(boxes, *shot.size) > self.max_dirty:
                        boxes = None
            if boxes is None:
                self.stats["full_reads"] += 1
                det_els, ocr_els = self._read_pixels(shot, origin, t)
            else:
                self.stats["incremental"] += 1
                keep = lambda e: not any(live.touches(self._to_box(e, origin), b) for b in boxes)   # noqa: E731
                det_els = [e for e in prev["det"] if keep(e)]
                ocr_els = [e for e in prev["ocr"] if keep(e)]
                for b in boxes:
                    d, o = self._read_pixels(shot.crop(b), (origin[0] + b[0], origin[1] + b[1]), t)
                    det_els += d
                    ocr_els += o
            self._px_ok = not self._px_fail       # a failed read is never cached as "nothing there"
            if ocr_els:
                tier = "1.5"
            if det_els and not a11y:
                tier = "2" if not ocr_els else "1.5"
        merged = merge(a11y, self._copies(ocr_els), self._copies(det_els))   # merge edits in place; keep ours clean
        # OCR reads the window's own title bar. Mark it as a header so it's never picked as a click target.
        title = (win.title or "").strip().lower()
        for e in merged:
            if e.source == "ocr" and title and e.name.strip().lower() == title and e.rect.top - win.rect.top < 40:
                e.role = "header"
        merged = [e for e in merged if e.rect.width > 0 and e.rect.height > 0
                  and e.rect.intersect(win.rect).area > 0][: self.cfg.max_elements]
        return assign_ids(merged, ids, win.rect), tier, ocr_els, det_els

    @staticmethod
    def _copies(els: list[Element]) -> list[Element]:
        """merge() names and edits elements in place, so the cache keeps its own copies."""
        return [Element.from_dict(e.to_dict()) for e in els]

    @staticmethod
    def _to_box(e: Element, origin) -> tuple:
        r = e.rect
        return (r.left - origin[0], r.top - origin[1], r.right - origin[0], r.bottom - origin[1])

    def _expand(self, boxes, old: list[Element], origin, size) -> list:
        """Grows each changed box to take in every earlier element it touches (so none is cut in half), then pads
        it a little so borders and labels next to a change are re-read with it."""
        w, h = size
        out = [live.grow_box(b, 8, w, h) for b in boxes]
        for _ in range(64):                      # until nothing grows (each pass only grows boxes, so it ends)
            moved = False
            for i, b in enumerate(out):
                for e in old:
                    eb = live.clamp(self._to_box(e, origin), w, h)
                    if live.touches(eb, b) and not (eb[0] >= b[0] and eb[1] >= b[1] and eb[2] <= b[2] and eb[3] <= b[3]):
                        out[i] = b = live.union(b, eb)
                        moved = True
            out = live.merge_boxes(out)
            if not moved:
                break
        return out

    OCR_WAIT_S = 4.0

    def _read_pixels(self, img, origin, t: Timings):
        """Runs the detector and OCR over one image (the whole window, or one changed region of it)."""
        with self.pixel_lock:
            return self._read_pixels_locked(img, origin, t)

    def _read_pixels_locked(self, img, origin, t: Timings):
        det_els: list[Element] = []
        ocr_els: list[Element] = []
        failed = False
        # Text recognition is a fallback, and on a slow CPU it can take many seconds: a step never waits long for it
        # (the model also gets the screenshot), and a new read never queues behind one that is still running.
        last = getattr(self, "_ocr_future", None)
        if last is not None and not last.done():
            ocr_f = None
        else:
            ocr_f = self._pool.submit(self.ocr.read, img, origin)
            self._ocr_future = ocr_f
        if self.detector is not None:
            with t.stage("detector"):
                try:
                    det_els = self.detector.detect(img, origin)
                except Exception as e:  # noqa: BLE001
                    log.warning("detector failed: %s", e)
                    failed = True
        with t.stage("ocr"):
            try:
                ocr_els = ocr_f.result(timeout=self.OCR_WAIT_S) if ocr_f is not None else []
            except Exception as e:  # noqa: BLE001
                log.warning("ocr was too slow or failed (%s): carrying on without it", type(e).__name__)
                failed = True
        if failed:
            self._px_fail = True
        elif det_els:
            with t.stage("ocr_boxes"):
                self._name_small_boxes(img, origin, det_els, ocr_els)
        return det_els, ocr_els

    def _name_small_boxes(self, img, origin, det_els, ocr_els, max_w: int = 400, max_h: int = 150,
                          min_conf: float = 0.5, max_boxes: int = 64, min_side: int = 20) -> None:
        """Full-image OCR skips lone short labels (calculator keys like 7, =, a display showing "0") and sometimes
        misreads a single glyph. For each detector box, blank out the text OCR read with confidence, find the ink
        that is left, and read just that piece (padded, upscaled, recognition only). A sure read names an unnamed
        box, replaces a shaky one-character read, or is added as a new text element."""
        import numpy as np
        from PIL import Image, ImageOps

        ox, oy = origin
        gray = np.asarray(img.convert("L"), dtype=np.int16)
        H, W = gray.shape
        done = 0
        for e in det_els:
            r = e.rect
            if not (min_side <= r.width <= max_w and min_side <= r.height <= max_h) or done >= max_boxes:
                continue
            x0, y0 = max(0, r.left - ox + 3), max(0, r.top - oy + 3)
            x1, y1 = min(W, r.right - ox - 3), min(H, r.bottom - oy - 3)
            if x1 - x0 < 4 or y1 - y0 < 4:
                continue
            inside = [o for o in ocr_els if r.left <= o.rect.center[0] <= r.right and r.top <= o.rect.center[1] <= r.bottom]
            # a lone CJK or full-width glyph from a whole-window read is usually a misread symbol ("*" read as "本")
            shaky = [o for o in inside if len(o.name) <= 1 and ((o.confidence or 0) < 0.9 or _cjk(o.name))]
            sure = [o for o in inside if o not in shaky]
            patch = gray[y0:y1, x0:x1].copy()
            bg = int(np.median(patch))
            for o in sure:      # text already read well is blanked, so it is not read again
                patch[max(0, o.rect.top - oy - y0 - 1):max(0, o.rect.bottom - oy - y0 + 1),
                      max(0, o.rect.left - ox - x0 - 1):max(0, o.rect.right - ox - x0 + 1)] = bg
            ink = np.abs(patch - bg) > 60
            ph, pw = ink.shape
            ink[ink.sum(1) > 0.7 * pw, :] = False   # frame lines and separators are not text
            ink[:, ink.sum(0) > 0.7 * ph] = False
            if ink.sum() < 4:
                continue
            clean = np.where(ink, patch, bg).clip(0, 255).astype(np.uint8)
            ys, xs = np.nonzero(ink)
            cy0, cx0 = max(0, ys.min() - 2), max(0, xs.min() - 2)
            cy1, cx1 = min(ph, ys.max() + 3), min(pw, xs.max() + 3)
            bx0, by0, bx1, by1 = x0 + cx0, y0 + cy0, x0 + cx1, y0 + cy1
            c = Image.fromarray(clean[cy0:cy1, cx0:cx1])
            c = ImageOps.expand(c.resize((c.width * 3, c.height * 3), Image.LANCZOS), border=20, fill=bg)
            done += 1
            try:
                text, conf = self.ocr.read_line(c)
            except Exception as ex:  # noqa: BLE001
                log.debug("box read failed: %s", ex)
                return
            # replacing a lone CJK misread with a single ASCII symbol needs less certainty: tiny glyphs read low
            floor = 0.3 if any(_cjk(o.name) for o in shaky) and len(text) == 1 and text.isascii() else min_conf
            if not text or conf < floor or len(text) > 12:
                continue
            if shaky and conf < max(0.0 if _cjk(o.name) else (o.confidence or 0) for o in shaky) + 0.1:
                continue
            for o in shaky:
                ocr_els.remove(o)
            if not sure and not e.name:
                e.name = text
                e.confidence = min(e.confidence, conf) if e.confidence else conf
            else:
                ocr_els.append(Element(id="", role="text", name=text,
                                       rect=Rect(bx0 + ox, by0 + oy, bx1 + ox, by1 + oy), source="ocr",
                                       confidence=conf))

    @staticmethod
    def _pointed(elements: list[Element], cursor) -> Optional[Element]:
        hits = [e for e in elements if e.rect.contains(*cursor)]
        if not hits:
            return None
        return min(hits, key=lambda e: e.rect.area)

    def snapshot_context(self) -> dict:
        """Called when the command bar opens, *before* anything takes focus (review #10)."""
        t0 = time.perf_counter()
        win = self.p.foreground_window()
        if win is not None and win.handle in self.p.excluded_windows:
            win = None
        x, y = self.p.cursor_pos()
        under = None
        try:
            under = self.p.element_at(x, y)
        except Exception as e:  # noqa: BLE001
            log.debug("element_at failed: %s", e)
        selection = ""
        sel_fn = getattr(self.p, "selected_text", None)
        if callable(sel_fn):
            try:
                selection = sel_fn() or ""
            except Exception as e:  # noqa: BLE001
                log.debug("selected_text failed: %s", e)
        ctx = {"window": win, "cursor": (x, y), "under_cursor": under, "selection": selection}
        gaze, under_gaze, near_gaze = None, None, []
        gp = getattr(self, "gaze", None)                    # the third eye, when it is on: where the user is looking
        if callable(gp):
            try:
                gaze = gp()
            except Exception as e:  # noqa: BLE001
                log.debug("gaze failed: %s", e)
            if gaze:
                seen = set()
                for i, (dx, dy) in enumerate(((0, 0), (-130, 0), (130, 0), (0, -130), (0, 130))):
                    try:
                        el = self.p.element_at(gaze[0] + dx, gaze[1] + dy)
                    except Exception:  # noqa: BLE001
                        el = None
                    if el is None or not getattr(el, "name", ""):
                        continue
                    key = (el.role, el.name)
                    if key in seen:
                        continue
                    seen.add(key)
                    if i == 0:
                        under_gaze = el
                    else:
                        near_gaze.append(el)
        ctx.update({"gaze": gaze, "under_gaze": under_gaze, "near_gaze": near_gaze[:4],
                    "ms": round((time.perf_counter() - t0) * 1000, 2)})
        return ctx

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
