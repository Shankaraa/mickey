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
    on_accent: str = "#ffffff"       # text on an accent-coloured button or badge
    font: str = "Inter"
    mono: str = "JetBrains Mono"


# The palette is the pick's (docs/BRAND.md): gold on dark surfaces, the pick's own brown on light ones, with warm greys.
DARK = Theme(bg="#151316", surface="#201d21", text="#f6f1eb", subtle="#a8a19a", accent="#ffce54",
             ok="#4cc38a", warn="#ff8a4c", danger="#ff6b6b", border="#332f34", on_accent="#2a2420")
LIGHT = Theme(bg="#ffffff", surface="#f7f3ee", text="#1d1a17", subtle="#6b645d", accent="#8a5a3c",
              ok="#1f9d63", warn="#c2521f", danger="#d64545", border="#e6dfd7", on_accent="#ffffff")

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
