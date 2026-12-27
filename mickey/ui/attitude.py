"""How the Mickey pick talks. The pick is the one with a personality; the Mickey bar is a remote control and always speaks
plainly, so nothing here is used by it (nor by replies said out loud, the chat, or any question about safety).

The app keeps writing its plain lines ("On it."). `say` swaps a known line for the same line in the chosen style just before the
pick shows it, so a style can change the tone but never what is meant: a line it does not know is shown as it is.

A new style: one entry in STYLES and one in LINES. The rules for a line: say what the plain one says, 44 letters at most (the
capsule cuts longer ones), keep the word you have to say back ("yes", "Mickey", "stop dictation"), and tease the computer, never
the person.
"""
from __future__ import annotations

import re

DEFAULT = "friendly"
# id -> (its name in Settings, what it is like)
STYLES = {
    "friendly": ("Friendly", "Warm and simple."),
    "professional": ("Professional", "Polite, brief, no small talk."),
    "genz": ("Gen Z", "Lowkey your bestie."),
    "cheeky": ("Cheeky", "A little sass, always on your side."),
    "calm": ("Calm", "Slow, soft, no rush."),
}

# what the app writes -> which line it is. {} is what was heard.
PLAIN = {
    "Yes?": "greet", "Hi, I'm here.": "greet", "Yes, I'm listening.": "greet", "Hi! Go ahead.": "greet",
    "Yes? I'm listening. What should I do?": "what",
    "I'm listening…": "listening",
    "Got it, writing it down…": "writing",
    "Got it.": "got",
    "On it.": "go",
    "I didn't catch that.": "missed",
    "Okay. Say “Mickey” when you need me.": "bye",
    "I won't click that from a gesture.": "gesture",
    "Typing what you say. Say “stop dictation” to end.": "dictate",
    "Dictation is off.": "dictated",
    "I'm the Mickey pick. I point, click and type for you.": "hello",
}
HEARD = ((re.compile(r"^“(.*)”\? Say yes and I'll do it\.$", re.S), "sure"),
         (re.compile(r"^I heard “(.*)”\. Say it once more\?$", re.S), "again"))

# "done" and "failed" are the pick's own: the friendly pick leaves the end of a job to its green tick, as it always has.
LINES = {
    "professional": {
        "greet": ("Yes?", "Ready.", "Listening.", "How can I help?"),
        "what": ("Listening. What do you need?",),
        "listening": ("Listening.",),
        "writing": ("One moment.",),
        "got": ("Noted.",),
        "go": ("Certainly.", "Right away.", "Starting now."),
        "missed": ("I didn't hear that clearly.",),
        "bye": ("Standing by. Say “Mickey” to resume.",),
        "gesture": ("That needs more than a gesture.",),
        "dictate": ("Dictating. “Stop dictation” ends it.",),
        "dictated": ("Dictation ended.",),
        "hello": ("I'm the Mickey pick. I point, click and type on your behalf.",),
        "sure": ("“{}”? Say yes to confirm.",),
        "again": ("I heard “{}”. Please repeat it.",),
        "done": ("Completed.", "That's finished."),
        "failed": ("I couldn't finish that.",),
    },
    "genz": {
        "greet": ("Yo, what's up?", "I'm here, spill.", "Heyy, go off.", "Main character's calling."),
        "what": ("I'm all ears. What's the move?",),
        "listening": ("Spill, I'm listening…",),
        "writing": ("Hold up, writing it down…",),
        "got": ("Say less.", "Bet."),
        "go": ("Bet.", "Say less.", "On it, no cap.", "Watch me cook."),
        "missed": ("Wait, what? Didn't catch that.",),
        "bye": ("Aight, say “Mickey” when you need me.",),
        "gesture": ("Nah, not clicking that off a gesture.",),
        "dictate": ("Typing it all. “Stop dictation” ends it.",),
        "dictated": ("Dictation's off.",),
        "hello": ("I'm the Mickey pick. I point, click and type. You just vibe.",),
        "sure": ("“{}”? Say yes and I'm on it.",),
        "again": ("“{}”? Run that back for me?",),
        "done": ("Ate that.", "Done, easy W.", "Slay. Next?"),
        "failed": ("Oof, that one was an L. My bad.",),
    },
    "cheeky": {
        "greet": ("You rang?", "At your service. Mostly.", "Yes, boss?", "I was hoping you'd call."),
        "what": ("You have my full attention. Go on.",),
        "listening": ("Go on, I'm all ears…",),
        "writing": ("Writing that down. Fancy.",),
        "got": ("Got it. Obviously.",),
        "go": ("Watch this.", "Hold my cheese.", "Consider it done. Almost.", "Stand back."),
        "missed": ("My ears failed me. Again?",),
        "bye": ("Nap time. Say “Mickey” to wake me.",),
        "gesture": ("Nice wave. Still not clicking that.",),
        "dictate": ("You talk, I type. “Stop dictation” ends it.",),
        "dictated": ("Dictation's off. My keys thank you.",),
        "hello": ("I'm the Mickey pick. I do the clicking, you take the credit.",),
        "sure": ("“{}”? Say yes, I dare you.",),
        "again": ("“{}”? My ears doubt it. Again?",),
        "done": ("Ta-da!", "Too easy.", "Nailed it. You're welcome."),
        "failed": ("That one beat me. Don't tell anyone.",),
    },
    "calm": {
        "greet": ("I'm here.", "Take your time.", "Yes, I'm with you.", "Whenever you're ready."),
        "what": ("I'm listening. No rush.",),
        "listening": ("I'm listening. Take your time…",),
        "writing": ("Just a moment…",),
        "got": ("I have it.",),
        "go": ("I'll take care of it.", "Leave it with me.", "Gently, now."),
        "missed": ("That slipped past me. Once more?",),
        "bye": ("Resting. Say “Mickey” when you need me.",),
        "gesture": ("Let's not click that by gesture.",),
        "dictate": ("Speak freely. “Stop dictation” ends it.",),
        "dictated": ("Dictation is off. Well done.",),
        "hello": ("I'm the Mickey pick. Breathe. I'll do the clicking.",),
        "sure": ("“{}”? Say yes, and I'll begin.",),
        "again": ("I heard “{}”. Once more, slowly?",),
        "done": ("All done.", "There. That's done."),
        "failed": ("That didn't work. We can try again.",),
    },
}
ROOM = 44                                                # what fits in the capsule
_turn: dict = {}


def of(style: str) -> str:
    return style if style in STYLES else DEFAULT


def line(style: str, which: str, heard: str = "") -> str:
    """One line in this style, the next one each time so it does not repeat itself. "" if the style has none."""
    options = LINES.get(of(style), {}).get(which, ())
    if not options:
        return ""
    n = _turn.get((style, which), -1) + 1
    _turn[(style, which)] = n
    text = options[n % len(options)]
    if "{}" in text:
        room = ROOM - len(text) + 2                      # shorten what was heard, never the words that say what to do
        text = text.replace("{}", heard if len(heard) <= room else heard[:room - 1].rstrip() + "…")
    return text


def say(style: str, plain: str) -> str:
    """The plain line in this style, or the plain line itself."""
    which = PLAIN.get(plain)
    if which:
        return line(style, which) or plain
    for pattern, name in HEARD:
        m = pattern.match(plain)
        if m:
            return line(style, name, m.group(1)) or plain
    return plain


def sample(style: str) -> str:
    """What Settings shows under the name: how it answers, starts and finishes."""
    if of(style) == DEFAULT:
        return "“Hi, I'm here.”   “On it.”"
    told = LINES[style]
    return "   ".join(f"“{told[k][0]}”" for k in ("greet", "go", "done"))
