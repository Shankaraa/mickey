"""The transition store, in SQLite: every verified step and every human demonstration, kept as (state, action, next state).

This is the training data for the memory baseline and the world model, and the source for replay. Episodes group
transitions by task. Only episodes the user marked successful, and human demonstrations, are used for learning
(adversarial review #15), so mickey doesn't reinforce its own mistakes.
"""

from __future__ import annotations

import functools
import json
import queue
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

import numpy as np

from ..core.log import data_dir, get_logger

log = get_logger("store")

SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app TEXT NOT NULL, task TEXT NOT NULL, source TEXT NOT NULL,   -- agent | demo
  success INTEGER DEFAULT NULL,                                   -- NULL unknown, 1 success, 0 failure
  name TEXT DEFAULT NULL, started REAL, ended REAL
);
CREATE TABLE IF NOT EXISTS transitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  episode INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
  step INTEGER NOT NULL, app TEXT NOT NULL, title TEXT,
  state BLOB NOT NULL, next_state BLOB, action_vec BLOB NOT NULL,
  action TEXT NOT NULL, locator TEXT, elements TEXT, fingerprint TEXT, next_fingerprint TEXT,
  verified INTEGER DEFAULT 1, ts REAL
);
CREATE INDEX IF NOT EXISTS tr_app ON transitions(app);
CREATE INDEX IF NOT EXISTS tr_ep ON transitions(episode, step);
CREATE INDEX IF NOT EXISTS ep_name ON episodes(name);
"""


@dataclass
class Transition:
    id: int
    episode: int
    step: int
    app: str
    title: str
    state: np.ndarray
    next_state: Optional[np.ndarray]
    action_vec: np.ndarray
    action: dict
    locator: Optional[dict]
    elements: list
    fingerprint: str
    next_fingerprint: str
    next_elements: Optional[list] = None   # the screen after the step (None for rows written before cards existed)
    next_title: str = ""
    ts: float = 0.0
    ok: bool = True


def _blob(a: Optional[np.ndarray]) -> Optional[bytes]:
    return None if a is None else np.asarray(a, dtype=np.float32).tobytes()


def _arr(b: Optional[bytes]) -> Optional[np.ndarray]:
    return None if b is None else np.frombuffer(b, dtype=np.float32).copy()


_TRIGGER = re.compile(r"\d{4}|[A-Za-z0-9+/=_\-]{24,}|BEGIN|sk-|gh[pousr]_|pass|pwd|pin|otp|secret", re.I)


@functools.lru_cache(maxsize=8192)
def _redacted(text: str) -> str:
    """redact(), but only the strings that could hold a secret pay for it, and a repeated label is paid for once.
    Element names repeat on every step, so this keeps saving a step cheap."""
    if not _TRIGGER.search(text):
        return text
    from ..agent.safety import redact
    return redact(text)


def _clean_strs(d):
    """Redacts every plain string in a flat dict (names, titles, values)."""
    return {k: (_redacted(v) if isinstance(v, str) and v else v) for k, v in d.items()} if isinstance(d, dict) else d


def _without_secrets(action: dict, elements: list, next_elements: Optional[list], locator=None, title: str = "",
                     next_title: str = ""):
    """What is typed, what a field holds and what labels say can be a card number or a password the user chose to
    type. The agent may do that step, but memory must not keep it: it is replaced before it is stored."""
    from ..agent.safety import is_secret_field, redact

    def clean_els(els):
        if not isinstance(els, list):
            return els
        return [_clean_strs(e) for e in els]
    action = dict(action) if isinstance(action, dict) else action
    if isinstance(action, dict):
        text = action.get("text")
        if isinstance(text, str) and text:
            target = next((e for e in (elements or []) if isinstance(e, dict) and e.get("id") == action.get("target")), None)
            into_secret_field = bool(target and is_secret_field(str(target.get("name") or ""), target.get("extra")))
            action["text"] = "[REDACTED]" if into_secret_field and action.get("type") == "type" else redact(text)
        if isinstance(action.get("reason"), str):
            action["reason"] = redact(action["reason"])
    return (action, clean_els(elements), clean_els(next_elements) if next_elements is not None else None,
            _clean_strs(locator) if locator else locator, _redacted(title or ""), _redacted(next_title or ""))


class Store:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else data_dir() / "memory.sqlite3"
        self._lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA secure_delete=ON")   # deleted rows are overwritten, so `forget` really forgets
        self.db.executescript(SCHEMA)
        self._migrate()
        self._q: queue.Queue = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._wlock = threading.Lock()          # guards starting the writer thread and the closed flag
        self._closed = False

    def _migrate(self) -> None:
        """Adds the columns the button cards need to databases written before them. Old rows keep NULLs."""
        have = {r[1] for r in self.db.execute("PRAGMA table_info(transitions)")}
        for col, typ in (("next_elements", "TEXT"), ("next_title", "TEXT")):
            if col not in have:
                self.db.execute(f"ALTER TABLE transitions ADD COLUMN {col} {typ}")
        self.db.commit()

    # --- background writes: the agent's hot path hands work over and moves on ------------------------------
    def defer(self, fn) -> None:
        """Runs fn() on a background thread, in order. Every read below flushes first, so readers never see a gap.
        While close() is draining the queue, a write queued *by* a queued write runs inline (the database is still
        open). After close() the database is gone: the write is refused with a warning instead of being silently lost."""
        with self._wlock:
            if self._closed:
                inline = threading.current_thread() is self._worker
                if not inline:
                    log.warning("store is closed; a memory write was dropped")
                    return
            else:
                inline = False
            if not inline:
                if self._worker is None or not self._worker.is_alive():
                    self._worker = threading.Thread(target=self._drain, name="store-writer", daemon=True)
                    self._worker.start()
                self._q.put(fn)
                return
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log.warning("store write failed: %s", e)

    _STOP = object()

    def _drain(self) -> None:
        while True:
            fn = self._q.get()
            if fn is self._STOP:
                self._q.task_done()
                return
            try:
                fn()
            except Exception as e:  # noqa: BLE001 -- a lost memory write must never crash the agent
                log.warning("background store write failed: %s", e)
            finally:
                self._q.task_done()

    def flush(self) -> None:
        if threading.current_thread() is self._worker:
            return   # a queued write reading the store must not wait for itself
        self._q.join()

    def begin_episode(self, app: str, task: str, source: str = "agent", name: Optional[str] = None) -> int:
        with self._lock:
            from ..agent.safety import redact
            cur = self.db.execute("INSERT INTO episodes(app, task, source, name, started) VALUES (?,?,?,?,?)",
                                  (app, redact(task or ""), source, name, time.time()))
            self.db.commit()
            return int(cur.lastrowid)

    def end_episode(self, ep: int, success: Optional[bool]) -> None:
        with self._lock:
            self.db.execute("UPDATE episodes SET success=?, ended=? WHERE id=?",
                            (None if success is None else int(success), time.time(), ep))
            self.db.commit()

    def mark(self, ep: int, success: bool) -> None:
        with self._lock:
            self.db.execute("UPDATE episodes SET success=? WHERE id=?", (int(success), ep))
            self.db.commit()

    def unname(self, ep: int) -> None:
        """A discarded or empty recording loses its name, so `replay <name>` can never pick it."""
        with self._lock:
            self.db.execute("UPDATE episodes SET name=NULL WHERE id=?", (ep,))
            self.db.commit()

    def recording(self, name: str, app: Optional[str] = None) -> Optional[int]:
        """The newest usable recording with this name (optionally in this app): finished, not marked failed, and
        with at least one step. None when there is none."""
        self.flush()
        sql = ("SELECT e.id FROM episodes e WHERE e.name=? AND (e.success IS NULL OR e.success<>0) "
               "AND e.ended IS NOT NULL AND EXISTS (SELECT 1 FROM transitions t WHERE t.episode=e.id)")
        args: list = [name]
        if app:
            sql += " AND e.app=?"
            args.append(app)
        with self._lock:
            r = self.db.execute(sql + " ORDER BY e.id DESC LIMIT 1", args).fetchone()
        return int(r[0]) if r else None

    def state_key(self, app: str) -> tuple:
        """Changes whenever what is learnable in an app changes: steps added, runs confirmed or rejected (mark),
        episodes added or removed. Caches of derived indexes key on it."""
        self.flush()
        with self._lock:
            n = self.db.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM transitions WHERE app=?", (app,)).fetchone()
            e = self.db.execute("SELECT COUNT(*), COALESCE(SUM(success=1), 0), COALESCE(SUM(success=0), 0), "
                                "COALESCE(MAX(id), 0), COALESCE(SUM(name IS NOT NULL), 0) FROM episodes WHERE app=?",
                                (app,)).fetchone()
        return tuple(n) + tuple(e)

    def add(self, ep: int, step: int, app: str, title: str, state, next_state, action_vec, action: dict,
            locator: Optional[dict], elements: list, fingerprint: str = "", next_fingerprint: str = "",
            verified: bool = True, next_elements: Optional[list] = None, next_title: str = "") -> int:
        action, elements, next_elements, locator, title, next_title = _without_secrets(
            action, elements, next_elements, locator, title, next_title)
        with self._lock:
            cur = self.db.execute(
                "INSERT INTO transitions(episode, step, app, title, state, next_state, action_vec, action, locator, "
                "elements, fingerprint, next_fingerprint, verified, ts, next_elements, next_title) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ep, step, app, title, _blob(state), _blob(next_state), _blob(action_vec), json.dumps(action),
                 json.dumps(locator) if locator else None, json.dumps(elements)[:200_000], fingerprint,
                 next_fingerprint, int(verified), time.time(),
                 json.dumps(next_elements)[:200_000] if next_elements is not None else None, next_title))
            self.db.commit()
            return int(cur.lastrowid)

    def _rows(self, sql: str, args=()) -> Iterator[Transition]:
        with self._lock:
            rows = self.db.execute(sql, args).fetchall()
        for r in rows:
            try:
                yield Transition(r[0], r[1], r[2], r[3], r[4] or "", _arr(r[5]), _arr(r[6]), _arr(r[7]),
                                 json.loads(r[8]), json.loads(r[9]) if r[9] else None,
                                 json.loads(r[10]) if r[10] else [], r[11] or "", r[12] or "",
                                 json.loads(r[13]) if r[13] else None, r[14] or "", r[15] or 0.0, bool(r[16]))
            except (ValueError, TypeError):
                log.warning("skipped one damaged step (id %s) in memory", r[0])   # one bad row must not hide the rest

    _COLS = ("t.id, t.episode, t.step, t.app, t.title, t.state, t.next_state, t.action_vec, t.action, t.locator, "
             "t.elements, t.fingerprint, t.next_fingerprint, t.next_elements, t.next_title, t.ts, t.verified")

    def training(self, app: Optional[str] = None, exclude_episode: Optional[int] = None) -> list[Transition]:
        """Verified transitions from successful agent episodes and from demonstrations."""
        self.flush()
        sql = (f"SELECT {self._COLS} FROM transitions t JOIN episodes e ON e.id=t.episode "
               "WHERE t.verified=1 AND t.next_state IS NOT NULL AND (e.success=1 OR (e.source='demo' AND "
               "(e.success IS NULL OR e.success=1)))")
        args: list = []
        if app:
            sql += " AND t.app=?"
            args.append(app)
        if exclude_episode is not None:
            sql += " AND t.episode<>?"
            args.append(exclude_episode)
        return list(self._rows(sql + " ORDER BY t.episode, t.step", args))

    def history(self, app: str) -> list[Transition]:
        """Every recorded step in an app, whether or not the run was confirmed: what a control *did* is true either way."""
        self.flush()
        return list(self._rows(f"SELECT {self._COLS} FROM transitions t WHERE t.app=? ORDER BY t.episode, t.step", (app,)))

    def episode(self, ep: int) -> list[Transition]:
        self.flush()
        return list(self._rows(f"SELECT {self._COLS} FROM transitions t WHERE t.episode=? ORDER BY t.step", (ep,)))

    def episodes(self, app: Optional[str] = None, name: Optional[str] = None,
                 include_failed: Optional[bool] = None) -> list[dict]:
        """Newest first. Looking up by name (for replay) skips recordings marked failed unless `include_failed`."""
        self.flush()
        sql = "SELECT id, app, task, source, success, name, started, ended FROM episodes WHERE 1=1"
        args: list = []
        if app:
            sql += " AND app=?"; args.append(app)
        if name:
            sql += " AND name=?"; args.append(name)
        if include_failed is False or (include_failed is None and name):
            sql += " AND (success IS NULL OR success<>0)"
        with self._lock:
            rows = self.db.execute(sql + " ORDER BY id DESC", args).fetchall()
        keys = ("id", "app", "task", "source", "success", "name", "started", "ended")
        return [dict(zip(keys, r)) for r in rows]

    def apps(self) -> list[tuple[str, int]]:
        self.flush()
        with self._lock:
            return self.db.execute("SELECT app, COUNT(*) FROM transitions GROUP BY app ORDER BY 2 DESC").fetchall()

    def count(self, app: Optional[str] = None) -> int:
        self.flush()
        with self._lock:
            if app:
                return self.db.execute("SELECT COUNT(*) FROM transitions WHERE app=?", (app,)).fetchone()[0]
            return self.db.execute("SELECT COUNT(*) FROM transitions").fetchone()[0]

    def known_app(self, app: str) -> bool:
        """True once the user has confirmed a run (👍) or recorded a demonstration in this app."""
        self.flush()
        with self._lock:
            return self.db.execute("SELECT COUNT(*) FROM episodes WHERE app=? AND (success=1 OR source='demo')",
                                   (app,)).fetchone()[0] > 0

    def trusted_runs(self, app: str, task: str) -> int:
        self.flush()
        with self._lock:
            return self.db.execute("SELECT COUNT(*) FROM episodes WHERE app=? AND lower(task)=lower(?) AND success=1",
                                   (app, task)).fetchone()[0]

    def prune(self, keep_days: float = 120.0, max_unconfirmed: int = 300, max_per_app: int = 3000,
              now: Optional[float] = None) -> dict:
        """Retention. Never touches named recordings, demonstrations or runs the user confirmed (up to `max_per_app`
        per app, oldest first beyond that). Failed and unconfirmed runs go after `keep_days`, and only the newest
        `max_unconfirmed` per app are kept regardless of age. Returns how many episodes and steps were removed.
        Transitions go with their episode (foreign-key cascade)."""
        self.flush()
        now = now or time.time()
        cut = now - keep_days * 86400
        gone: list[int] = []
        with self._lock:
            apps = [r[0] for r in self.db.execute("SELECT DISTINCT app FROM episodes")]
            for app in apps:
                rows = self.db.execute(
                    "SELECT id, success, source, name, COALESCE(ended, started, 0) FROM episodes WHERE app=? "
                    "ORDER BY id DESC", (app,)).fetchall()
                keepers = [r for r in rows if r[3] or r[2] == "demo" or r[1] == 1]
                loose = [r for r in rows if not (r[3] or r[2] == "demo" or r[1] == 1)]
                gone += [r[0] for r in loose[max_unconfirmed:]]
                gone += [r[0] for r in loose[:max_unconfirmed] if r[4] < cut]
                named = [r for r in keepers if r[3]]               # taught recordings are never removed, and use up slots
                room = max(0, max_per_app - len(named))
                gone += [r[0] for r in [r for r in keepers if not r[3]][room:]]
            n_steps = 0
            for i in range(0, len(gone), 400):
                chunk = gone[i:i + 400]
                q = ",".join("?" * len(chunk))
                n_steps += self.db.execute(f"SELECT COUNT(*) FROM transitions WHERE episode IN ({q})", chunk).fetchone()[0]
                self.db.execute(f"DELETE FROM transitions WHERE episode IN ({q})", chunk)
                self.db.execute(f"DELETE FROM episodes WHERE id IN ({q})", chunk)
            self.db.commit()
        if gone:
            log.info("retention removed %d episodes (%d steps)", len(gone), n_steps)
        return {"episodes": len(gone), "steps": n_steps}

    def summary(self) -> list[dict]:
        """Per app: runs, confirmed runs, recordings, steps and the last time it was used. For `mickey memory`."""
        self.flush()
        with self._lock:
            rows = self.db.execute(
                "SELECT e.app, COUNT(*), SUM(e.success=1), SUM(e.name IS NOT NULL), MAX(COALESCE(e.ended, e.started)), "
                "(SELECT COUNT(*) FROM transitions t WHERE t.app=e.app) FROM episodes e GROUP BY e.app "
                "ORDER BY 5 DESC").fetchall()
        return [{"app": r[0], "runs": r[1], "confirmed": r[2] or 0, "recordings": r[3] or 0, "last": r[4] or 0.0,
                 "steps": r[5]} for r in rows]

    def forget(self, app: str, keep_named: bool = False) -> dict:
        """Deletes what was learned in one app: its runs, steps and button cards. `keep_named` keeps taught
        recordings (and their steps). The decision head file is removed by the caller (decide/head.forget_head)."""
        self.flush()
        with self._lock:
            sql = "SELECT id FROM episodes WHERE app=?" + (" AND name IS NULL" if keep_named else "")
            ids = [r[0] for r in self.db.execute(sql, (app,))]
            n_steps = 0
            for i in range(0, len(ids), 400):
                chunk = ids[i:i + 400]
                q = ",".join("?" * len(chunk))
                n_steps += self.db.execute(f"DELETE FROM transitions WHERE episode IN ({q})", chunk).rowcount
                self.db.execute(f"DELETE FROM episodes WHERE id IN ({q})", chunk)
            n_cards = 0
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cards'").fetchone():
                n_cards = self.db.execute("DELETE FROM cards WHERE app=?", (app,)).rowcount
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reflexes'").fetchone():
                self.db.execute("DELETE FROM reflexes WHERE app=?", (app,))
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='habits'").fetchone():
                self.db.execute("DELETE FROM habits WHERE app=?", (app,))
            self.db.commit()
            try:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")   # the write-ahead log keeps old pages until this
            except sqlite3.Error:
                pass
        log.info("forgot %s: %d runs, %d steps, %d cards", app, len(ids), n_steps, n_cards)
        return {"episodes": len(ids), "steps": n_steps, "cards": n_cards}

    def close(self) -> None:
        """Finishes every queued write, stops the writer, then closes the database. Later writes are refused."""
        with self._wlock:
            if self._closed:
                return
            self._closed = True
            w = self._worker
            if w is not None and w.is_alive():
                self._q.put(self._STOP)
        if w is not None and w.is_alive() and threading.current_thread() is not w:
            w.join()
        with self._lock:
            self.db.close()
