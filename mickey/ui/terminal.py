"""The terminal shell: the same experience in plain text, for SSH, CI, headless boxes and Pythons without Tk.

It renders agent events as short status lines and asks for confirmations inline. Narration uses the same words
as the overlay so the product reads the same everywhere.
"""

from __future__ import annotations

import sys
import threading
from typing import Callable, Optional

from . import theme as th

_TTY = sys.stdout.isatty()


def _c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _TTY else s


DIM, BOLD, ACC, OK, WARN, BAD = "2", "1", "38;5;111", "38;5;78", "38;5;214", "38;5;203"


class TerminalShell:
    def __init__(self, on_answer: Callable[[object], None], input_fn: Callable[[str], str] = input,
                 out=None):
        self.on_answer = on_answer
        self.input = input_fn
        self.out = out or sys.stdout
        self._lock = threading.Lock()
        self.last_done: Optional[dict] = None

    def _p(self, s: str) -> None:
        with self._lock:
            print(s, file=self.out, flush=True)

    def _ask(self, prompt: str) -> str:
        try:
            return self.input(prompt)
        except (EOFError, KeyboardInterrupt):
            return ""

    def _answer(self, value, d: dict) -> None:
        """Echoes the prompt id back, so an answer can only ever settle the prompt it was given for."""
        pid = d.get("prompt")
        if pid is None:
            self.on_answer(value)
            return
        try:
            self.on_answer(value, pid)
        except TypeError:          # an older single-argument callback
            self.on_answer(value)

    def post(self, kind: str, d: Optional[dict] = None) -> None:
        d = d or {}
        if kind == "state":
            st = d.get("state")
            label = th.STATES.get(st, (st, ""))[0]
            if st == "asking":
                self._p(_c(WARN, f"? {d.get('text', '')}"))
                ans = self._ask(_c(DIM, "  your hint (Enter to stop): "))
                self._answer(ans.strip() or None, d)
            elif st in ("thinking", "acting"):
                self._p(_c(DIM, f"· {d.get('text') or label}"))
            elif st == "stopped":
                self._p(_c(WARN, f"■ {d.get('text', 'Stopped.')}"))
        elif kind == "lock":
            self._p(_c(DIM, "🔒 Mouse locked. Press any key to unlock." if d.get("locked") else "🔓 Mouse unlocked."))
        elif kind == "plan":
            self._p(_c(BOLD, f"\n{d.get('summary', 'Plan')}"))
            for i, s in enumerate(d.get("steps", []), 1):
                self._p(f"  {i}. {s}")
            if d.get("risky"):
                self._p(_c(WARN, "  ⚠ includes a step that's hard to undo; I'll ask again right before it"))
            ans = self._ask(_c(ACC, "Go? [Y/n] "))
            self._answer(ans.strip().lower() in ("", "y", "yes"), d)
        elif kind == "step":
            src = th.SOURCE_LABEL.get(d.get("source", ""), "")
            ms = d.get("ms")
            meta = " · ".join(x for x in (src, f"{ms:.0f} ms" if ms else "") if x)
            self._p(f"{_c(ACC, '→')} {d.get('desc', '')}" + (_c(DIM, f"  ({meta})") if meta else ""))
        elif kind == "result":
            if d.get("ok"):
                self._p(_c(DIM, f"  ✓ {d.get('how', '')}"))
            else:
                self._p(_c(WARN, f"  ✗ {d.get('how', '')}"))
        elif kind == "confirm":
            self._p(_c(WARN, f"\n! {d.get('desc', '')}"))
            if d.get("reason"):
                self._p(_c(DIM, f"  {d['reason']}"))
            ans = self._ask(_c(WARN, "Do it? [y/N] "))
            self._answer(ans.strip().lower() in ("y", "yes"), d)
        elif kind == "choices":
            self._p(_c(BOLD, d.get("question", "Which one?")))
            for o in d.get("options", []):
                self._p(f"  {o['mark']}. {o['label']}")
            ans = self._ask(_c(ACC, "Number (Enter to cancel): ")).strip()
            self._answer(int(ans) if ans.isdigit() else None, d)
        elif kind == "guide":
            self._p(_c(OK, f"☞ {d.get('desc', '')}"))
        elif kind == "done":
            self.last_done = d
            icon, col = ("✓", OK) if d.get("ok") else ("·", WARN)
            secs = d.get("ms", 0) / 1000.0
            meta = " · ".join(x for x in (f"{d['steps']} steps" if d.get("steps") else "", f"{secs:.1f} s" if secs else "") if x)
            self._p(_c(col, f"{icon} {d.get('summary', '')}") + (_c(DIM, f"  ({meta})") if meta else ""))
            if d.get("ok") and d.get("steps"):
                self._p(_c(DIM, f"  Was that right? `mickey feedback {d.get('episode')} up` teaches me."))
        elif kind == "error":
            self._p(_c(BAD, f"✗ {d.get('text', '')}"))
        elif kind == "toast":
            self._p(d.get("text", ""))
