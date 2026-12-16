# Starter tasks

Pick one, comment on the matching GitHub issue ("I'll take this"), and open a pull request when you're ready. Not sure?
Ask. Nobody will mind. Tests run with no display and no API key: `python -m unittest discover -s tests`.

Difficulty: 🟢 first-timer · 🟡 some Python · 🔴 needs digging

Each task below is written so it can be pasted straight into a GitHub issue (label: `good first issue`, plus the area).

---

### 1. 🟢 Try Mickey on an app you use and write an "App report"
**Area:** feedback. Run `python -m mickey doctor`, then try one simple task in an app you know. Open an issue with the
*App report* template: app, OS, what worked, what didn't. This is the most useful thing a beginner can do.

### 2. 🟢 Add setup notes for your operating system
**Area:** docs. Follow the README on Windows 10/11, Ubuntu, Fedora, or another distro, and note anything that tripped
you up. Add a short section to `README.md` or `CONTRIBUTING.md`.

### 3. 🟢 Make `mickey doctor` messages friendlier
**Area:** `mickey/cli.py` (`cmd_doctor`). For each warning, add one plain sentence saying exactly what to do next.

### 4. 🟢 Add a test for a file you read
**Area:** tests. Open any module in `mickey/`, find one function with no test, and write a small test in `tests/`.

### 5. 🟡 Test `mickey listen` with real voices and other machines
**Area:** voice. Install `pip install -e ".[voice]"` and run `python -m mickey listen`. So far it has been checked on one
Windows laptop with a computer-generated voice (it heard "export invoice 1003 as a PDF" correctly). We still need real
people, accents, noisy rooms, Linux and macOS. Report what you tried (OS, microphone, what you said, what it heard). If
the small model mishears a word, try `MICKEY_STT_MODEL=base.en` and tell us if it helped, or add the word to
`VOCAB_HINT` in `mickey/voice.py`.

### 6. 🟡 Hold-to-talk instead of a fixed 5 seconds
**Area:** voice. Record while a key is held (or until silence), instead of a fixed duration. Keep `record_seconds`
as the fallback.

### 7. 🟡 Voice feedback: make Mickey speak the plan
**Area:** voice. After planning, read the plan aloud with the system's text-to-speech (`pyttsx3` or the OS tools), behind
a setting that defaults to off.

### 8. 🟡 Test the Linux mouse lock on real hardware
**Area:** platform. The X11 mouse lock (`mickey/platform/xinput_lock.py`) switches off your physical mouse and touchpad
with `xinput` while Mickey draws, and any key unlocks it. It has only been tested against a fake `xinput`. Try it on a
real X11 desktop (`python -m mickey` then a drawing task, or `MICKEY_PLATFORM` unset), report which devices it
switched off, whether your mouse came back, and whether touchpads, USB mice and Bluetooth mice all behave. Wayland can
be a separate follow-up.

### 9. 🟡 Click the lock box to unlock
**Area:** `mickey/ui/overlay.py`. The glass lock box is click-through today. Make it unlock when clicked, without
breaking the "locked" guarantee for everything else.

### 10. 🟡 A setting for where the lock box appears
**Area:** `mickey/core/config.py`, `mickey/ui/overlay.py`. Corner or centre, chosen in the config.

### 11. 🟡 Add a Python 3.13 job
**Area:** `.github/workflows/ci.yml`. Add a 3.13 job to the test matrix; fix anything that fails.

### 12. 🟡 Chess, step one: read the board
**Area:** games. In `chess.com` or `lichess.org` on screen, turn a screenshot into a board position (FEN). A plain
vision approach is fine. Add a test using a saved screenshot.

### 13. 🔴 Watercolor brush
**Area:** `mickey/perception/strokes.py`. Make filled areas look like soft washes instead of thin hatching: wider
brush, overlapping strokes, lighter first pass. Compare before and after on the same poster.

### 14. 🔴 New platform: macOS
**Area:** `mickey/platform/`. See [issue #15](https://github.com/Shankaraa/mickey/issues/15) and
[`docs/MACOS.md`](../docs/MACOS.md). Phase 3 (screen capture, mouse, keyboard, windows, Accessibility tree, event tap,
recording, hotkey and mouse lock) is in; Retina capture and a signed app bundle are next.

### 15. 🔴 Plug-in tools (an MCP client)
**Area:** `mickey/agent/`. Let the planner call extra tools (a script, an HTTP API, an MCP server) as a new action type. Every call must go through the safety gate and ask first unless the tool is marked safe. Open an issue first to agree the design.

### 16. 🟡 Test a local model and report it
**Area:** models. Run `mickey use vllm` (or ollama / llamacpp / lmstudio) with a model you have, try `python -m mickey do` on a simple app, and report which models handle native function calling and which fall back to JSON. Add them to `docs/LOCAL_MODELS.md`.

### 17. 🔴 Teach-by-showing, smoother
**Area:** `mickey/memory/replay.py`. Make `mickey record` easier: clearer on-screen cues, and a friendlier summary of
what it learned.

---

Got a better idea? Open an issue and tell us. Big ideas are welcome. See [ROADMAP.md](../ROADMAP.md).

### Designers: draw a new Mickey
**Area:** icons, no code. Draw a new mood, a seasonal Mickey, a light-theme version or an app icon in the Mickey style.
Read [`docs/ICONS.md`](ICONS.md), then open an *Icon contribution* issue or a pull request with your PNG. 🟢
