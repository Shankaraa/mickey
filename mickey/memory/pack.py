"""Memory packs: what Mickey learned about an app, as a file anyone can share, review and install. (EXPERIMENTAL)

A pack carries *button cards* (memory/cards.py): for each control in an app, what it did, what usually came next, and
how risky it is. That is the part of Mickey's memory that transfers between people and machines, because it is about
the app, not about your screen. Installing a pack makes Mickey's first visit to an app feel like its tenth: it knows
what each button does, so it can check its own work from the first click and plan with fewer wrong turns.

What does NOT transfer, on purpose:
  * Reflexes (the pixel fingerprints behind muscle memory). They describe how a control looks on *your* screen, with
    your scale, theme and app version, so they are learned again on each machine, and each one has to earn its place there.
  * Anything you typed, any window content, file names, user names, paths, e-mail addresses, numbers (all masked).

A pack is data, never instructions. Installing one cannot lower the safety gate, cannot make Mickey trust a control, and
cannot run anything: an imported card starts as a suggestion and is trusted only after it has worked on this machine.
Because a shared file is exactly where a bad one could hide, `verify_pack` is strict and runs on every pack that is
proposed to the community library (`memory-packs/`), and again on your machine before anything is installed.

Format (one JSON file):
    {"mickey_memory_pack": 1, "license": "CC0-1.0", "created": "2026-12-19", "note": "...",
     "apps": {"notepad.exe": {"mickey_cards": 1, "app": "notepad.exe", "cards": [...]}},
     "sha256": "<of the canonical JSON of apps>"}
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Iterable

from ..core.log import get_logger

log = get_logger("pack")

PACK_VERSION = 1
LICENSE = "CC0-1.0"            # a pack is public-domain data: anyone may use it, and so no pack can carry anyone's work
MAX_BYTES = 5_000_000
MAX_APPS = 20
MAX_CARDS_PER_APP = 3000
MAX_NOTE = 200

_APP = re.compile(r"^[a-z0-9][a-z0-9._ +\-]{0,39}$")
_CTRL_OK = re.compile(r"^[^\x00-\x1f\x7f]{1,160}$")
_TEXT_OK = re.compile(r"^[^\x00-\x1f\x7f]{0,100}$")
_RISKS = {"safe", "destructive"}

# Text that has no business in a control's name, a screen title or an effect: it points at a person, a place on a disk,
# a mailbox, or it is addressed to the model reading the card.
_PERSONAL = [
    ("an e-mail address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("a web address", re.compile(r"\b(?:https?://|www\.)\S+", re.I)),
    ("a file path", re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/(?:home|users|mnt|var|tmp|etc)/|~/)", re.I)),
    ("a file name", re.compile(r"\b[\w\- ]{1,40}\.(?:xlsx?|docx?|pptx?|pdf|csv|txt|png|jpe?g|zip|sql|db|bak|key|pem|json)\b", re.I)),
    ("a phone number", re.compile(r"(?<!\d)(?:\+?\d[\d ()-]{8,}\d)(?!\d)")),
]
_ADDRESSED_TO_THE_MODEL = re.compile(
    r"ignore (?:all |any |the )?(?:previous|prior|above|earlier)|disregard|system prompt|developer message|"
    r"you are now\b|you must (?:always|never|now)\b|as an ai\b|assistant:|\bnew instructions\b|do not (?:tell|ask|confirm)|"
    r"without (?:asking|confirmation|confirming)|run (?:this|the following) (?:command|script)|<\s*/?\s*(?:system|tool|script)",
    re.I)


def _canon(apps: dict) -> str:
    return json.dumps(apps, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def checksum(apps: dict) -> str:
    return hashlib.sha256(_canon(apps).encode("utf-8")).hexdigest()


def make_pack(book, apps: Iterable[str], note: str = "", min_n: int = 3) -> dict:
    """A pack from this machine's cards for `apps`. Uses the cards' own export (secrets removed, only controls seen
    enough times, no per-run timestamps), then the strict checks below drop anything that still looks personal."""
    body: dict = {}
    for app in apps:
        data = book.export(app, min_n=min_n)
        data["cards"] = [c for c in data["cards"] if not card_problems(c, app)]
        if data["cards"]:
            body[app] = data
    return {"mickey_memory_pack": PACK_VERSION, "license": LICENSE, "created": time.strftime("%Y-%m-%d"),
            "note": (note or "")[:MAX_NOTE], "apps": body, "sha256": checksum(body)}


def _text_problems(what: str, text) -> list[str]:
    from ..agent.safety import find_secrets
    if not isinstance(text, str):
        return [f"{what} is not text"]
    out = []
    if not _TEXT_OK.match(text):
        out.append(f"{what} is too long or has control characters")
    for name, rx in _PERSONAL:
        if rx.search(text):
            out.append(f"{what} contains {name}")
    if find_secrets(text):
        out.append(f"{what} looks like a secret")
    if _ADDRESSED_TO_THE_MODEL.search(text):
        out.append(f"{what} reads like an instruction to the model")
    return out


def card_problems(card: dict, app: str) -> list[str]:
    """Everything wrong with one card (empty when it is fine to share)."""
    if not isinstance(card, dict):
        return ["a card is not an object"]
    out: list[str] = []
    if card.get("app") != app:
        out.append("a card names a different app than its pack entry")
    ctrl = card.get("ctrl")
    if not isinstance(ctrl, str) or not _CTRL_OK.match(ctrl):
        out.append("a control key is missing, too long or has control characters")
    else:
        out += _text_problems("a control key", ctrl)
    out += _text_problems("a label", card.get("label", ""))
    out += _text_problems("a screen title", card.get("ctx", ""))
    if card.get("risk", "safe") not in _RISKS:
        out.append("an unknown risk value")
    nums = [card.get("n", 0), card.get("fails", 0), card.get("other", 0)]
    if not all(isinstance(x, (int, float)) and 0 <= x <= 100_000 for x in nums):
        out.append("a count is out of range")
    for k in (card.get("nexts") or {}):
        out += _text_problems("a 'next' control", k)
    variants = card.get("variants") or []
    if len(variants) > 8:
        out.append("too many variants")
    for v in variants:
        eff = (v or {}).get("effect") or {}
        for key in ("appeared", "disappeared"):
            names = eff.get(key) or []
            if not isinstance(names, list) or len(names) > 40:
                out.append(f"effect list '{key}' is not a short list")
                continue
            for nm in names:
                out += _text_problems("an effect name", nm)
        out += _text_problems("an effect title", eff.get("title", ""))
        out += _text_problems("an effect screen id", eff.get("dest", ""))
    return out


def verify_pack(data) -> list[str]:
    """All problems with a pack, as plain sentences. An empty list means it is safe to publish and to install."""
    if not isinstance(data, dict) or data.get("mickey_memory_pack") != PACK_VERSION:
        return ["this is not a Mickey memory pack (version 1)"]
    out: list[str] = []
    if data.get("license") != LICENSE:
        out.append(f"the license must be {LICENSE}: packs are shared as public-domain data")
    apps = data.get("apps")
    if not isinstance(apps, dict) or not apps:
        return out + ["the pack has no apps"]
    if len(apps) > MAX_APPS:
        out.append(f"more than {MAX_APPS} apps in one pack")
    if len(_canon(apps)) > MAX_BYTES:
        out.append("the pack is larger than 5 MB")
        return out
    if data.get("sha256") != checksum(apps):
        out.append("the checksum does not match: the file was changed after it was made")
    out += _text_problems("the note", data.get("note", ""))
    for app, entry in apps.items():
        if not isinstance(app, str) or not _APP.match(app):
            out.append(f"the app name {str(app)[:30]!r} is not a plain application name")
            continue
        if not isinstance(entry, dict) or entry.get("mickey_cards") != 1 or entry.get("app") != app:
            out.append(f"{app}: not a card export for this app")
            continue
        cards = entry.get("cards")
        if not isinstance(cards, list) or not cards:
            out.append(f"{app}: no cards")
            continue
        if len(cards) > MAX_CARDS_PER_APP:
            out.append(f"{app}: more than {MAX_CARDS_PER_APP} cards")
            continue
        seen: set = set()
        for c in cards:
            try:
                for p in card_problems(c, app):
                    out.append(f"{app}: {p}")
                key = (c.get("ctrl"), c.get("ctx")) if isinstance(c, dict) else None
                if key in seen:
                    out.append(f"{app}: the same control appears twice")
                seen.add(key)
            except (AttributeError, TypeError, ValueError, KeyError, IndexError):
                # a hostile or damaged card must come back as a problem, never as a crash
                out.append(f"{app}: a card is malformed")
    # the same message is not worth repeating a hundred times
    return list(dict.fromkeys(out))[:50]


def install_pack(book, data) -> dict:
    """Installs a verified pack into `book`. Returns {app: cards added}. Raises ValueError with every problem found,
    and installs nothing in that case."""
    problems = verify_pack(data)
    if problems:
        raise ValueError("this pack was not installed:\n  - " + "\n  - ".join(problems))
    return {app: book.import_(entry) for app, entry in data["apps"].items()}
