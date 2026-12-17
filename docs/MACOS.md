# macOS (phase 3, experimental)

Mickey has a macOS adapter for issue #15: **screen capture, mouse, keyboard and windows first; the
Accessibility tree next; the event tap now.** Phase 3 adds instant physical-input stop, recording, the global
hotkey and the mouse lock. It is written with `ctypes` only, so there is nothing extra to install.

## What works in phase 3

- Screenshots of the screen or a region, used by OCR and the pixel detector.
- Mouse move, click, double-click, right-click, drag and scroll.
- Keyboard text and key combinations (for example `cmd+s`).
- Window list, foreground window, focus, and point-to-window.
- **Accessibility tree (Tier 1):** roles, names, values, positions, enabled/focused state, actions, and
  `AXPress`/`AXRaise` for controls where that is more faithful than a synthetic click.
- **A CGEventTap:** any physical key or click stops instantly, `mickey record` sees your own clicks and keys,
  `Ctrl+Shift+Space` opens the bar, and long drawings can lock the physical mouse.
- `mickey doctor` checks the macOS permissions and shows exactly what to fix.
- If a crash ever leaves the cursor disconnected from the mouse, run `mickey release` (it restores the normal
  mouse association); a logout/login is the fallback.

## What is not here yet

- **Retina 2x capture.** Phase 3 uses nominal 1x so points and pixels line up. If OCR looks weak on a
  Retina display, report it; a later phase can add 2x capture and coordinate scaling.
- **A signed `.app` bundle.** Run it from source for now.

## Install and permissions

```bash
git clone https://github.com/Shankaraa/mickey && cd mickey
pip install -e .                 # core
pip install -e ".[ocr]"          # recommended: apps with a thin AX tree still need OCR
python -m mickey doctor
python -m mickey doctor --setup-permissions   # asks macOS and opens Settings
```

If `rapidocr-onnxruntime` has no wheel for your Python, `brew install tesseract` gives Mickey a fallback OCR
engine. Without either, only the pixel detector and the AX tree run.

macOS attaches permissions to the app that **launches** Mickey (Terminal, iTerm2, VS Code, PyCharm, ...),
not to the Python binary. Grant them there, then **quit and reopen that app**.

| Permission | Used for | Where |
|---|---|---|
| Screen Recording | screenshots, window titles | Privacy & Security → Screen & System Audio Recording |
| Accessibility | AX tree, AX actions, mouse and keyboard control | Privacy & Security → Accessibility |
| Input Monitoring | instant stop, recording, global hotkey, mouse lock | Privacy & Security → Input Monitoring |

If a switch was already on but Mickey still says no, the host app may need a restart. A future `.app`
bundle will carry its own permission identity.

## Paths

- Config: `~/Library/Application Support/mickey/config.json`
- Data (memory, audit, learned models): `~/Library/Application Support/mickey/`
- Override with `MICKEY_CONFIG` / `MICKEY_HOME`, as on the other platforms.

## Manual smoke check

A CI runner cannot grant TCC permissions, so phase 3 has a short manual list:

1. `python -m mickey doctor` shows Screen Recording, Accessibility and Input Monitoring as ✓.
2. `python demo/macos_probe.py` prints the front window and saves a screenshot.
3. In TextEdit or Finder, move, click, drag and scroll.
4. Type text, then `cmd+s`.
5. `mickey guide "where is ..."` finds a control through the AX tree; `mickey do` can press controls through
   `AXPress` (the safety gate still decides).
6. Press `Ctrl+Shift+Space`: the bar opens. While a task is running, touch the mouse or press any key: it stops.
7. `mickey record test` sees your own clicks and keys; `mickey replay test` repeats them.
8. Start a long drawing program: the glass box says **Mouse locked**; a physical mouse/click is ignored, and any
   key unlocks and stops.
9. `mickey demo` still works (it uses the simulated desktop and needs no permissions).
10. Try a second display, including one left of the main display (negative coordinates).

## Reporting a problem

Run `python demo/macos_probe.py`, then open an issue titled `App report: macOS` with:

- macOS version and Apple Silicon/Intel
- the app you launched Mickey from (Terminal, iTerm2, VS Code, ...)
- the probe output and screenshot
- what you asked, what happened, and whether `mickey doctor` showed all permissions as ✓

See [issue #15](https://github.com/Shankaraa/mickey/issues/15) for the phase plan.
