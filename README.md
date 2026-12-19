<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/hero-light.png">
    <img src="assets/brand/hero-light.png" alt="Meet Mickey. Say it. Mickey does it. The open-source voice and screen agent for any app. Any model. You stay in charge." width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/Shankaraa/mickey/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/Shankaraa/mickey/ci.yml?branch=main&style=flat-square&labelColor=151316&color=2b2623&label=CI"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache--2.0-2b2623?style=flat-square&labelColor=151316"></a>
  <img alt="Platforms" src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-2b2623?style=flat-square&labelColor=151316">
</p>

<p align="center">
  <a href="#get-started"><b>Get started</b></a> &nbsp;·&nbsp;
  <a href="#what-works-today"><b>What works today</b></a> &nbsp;·&nbsp;
  <a href="#safety-and-what-leaves-your-computer"><b>Safety</b></a> &nbsp;·&nbsp;
  <a href="#questions"><b>Questions</b></a> &nbsp;·&nbsp;
  <a href="ROADMAP.md"><b>Roadmap</b></a> &nbsp;·&nbsp;
  <a href="#contribute"><b>Contribute</b></a>
</p>

<h3 align="center">A free AI helper that uses your computer for you.</h3>

<p align="center">
  Hold a key and say "export invoice INV-1003 as PDF". Mickey finds the right buttons, shows you its plan, and clicks<br>
  through it, even in old business apps that no AI model has ever seen. The second time you do a task, it remembers how.
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/cards-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/cards-light.png">
    <img src="assets/brand/cards-light.png" alt="Any app: it looks, points, clicks and types like a person, so an app does not need an API. Any model: hosted, or running on your own computer; you choose, and your key stays yours. You stay in charge: it asks before it deletes, sends or pays; move the mouse or press Esc and everything stops." width="100%">
  </picture>
</p>

> **Where things stand, honestly.** Mickey is an early alpha. It has run on real desktops (Windows 11: Notepad, Paint, Chrome;
> Linux X11: xcalc, LibreOffice Calc) and on a simulated desktop for its tests. It will meet apps it can't handle yet, and
> there is no packaged release yet: you install from source for now. A macOS port from a contributor is in review.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Meet the pointer

<table>
  <tr>
    <td align="center" valign="middle" width="38%">
      <img src="assets/brand/wake.png" alt="The Mickey pick, black glass, waking up: light blooms from the middle of the lens, then a thin edge light runs from the tip round the pick." width="210">
    </td>
    <td>
      <b>Off, it is black glass with a white M.</b> Awake, the lens lights up in one smooth move: light blooms from the middle,
      then a thin edge light runs from the tip round the pick. It never flickers.
      <br><br>
      <b>The glow is the signal.</b> While Mickey is live, the lens and a thin edge glow share one colour, and the colour says what it
      is doing: white for working, listening and thinking, orange for asking you, green for done, red for went wrong, blue for fast mode.
      You can tell without reading anything, and without looking away from your work.
    </td>
  </tr>
</table>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/faces-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/faces-light.png">
    <img src="assets/brand/faces-light.png" alt="The Mickey pick as black glass in ten states: off (a white M on a dark lens), awake (a dark M on a white lens), listening (four bars that follow your voice), thinking (a turning ring), asking you (an orange exclamation mark), done (a green tick), went wrong (a red cross), stopped (a square), mouse locked (an orange padlock) and fast mode (a white bolt on a blue lens)." width="900">
  </picture>
  <br>
  <sub>Drawn from code (<code>python assets/build/make_readme_art.py</code>). This is the new pointer design; the app is still moving over to it, so the screenshots below, taken from the current build, still show the earlier pick.</sub>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Get started

You need Python 3.10 or newer. The demo needs no key and touches nothing on your real screen.

```bash
git clone https://github.com/Shankaraa/mickey && cd mickey
pip install -e .
python -m mickey demo         # a one-minute tour on a simulated desktop: no key, no real app
python -m mickey setup        # pick a model, once
```

<p align="center">
  <img src="assets/demo.gif" alt="The real mickey demo: it learns an export once, repeats a different one from memory with zero model calls, and stops at a delete to ask first." width="760">
  <br>
  <sub>The real output of <code>python -m mickey demo</code>, drawn with nicer type (<code>python assets/build/make_demo.py</code>).</sub>
</p>

Windows and Linux installers, checked with a SHA-256 file and a build attestation, arrive with the first release. Watch the
[releases page](https://github.com/Shankaraa/mickey/releases). More install detail is in the [reference](#reference) at the end.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## The real interface

Screenshots of the real app on Windows 11, captured from the screen by `python assets/build/make_gallery.py`. The only thing added
is the soft backdrop. From the top left: the command bar at your pointer, the listening pointer, the plan before anything runs, a
confirmation before a risky click, the result, and the lock box.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/ui-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/ui-light.png">
    <img src="assets/brand/ui-light.png" alt="Six real screenshots of Mickey on Windows: the command bar, the listening pointer, the plan, an ask-first card for a Delete button, the result with thumbs up and down, and the mouse-locked box." width="100%">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## What works today

| Feature | Today |
|---|---|
| **Sees almost any app** | Accessibility tree, OCR and a pixel detector, with a vision model only if you allow it |
| **Learns once, repeats free** | A run you approve becomes a memory. Next time: "from memory", zero model calls |
| **Stays safe** | One gate allows, asks or blocks every action. Delete, send, pay and submit always ask |
| **Stays stoppable** | Kill switch on any key. Long drawings lock your mouse, and any key unlocks and stops |
| **Runs long jobs** | Checked programs trace outlines and fill colour in Paint without one model call per stroke |
| **Uses native tool calls** | Function calling with an automatic JSON fallback; no step cap unless you set one |
| **Shows you how** | `mickey guide "where is Export"` points at the control and says why, and never clicks |
| **Tries things safely first** | `mickey dry-run "..."` plans on your real screen and shows where it would click. It clicks nothing |
| **Shows where it is going** | The pick flies to each target a moment before the click. Off with `MICKEY_COMPANION=0`. Seen on real Windows; not yet on Linux |
| **Talks back** *(opt-in)* | `mickey config ui.narrate_voice=true`: a short spoken line when it is done, needs your OK, or stops |
| **Speaks to you** *(experimental)* | Hold `Ctrl+Shift+M` and talk: a level meter shows it hears you, it is transcribed on your machine, and the words wait in the bar for your Enter. Not yet tried with a real microphone ([hardware tests](docs/HARDWARE_TESTS.md)) |
| **Your language** *(experimental)* | Hindi, Tamil and 12 more: `mickey languages`. Accuracy with real speakers is not measured yet ([details](docs/LANGUAGES.md)) |
| **Gets faster with practice** *(experimental)* | Muscle memory: controls it clicks again and again become reflexes. Opt-in with `MICKEY_REFLEX=1` |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Five steps and a gate

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/how-it-works-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/how-it-works-light.png">
    <img src="assets/brand/how-it-works-light.png" alt="How Mickey works in five steps: hear you, see the screen, decide, the safety gate, then click and type. You stay in charge: move the mouse or press Esc and everything stops." width="900">
  </picture>
  <br>
  <sub>An illustration of the five steps, drawn from code. It is not a screen recording.</sub>
</p>

Inside step 3, deciding, Mickey tries the cheapest answer it trusts first, so most steps cost nothing:

1. **Replay** a recorded demonstration: free and instant.
2. **Memory** of a similar run you approved, with the details swapped in.
3. **World model**, only in apps where it has been shown to beat memory.
4. **Quick decision** from a small local model, only in apps where it has proven itself.
5. **Scorer** that matches the task text to a control locally, for tasks like "click Save".
6. **A model**: a fast one for easy screens, the main one otherwise. The only step that costs a model call.
7. **You**, as a last resort.

Every action from every step passes the safety gate first. The technical details are in the
[deep dive](#deep-dive-how-it-works).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Safety, and what leaves your computer

Mickey controls a real mouse and keyboard, so safety comes first. Every action from every source passes one gate that allows,
asks or blocks. Delete, send, pay, submit and overwrite always ask, with the exact control named. Moving the mouse or pressing Esc
stops a normal task, and any key stops a locked drawing.

| What | With a model on your computer | With a hosted model |
|---|---|---|
| Your voice | Turned into text on your computer | Turned into text on your computer |
| Your request and the names of controls | Stay on your computer | Sent to the provider you chose, with secrets redacted |
| Screenshots | Off by default | Off by default; sent only if you turn the vision tier on |
| What it learns about your apps | Kept in its folder; `mickey forget <app>` deletes it | Kept in its folder; `mickey forget <app>` deletes it |
| Update checks | Off unless you switch them on: one request to GitHub, nothing about you | Same |

Details, and how to report a problem privately, are in [SECURITY.md](SECURITY.md).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Models

Mickey works with any OpenAI-compatible server, hosted or local. Switch with one command:

| Run | Command | Notes |
|---|---|---|
| **vLLM** (your GPU) | `mickey use vllm --model Qwen/Qwen3-8B-Instruct` | Start the server first: `vllm serve Qwen/Qwen3-8B-Instruct --enable-auto-tool-choice --tool-call-parser hermes` |
| **Ollama** | `mickey use ollama --model qwen3:8b` | `ollama pull qwen3:8b` |
| **llama.cpp** (CPU) | `mickey use llamacpp` | `llama-server -m model.gguf --jinja` |
| **LM Studio** | `mickey use lmstudio` | Start its local server from the Developer tab |
| **DeepSeek** | `mickey use deepseek` | Set `DEEPSEEK_API_KEY` |
| **OpenAI / OpenRouter** | `mickey use openai` / `mickey use openrouter` | Set `OPENAI_API_KEY` / `OPENROUTER_API_KEY` |

`mickey use` with no name lists them, and `mickey models` shows what your server offers. When the model supports native
function calling, Mickey uses it and quietly falls back to plain JSON replies when it doesn't (`llm.tool_calling`).
**None of these has been tested by a report yet**: they are supported because they speak the same protocol. A model counts as
tested after someone sends a report of a real run, with its name and what happened ([docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md)).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## How Mickey is different, and where it isn't

Computer-using agents are a busy field, and Mickey is not the first: older open-source ones exist, such as Open Interpreter and UI-TARS-desktop. What it aims to be is a friendly, local-first, voice-first
one that you can read and help build.

| Area | Mickey today |
|---|---|
| Platforms | Windows and Linux first. **macOS: in review.** A contributor's Mac port is open as pull requests, and there is no Mac download until it is merged and run on a real Mac |
| Models | Any OpenAI-compatible server, including one on your own computer |
| Safety | One gate for every action, an always-on stop, and a lock box. Risky steps ask first |
| Learning | Remembers an approved run and replays it with no model call |
| Licence | Apache-2.0, plain readable Python |
| **Not there yet** | No packaged release, only a handful of real apps tried, voice not tried with a real microphone, and a few experimental features |

**Dates, from GitHub and the press.** Mickey's repository was created on 5 Dec 2026 and is open source (Apache-2.0). OpenAI Skydive launched on 14 Dec 2026, per press coverage. Freefall's repository was created on 15 Dec 2026. We have not run either of them, and there are no benchmarks yet.

If an app has an API, use that: it's better. Mickey is for the apps that don't. Read the longer story in
[docs/STORY.md](docs/STORY.md).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Questions

<details><summary><b>Do I need an API key?</b></summary>

Not to try it: `mickey demo` runs with none. To use it on your real apps you need a model, either a hosted one with your own
key or one running on your computer, which needs no key at all.
</details>

<details><summary><b>Will it take over my mouse?</b></summary>

It moves a pointer you can see and acts only on the app in front of it. Move the mouse or press Esc and it stops. For long
drawings it locks your physical mouse behind a visible box, and any key unlocks it and stops the run.
</details>

<details><summary><b>Does it see my screen?</b></summary>

It reads the app's controls and their names. Screenshots are off unless you turn them on. With a hosted model the request and
those names go to that provider; with a local model nothing leaves your computer.
</details>

<details><summary><b>Does it run on a Mac?</b></summary>

Not yet. The code is in review but nobody has run it on a real Mac, so there is no Mac download. Windows and Linux come first.
</details>

<details><summary><b>Why a guitar pick?</b></summary>

It is a pointer. Its tip is where Mickey acts, so the shape makes that obvious, and the lens on it is Mickey's face. The
colours, the faces and how to rebuild every image are in [docs/BRAND.md](docs/BRAND.md).
</details>

<details><summary><b>Is it finished?</b></summary>

No. It is an early alpha. It has run on real Windows and Linux desktops and on a simulated one for its tests, and the
[honest limits](#honest-limits) say what does not work yet.
</details>

<details><summary><b>Where is this going?</b></summary>

Windows first, then Linux, and, only if that goes well, Android, Smart TVs and iOS. Only Windows and Linux exist now. The
[roadmap](ROADMAP.md) marks every idea as works today, experimental or vision, so you always know which is which.
</details>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Honest limits

- It has run on a handful of real apps, not hundreds. The simulated numbers say the logic works, not that every real
  app cooperates. **App reports from real use are the best contribution you can make.**
- Chromium and Electron apps expose accessibility lazily on Linux; Mickey falls back to OCR there.
- On Wayland, screenshots need the portal permission prompt once, and real input needs uinput.
- Apps running as administrator can't be controlled unless Mickey also runs as administrator (Windows).
- The mouse lock works on Windows. On Linux it is experimental and X11-only (it uses `xinput`, and has only been tested
  against a simulated `xinput`). If it ever leaves your mouse off, run `mickey release`, or `xinput enable <id>`.
- Painting is rough: it traces outlines and hatches colour washes. It does not yet produce a recognisable watercolor.
- The world model needs roughly 40+ transitions per app before it can be trusted.
- The `logits` backend is tested against a simulated server only. Real latency and accuracy depend on your model.
- Quick decisions only choose clicks. Typing, keys, drags and "done" stay with memory, the world model and the LLM.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Contribute

> **A note from the maker.** Mickey comes from India, from an independent researcher who has built it alone so far, and
> it's now an offering to the open-source world. I'd love company. Students, self-taught builders, designers, testers,
> tinkerers, from anywhere in the world: you're welcome here, with any amount of experience. Say hello in
> [Discussions](https://github.com/Shankaraa/mickey/discussions), pick a
> [starter issue](https://github.com/Shankaraa/mickey/issues?q=is%3Aopen+label%3A%22good+first+issue%22), or just tell me
> what you'd like to build.

You do not need to be an AI expert: most of Mickey is ordinary, readable Python. It runs on a laptop with no GPU, the tests run
in about a minute on a simulated desktop with no display or key, and you can watch your change move a real mouse.

**The most useful thing a beginner can do:** try Mickey on an app you use and tell us what happened (open an issue titled
"App report: *name*" with the app, your OS, what worked and what didn't).

<details>
<summary><b>More ways to help, and your first pull request step by step</b></summary>

**Ways to help (pick what you like)**

| Level | Idea |
|---|---|
| Easiest | **Try Mickey on an app you use** and tell us what happened (open an issue titled "App report: *name*": app, OS, what worked, what didn't). This is the most useful thing a beginner can do. |
| Easiest | Fix a typo, make a confusing sentence clearer, or add setup notes for your OS (Windows, Ubuntu, Fedora, macOS-via-Linux-VM…). |
| Easy | Add a **test**: pick any file in `mickey/`, read it, write a small test in `tests/`. |
| Easy | Improve a message in `mickey doctor` so the next person knows exactly what to fix. |
| Medium | **Test the Linux mouse lock.** On X11 it switches off your physical mouse and touchpad with `xinput` while Mickey draws, but it has only been tested against a fake `xinput`, not on real hardware. Wayland has no way to do this. |
| Medium | **Try muscle memory on an app you use** (`MICKEY_REFLEX=1`, then `python -m mickey reflex`) and tell us what became a reflex, what fired, and whether it ever clicked wrong. Measuring and benchmarking it on more apps is a great first research-style contribution. See [docs/MUSCLE_MEMORY.md](docs/MUSCLE_MEMORY.md). |
| Medium | Make the lock box clickable, or add a setting for where it appears. |
| Medium | Make it easier to **teach a new app** (`mickey record`): better prompts, clearer feedback. |
| Harder | **Watercolor painting.** Fill areas with a wide, soft brush instead of thin lines. |
| Harder | A new platform adapter (for example macOS). Open an issue first to plan it with us. |

**Your first pull request, step by step**
1. Fork the repo and clone your fork.
2. `pip install -e ".[all]"` (or `./setup.sh` on Linux/macOS).
3. Run the tests: `MICKEY_PLATFORM=fake python -m unittest discover -s tests -t .`
   (PowerShell: `$env:MICKEY_PLATFORM = "fake"` first). They should all pass before you start.
4. Make a small change. Add or update a test for it.
5. Run the tests again, then open a pull request. The template asks three plain questions.

**What to expect.** Mickey is maintained by a small team, so a reply can take a few days. No question is too basic:
ask in an issue or in your pull request, and we'll help you finish it. For anything big (a new adapter, the safety
gate, a new model provider) please open an issue first so we can agree on the plan before you spend your time.

</details>

See [CONTRIBUTING.md](CONTRIBUTING.md) for the longer guide. Mickey can control a real mouse and keyboard, so please read its
safety notes before touching the safety gate or input code. To report a vulnerability privately, see [SECURITY.md](SECURITY.md).

## Reference

<details>
<summary><b>Install in detail</b> (Windows extras, OCR, Linux and Wayland notes)</summary>

```bash
git clone https://github.com/Shankaraa/mickey && cd mickey
pip install -e .                 # core: numpy, Pillow, scipy
pip install -e ".[windows]"      # + uiautomation (Windows accessibility)
pip install -e ".[ocr]"          # + rapidocr-onnxruntime (recommended for legacy apps)
```

**Linux:** accessibility goes through the system Python's `gi` (`python3-gi`, `gir1.2-atspi-2.0`), so Mickey works from
a venv or conda too. On Wayland, Mickey acts through accessibility actions. For apps that need real clicks, enable
uinput (`MICKEY_UINPUT=1`, user in the `input` group) or run under XWayland (`MICKEY_XWAYLAND=1`).
`mickey doctor` explains what's missing, and `mickey doctor --setup-hotkey` adds a GNOME shortcut for the hotkey.

Building a wheel or a Windows bundle: see `packaging/README.md`. The release pipeline and launch checklist are in
`docs/LAUNCH_CHECKLIST.md`.

</details>

<details>
<summary><b>Every command, and the configuration</b></summary>

```bash
mickey                         # start in the background, then press Ctrl+Shift+Space
mickey use vllm --model <name> # switch model server (also: ollama, llamacpp, lmstudio, deepseek, openai, openrouter)
mickey models                  # list the models your server offers
mickey setup                   # first run: pick a model, see what leaves your computer, try a dry run
mickey dry-run "click Save"    # plan on your real screen and show the first action; clicks nothing
mickey do "click Save"         # run one task in the foreground window
mickey languages               # the languages you can speak in (ui.language)
mickey voice-check             # a short microphone check to paste into an issue (needs the voice extras)
mickey update                  # is there a newer release? links only, never installs (ui.check_updates=true to check at start)
mickey listen                  # (experimental) say it out loud; needs: pip install -e ".[voice]"
mickey guide "where is Export" # only point, never click
mickey record invoice-export   # demonstrate a task; Ctrl+Shift+Space again to finish
mickey replay invoice-export
mickey train                   # retrain memory and the world model from confirmed runs
mickey demo                    # a 1-minute tour on the simulated desktop (no model needed; --slow for recordings)
mickey bench                   # grounding and next-action benchmarks on the simulated desktop
mickey mcp                     # expose observe/find/act tools to any MCP client (Claude Desktop, IDEs…)
mickey doctor                  # check the platform: accessibility, input, hotkey, OCR, model
mickey toggle | stop | status  # control a running instance (bind `mickey toggle` to a key on Wayland)
mickey release                 # release any stuck keys or buttons
mickey memory                  # what has been learned, per app
mickey forget <app>            # delete one app's memory (asks first)
mickey map | cards             # learned screens and skills; button cards (export/import as local files)
```

### Configuration

The config lives in `~/.config/mickey/config.json` (`%APPDATA%\mickey\config.json` on Windows). Change it with
`mickey config key=value`. Useful keys:

| Key | Default | Meaning |
|---|---|---|
| `ui.hotkey` | `ctrl+shift+space` | Summon key |
| `ui.theme` / `ui.reduce_motion` | `auto` / `false` | Look and motion |
| `safety.auto_run_safe_plans` | `false` | Skip the plan confirmation and pre-approve low-risk steps |
| `safety.auto_approve_programs` | `false` | Skip the separate consent card for long drawing programs |
| `safety.lock_mouse` | `true` | Block physical mouse input during long drawings (any key unlocks and stops) |
| `safety.max_steps_per_task` | `0` | Step limit for one task. `0` means no cap (the kill switch, the stuck-loop guard and the safety gate still apply) |
| `safety.send_screenshots_to_cloud` | `false` | Allow the vision tier to upload screenshots |
| `safety.blocked_apps` / `safety.guide_only_apps` | password managers / none | Apps Mickey must never touch, or must only point at |
| `perception.ocr` | `auto` | `rapidocr`, `tesseract`, or `off` |
| `llm.tool_calling` | `auto` | Use the model's native function calling for actions (`auto` falls back to JSON replies if the server can't; `on`, `off`) |
| `llm.vision_model` | empty | A vision-capable model, used only if screenshots are allowed |
| `world.enabled` | `true` | Train and evaluate the world model |
| `decide.enabled` / `decide.backends` | `true` / `head,logits` | Quick typed decisions, and which backends to use |
| `decide.base_url` / `decide.model` | empty | An OpenAI-compatible server with logprobs |
| `decide.threshold` | `0.85` | Calibrated confidence needed to act |

Environment variables: `MICKEY_PLATFORM` (`windows`, `linux`, `fake`), `MICKEY_HOME` (data directory),
`MICKEY_CONFIG`, `MICKEY_LLM_BASE_URL`, `MICKEY_LLM_MODEL`, `MICKEY_FAST_MODEL`, `MICKEY_VISION_MODEL`,
`MICKEY_SEND_SCREENSHOTS`, `MICKEY_DECIDE_BASE_URL`, `MICKEY_DECIDE_MODEL`, `MICKEY_DECIDE_BACKENDS`, `MICKEY_LEAN`,
`MICKEY_UINPUT`, `MICKEY_XWAYLAND`, `MICKEY_ATSPI_PYTHON`, `MICKEY_MCP_ALLOW_DO`, `MICKEY_MCP_ALLOW_CONFIRM`.

</details>

<details>
<summary><b>Muscle memory</b> (experimental): a mouse that gets faster with practice</summary>

Reach for the TV remote in a dark room and you don't think, your hand just knows where it is. A blind person finds their
walking stick the same way. A shooter player flicks to a target before the brain has finished deciding. That's **muscle
memory**, and it's what we're teaching Mickey.

Today Mickey is the careful kind of helper: every step it reads the whole screen, finds the button *by meaning*, then
clicks. That's right for a new app. For a button that has sat in the same corner a thousand times it's wasteful. So Mickey now
notices which plain controls it clicks again and again, in the same place and with the same look, and can use them with a
**glance**: grab one small patch of screen, check it looks exactly as always, click, then check the result.

On Windows Calculator, on one laptop, that took a click from about **2.9 s with 3 full screen reads** to about **0.67 s with
none**. One laptop and one app, so treat it as a promising first result, not a promise.

It's **experimental and off by default** (`MICKEY_REFLEX=1` turns it on), and built to give up rather than guess: it never
touches delete, send or pay, text fields, or toggles; it hands back to the careful path at the first doubt; and after it
clicks it never retries on its own. Try it with `python -m mickey reflex`, and read the full story, numbers and safety
rules in [docs/MUSCLE_MEMORY.md](docs/MUSCLE_MEMORY.md). Next up: short sequences that fire as one reflex, and *you* testing
it on the apps you use.

</details>

<details>
<summary><b>Where to look in the code, and the measurements</b></summary>

New here? Start with `docs/DESIGN.md` (the architecture), then `mickey/agent/loop.py` (the observe → decide → gate →
act → verify loop). Each folder has one job:

```
mickey/
  core/        types, config, logging, the LLM client
  platform/    base adapter, windows (UIA + SendInput), linux (AT-SPI + X11/uinput/portal), fake desktop
  perception/  observer, OCR, widget detector, merge, element ids/locators, pixel-to-stroke primitives
  grounding/   local text-to-element scorer
  agent/       loop, planner, checked-program interpreter, safety gate, kill switch, verification, audit log
  memory/      transition store, nearest-neighbour memory, slot transfer, record and replay, button cards, app map
  world/       JEPA features, predictor, planner
  decide/      quick typed decisions: options, local decision head, logit reader, calibration and trust
  ui/          Tk overlay (command bar, pill, ring, cards, toasts, lock box), terminal shell
  mcp/         MCP stdio server
  bench/       simulated scenarios and benchmarks
tests/         unit tests: MICKEY_PLATFORM=fake python -m unittest discover -s tests -t .
packaging/     build scripts for a wheel or a Windows bundle
phase0/, phase1/  the earlier measurement study and Windows prototype (kept as history)
```

**Good first reads:** `mickey/platform/fake.py` (a tiny scripted desktop used by the tests) and `tests/test_program.py`
(how a drawing program is checked). They show how the pieces fit without needing any real app.

### Measured, on the simulated desktop

- Grounding top-1: 100% at OCR noise 0, 0.15 and 0.3. Local answers (no model): 100% / 79% / 36%, all correct.
- Next action, leave-one-episode-out: memory 100% (~1 ms per step); world model 83% coverage at 100% precision (~2 ms).
- End to end with no LLM, after one demonstration: 100% of the benchmark tasks, including different invoice numbers.
- Quick decisions (`head`, held out by task): ERP 86% accuracy at 100% precision, about 0.2 ms per decision.

The earlier Windows study (1,545 events over 13 real apps) found 64% of interactions resolve from cursor shape and
accessibility alone, and only 17% for a very old dialog (Character Map). That's the case Mickey is built for.

</details>

<h2 id="deep-dive-how-it-works">Deep dive: how it works</h2>

<details>
<summary><b>Open the technical details</b> (perception tiers, quick decisions, the world model, checked programs)</summary>

### How it feels

1. **Summon.** Press `Ctrl+Shift+Space`. A command bar opens at your pointer, with suggestions for the app you're in
   and your recent tasks.
2. **Say it.** "Mark the first three rows as paid." Press Enter. A thin coloured frame shows which window Mickey is
   working in, and a small status pill shows what it's doing.
3. **See the plan.** Mickey shows its steps first. Press Enter to go or Esc to cancel. For each target, a ring pulses
   on the element before it's clicked.
4. **Stay in control.** Move the mouse or click Stop, and Mickey stops. Esc also stops it where Mickey can see the
   keyboard. During long drawings a small glass box in the corner shows **Mouse locked**: your mouse can't disturb
   the drawing, and **pressing any key unlocks it and stops the run**.
5. **Risky steps ask first.** Delete, send, pay and submit always need an explicit yes. Password managers are blocked.
   Card numbers, Aadhaar numbers and passwords are redacted before anything leaves your machine.
6. **It learns.** Give a thumbs up at the end and the run becomes a memory. Next time, Mickey replays it, adapting the details
   ("INV-1001" becomes "INV-1003"), and shows "from memory" instead of "thinking".
7. **It decides on its own.** Mickey picks the most likely option and acts. It asks you only when something could be
   irreversible, or when it needs a fact only you know.

If Mickey isn't sure which element you mean, it puts numbered badges on the candidates and you pick one.

### How it works (the short version)

Mickey answers each step at the cheapest level that can:

| Tier | Signal | Cost |
|---|---|---|
| 0 | Cursor shape (I-beam = text, hand = link) | microseconds |
| 1 | Accessibility tree (UI Automation / AT-SPI): role, name, value, state | 1–30 ms |
| 1.5 | Local OCR plus a heuristic widget detector, for apps with no accessibility tree | 50–300 ms |
| 2 | Vision model, only if you enable it | 0.5–3 s |

All tiers merge into one list of numbered elements (`e1`, `e2`, …). The model picks a number and never guesses
coordinates, which removes most "clicked the wrong thing" failures. Every element also gets a **locator** (role, name,
neighbours, position) so it can be found again after the screen changes.

The decision for each step goes down a ladder and stops at the first confident answer:

1. **Replay** of a recorded demonstration.
2. **World model** (a small JEPA-style predictor), only for apps where it has been shown to beat memory.
3. **Memory**: nearest-neighbour lookup over past successful runs, with the details swapped in.
4. **Quick decision**: a typed, calibrated one-pass choice, only for apps where it has proven itself.
5. **Scorer**: matches the task text to an element locally, for one-step tasks like "click Save".
6. **LLM**: the fast model for easy screens, the main model otherwise.
7. **Ask you**, as a last resort.

#### Quick decisions (typed, calibrated, one forward pass)

This borrows the idea behind "System One" decision models such as TypeSafe's Jev and its open alternatives. To pick the
next step, Mickey doesn't ask a model to write an answer. It asks one **typed question**: "which of these on-screen
options is next?" The options are the clickable elements, plus "something else". It reads a probability for every
option in a single pass. The answer is always one of the options, so it can't invent a target, and the confidence is
**calibrated** (Platt scaling, measured with ECE), so "0.9" means right about 9 times in 10.

There are two backends behind one interface (`mickey/decide/`), and neither needs anything installed:

- **`head`**: a local pointer scorer (sparse numpy, about 0.2 ms) trained on your confirmed runs. It learns task words ×
  element names, the screen title, and whether an element holds a number the task names (so INV-1002 maps to the right row).
- **`logits`**: any open-weights model behind an OpenAI-compatible server that returns `logprobs` (llama.cpp
  `llama-server`, vLLM, SGLang, Ollama, LM Studio, or a hosted API). The options get letter labels, the model is asked
  for one token, and the label probabilities are read straight from its logits. It's off until you set `decide.base_url`
  and `decide.model`, because screen text (redacted) is sent there.

Each backend earns the right to act **per app**: it must reach 95% precision on episodes it never trained on (or over
20+ confirmed live outcomes) before it's obeyed. Until then it runs in shadow mode: asked, scored, never obeyed. Two
confident mistakes in live use send it back to shadow mode. It never acts on "the task is done", on one of several
identical rows, or on a task whose intent it never learned. Its clicks pass through the same safety gate as every other
source.

#### The JEPA world model

Following LeCun's JEPA idea, Mickey predicts in **embedding space**, not pixels. It encodes each screen with frozen
features (element roles, names, layout, a small thumbnail), whitens them with PCA, and trains a small residual MLP to
predict the next screen's embedding from (screen, action). To choose an action, it rolls out each candidate and picks
the one whose predicted next state is closest to the next step of the most similar past run. Per app, it's trusted only
if it beats the memory baseline on leave-one-episode-out evaluation, and it abstains on screens it hasn't seen. Until
then it runs in shadow mode. Training uses numpy only and takes seconds on a CPU.

#### Long work without a special mode

A task such as tracing a picture, laying out a diagram, or editing hundreds of rows can't be done with one model call
per mouse movement. The agent can instead propose a **checked program**: a short JSON plan using reusable operations
(capture pixels from another visible window, extract a colour palette or outlines, pick a colour swatch, make strokes,
repeat a sequence, click/type/drag, compare the result). A local interpreter does the repetitive work.

You see the estimated time and number of strokes and approve the program separately, unless you've opted in to
auto-approval (`safety.auto_approve_programs`). Every keyboard action, click and stroke still goes through the safety
gate. While it runs, physical mouse input is blocked (`safety.lock_mouse`) and any key press stops it. A source image
must be visible: if another window covers it, the capture is refused rather than pretending to understand the pixels.
Programs are never silently replayed from memory.

Try the isolated simulation: `python -m mickey program-demo`. It uses two fake windows and a synthetic silhouette. It
tests the plumbing; it does **not** demonstrate photo understanding or realistic watercolor.

</details>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/band-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/band-light.png">
    <img src="assets/brand/band-light.png" alt="" width="100%">
  </picture>
</p>

## Thank you, contributors

<p align="center">
  <img src="assets/brand/thanks.png" alt="The Mickey pick with a pink heart on its disc." width="140">
</p>

Thank you to everyone who has sent code, tests, ideas or a bug report, including
[Shankaraa](https://github.com/Shankaraa), [gardemia-desing](https://github.com/gardemia-desing) and
[prashanthgit19](https://github.com/prashanthgit19). The full list is on the
[contributors graph](https://github.com/Shankaraa/mickey/graphs/contributors).

## License

Apache-2.0. See `LICENSE`.
