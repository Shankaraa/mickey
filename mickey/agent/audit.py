"""Append-only audit log of every action mickey takes or proposes, written as JSONL with secrets redacted.

There's one file per day in <data_dir>/audit/. Files older than the retention period are pruned at startup.
Thumbnails are off by default. When they're on, they're stored small, with password fields painted over.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Optional

from ..core.log import data_dir, get_logger
from .safety import redact

log = get_logger("audit")


class Audit:
    def __init__(self, directory: Optional[Path] = None, retention_days: int = 14, thumbnails: bool = False):
        self.dir = directory or (data_dir() / "audit")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.thumbnails = thumbnails
        self._lock = threading.Lock()
        self._prune(retention_days)

    def _prune(self, days: int) -> None:
        cutoff = time.time() - days * 86400
        for f in self.dir.glob("*.jsonl"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError as e:
                log.warning("could not prune %s: %s", f, e)

    def write(self, kind: str, **fields) -> None:
        rec = {"ts": round(time.time(), 3), "kind": kind}
        for k, v in fields.items():
            rec[k] = redact(v) if isinstance(v, str) else v
        path = self.dir / (time.strftime("%Y-%m-%d") + ".jsonl")
        line = json.dumps(rec, ensure_ascii=False, default=str)
        with self._lock:
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(redact(line) + "\n")
            except OSError as e:
                log.error("audit write failed: %s", e)

    def tail(self, n: int = 50) -> list[dict]:
        files = sorted(self.dir.glob("*.jsonl"))
        out: list[dict] = []
        for f in reversed(files):
            try:
                lines = f.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
                if len(out) >= n:
                    return list(reversed(out))
        return list(reversed(out))
