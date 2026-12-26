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

## What we do next, in order (stress-tested 21 Dec 2026)

Our aim is to be the tool people reach for when they want their Windows or Linux computer to do something by voice:
the one that works, is fast, is safe, and stays on their machine. That is a goal, not a claim. To get there we put every
open item below through the same five questions: does it make Mickey clearly better for real people, is there evidence
it works, what does it cost, what must come first, and does it keep you safe? Then we ranked them. Three things
decided most of the order:

- **Nothing beats shipping.** The first release is out (v0.1.0 and v0.1.1, 25–26 Dec 2026), but voice has never been tried with a real microphone,
  and no model call has been timed on a real app. Until those are done, every other number is a guess.
- **Speed is in the screen reads and the waiting, not the language.** On Windows Calculator a careful step spends about
  1.3 s reading the screen (two reads of about 660 ms, each made of hundreds of separate calls into the app) and about
  0.43 s in fixed pauses, before any model call. Mickey's own Python is about 1% of a step. Rewriting it in Rust would
  save 1–3%; batching the reads and waiting on events instead of the clock can save most of the rest. Anthropic's new
  Rattle language is a Linux-only research preview and can't reach Windows at all.
- **Reach only after safety.** Letting Mickey call other tools widens what a hidden instruction on a page could reach,
  so the screen-blind second opinion comes before Mickey becomes an MCP client.

| # | What | Why it is here | Effort | Status |
|---|---|---|---|---|
| **Ship and prove** | | | | |
| 1 | **Publish the first release**, and install it once on a clean Windows and Ubuntu machine | Published as v0.1.0 and v0.1.1 (Windows installer and zip, Linux AppImage, wheel, checksums). Not yet installed on a clean machine | S | 🧪 published |
| 2 | **Try voice with a real person and microphone**, on Windows and Linux | "Your voice stays on your computer" is a headline promise; it must work on day one | S | 🧪 |
| 3 | **Time every stage on real apps with a real model** (screen read, model, safety, act, settle) and publish the table | Every speed decision below depends on it; today model time is a guess | S–M | 🌠 |
| **Fast where it actually hurts** | | | | |
| 4 | **One batched screen read** (a single UI Automation cache request for the window) | The read was hundreds of round trips. Done on Windows: the same elements in a third to a half of the time (Calculator 385 → 124 ms, Explorer 1194 → 515 ms, Chrome 833 → 348 ms). Linux still walks AT-SPI | M | ✅ Windows |
| 5 | **One full read per step**, a targeted check after acting, and no full walk just to see if anything changed | A step read the whole window two or three times. Now on by default: after a click that worked on a screen that held still, the check's read is the next step's read | M | 🧪 |
| 6 | **Wait for the screen, not the clock**, and make the adaptive settle the default | About 0.43 s of every default step was fixed pauses. Now the default in every profile; never longer than before when nothing changes, and at most 0.5 s on a window that never holds still (a video) | M | ✅ |
| 7 | **Fewer model calls:** run several planned actions on one screen read, check each element first, stop at the first failure; start acting as the model writes | Planning is 76–96% of a typical agent's time; this is how the big tools cut it. First piece done: the first step is worked out while you read the plan, so it starts the moment you say go | M | 🧪 |
| 8 | **Smaller, quicker model calls:** a trimmed control list, prompt caching, a small local model for yes/no checks | Same reason; cheaper calls on every step | M | 🌠 |
| **Reliable enough to trust** | | | | |
| 9 | **Press, don't point:** UI Automation and AT-SPI actions before the mouse | Microsoft's UFO2 did best this way; it also makes a background mode possible | M | 🌠 |
| 10 | **Check every action in layers**, read the pointer back after each move, double-clicks as one burst, and a recovery ladder | Most misclicks are mechanical and each has a known fix | M | 🌠 |
| 11 | **A second opinion that never reads the screen**, plus prompt-injection tests on every release | Must land before Mickey can call other tools | M | 🌠 |
| **Everywhere other agents are** | | | | |
| 12 | **A better MCP server:** your own confirm card for risky steps, tool annotations, long tasks, the shortcuts and "show me where" as tools; listed in the official MCP Registry | Small work, large reach: every MCP client can find and use Mickey safely | S–M | 🌠 |
| 13 | **Mickey as an MCP client:** an app's API first, clicks second, every call behind the gate | The biggest jump in what Mickey can do; after 11 | L | 🌠 |
| 14 | **Skills from approved runs**, with blanks, written as `SKILL.md` | Turns memory into something that carries to new tasks and other tools | M–L | 🌠 |
| 15 | **Honest scores** on a fixed set of desktop tasks every release | Shows where we stand instead of claiming a place | M | 🌠 |
| **Next wave** | | | | |
| 16 | **Live voice:** start when the sentence ends, keep the model warm, act while you talk | Needs 2 and 3 first | M–L | 🌠 |
| 17 | **Zoom and look again**, then a small local "where is it" model, only for targets the accessibility tree can't see | Measure how often that happens first; Mickey reads the tree before pixels | M | 🌠 |
| 18 | **A ghost pointer and background mode** | Needs 9 | M | 🌠 |
| 19 | **Wayland** through the desktop's remote-desktop portal | Linux desktops are moving there | M–L | 🌠 |
| 20 | **Shared memory packs and chunks**, measured on real apps | Needs real users first (1) | M | 🧪 |
| **Not now** | | | | |
| – | A small Rust module, only if a measured part takes more than about 10% of a step | Measurement says Python is about 1% | – | on hold |
| – | Rewriting Mickey in Rust | Saves 1–3%; costs months | – | not planned |
| – | Rattle | Linux-only research preview, not maintained, no Windows | – | watching |
| – | macOS, Android, TV | After Windows and Linux are solid (see below) | – | 🌠 |

The sections below keep the full detail and the research behind each item.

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

### Next: muscle memory
- 🧪 **Reflexes.** Mickey notices which plain controls it clicks again and again, in the same place and with the same look
  (`mickey reflex`). With `MICKEY_REFLEX=1`, a one-step task like "click Save" on a hot control grabs one small patch of
  screen instead of reading the whole window, checks it looks the same, clicks, and verifies with another patch; any doubt
  hands back to the careful path, and it never clicks twice on its own. On one Windows laptop that took a Calculator click
  from about 2.9 s (3 full reads) to about 0.67 s (0). Opt-in and experimental. Read
  [docs/MUSCLE_MEMORY.md](docs/MUSCLE_MEMORY.md).
- 🧪 **Chunks (phase 3).** Short sequences of plain clicks that fire as one reflex ("open File, then Save As"), checked at
  each step, plus learned keyboard shortcuts. Opt-in with `MICKEY_HABITS=1`; measured on the simulated desktop only, not yet on
  real apps. Never for destructive controls, text fields or secrets.

### Next: a memory the whole world can build 🧪
- 🧪 **Memory packs.** What Mickey learned about an app (what each control does, what comes next, how risky it is) as one
  readable file you can check, share and install: `mickey cards pack`, `verify`, `import`. Verified strictly, shared as
  CC0 public-domain data, and only ever a *suggestion* until the control works on your machine. See
  [docs/SHARED_MEMORY.md](docs/SHARED_MEMORY.md) and [memory-packs/](memory-packs/). The library is empty today: it is yours to fill.
- 🌠 **Packs for app maps and recorded tasks**, app-version tags, and a way to see how many people confirmed a pack worked.
- 🌠 **A much bigger muscle memory.** Today it learns one-step clicks. Next: short *chunks* that fire as one reflex, learning
  from several machines' confirmed cards so reflexes warm up in a few uses instead of many, keyboard shortcuts as
  reflexes, scrolling and "go to this screen" routes, and a measurement of how much faster each one really is.

### Next: as fast as you can talk
A helper you have to wait for is a helper you stop using. These are the ways we plan to cut the waiting, in the order
we expect to do them. Each one will be measured, and we'll say whether the number comes from a simulated desktop or a
real one.
- 🧪 **Instant commands.** "Scroll down", "page down", "next tab", "zoom in", "go back", "press ctrl+t" run with no
  model and no screen read, through the same safety gate (`MICKEY_INSTANT=0` turns it off).
- ✅ **Built-in muscle memory.** About 60 everyday shortcuts and right-click ("copy", "new folder", "show the desktop",
  "snap this window left", "right click here") run the same way, only where the shortcut means that (`mickey shortcuts`). About 4 ms of Mickey's own
  time on the simulated desktop; real apps will add their own time.
- 🌠 **Run steps as the model writes them.** Start the first action as soon as the model has written it, instead of
  waiting for the whole plan, and stop if the plan changes under it.
- 🌠 **Keep the model warm.** Open the connection and load the app's memory while you are still speaking or typing.
- 🌠 **Start when the sentence ends.** Check the voice transcript as you speak and begin when the request is complete.
- 🌠 **Show the target early.** Point at where Mickey will click while the safety check is still deciding.
- 🌠 **Ignore a busy screen.** A video or a ticker shouldn't make Mickey re-read the screen again and again.
- 🌠 **Time every stage and publish the numbers** (item 3 in the ranked list). Observe, decide, safety, act and settle, recorded per step, with a
  benchmark anyone can rerun and tables that say what was simulated and what was real.

### Next: a mouse that listens and watches while you talk
- 🌠 **Live mode.** One always-on voice and screen session: Mickey hears you, watches, and acts while you are still
  talking, with Stop always a keypress away.
- 🧪 **Talk in your own language.** Hindi, Tamil and 12 more (`mickey languages`); accuracy with real speakers not measured yet.
- 🌠 **Background mode.** Work inside another window without moving your pointer, where the platform allows it.
- ✅ **A companion on screen.** The pick flies to where it is about to act, so you always see it coming. Seen on real Windows; not yet on Linux.
- 🌠 **Teach it by talking.** "This is the Save button" while you point at it.

### Next: easy to install, easy to trust
- 🧪 One-line installers, a Windows installer and a Linux AppImage are built by the release workflow (unsigned; published
  from v0.1.0). Next: a signed Windows installer and a clean first run: pick a model, a dry run that clicks nothing,
  and a demo that needs no key.
- 🌠 A page of models people have tested (which ones handle function calling, and how fast) built from reports like the
  Qwen3 / Ollama one already sent in. See [docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md).
- ✅ Security checks on every change (code scanning, dependency review, a public security scorecard), and release files
  with checksums and signed build provenance. Next: a code-signed Windows installer.
- 🌠 Tests on real hardware: Windows, Ubuntu on X11, and Wayland, with the results written down in the repo.
- 🌠 macOS, once the Windows and Linux versions are solid.

### Where Mickey can be better, not just as fast
These are the ideas we think set Mickey apart, and they build on what already exists.
- 🧪 **It gets faster with practice** (muscle memory, above), and will fire whole short sequences, not only clicks.
- 🌠 **It remembers your apps** and can share what it learned, so a new app works on day one.
- 🌠 **It checks its own work from the backend** (a log, an output file, a read-only query) where one exists.
- 🌠 **Runs fully on your own machine:** a local model, local voice, nothing sent anywhere unless you choose.
- 🌠 **A safety gate you can read:** every rule in one place, with a test for each, and a plain reason whenever it asks.
- ✅ **An honest comparison page:** what Mickey does today, what it doesn't, and how it differs from other tools, with
  every fact dated (on the website).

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
- 🧪 Hold-to-talk hotkey: hold `Ctrl+Shift+M` and talk (not yet tried with a real microphone)
- 🧪 Spoken replies, opt-in (`ui.narrate_voice`): a short line when it is done or needs you. Next: real answers, "I found three invoices. Should I open the largest?"
- 🧪 Say "Mickey" to start, queue or correct a task while it works (`mickey listen --loop`), offline. Not yet tried with a real microphone
- 🌠 Voice for people who can't use a mouse: hands-free control of a whole computer

### Next: MCP everywhere, and smarter (researched 20 Dec 2026)
What the field learned this year, and what it means for Mickey. Every item is 🌠 (not built) unless marked; we'll measure
each one before we claim it helps.

**Mickey uses other tools (MCP client): an API first, clicks second**
- 🌠 **Mickey as an MCP client.** Connect the MCP servers you trust (files, a browser, mail, GitHub, your company's tools)
  and let the planner pick the channel for each step: a tool call when an app offers one, the screen when it doesn't.
  Microsoft's desktop agent UFO2 works this way and reports better results with less overhead, and its open Hybrid
  Computer Use server lets a model choose between the accessibility tree and the screen. Every tool call goes through the same safety gate as a click: a tool marked read-only can run, anything
  that writes, sends or deletes asks, and a tool's own description can never lower the gate.
- 🌠 **The connectors Windows ships.** Windows 11 has a preview of built-in MCP support, with an on-device registry and
  connectors for File Explorer and Settings. When it is generally available, Mickey should find and use them, so "open
  my downloads folder" or "turn on dark mode" needs no clicking at all. Status today: preview, not checked by us.

**Other agents use Mickey (MCP server), better**
- ✅ `mickey mcp` today: observe, find, act and do, over stdio, through the gate; risky steps are refused.
- 🌠 **Follow the 2026-07-28 MCP spec.** The stateless core, the Tasks extension (so a long `do` runs in the
  background and the client checks on it), and tool annotations (read-only, destructive) on every tool.
- 🌠 **Ask the person, not the model.** Today a risky step from another agent is simply refused. Instead, Mickey shows
  its own confirm card on your screen, with the control named, and only your click (never the calling model) says yes.
- 🌠 **More tools to share:** the everyday shortcuts, "show me where", dry run, recall a task it has learned, and the
  audit log as a read-only resource.
- 🌠 **Listed where people look.** Publish Mickey to the official MCP Registry (`io.github.shankaraa/mickey`) so any
  MCP client can find it, and to Windows' on-device registry once that is open.

**Smarter on screen**
- 🌠 **Zoom before it clicks.** When it is unsure where something is, crop the area and look again at full detail
  (a paper this year, GUI-Lens, reports that this coarse-to-fine cropping makes off-the-shelf vision models more precise).
- 🌠 **A small local "where is it" model** as one more step between OCR and a big vision model: 2B-class grounding
  models such as GUI-Actor run on a laptop and find controls from a description. We'll measure it before turning it on.
- 🌠 **Skills, not just recordings.** Turn the runs you approved into reusable skills with blanks ("export invoice ___
  as PDF"), revise a skill when a step fails, and write them as `SKILL.md` files, the open Agent Skills format that
  more than 70 agent tools read. Recent work (Agent Workflow Memory, Work2Skill, TutorialGUI) builds skill libraries
  this way, aiming for skills that carry over to new tasks.
- 🌠 **Honest scores.** Run a fixed subset of OSWorld-Verified and Windows tasks on every release and publish the result,
  good or bad, with the model used. Leaderboards report the best systems above the human baseline on OSWorld-Verified; we'll show
  where Mickey stands, not claim a place.

**Safer as it gets more capable**
- 🧪 Screen text is already treated as untrusted: text Mickey didn't get from you asks before it is typed.
- 🌠 **A second opinion that never reads the screen.** Before a risky action, a separate check sees only your request
  and the proposed action, not the page, so a message hidden on a web page can't argue its way past it (the idea
  behind Google's "user alignment critic").
- 🌠 **Attack tests in the bench:** multi-step and visual prompt-injection tasks, run on every release.

### Next: a mouse that doesn't miss (researched 21 Dec 2026)
The best agents get reliable mouse control mostly by needing the mouse less: act through accessibility first, point
second, and check every action cheaply before asking a model. Planning takes 76–96% of an agent's time and moving the
pointer 1–2%, so speed comes from fewer model calls, which is what memory, reflexes and instant commands already go
after. Most remaining misclicks are mechanical, and each has a known fix. In order of value for the effort:

- ✅ Already on Windows: per-monitor DPI awareness, multi-monitor coordinates, our own input tagged so the kill switch
  ignores it, and a clear refusal for windows running as administrator.
- 🌠 **Read the pointer back after every move** and stop if it didn't land within a pixel, so a scaling bug shows up on
  the first click, not the hundredth. One coordinate space for screenshots, accessibility boxes and the cursor.
- 🌠 **Press, don't point, when the app allows it:** UI Automation patterns on Windows (Invoke, Toggle, Expand, Select,
  Scroll, Value) and AT-SPI actions on Linux, before moving the pointer. Microsoft's UFO2 did best with this plus vision.
- 🌠 **Check each action in layers:** the element is still there and enabled before the click; accessibility events and
  a crop/window comparison after it; a model only when those disagree. A changed screen alone can be a dialog that
  stole the click.
- 🌠 **Double- and triple-clicks as one burst**, never two steps with a model call between them (Explorer reads a slow
  double-click as "rename").
- 🌠 **Batches that stop at the first failure:** run several planned actions on one screen read, the way Claude, Gemini
  and OpenAI now return them, checking each element first.
- 🌠 **Wait for the screen, not the clock:** continue when the app signals a change, instead of fixed sleeps.
- 🌠 **A recovery ladder:** a limited retry by another route, then Esc, then a guarded undo, then hand back and say what
  happened.
- 🌠 **Recipes that respect the system's own thresholds** (read at startup): drags that press, pause, cross the drag
  distance, step and release; hover with the system's hover time; scrolling aimed at the pane under the pointer and
  stopping when nothing moves; context menus read item by item. The overlay never takes focus while a menu is open.
- 🌠 **Zoom and look again** for small targets that only vision can see, and refuse the point if the two looks disagree.
- 🌠 **One MCP "computer" server** with the ~17 primitives the big tools converged on (click, down/up, drag along a path,
  scroll at a point, hover, hold key, zoom...), mapped from each model's own action format.
- 🌠 **Timing per stage** in every run, and a bench command, so each change above is measured, not guessed.
- 🌠 **Wayland:** the desktop's remote-desktop portal with libei (GNOME 46+, KDE Plasma 6, after one consent prompt).
- 🌠 **A ghost pointer:** act in the background where accessibility allows and draw where Mickey is working, so you
  keep your own pointer.


### Next: more tools
- 🌠 Plug-in tools: let anyone add a new thing Mickey can call (a script, an API, an MCP server), each one behind the safety gate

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
| 3 | **Android phone** | 🌠 Vision | An Android accessibility service that can see and tap, plus the same voice and safety gate |
| 4 | **Android tablet** | 🌠 Vision | Same app as the phone, laid out for the bigger screen |
| 5 | **Smart TV** (Android TV / Google TV first) | 🌠 Vision | A TV has no mouse, so Mickey *is* the remote: say it, and he navigates the menus for you |
| 6 | **iOS** (iPhone, iPad) | 🌠 Vision, only after the rest succeeds | Apple limits what one app may control, so this needs its own, honest design |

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
