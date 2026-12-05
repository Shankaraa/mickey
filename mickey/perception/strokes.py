"""Generic image computation for programs: turning pixels into things a mouse can do.

Nothing here knows about painting, Paint, or any app. These are the building blocks a program combines:
  palette    the k main colours of an image (k-means), optionally lightened or saturated (styles like watercolour)
  quantize   each pixel's nearest palette colour, with small specks smoothed away
  edges      the image's outlines as polylines (Sobel, non-maximum suppression, tracing, simplification)
  fill       strokes that cover one region: hatch, crosshatch, scribble, stipple or contour
  order      reorders strokes so the pen travels as little as possible between them
  similarity how alike two images are (0..1), so a program can check its own result

Every polyline uses coordinates normalised to [0, 1] across the source image. `Paths.aspect` keeps the shape, so
drawing into any target rectangle doesn't distort it. Pure numpy and scipy.ndimage.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


class _LazyNdimage:
    """`scipy.ndimage`, imported on first use. Only drawing programs need SciPy, so everything else (the demo, ordinary
    tasks, the app) keeps working where SciPy isn't installed or its native DLLs are blocked by an application-control
    policy; a drawing program then fails with one clear message instead of the whole package failing to import."""

    def __getattr__(self, name):
        try:
            from scipy import ndimage as real
        except ImportError as e:
            raise RuntimeError("Drawing programs need SciPy (pip install scipy), and it can't be loaded here: "
                               f"{e}") from e
        return getattr(real, name)


ndimage = _LazyNdimage()

MAX_SIDE = 220          # images are analysed at this size at most: plenty for strokes a mouse can draw


@dataclass
class Paths:
    lines: list[np.ndarray] = field(default_factory=list)   # each [n, 2] of (x, y) in 0..1
    aspect: float = 1.0                                      # source width / height

    @property
    def points(self) -> int:
        return int(sum(len(p) for p in self.lines))

    def __len__(self) -> int:
        return len(self.lines)

    def __add__(self, other: "Paths") -> "Paths":
        return Paths(self.lines + other.lines, self.aspect)


def to_array(img, max_side: int = MAX_SIDE) -> np.ndarray:
    """A PIL image as float RGB in 0..255, downscaled so its longer side is at most max_side."""
    im = img.convert("RGB")
    s = min(1.0, max_side / max(im.size))
    if s < 1.0:
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))))
    return np.asarray(im, dtype=np.float32)


def autocrop(img, tol: float = 18.0):
    """Trims a uniform border (a viewer's background or a window's padding) so only the picture remains."""
    # Borders are estimated at a bounded resolution; never materialise a huge float32 desktop screenshot.
    scale = min(1.0, 512 / max(img.size))
    im = img.convert("RGB")
    if scale < 1.0:
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))))
    a = np.asarray(im, dtype=np.float32)
    if a.shape[0] < 8 or a.shape[1] < 8:
        return img
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(border, axis=0)
    diff = np.abs(a - bg).max(axis=2) > tol
    rows = np.where(diff.mean(axis=1) > 0.02)[0]
    cols = np.where(diff.mean(axis=0) > 0.02)[0]
    if len(rows) < 4 or len(cols) < 4:
        return img
    return img.crop((max(0, int(cols[0] / scale)), max(0, int(rows[0] / scale)),
                     min(img.width, int((cols[-1] + 1) / scale)),
                     min(img.height, int((rows[-1] + 1) / scale))))


def _lum(c: np.ndarray) -> np.ndarray:
    return c[..., 0] * 0.299 + c[..., 1] * 0.587 + c[..., 2] * 0.114


def palette(a: np.ndarray, k: int = 8, lighten: float = 0.0, saturate: float = 1.0, iters: int = 12,
            seed: int = 0) -> list[dict]:
    """The k main colours (k-means seeded on luminance quantiles), lightest first: the order a painter lays them
    down, light washes before dark detail. lighten 0..1 mixes towards white; saturate scales chroma."""
    k = max(1, min(32, int(k)))
    px = a.reshape(-1, 3)
    rng = np.random.default_rng(seed)
    if len(px) > 20000:
        px = px[rng.choice(len(px), 20000, replace=False)]
    order = np.argsort(_lum(px))
    C = np.stack([px[order[int((i + 0.5) / k * (len(px) - 1))]] for i in range(k)]).astype(np.float64)
    for _ in range(iters):
        d = ((px[:, None, :] - C[None]) ** 2).sum(-1)
        lab = d.argmin(1)
        for j in range(k):
            m = lab == j
            if m.any():
                C[j] = px[m].mean(0)
    counts = np.bincount(((px[:, None, :] - C[None]) ** 2).sum(-1).argmin(1), minlength=k)
    out = []
    for j in np.argsort(-_lum(C)):
        if counts[j] == 0:
            continue
        c = C[j].copy()
        if saturate != 1.0:
            g = c.mean()
            c = g + (c - g) * saturate
        if lighten:
            c = c + (255.0 - c) * max(0.0, min(1.0, lighten))
        c = np.clip(np.round(c), 0, 255).astype(int)
        r, g_, b = (int(v) for v in c)
        out.append({"index": len(out), "r": r, "g": g_, "b": b, "hex": f"#{r:02x}{g_:02x}{b:02x}",
                    "share": round(float(counts[j]) / max(1, len(px)), 4), "source": [float(v) for v in C[j]]})
    return out


def quantize(a: np.ndarray, pal: list[dict], smooth: int = 3) -> np.ndarray:
    """Each pixel's palette index (matched against the colours as found in the image, before any lighten or
    saturate), with a mode filter that removes specks too small to paint."""
    C = np.array([p.get("source", [p["r"], p["g"], p["b"]]) for p in pal], dtype=np.float32)
    lab = ((a[:, :, None, :] - C[None, None]) ** 2).sum(-1).argmin(-1).astype(np.int32)
    if smooth and smooth > 1:
        lab = ndimage.generic_filter(lab, lambda v: np.bincount(v.astype(np.int64)).argmax(), size=int(smooth),
                                     mode="nearest").astype(np.int32)
    return lab


def _rdp(pts: np.ndarray, eps: float) -> np.ndarray:
    """Ramer–Douglas–Peucker simplification (iterative)."""
    if len(pts) < 3:
        return pts
    keep = np.zeros(len(pts), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = pts[i], pts[j]
        ab = b - a
        n = math.hypot(*ab) or 1e-9
        seg = pts[i + 1:j] - a
        d = np.abs(ab[0] * seg[:, 1] - ab[1] * seg[:, 0]) / n
        m = int(d.argmax())
        if d[m] > eps:
            keep[i + 1 + m] = True
            stack += [(i, i + 1 + m), (i + 1 + m, j)]
    return pts[keep]


_NB = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def trace(mask: np.ndarray, min_len: int = 4, eps: float = 0.8) -> list[np.ndarray]:
    """Turns a thin binary mask into polylines (pixel coordinates, x then y), starting from endpoints first."""
    m = mask.copy().astype(bool)
    h, w = m.shape
    nbcount = ndimage.convolve(m.astype(np.int32), np.ones((3, 3), np.int32), mode="constant") - m
    ys, xs = np.nonzero(m)
    starts = sorted(zip(ys.tolist(), xs.tolist()), key=lambda p: nbcount[p])   # endpoints (1 neighbour) first
    lines = []
    for y0, x0 in starts:
        if not m[y0, x0]:
            continue
        line = [(x0, y0)]
        m[y0, x0] = False
        y, x = y0, x0
        dy, dx = 0, 0
        while True:
            best = None
            for ny, nx in _NB:
                yy, xx = y + ny, x + nx
                if 0 <= yy < h and 0 <= xx < w and m[yy, xx]:
                    score = ny * dy + nx * dx          # prefer carrying on in the same direction
                    if best is None or score > best[0]:
                        best = (score, yy, xx, ny, nx)
            if best is None:
                break
            _, y, x, dy, dx = best
            m[y, x] = False
            line.append((x, y))
        if len(line) >= min_len:
            lines.append(_rdp(np.array(line, dtype=np.float32), eps))
    return lines


def edges(a: np.ndarray, detail: float = 0.5, min_len: int = 5, sigma: float = 1.0) -> Paths:
    """Outlines as polylines. detail 0..1: more detail keeps weaker edges (0.5 keeps about the strongest 12%)."""
    h, w = a.shape[:2]
    g = ndimage.gaussian_filter(_lum(a), max(0.5, float(sigma)))
    gx, gy = ndimage.sobel(g, axis=1), ndimage.sobel(g, axis=0)
    mag = np.hypot(gx, gy)
    # non-maximum suppression along the gradient, quantised to 4 directions, so lines are one pixel wide
    ang = (np.rad2deg(np.arctan2(gy, gx)) + 180.0) % 180.0
    q = ((ang + 22.5) // 45).astype(int) % 4
    offs = {0: (0, 1), 1: (1, 1), 2: (1, 0), 3: (1, -1)}
    keep = np.zeros_like(mag, bool)
    pad = np.pad(mag, 1)
    for d, (oy, ox) in offs.items():
        n1 = pad[1 + oy:1 + oy + h, 1 + ox:1 + ox + w]
        n2 = pad[1 - oy:1 - oy + h, 1 - ox:1 - ox + w]
        keep |= (q == d) & (mag >= n1) & (mag >= n2)
    pct = 97.0 - 25.0 * max(0.0, min(1.0, detail))
    thr = np.percentile(mag, pct)
    lines = trace(keep & (mag > max(thr, 1e-3)), min_len=min_len)
    return Paths([np.column_stack([ln[:, 0] / max(1, w - 1), ln[:, 1] / max(1, h - 1)]) for ln in lines], w / h)


def fill(lab: np.ndarray, index, style: str = "hatch", spacing: float = 3.0, angle: float = 45.0,
         seed: int = 0, jitter: float = 0.0) -> Paths:
    """Strokes covering every pixel whose label is `index` (an int, or a list of ints).
    style: hatch (parallel lines), crosshatch (two directions), scribble (hatch joined into zig-zags, for loose,
    painterly coverage), stipple (dots, density set by spacing), contour (the region's outline)."""
    idx = [int(i) for i in (index if isinstance(index, (list, tuple)) else [index])]
    mask = np.isin(lab, idx)
    h, w = mask.shape
    asp = w / h
    if not mask.any():
        return Paths([], asp)
    spacing = max(1.0, float(spacing))
    rng = np.random.default_rng(seed)

    def norm(ln: np.ndarray) -> np.ndarray:
        return np.column_stack([ln[:, 0] / max(1, w - 1), ln[:, 1] / max(1, h - 1)])

    if style == "contour":
        er = ndimage.binary_erosion(mask)
        return Paths([norm(ln) for ln in trace(mask & ~er, min_len=3)], asp)
    if style == "stipple":
        ys, xs = np.nonzero(mask)
        n = int(len(xs) / (spacing * spacing))
        if n <= 0:
            return Paths([], asp)
        pick = rng.choice(len(xs), min(n, len(xs)), replace=False)
        out = []
        for i in pick:
            x, y = float(xs[i]), float(ys[i])
            a2 = rng.uniform(0, math.pi)
            x2, y2 = x + 0.6 * math.cos(a2), y + 0.6 * math.sin(a2)
            if not mask[min(h - 1, max(0, round(y2))), min(w - 1, max(0, round(x2)))]:
                x2, y2 = x, y + (0.4 if y + 0.4 < h and mask[min(h - 1, round(y + 0.4)), int(x)] else 0)
            out.append(norm(np.array([[x, y], [x2, y2]], np.float32)))
        return Paths(out, asp)
    angles = [angle, angle + 90.0] if style == "crosshatch" else [angle]
    out: list[np.ndarray] = []
    for ang in angles:
        t = math.radians(ang)
        ux, uy = math.cos(t), math.sin(t)             # along the stroke
        vx, vy = -uy, ux                               # across strokes
        corners = np.array([[0, 0], [w, 0], [0, h], [w, h]], np.float32)
        vs = corners @ np.array([vx, vy])
        us = corners @ np.array([ux, uy])
        segs_by_row = []
        for k, v in enumerate(np.arange(vs.min(), vs.max() + spacing, spacing)):
            u = np.arange(us.min(), us.max(), 0.7)
            xs = u * ux + v * vx
            ys = u * uy + v * vy
            ok = (xs >= 0) & (xs <= w - 1) & (ys >= 0) & (ys <= h - 1)
            if not ok.any():
                continue
            xi, yi = np.round(xs).astype(int), np.round(ys).astype(int)
            inside = np.zeros_like(ok)
            inside[ok] = mask[yi[ok], xi[ok]]
            # runs of "inside"
            d = np.diff(np.concatenate([[0], inside.astype(np.int8), [0]]))
            st, en = np.where(d == 1)[0], np.where(d == -1)[0] - 1
            row = []
            for s, e in zip(st, en):
                if e - s < 1:
                    continue
                p0 = np.array([xs[s], ys[s]], np.float32)
                p1 = np.array([xs[e], ys[e]], np.float32)
                if jitter:
                    p0 += rng.normal(0, jitter, 2).astype(np.float32)
                    p1 += rng.normal(0, jitter, 2).astype(np.float32)
                row.append(np.stack([p0, p1]) if k % 2 == 0 else np.stack([p1, p0]))
            segs_by_row.append(row)
        if style == "scribble":
            # join consecutive rows' segments into one zig-zag while they stay close (the pen never lifts)
            cur: list[np.ndarray] = []
            for row in segs_by_row:
                for seg in row:
                    if cur and np.hypot(*(cur[-1][-1] - seg[0])) <= spacing * 2.5:
                        cur[-1] = np.vstack([cur[-1], seg])
                    else:
                        cur.append(seg)
            out += cur
        else:
            out += [s for row in segs_by_row for s in row]
    out = [np.clip(o, [0, 0], [w - 1, h - 1]) for o in out]
    return Paths([norm(o) for o in out], asp)


def order(paths: Paths) -> Paths:
    """Greedy nearest-neighbour ordering (a stroke may be drawn backwards), to cut pen travel between strokes."""
    lines = [ln for ln in paths.lines if len(ln) >= 2]
    if len(lines) < 3:
        return Paths(lines, paths.aspect)
    starts = np.array([ln[0] for ln in lines])
    ends = np.array([ln[-1] for ln in lines])
    used = np.zeros(len(lines), bool)
    out = []
    pos = np.array([0.0, 0.0])
    for _ in range(len(lines)):
        ds = np.hypot(*(starts - pos).T)
        de = np.hypot(*(ends - pos).T)
        ds[used] = de[used] = np.inf
        i_s, i_e = int(ds.argmin()), int(de.argmin())
        if ds[i_s] <= de[i_e]:
            ln, i = lines[i_s], i_s
        else:
            ln, i = lines[i_e][::-1], i_e
        used[i] = True
        out.append(ln)
        pos = ln[-1]
    return Paths(out, paths.aspect)


def similarity(img_a, img_b, size: int = 64) -> float:
    """Structural likeness in 0..1: correlation of blurred, contrast-normalised greyscale thumbnails. Aspect is
    fitted, not stretched, so a portrait drawn into a wide canvas still compares fairly."""
    def prep(img):
        im = img.convert("L")
        s = size / max(im.size)
        im = im.resize((max(4, int(im.width * s)), max(4, int(im.height * s))))
        canvas = np.full((size, size), float(np.median(np.asarray(im))), np.float32)
        a = np.asarray(im, dtype=np.float32)
        oy, ox = (size - a.shape[0]) // 2, (size - a.shape[1]) // 2
        canvas[oy:oy + a.shape[0], ox:ox + a.shape[1]] = a
        canvas = ndimage.gaussian_filter(canvas, 1.5)
        canvas -= canvas.mean()
        n = np.linalg.norm(canvas)
        return canvas / n if n > 0 else canvas
    a, b = prep(img_a), prep(img_b)
    if not np.any(a) or not np.any(b):
        return 1.0 if not np.any(a) and not np.any(b) else 0.0
    return round(float(max(0.0, (a * b).sum())), 3)
