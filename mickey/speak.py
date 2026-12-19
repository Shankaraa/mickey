"""Spoken replies (opt-in): Mickey says the few things you'd otherwise have to look for.

    mickey config ui.narrate_voice=true        or        MICKEY_SPEAK=1

It speaks only when something needs your ears: a finished task ("Done. Exported INV-1003"), a problem, a question or
an OK it is waiting for, and a stop. It never reads out each step (that would be noise), never reads text it typed
into an app, and the newest sentence always cuts off the one before, so it can't fall behind.

Speech is made on this computer with what the system already has: Windows' built-in voices (System.Speech, through
one long-lived PowerShell process, so there is no start-up delay per sentence), `spd-say` or `espeak-ng` / `espeak`
on Linux, `say` on macOS. No extra installs, nothing sent anywhere. With none of those, it is silent.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from typing import Optional

from .core.log import get_logger

log = get_logger("speak")

MAX_CHARS = 160


def wanted(cfg_ui=None) -> bool:
    env = os.environ.get("MICKEY_SPEAK", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    return bool(getattr(cfg_ui, "narrate_voice", False))


_SYMBOLS = re.compile(r"[\U0001F300-\U0001FAFF☀-➿←-⇿⬀-⯿·•…→←✓✗⏎]")


def tidy(text: str) -> str:
    """What a voice should say: no emoji or arrows, no path-like noise, one short sentence or two."""
    t = _SYMBOLS.sub(" ", text or "")
    t = re.sub(r"`[^`]*`", "", t)                     # command examples read badly
    t = re.sub(r"\s+", " ", t).strip(" .")
    if len(t) > MAX_CHARS:
        cut = t[:MAX_CHARS]
        t = cut[:cut.rfind(" ")] if " " in cut else cut
    return t + "." if t and t[-1] not in ".!?" else t


def speech_for(kind: str, d: dict) -> Optional[str]:
    """The sentence for one agent event, or None to stay quiet. Only what needs your attention is spoken."""
    if kind == "done":
        return tidy(d.get("summary") or ("Done" if d.get("ok") else "That didn't work"))
    if kind == "error":
        return tidy(d.get("text") or "Something went wrong")
    if kind == "confirm":
        return tidy(f"I need your OK: {d.get('desc', '')}")
    if kind == "choices":
        return tidy(d.get("question") or "Which one?")
    if kind == "plan" and d.get("risky"):
        return tidy("Please check the plan before I start")
    if kind == "state":
        st = d.get("state")
        if st == "asking":
            return tidy(d.get("text") or "I need you")
        if st == "stopped":
            return "Stopped."
    return None


# ------------------------------------------------------------------------------------------------ voices
class _WindowsVoice:
    """One PowerShell process with System.Speech loaded; each line on stdin cancels what's playing and speaks."""

    SCRIPT = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Rate = 1; "
        "[Console]::InputEncoding = [Text.Encoding]::UTF8; "
        "while ($null -ne ($l = [Console]::In.ReadLine())) { $s.SpeakAsyncCancelAll(); "
        "if ($l.Length -gt 0) { [void]$s.SpeakAsync($l) } }; "
        "$s.SpeakAsyncCancelAll(); $s.Dispose(); exit 0"
    )

    def __init__(self):
        exe = shutil.which("powershell") or shutil.which("pwsh")
        if not exe:
            raise RuntimeError("no PowerShell")
        self.proc = subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-Command", self.SCRIPT],
                                     stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def say(self, text: str) -> None:
        self.proc.stdin.write((text.replace("\n", " ") + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def stop(self) -> None:
        self.say("")

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            self.proc.kill()


class _CommandVoice:
    """spd-say / espeak-ng / espeak / say: one process per sentence, the previous one cut off."""

    def __init__(self, argv: list[str]):
        self.argv = argv
        self.proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    def say(self, text: str) -> None:
        with self._lock:
            self.stop()
            self.proc = subprocess.Popen(self.argv + [text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
        if self.argv[0].endswith("spd-say"):
            subprocess.run([self.argv[0], "--cancel"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    def close(self) -> None:
        self.stop()


def system_voice():
    """The best voice this machine already has, or None."""
    try:
        if sys.platform == "win32":
            return _WindowsVoice()
        if sys.platform == "darwin" and shutil.which("say"):
            return _CommandVoice(["say"])
        for argv in (["spd-say", "--wait"], ["espeak-ng"], ["espeak"]):
            if shutil.which(argv[0]):
                return _CommandVoice(argv)
    except Exception as e:  # noqa: BLE001
        log.warning("no voice: %s", e)
    return None


class Speaker:
    """Say the right few things, newest first. Safe to call from any thread; never raises."""

    def __init__(self, voice=None):
        self.voice = voice if voice is not None else system_voice()
        self.last = ""

    @property
    def available(self) -> bool:
        return self.voice is not None

    def event(self, kind: str, d: dict) -> Optional[str]:
        text = speech_for(kind, d)
        if text and text != self.last:
            self.say(text)
            return text
        return None

    def say(self, text: str) -> None:
        self.last = text
        if self.voice is None:
            return
        try:
            self.voice.say(text)
        except Exception as e:  # noqa: BLE001
            log.warning("speaking failed, going quiet: %s", e)
            self.voice = None

    def close(self) -> None:
        if self.voice is not None:
            try:
                self.voice.close()
            except Exception:  # noqa: BLE001
                pass
