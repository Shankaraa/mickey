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


def _scrub(v):
    """Redacts every string inside a value. Typed text is never kept: only how long it was. A string that is itself
    JSON (a program plan) is opened, scrubbed and written back."""
    if isinstance(v, str):
        if v[:1] in "{[":
            try:
                inner = json.loads(v)
            except ValueError:
                inner = None
            if isinstance(inner, (dict, list)):
                return json.dumps(_scrub(inner), ensure_ascii=False)
        return redact(v)
    if isinstance(v, dict):
        out = {k: _scrub(x) for k, x in v.items()}
        if str(v.get("type", "")).lower() == "type":
            for key in ("text", "value"):
                if isinstance(v.get(key), str):
                    out[key] = f"[typed {len(v[key])} chars]"
        return out
    if isinstance(v, (list, tuple)):
        return [_scrub(x) for x in v]
    return v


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
            rec[k] = _scrub(v)
        path = self.dir / (time.strftime("%Y-%m-%d") + ".jsonl")
        line = json.dumps(rec, ensure_ascii=False, default=str)
        with self._lock:
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")   # fields are redacted above; redacting the finished line breaks the JSON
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
