# mickey — design (v0.1, the "do anything with the mouse" rebuild)

This document describes the rebuild (Phases A–H of the original plan). The original
prototype (`phase0/`, `phase1/`) stays in the repo as history. All new code lives in the `mickey/` package.

## 1. What we're building, in one paragraph

You press a hotkey, point at something, and say what you want: "fill this form from the email",
"export this report as PDF", "click the third invoice". mickey works out which on-screen controls
you mean. It does this even in a 2004-era app with no accessibility tree, using OCR, a pixel element
detector and numbered labels. It shows you what it's about to do, then does it with a visible ghost
cursor, checking each step. For repeated steps it uses a small local model that predicts what each
action will do, so it doesn't need to call a cloud model each time. You can stop it at any moment
by touching the mouse.

## 2. Experience principles (how a top-tier product team would approach it)

1. **One gesture to start, zero to stop.** `Ctrl+Shift+Space` opens the command bar at the cursor (plain `Ctrl+Space`
   collides with IME toggles). Moving the physical mouse stops everything immediately, and so does `Esc` wherever the
   keyboard can be observed. Pressing the hotkey while mickey is working also stops it.
2. **Point is context.** Whatever is under the cursor when you open the bar is "this". It gets a
   soft focus ring, so "translate this" or "click this" needs no explanation.
3. **Show before do.** Every action plan appears first as a short step strip and numbered ghost
   markers on screen. By default every plan waits for `Enter` (`safety.auto_run_safe_plans` opts into a
   countdown for safe plans). Risky steps (send, delete, submit, pay, overwrite) always ask, at the step itself.
4. **Motion means something.** The real cursor moves along eased curves and never teleports, and a ring pulses
   on each target before the click. `ui.reduce_motion` turns animation off. You can always follow what it's doing.
5. **Honest when unsure.** If two targets are close, it doesn't guess. It labels both ("1", "2")
   and asks you to pick with one keystroke.
6. **Calm, not chatty.** One-line captions, no essays. Details are in an expandable panel and in
   the audit log.
7. **Fast feels fast.** A visible response within 100 ms, element prefetch while you type, and the
   cursor starts moving as soon as the first target is known.
8. **A frame shows who is driving.** While mickey is in control, a thin coloured frame surrounds the window it's
   working in, and a status pill shows the state and the source of each decision ("from memory", "thinking").
9. **It learns your apps.** A task you've done once becomes faster the next time, because the
   world model and memory recognise the screen.

### States (one state machine, `mickey/app.py`)

```
Idle ─hotkey─▶ Listening ─submit─▶ Thinking ─plan─▶ Previewing ─go─▶ Acting ─done─▶ Done ─timeout─▶ Idle
                   ▲                   │                │               │  │
                   └─────── Asking ◀───┴── ambiguous ───┘               │  └─user moves mouse / Esc─▶ Stopped
                                                                         └─step failed twice─▶ Asking
```

## 3. Architecture

```
mickey/
  core/        types (Rect, Element, Observation, Action), config, llm client (stdlib HTTP), logging, timing
  platform/    Platform interface + windows.py, macos.py (CoreGraphics + AX, phase 2), linux.py (X11 + Wayland portals), fake.py (a scripted desktop)
  perception/  observer: Tier 0 cursor shape → Tier 1 accessibility → Tier 1.5 OCR → Tier 2 detector/vision;
               element merge with stable IDs; Set-of-Mark rendering; screen fingerprints and cache
  grounding/   lexical and role scorer; decides whether the LLM is needed
  agent/       action schema, safety gate, kill switch, verify, planner (LLM), observe→decide→act→verify loop, audit
  memory/      SQLite transition store, recorder, replay, kNN memory baseline policy
  world/       JEPA-style world model: frozen encoder → latent; predictor (latent, action) → next latent; planner
  ui/          Tk overlay (stdlib): command bar, status pill, window frame, target ring, choice badges, cards, toasts;
               terminal shell as the fallback
  mcp/         MCP server (stdio JSON-RPC), stdlib only
  bench/       grounding and next-action benchmarks on the fake desktop
  app.py       the resident app: hotkey, UI, worker thread, control socket (`mickey toggle/stop/status`)
  cli.py       python -m mickey {run, do, guide, record, replay, train, bench, demo, mcp, doctor, config, ...}
```

### Dependency policy
The core runs on **Python ≥3.10 plus numpy and Pillow**. Everything else is optional and loaded
lazily, and the system degrades if it's missing:

| Optional package | Enables | Without it |
|---|---|---|
| `tkinter` (stdlib) | Graphical overlay | Terminal shell |
| `uiautomation` | Windows Tier 1 | OCR and vision only (input uses ctypes `SendInput`, so it always works) |
| `gi` + AT-SPI (system Python) | Linux Tier 1 and Wayland actions | OCR and vision only. Run through `atspi_bridge.py` under `/usr/bin/python3` when the active Python lacks `gi` |
| libX11, libXtst, libXfixes (via ctypes) | X11 input, cursor shape and hotkey | uinput |
| `gdbus` (glib) | Wayland screenshot portal | No screenshots (accessibility only) |
| `rapidocr_onnxruntime` | OCR | `tesseract` binary if present, otherwise no Tier 1.5 |
| `onnxruntime` + an encoder model | Neural screen encoder | numpy handcrafted encoder |

The LLM client uses `urllib` and any OpenAI-compatible endpoint (DeepSeek, OpenAI, a local llama.cpp server, Ollama).

## 4. Perception and grounding

Every observation produces one merged element list. Each element has:
`id` (stable), `role` (button, edit, menuitem, checkbox, link, text, icon, ...), `name`, `value`, `rect`, `source`
(`a11y` | `ocr` | `detector` | `vision`), `enabled`, and `confidence`.

**IDs and locators** (changed after the adversarial review). The IDs `e1`, `e2`, … are per-observation and exist
only so the model can say "e7". Hashes broke as soon as a label changed or a list scrolled, so persistence uses a
**Locator** instead: role, normalized name, a literal name (digits kept), automation id, the names of neighbouring
elements, and the position relative to the window. `relocate(locator, observation)` scores every element and accepts
the best one only above a threshold and with a clear margin. A locator can also carry a `contains` constraint
(set by slot transfer) that the element's literal name must satisfy.

**Merge rules.** a11y elements win. An OCR text box inside an a11y element with an empty name *names* that element.
An OCR box next to a detector box (a label to the left or above) names the detector box. Leftover OCR boxes become `text`
elements, which are still clickable.

**Target choice** (`grounding/scorer.py`): fuzzy token match between the query and the element's name and value, plus a role
prior from the verb ("type" → edit, "check" → checkbox, "open/click" → button/menuitem), a pointing bonus
for elements near the cursor when the query says "this/that/here", and an enabled check. If the top score is above
0.75 and leads the second-best by 0.15 or more, it's resolved locally. Otherwise it goes to the LLM with a Set-of-Mark prompt (numbered
list, plus a numbered screenshot if vision is enabled). If the LLM is still unsure, the state becomes **Asking**.

## 5. Acting

**Actions**: `move`, `click(button, count)`, `drag(from, to)`, `scroll(dx, dy)`, `type(text)`, `key(combo)`, `wait(ms)`,
`focus_window`. Each one targets either an element ID or raw coordinates.

**Safety gate** (`agent/safety.py`): every action passes `gate.check(action, context)` → `allow | confirm | block`.
- `block`: typing text that looks like a secret into a non-password field; actions outside the target window; 
  and key combos on a deny list (`ctrl+alt+del`, `win+r` unless allowed).
- `confirm`: the target name or task matches destructive verbs (delete, remove, send, submit, pay, transfer,
  overwrite, format, close without saving, ...), a first action in an app with no history, or Guide-only apps.
- `allow`: everything else. Per-app policy overrides are stored in the config.

**Kill switch** (`agent/killswitch.py`): before each low-level input event, compare the real cursor position with the last
position mickey set. A difference of more than `safety.kill_on_mouse_move_px` (12 px) means the user touched the mouse, so it stops. Where a physical input monitor is available (Windows hooks, X11, readable evdev), any real mouse or Esc event stops it immediately.

**Verify** (`agent/verify.py`): every action has an expected effect: screen changed, focus changed, value changed,
or the window changed. If the effect isn't seen within a timeout, it retries once with a refreshed element, then
asks the user. It never chains blind actions.

**Audit** (`agent/audit.py`): JSONL with the action, target, gate decision, before and after fingerprints, and optional
thumbnails, stored in `~/.local/share/mickey/audit/` (or `%LOCALAPPDATA%\mickey\audit`).

### Long-horizon work: checked programs, not task-specific modes

A single agent can assemble a short **program** from generic operations when a task requires thousands of inputs.
`agent/program.py` validates JSON before execution, computes a dry-run estimate (operations, strokes, points, time),
then requires a second, explicit human confirmation. `-y` does not waive it. Ops include `capture`, `palette`,
`quantize`, `edges`, `fill`, `merge`, `for_each`, `click`, `type`, `key`, `drag`, `draw`, `compare`, `observe` and `say`.
Capture can read an uncovered image in another visible window. References are element ids from the current screen or
names re-grounded before use; drag endpoints are fractions within a target element, never free screen coordinates.
`perception/strokes.py` implements CPU-only generic image→paths calculations with numpy/scipy; it doesn't know any app.
The model must plan tool use, intent and style; the interpreter only executes and cannot infer a face or a 3D asset.

Guardrails: limited JSON size, bounded loop depth/count, 20k operations, 600k estimated pointer points and a 120-minute
wall clock cap. The existing `Gate` checks **every input**, including every stroke; blocked operations abort,
confirmations pause, and `KillSwitch.guard()` runs between mouse points. The dry run sends no input. Scripts are not
stored as replayable memory actions, since the source image, available tools and canvas may change. The agent counts
one completed program as one high-level step but does not claim a successful artwork simply because drawing occurred.

A deterministic test (`mickey program-demo`) has two fake windows and a synthetic silhouette. A scripted planner
proposes capture→edges→draw→compare; the fake canvas records real path events. The test reports stroke count and a
rough likeness metric, not actual Windows Paint compatibility or artistic quality. This is the core architecture
for future long jobs, not a special Paint or Blender mode.

## 6. Memory, replay, and the JEPA world model

**Transition store** (SQLite): `(app, state_latent, state_fingerprint, elements_json, action_json, target_element_json,
next_latent, next_fingerprint, task_text, success, ts)`. Two things write to it: the agent loop records every step it verifies,
and record mode captures human demonstrations from the input hooks.

**Memory baseline** (`memory/baseline.py`): given the current state features and the task, find the k nearest stored states
in the same app with a similar task, and propose the action they took, re-found on the current screen with `relocate`.
This works well and must be beaten.
- *Task similarity* is intent-aware. Tasks are mapped to intent groups (open, export, delete, send, pay, create, …). A
  different intent gives similarity 0, so "delete invoice 7" never borrows the steps of "export invoice 7".
- *Slot transfer* (`memory/slots.py`): the demo task and the current task are aligned with difflib, and the content words
  that differ (numbers, ids like `INV-1001`, capitalised names) become slots. Typed text, the step's reason and the
  locator's literal name are rewritten, so a demonstration on INV-1001 replays correctly on INV-1003.
- *Done detection*: the final screen of every successful episode is stored as a "done" example, so a learned run
  stops by itself ("Done. Same as last time.").

**World model** (`world/`), following JEPA:
- *Encoder* `f(s)`: frozen features (a small thumbnail, a bag of hashed element roles and names, layout statistics),
  PCA-whitened to a 48-d latent `z`. After review, the encoder stays **fixed**: with a frozen, whitened target there's
  nothing to collapse, so the EMA target encoder and VICReg terms were dropped. They added instability without benefit
  at this data size.
- *Action encoder* `a`: the action type as one-hot, the target element's features (role, normalized position, name hash), and text length.
- *Predictor* `g(z, a)` → `z + Δ`, a residual MLP trained to minimise `‖ẑ' − f(s')‖²`. It's pure numpy with Adam, so it
  trains on a CPU in seconds.
- *Goal*: the latent of the next step of the nearest matching demonstration (not the final state, which is too far away
  to rank single actions).
- *Planner*: for each candidate action (top-N scorer elements × applicable action types), predict `ẑ'` and
  take the one with the smallest `d(ẑ', z_goal)`. Act locally only if the margin is clear and the latent is
  in-distribution (distance to the nearest training state is below a threshold). Otherwise, fall back to memory, then the LLM.
- *Trust*: per app, the world model acts only after it beats the memory baseline on leave-one-episode-out evaluation
  (`mickey bench`, stored in `world/trust.json`). Until then it runs in shadow mode: it's logged, never acted on.
- *Slot-changed steps*: when slot transfer rewrote the demo's action, the world model can't have seen it. It proposes it
  only if it's in the model's top 3 candidates, with a capped confidence.
- *Online*: only runs confirmed with 👍 (and recordings) become training data. A 👍 triggers a background retrain once
  the app has `world.min_transitions` transitions.

**Quick typed decisions** (`decide/`, after Jev-style "System One" models and their open alternatives):
- *Contract* (`options.py`): one typed question per step, "which option next?". The options are one per distinct
  clickable element (identical rows collapse into one option that carries a count), plus `done` and `other`. A backend
  returns a probability for every option. Only a click on a unique element is actionable.
- *Backends*: `head.py` is a sparse linear pointer scorer (hashed task×element, title×element, slot-number match, role,
  position relative to the element bounding box), trained with softmax cross-entropy and AdaGrad, per app, about 0.2 ms.
  `logits.py` labels the options B, C, D… ("A" and "I" are English words), asks an OpenAI-compatible server for one token
  with `top_logprobs`, and reads the label probabilities. Mass outside the labels is kept as uncertainty. Text is redacted
  before truncation. Three failures in a row disable it for five minutes.
- *Calibration and trust* (`calibrate.py`): a Platt map (damped Newton with a line search), ECE and Brier.
  - The head is calibrated on held-out predictions, holding out every episode of the same task together. It's trusted at
    precision ≥ 0.95 above the threshold, with coverage ≥ 0.25 over *all* steps and ≥ 20 outcomes.
  - The logits backend (nothing to train) earns trust from live outcomes. Those count only from 👍 episodes, plus
    rejections, and never from steps decided by replay, memory or the world model, since agreeing with the head's own
    training demonstrations proves nothing.
  - Live evidence can revoke held-out trust (two confident mistakes, or precision < 0.95 over 10+), but never grant it.
  - A step the layer chose that the user declined or stopped, or the gate blocked, is logged as a mistake.
- *Integration* (`layer.py`, `agent/loop.py`): after memory and before the LLM. When an earlier source decides, the layer
  is still asked (inline for the head, in a background thread for network backends) so it gets scored. A trusted network
  backend is called on the critical path only if nothing earlier answered. The head also abstains when the task's intent
  never appeared in its training tasks (`task_sim` < 0.2). A 👍 retrains and recalibrates the head in under a second.

**Decision cascade per step:** replay (exact screen match) → world model (trusted apps, confident, in-distribution) →
memory baseline → quick typed decision (trusted backends, calibrated ≥ threshold) → local lexical scorer (single-step tasks) → LLM (the fast model for easy screens: ≤60 elements, no recent
failure, no vision needed; the main model otherwise and on retry) → ask the user. A loop guard asks the user when the same
action repeats three times. The source of each step is logged and shown on the status pill.

## 7. Platform adapters

The interface is `mickey/platform/base.py` (`Platform`). Implementations:
- **Windows**: UI Automation (`uiautomation`), `SendInput` (move, buttons, wheel, unicode keyboard), `RegisterHotKey`,
  PIL `ImageGrab`, and cursor shape through `GetCursorInfo`. It's DPI-aware.
- **macOS (phase 3)**: CoreGraphics via ctypes for captures (`CGWindowListCreateImage`) and input (`CGEvent`),
  `CGWindowListCopyWindowInfo` for windows, Carbon `SetFrontProcessWithOptions` for focus, ApplicationServices
  `AXUIElement` for the Accessibility tree/actions, and a CGEventTap for the kill switch, recording, hotkey and mouse
  lock. No new dependency. Retina capture and a signed app bundle are later. See `docs/MACOS.md`.
- **Linux X11**: AT-SPI (in-process if `gi` imports, otherwise through the `atspi_bridge.py` JSON-lines subprocess under the
  system Python), XTest via ctypes for input, XFixes cursor name for Tier 0, `XGrabKey` hotkey, and PIL screenshots.
- **Linux Wayland**: AT-SPI for reading **and acting** (the action interface clicks, the editable-text interface types), so
  most tasks need no input permission at all. Screenshots go through the `org.freedesktop.portal.Screenshot` portal (via
  `gdbus`). Real input through `uinput` is opt-in (`MICKEY_UINPUT=1`, needs `/dev/uinput` access); the evdev monitor is
  used for the kill switch where `/dev/input` is readable. The hotkey is a GNOME custom keybinding that runs
  `mickey toggle`, which reaches the running app over a unix socket (`mickey doctor --setup-hotkey`). Tier 0 is unavailable.
- **MCP** (`mcp/server.py`): `observe`, `find`, `act` and (opt-in) `do` over stdio JSON-RPC, through the same safety gate.
  Steps that need confirmation are refused unless `MICKEY_MCP_ALLOW_CONFIRM=1`, because the MCP client isn't the user.
- **Fake**: a scripted desktop with windows, elements and state transitions, used by tests, benchmarks and the demo.

## 8. Known limits (honest)
- The Wayland security model limits global input capture. Record mode on Wayland can only see mickey's own actions plus
  AT-SPI events, not raw human clicks, unless evdev access is granted.
- The JEPA predictor runs on handcrafted features unless an ONNX encoder is supplied. Its value has to show up on the
  benchmark against the memory baseline (`python -m mickey bench nextaction`).
- Chromium and Electron build their accessibility tree lazily on Linux (Edge returned 0 elements); OCR covers them.
- macOS phase 3 has capture, AX, the event tap, recording, hotkey and mouse lock, but no Retina 2x capture or signed app
  bundle yet. It needs Screen Recording + Accessibility + Input Monitoring permissions for the launch app. It has been
  checked on one Mac for capture, windows, cursor, event posting, AX reading/pressing, hotkey and input monitoring;
  physical mouse-lock behavior still needs a real-hardware report. See `docs/MACOS.md`.
- Windows and Linux end-to-end behavior is as previously measured.
