# Mickey roadmap

Mickey is a mouse that understands you. This page is where we say where it's going, including the parts that are
still just a dream. **Each item is marked so you can tell the difference between what exists and what we're imagining.**

- ✅ **Works today** — you can run it.
- 🧪 **Experimental** — a first version exists; it needs people to try it and improve it.
- 🌠 **Vision** — not built. A direction we'd love company on.

## The dream: a mouse you can talk to

Mouse + keyboard + microphone. *Mic + Key = Mickey.*

Today, a computer mouse is a thing you drag. We think it can become a helper that sits where your hand is, hears you,
sees the screen, and does the clicking and typing for you, while you stay in charge. Say "open my invoices from
last week and export the biggest one", and watch the pointer go and do it.

That's a big dream, and we'll take it in small, honest steps. Nobody here is pretending it's finished.

## Step by step

### Now: a pointer that sees, acts, and learns
- ✅ Finds buttons in almost any app (accessibility, OCR, a pixel detector, and optionally a vision model)
- ✅ Learns a task once and repeats it from memory, usually with **zero model calls**
- ✅ Safety gate, plan approval, kill switch, and a mouse lock with a glass "locked" box (Windows)
- 🧪 Mouse lock on Linux X11 (via `xinput`; needs testing on real hardware; Wayland can't do it)
- ✅ Native function calling with an automatic JSON fallback, and no step cap unless you set one
- ✅ Any OpenAI-compatible model, hosted or local: vLLM, Ollama, llama.cpp, LM Studio (`mickey use`)
- ✅ Draws outlines in Paint from a reference picture
- ✅ Runs on Windows and Linux, with a simulated desktop for tests
- 🧪 macOS phase 3: screen capture, mouse, keyboard, windows, Accessibility tree, instant stop, recording, hotkey and mouse lock; Retina next ([docs/MACOS.md](docs/MACOS.md))

### Next: muscle memory
- 🧪 **Reflexes.** Mickey notices which plain controls it clicks again and again, in the same place and with the same look
  (`mickey reflex`). With `MICKEY_REFLEX=1`, a one-step task like "click Save" on a hot control grabs one small patch of
  screen instead of reading the whole window, checks it looks the same, clicks, and verifies with another patch; any doubt
  hands back to the careful path, and it never clicks twice on its own. On one Windows laptop that took a Calculator click
  from about 2.9 s (3 full reads) to about 0.67 s (0). Opt-in and experimental. Read
  [docs/MUSCLE_MEMORY.md](docs/MUSCLE_MEMORY.md).
- 🌠 **Chunks (phase 3).** Short sequences that fire as one reflex ("open menu, Save As, type the name"), checked at each
  step. Never for destructive controls, text fields or secrets.

### Next: use the backend when there is one
- 🌠 **Hybrid actions.** If an app has an API, a command line, COM/automation or a script hook, use it first and fall
  back to the mouse only for what has none. Faster and more reliable than clicking.
- 🌠 **Verify from the backend.** After an action, confirm it from a log, an output file or a read-only database
  query instead of only judging the screenshot. (Writing straight into an app's database can skip its checks, so
  Mickey would read, never write.)

### Next: give it a voice
- 🧪 `mickey listen`: speak a request; it's transcribed on your own machine, shown to you, and run only if you confirm.
  Checked on one Windows laptop: the microphone records, the local Whisper model loads and transcribes a spoken
  sentence correctly. Not yet checked with a person talking, on Linux or macOS, or with noisy rooms and accents.
- 🌠 Hold-to-talk hotkey instead of a command
- 🌠 Spoken replies: "I found three invoices. Should I open the largest?"
- 🌠 A wake word ("Hey Mickey") that runs fully offline
- 🌠 Voice for people who can't use a mouse: hands-free control of a whole computer

### Next: more tools
- 🌠 Plug-in tools: let anyone add a new thing Mickey can call (a script, an API, an MCP server), each one behind the safety gate
- 🌠 Mickey as an MCP *client*, so it can use other tools while it works the screen

### Then: make it good at what a mouse does
- 🌠 Painting that actually looks like painting: soft brush strokes, blended colour, real watercolor
- 🌠 Smooth, human-feeling pointer movement
- 🌠 Teach by showing: do a task once with your own hand and Mickey picks it up
- 🌠 Your apps, shared: a library of "button cards" so a new app works on day one

### Later: bigger dreams
- 🌠 **Playing games.** Mickey watches the screen and plays: chess first, then anything turn-based, then maybe more.
- 🌠 **Working remotely.** Control a computer in another room, or on the other side of the world, the way you'd
  use your own, with the same safety rules.
- 🌠 **Acting as a keyboard too.** One small device: mouse, keyboard and mic in one.
- 🌠 **Any screen.** Phones, tablets, TVs, kiosks, lab machines, anything with a screen and no API. The plan for
  that is in *Where Mickey will live* above.

These later items are theoretical, and we're fine with that. Some will turn out to be easy, some hard, some wrong.
Big ideas deserve a try, and you're welcome to bring a bigger one.

## Where Mickey will live

Our goal is one Mickey on every screen you own. We're going in this order, and we won't start the next row until
the one before it is solid.

| Order | Where | Status | How we think it will work |
|---|---|---|---|
| 1 | **Windows** | ✅ Works today (alpha) | Real mouse and keyboard, the Windows accessibility tree, OCR |
| 2 | **Linux** (X11 first) | ✅ Works today (alpha), 🧪 mouse lock (X11) needs real-hardware testing | Same agent, X11 input; Wayland later |
| 3 | **macOS** | 🧪 Phase 3: screen, mouse, keyboard, windows, Accessibility tree, instant stop, recording, hotkey and mouse lock; Retina next | CoreGraphics + AX + CGEventTap via ctypes; no new dependency ([docs/MACOS.md](docs/MACOS.md)) |
| 4 | **Android phone** | 🌠 Vision | An Android accessibility service that can see and tap, plus the same voice and safety gate |
| 5 | **Android tablet** | 🌠 Vision | Same app as the phone, laid out for the bigger screen |
| 6 | **Smart TV** (Android TV / Google TV first) | 🌠 Vision | A TV has no mouse, so Mickey *is* the remote: say it, and he navigates the menus for you |
| 7 | **iOS** (iPhone, iPad) | 🌠 Vision, only after the rest succeeds | Apple limits what one app may control, so this needs its own, honest design |

We'll share what we learn as we go. If you know Android accessibility services, TV apps, or iOS automation, you can
help long before we get there: open an issue and tell us what's possible and what isn't.

## Where help matters most

| Area | Good for | Start here |
|---|---|---|
| Voice | Students who like audio, speech, or accessibility | [`mickey/voice.py`](mickey/voice.py) |
| Linux mouse lock (test it!) | Anyone with a real X11 desktop; or who knows a Wayland way | [`mickey/platform/`](mickey/platform) |
| Painting | Graphics and creative-coding people | [`mickey/perception/strokes.py`](mickey/perception/strokes.py) |
| Icons and art | Pixel artists and designers, no code needed | [`docs/ICONS.md`](docs/ICONS.md) |
| Android / Smart TV | Mobile developers; anyone who has built an accessibility service | open an issue to plan it |
| Games (chess first) | Anyone who loves games or reinforcement learning | open an issue to plan it |
| Tests and docs | Absolute beginners | [`tests/`](tests), [`README.md`](README.md) |
| Trying apps | Everyone | open an *App report* issue |

Ready-to-pick starter tasks are in [`docs/GOOD_FIRST_ISSUES.md`](docs/GOOD_FIRST_ISSUES.md).
How to send a change: [`CONTRIBUTING.md`](CONTRIBUTING.md).

## How we decide

Safety comes first and speed second. Anything that lets Mickey act on its own, which is a lot of the dream, has to come
with a way for you to see it and a way to stop it. If an idea is exciting but unsafe, we build the safe version first.
