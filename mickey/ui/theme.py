"""Visual language, shared by every surface. One accent, generous spacing, short sentences, no jargon.

Motion: 120 ms for appear and disappear, 180 ms for travel, and nothing bounces. `reduce_motion` turns it all into
instant changes. Colour is never the only signal: every state also has a word ("Working", "Needs you").
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    bg: str
    surface: str
    text: str
    subtle: str
    accent: str
    ok: str
    warn: str
    danger: str
    border: str
    font: str = "Inter"
    mono: str = "JetBrains Mono"


DARK = Theme(bg="#111214", surface="#1b1d21", text="#f2f3f5", subtle="#9aa0a8", accent="#7c9cff",
             ok="#4cc38a", warn="#f5b14c", danger="#ff6b6b", border="#2a2d33")
LIGHT = Theme(bg="#ffffff", surface="#f5f6f8", text="#15171a", subtle="#5f6670", accent="#3a63f0",
              ok="#1f9d63", warn="#b7791f", danger="#d64545", border="#e3e5e8")

# state → (label, colour attribute). The label is what the HUD says; the colour reinforces it.
STATES = {
    "idle": ("Ready", "subtle"),
    "listening": ("Listening", "accent"),
    "thinking": ("Thinking", "accent"),
    "previewing": ("Review the plan", "accent"),
    "acting": ("Working", "accent"),
    "asking": ("Needs you", "warn"),
    "confirm": ("Needs your OK", "warn"),
    "done": ("Done", "ok"),
    "stopped": ("Stopped", "subtle"),
    "error": ("Couldn't do that", "danger"),
}

SOURCE_LABEL = {
    "replay": "from your recording",
    "world": "learned",
    "memory": "from memory",
    "decide": "quick decision",
    "scorer": "matched on screen",
    "llm": "AI",
    "none": "",
}


def pick(name: str) -> Theme:
    if name == "light":
        return LIGHT
    if name == "dark":
        return DARK
    # auto: follow the desktop if we can tell cheaply, otherwise dark (reads well over most apps)
    import os
    gtk = os.environ.get("GTK_THEME", "").lower()
    if gtk and "dark" not in gtk:
        return LIGHT
    return DARK
