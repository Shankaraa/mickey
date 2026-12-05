"""A JEPA-style action-conditioned world model, written in pure numpy, that runs and trains on the CPU.

    z  = P · φ(s)            φ: frozen features (world/features.py); P: a fixed PCA whitening fitted on the data
    ẑ' = z + g([z, ψ(a)])    g: a two-layer MLP predicting the change in embedding space (residual)
    loss = ‖ẑ' − P·φ(s')‖²   the target is a fixed embedding, so it cannot collapse (adversarial review #12)

This follows V-JEPA 2-AC: predict the next state in a frozen representation, not in pixels, and plan by scoring
candidate actions against a goal embedding. Two changes come from the review (#11, #14):
  * Goal = the *next step of the nearest demonstration*, not the final state. Greedy final-state distance fails on
    multi-step tasks where intermediate screens (menus, dialogs) move away from the end state.
  * In-distribution check: a prediction is only trusted if z is close to the training data (the per-app 95th
    percentile of nearest-neighbour distances). Otherwise the planner defers to the memory baseline and then the LLM.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from ..core.fsutil import replace_file
from ..core.log import get_logger

log = get_logger("world")

OOD_MAX_LATENTS = 2000     # latents kept for the in-distribution check (and its threshold): bounds memory and time


@dataclass
class TrainReport:
    n: int
    epochs: int
    train_loss: float
    val_loss: float
    identity_val_loss: float     # the loss from predicting "no change", which the model must beat
    ood_threshold: float

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class WorldModel:
    def __init__(self, state_dim: int, action_dim: int, latent: int = 48, hidden: int = 128, seed: int = 0):
        self.state_dim, self.action_dim, self.latent, self.hidden = state_dim, action_dim, latent, hidden
        self.rng = np.random.default_rng(seed)
        self.mean = np.zeros(state_dim, np.float32)
        self.P = np.eye(state_dim, latent, dtype=np.float32)
        self._init_mlp()
        self.train_latents: Optional[np.ndarray] = None
        self.ood_threshold = 0.0
        self.report: Optional[TrainReport] = None
        self.trained_at = 0.0
        self._digest = ""

    def digest(self) -> str:
        """Identifies these exact parameters: trust earned by one model must not pass to a retrained one."""
        if not self._digest:
            h = hashlib.blake2s(digest_size=12)
            for a in (self.mean, self.P, self.W1, self.b1, self.W2, self.b2):
                h.update(np.ascontiguousarray(np.asarray(a, dtype=np.float32) + np.float32(0.0)).tobytes())
            h.update(repr(round(float(self.trained_at), 6)).encode())
            self._digest = h.hexdigest()
        return self._digest

    def _init_mlp(self) -> None:
        d_in = self.latent + self.action_dim
        s1 = np.sqrt(2.0 / d_in)
        self.W1 = (self.rng.standard_normal((d_in, self.hidden)) * s1).astype(np.float32)
        self.b1 = np.zeros(self.hidden, np.float32)
        self.W2 = (self.rng.standard_normal((self.hidden, self.latent)) * 0.01).astype(np.float32)
        self.b2 = np.zeros(self.latent, np.float32)

    # --- encoder (fixed after fit_encoder) ------------------------------------------
    def fit_encoder(self, S: np.ndarray) -> None:
        self.mean = S.mean(0).astype(np.float32)
        X = S - self.mean
        k = min(self.latent, X.shape[0] - 1, X.shape[1])
        if k < 1:
            self.P = np.eye(self.state_dim, self.latent, dtype=np.float32)
            return
        _U, sv, Vt = np.linalg.svd(X, full_matrices=False)
        comps = Vt[:k].T
        scale = (sv[:k] / np.sqrt(max(1, X.shape[0] - 1))) + 1e-3
        P = np.zeros((self.state_dim, self.latent), np.float32)
        P[:, :k] = comps / scale
        self.P = P

    def encode(self, S: np.ndarray) -> np.ndarray:
        return ((np.atleast_2d(S) - self.mean) @ self.P).astype(np.float32)

    # --- predictor ---------------------------------------------------------------
    def _forward(self, Z: np.ndarray, A: np.ndarray):
        X = np.concatenate([Z, A], axis=1)
        H = X @ self.W1 + self.b1
        Hr = np.maximum(H, 0)
        D = Hr @ self.W2 + self.b2
        return Z + D, (X, H, Hr)

    def predict(self, z: np.ndarray, A: np.ndarray) -> np.ndarray:
        Z = np.repeat(np.atleast_2d(z), A.shape[0], axis=0) if np.atleast_2d(z).shape[0] == 1 else np.atleast_2d(z)
        return self._forward(Z, np.atleast_2d(A).astype(np.float32))[0]

    def train(self, S: np.ndarray, A: np.ndarray, S2: np.ndarray, epochs: int = 300, lr: float = 3e-3,
              batch: int = 64, wd: float = 1e-4, val_frac: float = 0.15, groups: Optional[np.ndarray] = None) -> TrainReport:
        """S, S2: [N, state_dim] frozen features before and after; A: [N, action_dim]; groups: episode ids (the validation split is by episode)."""
        n = S.shape[0]
        self.fit_encoder(np.concatenate([S, S2], 0))
        Z, Z2 = self.encode(S), self.encode(S2)
        A = A.astype(np.float32)
        if groups is not None and len(set(groups.tolist())) >= 3:
            ug = np.unique(groups)
            self.rng.shuffle(ug)
            val_g = set(ug[: max(1, int(len(ug) * val_frac))].tolist())
            val = np.array([g in val_g for g in groups])
        else:
            idx = self.rng.permutation(n)
            val = np.zeros(n, bool)
            val[idx[: max(1, int(n * val_frac))] if n >= 8 else []] = True
        tr = ~val
        if tr.sum() == 0:
            tr = np.ones(n, bool)
        self._init_mlp()
        params = [self.W1, self.b1, self.W2, self.b2]
        m = [np.zeros_like(p) for p in params]
        v = [np.zeros_like(p) for p in params]
        b1c, b2c, eps = 0.9, 0.999, 1e-8
        step = 0
        tri = np.nonzero(tr)[0]
        best = (np.inf, None)
        for ep in range(epochs):
            self.rng.shuffle(tri)
            for s in range(0, len(tri), batch):
                bi = tri[s:s + batch]
                pred, (X, H, Hr) = self._forward(Z[bi], A[bi])
                err = pred - Z2[bi]
                g = 2 * err / len(bi)
                gW2 = Hr.T @ g + wd * self.W2
                gb2 = g.sum(0)
                gH = (g @ self.W2.T) * (H > 0)
                gW1 = X.T @ gH + wd * self.W1
                gb1 = gH.sum(0)
                step += 1
                for i, gr in enumerate((gW1, gb1, gW2, gb2)):
                    np.clip(gr, -5, 5, out=gr)
                    m[i] = b1c * m[i] + (1 - b1c) * gr
                    v[i] = b2c * v[i] + (1 - b2c) * gr * gr
                    mh = m[i] / (1 - b1c ** step)
                    vh = v[i] / (1 - b2c ** step)
                    params[i] -= lr * mh / (np.sqrt(vh) + eps)
            if val.any() and (ep % 10 == 9 or ep == epochs - 1):
                vl = float(((self._forward(Z[val], A[val])[0] - Z2[val]) ** 2).sum(1).mean())
                if vl < best[0]:
                    best = (vl, [p.copy() for p in params])
        if best[1] is not None:
            for p, bp in zip(params, best[1]):
                p[...] = bp
        train_loss = float(((self._forward(Z[tr], A[tr])[0] - Z2[tr]) ** 2).sum(1).mean())
        if val.any():
            val_loss = float(((self._forward(Z[val], A[val])[0] - Z2[val]) ** 2).sum(1).mean())
            ident = float(((Z[val] - Z2[val]) ** 2).sum(1).mean())
        else:
            val_loss, ident = train_loss, float(((Z - Z2) ** 2).sum(1).mean())
        if Z.shape[0] > OOD_MAX_LATENTS:     # an even subsample: the nearest-neighbour check stays O(cap) per step
            keep = np.sort(self.rng.choice(Z.shape[0], OOD_MAX_LATENTS, replace=False))
            Z = Z[keep]
        self.train_latents = Z
        self.ood_threshold = self._ood(Z)
        self.trained_at = time.time()
        self._digest = ""
        self.report = TrainReport(n, epochs, round(train_loss, 4), round(val_loss, 4), round(ident, 4),
                                  round(self.ood_threshold, 4))
        return self.report

    @staticmethod
    def _ood(Z: np.ndarray, pct: float = 95.0) -> float:
        """95th percentile of nearest-neighbour distances (× 1.25). Computed in row chunks through
        |a|² + |b|² − 2a·b, so memory is O(chunk × N), never N × N × D."""
        if Z.shape[0] < 3:
            return 0.0
        Z = np.asarray(Z, np.float64)
        sq = (Z * Z).sum(1)
        nn = np.empty(Z.shape[0])
        chunk = 256
        for s in range(0, Z.shape[0], chunk):
            blk = Z[s:s + chunk]
            d = sq[s:s + chunk, None] + sq[None, :] - 2.0 * (blk @ Z.T)
            np.maximum(d, 0.0, out=d)
            d[np.arange(blk.shape[0]), np.arange(s, s + blk.shape[0])] = np.inf
            nn[s:s + chunk] = np.sqrt(d.min(1))
        return float(np.percentile(nn, pct)) * 1.25 + 1e-6

    def in_distribution(self, z: np.ndarray) -> tuple[bool, float]:
        if self.train_latents is None or self.train_latents.shape[0] < 3:
            return False, float("inf")
        d = float(np.sqrt(((self.train_latents - z) ** 2).sum(1).min()))
        return d <= self.ood_threshold, d

    # --- persistence -------------------------------------------------------------
    def save(self, path: Path) -> None:
        """Written to a temp file unique to this process and thread, then swapped in with os.replace, so a reader
        never sees half a file and two writers never share a temp name."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp, "wb") as f:
                self._savez(f)
            replace_file(tmp, path)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _savez(self, f) -> None:
        np.savez_compressed(f, mean=self.mean, P=self.P, W1=self.W1, b1=self.b1, W2=self.W2, b2=self.b2,
                            train_latents=self.train_latents if self.train_latents is not None else np.zeros((0, self.latent)),
                            meta=np.frombuffer(json.dumps({
                                "state_dim": self.state_dim, "action_dim": self.action_dim, "latent": self.latent,
                                "hidden": self.hidden, "ood": self.ood_threshold, "trained_at": self.trained_at,
                                "report": self.report.to_dict() if self.report else None}).encode(), dtype=np.uint8))

    @staticmethod
    def load(path: Path) -> "WorldModel":
        with np.load(path) as d:
            meta = json.loads(bytes(d["meta"]).decode())
            m = WorldModel(meta["state_dim"], meta["action_dim"], meta["latent"], meta["hidden"])
            m.mean, m.P, m.W1, m.b1, m.W2, m.b2 = d["mean"], d["P"], d["W1"], d["b1"], d["W2"], d["b2"]
            tl = d["train_latents"]
        m.train_latents = tl if tl.shape[0] else None
        m.ood_threshold = float(meta["ood"])
        m.trained_at = float(meta.get("trained_at", 0.0))
        m._digest = ""
        if meta.get("report"):
            m.report = TrainReport(**meta["report"])
        return m
