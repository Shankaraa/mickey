# macOS (phase 2, experimental)

Mickey has a macOS adapter for issue #15. Phase 2 covers **screen capture, mouse, keyboard, windows and the
Accessibility tree**. It is written with `ctypes` only, so there is nothing extra to install. The event tap for the
kill switch, recording, hotkey and mouse lock (phase 3) follows in a separate PR.

## What works in phase 2

- Screenshots of the screen or a region, used by OCR and the pixel detector.
- Mouse move, click, double-click, right-click, drag and scroll.
- Keyboard text and key combinations (for example `cmd+s`).
- Window list, foreground window, focus, and point-to-window.
- **Accessibility tree (Tier 1):** roles, names, values, positions, enabled/focused state, actions, and
  `AXPress`/`AXRaise` for controls where that is more faithful than a synthetic click.
- The macOS overlay uses managed Tk windows with native borderless styling, so the command bar can become the key
  window and fullscreen terminals keep focus.
- `mickey doctor` checks the macOS permissions and shows exactly what to fix.
- `demo/macos_probe.py` prints the front window and saves a screenshot.

## What is not here yet

- **Event tap, recording, global hotkey and mouse lock** (phase 3).
- **Retina 2x capture.** Phase 1 uses nominal 1x so points and pixels line up.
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
engine. Without either, only the pixel detector runs.

macOS attaches permissions to the app that **launches** Mickey (Terminal, iTerm2, VS Code, PyCharm, ...), not to
the Python binary. Grant them there, then **quit and reopen that app**.

| Permission | Used for | Where |
|---|---|---|
| Screen Recording | screenshots, window titles | Privacy & Security → Screen & System Audio Recording |
| Accessibility | mouse and keyboard control, AX tree and AX actions | Privacy & Security → Accessibility |

If a switch was already on but Mickey still says no, the host app may need a restart. A future `.app` bundle will
carry its own permission identity.

## Paths

- Config: `~/Library/Application Support/mickey/config.json`
- Data (memory, audit, learned models): `~/Library/Application Support/mickey/`
- Override with `MICKEY_CONFIG` / `MICKEY_HOME`, as on the other platforms.

## Manual smoke check

1. `python -m mickey doctor` shows Screen Recording and Accessibility as ✓.
2. `python demo/macos_probe.py` prints the front window and saves a screenshot.
3. In TextEdit or Finder, move, click, drag and scroll.
4. Type text, then `cmd+s`.
5. `mickey guide "where is ..."` finds a control through the AX tree; `mickey do` can press controls through
   `AXPress` (the safety gate still decides).
6. Start `mickey`: the ready toast appears over the terminal; run `mickey toggle` to open the command bar, type,
   and Esc to close it. Keyboard focus returns to the terminal.
7. `mickey demo` still works (it uses the simulated desktop and needs no permissions).
8. Try a second display, including one left of the main display (negative coordinates).

## Reporting a problem

Run `python demo/macos_probe.py`, then open an issue titled `App report: macOS` with:

- macOS version and Apple Silicon/Intel
- the app you launched Mickey from (Terminal, iTerm2, VS Code, ...)
- the probe output and screenshot
- what you asked, what happened, and whether `mickey doctor` showed the permissions as ✓

See [issue #15](https://github.com/Shankaraa/mickey/issues/15) for the phase plan.
