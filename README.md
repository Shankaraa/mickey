<p align="center">
  <a href="https://shankaraa.github.io/mickey/"><img src="assets/animation/wake.png" alt="The Mickey pick, a piece of black glass, waking up: the white M melts like liquid into a microphone, then light blooms from the middle of the lens and a thin edge light runs from the tip round the pick; the microphone flows into four listening bars that follow a voice, and the bars melt back into the M." width="200"></a>
</p>

<p align="center">
  <a href="https://shankaraa.github.io/mickey/"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/hero-light.png">
    <img src="assets/readme/hero-light.png" alt="Meet Mickey. The open-source AI mouse for your computer. Windows and Linux, macOS coming soon." width="100%">
  </picture></a>
</p>

<p align="center">
  <a href="https://shankaraa.github.io/mickey/#download">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="assets/readme/cta-dark.png">
      <source media="(prefers-color-scheme: light)" srcset="assets/readme/cta-light.png">
      <img src="assets/readme/cta-light.png" alt="Download now" width="240">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://github.com/Shankaraa/mickey/actions/workflows/ci.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Shankaraa/mickey/ci.yml?branch=main&style=flat-square&label=tests&labelColor=f2f4f8&color=3a6edc"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-3a6edc?style=flat-square&labelColor=f2f4f8"></a>
  <img alt="Windows and Linux" src="https://img.shields.io/badge/runs%20on-Windows%20%C2%B7%20Linux-3a6edc?style=flat-square&labelColor=f2f4f8">
  <a href="https://github.com/Shankaraa/mickey/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/Shankaraa/mickey?style=flat-square&labelColor=f2f4f8&color=3a6edc"></a>
</p>

<p align="center"><a href="https://shankaraa.github.io/mickey/"><b>shankaraa.github.io/mickey</b></a> · <a href="https://shankaraa.github.io/mickey/demo/"><b>See it in action</b></a> · <a href="https://shankaraa.github.io/mickey/compare/"><b>Mickey vs everyone</b></a></p>

<p align="center"><b>The open-source AI mouse, built for Windows and Linux.</b><br>
Say or type what you want. Mickey shows you the plan, moves the real mouse in any app, and asks before anything risky.<br>
<sub>An open-source alternative to OpenAI Skydive, for the computers Skydive doesn't run on. <a href="https://shankaraa.github.io/mickey/compare/#skydive">Compare</a> · Not affiliated with OpenAI.</sub></p>

<p align="center">
  Your voice is turned into text on your computer &nbsp;·&nbsp; A plan you approve before it acts &nbsp;·&nbsp; Delete and pay always ask first<br>
  Works with the Wi-Fi off, with a local model &nbsp;·&nbsp; Built-in mouse and keyboard shortcuts &nbsp;·&nbsp; Any OpenAI-compatible model, local or hosted
</p>

<br>

## What Mickey can do

| | |
|---|---|
| 🎙️ **Talk to it** | Tap the mic and talk: no key to hold, your words appear while you speak, and it stops when you do. Drag the mic up and it keeps listening, but only acts on sentences that start with *"Hey Mickey"*. Or just type. |
| 🖱️ **Moves the real mouse** | Click, double-click, right-click, hover, drag, scroll and type, in any app, with the pointer you can see. Long drags can draw shapes in Paint. |
| ⌨️ **Mouse and keyboard muscle memory** | 68 everyday shortcuts on Windows (56 on Linux) and right-click, built in, and each one knows the app: "bold" is Ctrl+B in a document but not in a browser, "copy" is never Ctrl+C in a terminal. [The list](#mouse-and-keyboard-built-in) |
| ⚡ **Instant commands** | "down", "go back", "next tab", "copy", "bluetooth": about 460 ways of saying everyday things, done at once with no model and no screen read. |
| 🚀 **Opens what you name** | "Open Gmail" or "open the calculator" goes straight there in one step. Only web addresses and a short list of known apps, never a file path or a command. |
| 👁️ **The third eye** | *Experimental, off by default.* Your webcam gives Mickey a rough idea of where you are looking, so "click that" means the part of the screen you are looking at. [More](#the-third-eye) |
| ✈️ **Works with the Wi-Fi off** | With a model on your computer, nothing needs the internet: your voice, the screen reading, the decisions and the clicks all stay on your machine. [What runs where](#works-with-the-wi-fi-off) |
| 🔁 **Remembers what you approved** | Approve a task once and Mickey can repeat it next time with no model call at all (experimental). |
| 🛡️ **Asks before anything risky** | Delete, pay, submit, overwrite and close always ask first and name the exact button. Esc or moving the mouse stops it. |
| 🏎️ **Speed of thought** | It reads a whole window in one request (Chrome in 0.35 s instead of 0.83 s on one laptop), plans the first step while you read the plan, and moves on as soon as the app has finished reacting. |
| 🧩 **Works from Claude and other AI tools** | `python -m mickey mcp` lets Claude Code, Claude Desktop or any MCP client see your screen through Mickey and act through its safety gate. [How](docs/GUIDE.md#use-mickey-from-claude-and-other-ai-tools-mcp) |

<br>

<p align="center" id="how-mickey-works">
  <a href="https://shankaraa.github.io/mickey/#how"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/how-it-works-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/how-it-works-light.png">
    <img src="assets/readme/how-it-works-light.png" alt="Every request goes through the same steps, and every action passes one safety gate before it touches your screen. Hearing: tap the mic and talk, or type; your voice becomes text on your computer. Seeing: it reads the app's controls through accessibility, OCR and a pixel detector. Deciding: memory of a run you approved first, then a quick local choice, then your model. Acting: the real mouse and keyboard, in any app, then it checks the result. Hear, see, decide, safety gate, act." width="100%">
  </picture></a>
</p>

<br>

## Mouse and keyboard, built in

Mickey does the things you do without thinking with one key press or one click, not a model call. A few of them:

| Say | In | Mickey presses |
|---|---|---|
| "copy", "paste", "select all", "save", "undo" | any app | Ctrl+C, Ctrl+V, Ctrl+A, Ctrl+S, Ctrl+Z |
| "right-click", then "copy" or "rename" | any app | a right-click where the pointer is, then closes the menu and does it |
| "scroll down a lot", "again", "page up" | any app | the mouse wheel, or Page Up |
| "bold", "italic", "find and replace" | documents | Ctrl+B, Ctrl+I, Ctrl+H |
| "go back", "new tab", "reopen the closed tab" | browsers | Alt+Left, Ctrl+T, Ctrl+Shift+T |
| "rename", "new folder", "go up a folder" | File Explorer and Linux file managers | F2, Ctrl+Shift+N, Alt+Up |
| "show the desktop", "snap this window left", "take a screenshot" | Windows | Win+D, Win+Left, Win+Shift+S |

Every key press still goes through the safety gate. `python -m mickey shortcuts` prints the whole list for your system, and
[`mickey/agent/shortcuts.py`](mickey/agent/shortcuts.py) and [`mickey/agent/phrases.py`](mickey/agent/phrases.py) are the tables themselves.

<br>

## Works with the Wi-Fi off

Pick a model that runs on your computer (`mickey use ollama --model qwen3:8b`) and Mickey works with no internet at all:

| Part | Where it runs |
|---|---|
| Your voice into text | On your computer ([faster-whisper](https://github.com/SYSTRAN/faster-whisper); the 75 MB model downloads once, on first use) |
| Reading the screen | On your computer: the apps' own accessibility controls, then OCR |
| Deciding what to do | Your model. On your computer with Ollama, vLLM, llama.cpp or LM Studio |
| Instant commands, shortcuts, repeated tasks | On your computer, with no model at all |
| The third eye | On your computer; the camera picture is never saved or sent |
| Clicking and typing | On your computer, with your real mouse and keyboard |

With a hosted model (OpenAI, DeepSeek, OpenRouter), the text of the request and of the screen goes to that provider.
Screenshots never do unless you switch them on. Everything that can leave your computer is listed in [SECURITY.md](SECURITY.md).

<br>

## The third eye

*Experimental and off by default.* Drag the mic in the Mickey bar to the left, look at nine dots for a few seconds, and your
webcam starts telling Mickey roughly where you are looking. Then "click that" or "open this one" means the part of the screen
you are looking at. It gets better from your own clicks.

- **It is a hint, never a click target.** On one laptop the error was about 12% of the screen width, so Mickey still finds the
  control itself.
- **The camera picture stays on your computer** and is never saved. The bar says when the camera is on, and the pick gets a teal rim.
- Needs `pip install -e ".[eye]"`. The 3.7 MB face model is downloaded once and checked against its SHA-256.
- Drag left again to turn it off.

<br>

## What you can ask

<p align="center">
  <a href="https://shankaraa.github.io/mickey/#ask"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/ask-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/ask-light.png">
    <img src="assets/readme/ask-light.png" alt="What you can ask. Do a task: 'Export invoice INV-1003 as PDF'; it plans, shows you the plan, and clicks through it. Repeat it: ask for INV-1004 next time and it runs from memory, with zero model calls. Show me how: 'Where is Export?'; it points at the control and says why, and never clicks. Try it first: a dry run plans on your real screen and shows where it would click, without clicking." width="100%">
  </picture></a>
</p>

<br>

<p align="center">
  <a href="https://shankaraa.github.io/mickey/#pointer"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/states-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/states-light.png">
    <img src="assets/readme/states-light.png" alt="The glow tells you what it is doing. The Mickey pick in ten states: off (a white M on a dark lens), awake (a dark microphone on a white lens), listening (four bars), thinking (a turning ring), asking you (orange), done (a green tick), went wrong (a red cross), stopped (a square), mouse locked (an orange padlock) and fast mode (a white bolt on a blue lens)." width="100%">
  </picture></a>
</p>

<br>

<p align="center">
  <a href="https://shankaraa.github.io/mickey/#reflex"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/practice-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/practice-light.png">
    <img src="assets/readme/practice-light.png" alt="Faster with practice. Controls Mickey clicks again and again become reflexes, and the lens turns blue when one fires. About 2.9 seconds for a careful click, about 0.67 seconds once it is a reflex. Experimental, off by default. Measured on Windows Calculator, one laptop." width="100%">
  </picture></a>
  <br>
  <sub><a href="docs/MUSCLE_MEMORY.md">How we measured</a> &nbsp;·&nbsp; turn it on with <code>MICKEY_REFLEX=1</code></sub>
</p>

<br>

## You stay in charge

<p align="center" id="you-stay-in-charge">
  <a href="https://shankaraa.github.io/mickey/#safety"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/safety-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/safety-light.png">
    <img src="assets/readme/safety-light.png" alt="You stay in charge. Delete, pay, submit, overwrite and close always ask you first, and name the exact button. Send asks too, unless your own words asked Mickey to send or reply. Esc stops it, or move the mouse; any key unlocks a locked drawing. Your voice is turned into text on your computer. No screenshots unless you switch them on. With a model on your computer, nothing leaves it." width="100%">
  </picture></a>
  <br>
  <sub>Send asks first unless your own words asked Mickey to send or reply ("reply hi to Sam"). Delete, pay and closing always ask.</sub><br>
  <sub>Exactly what leaves your computer, and how to report a problem privately: <a href="SECURITY.md">SECURITY.md</a></sub>
</p>

<br>

## Any model

<p align="center">
  <a href="https://shankaraa.github.io/mickey/#models"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/models-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/models-light.png">
    <img src="assets/readme/models-light.png" alt="Any model. A hosted model with your own key, or one running on your own computer, which needs no key at all. Hosted: OpenAI, DeepSeek, OpenRouter. On your computer: Ollama, vLLM, llama.cpp, LM Studio. None is marked tested until someone sends a report." width="100%">
  </picture></a>
  <br>
  <sub>Tried one? <a href="https://github.com/Shankaraa/mickey/issues/new/choose">Send a report</a></sub>
</p>

<br>

## Get started

<p align="center" id="get-started">
  <a href="https://shankaraa.github.io/mickey/#download"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/start-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/start-light.png">
    <img src="assets/readme/start-light.png" alt="Try Mickey today. The demo needs no key and touches nothing on your real screen. Windows 10 and 11, Linux (X11), any OpenAI-compatible model, free and open source. Installers arrive with the first release." width="100%">
  </picture></a>
</p>

```

<p align="center"><sub>Setup in detail, configuration and the reference: <a href="docs/GUIDE.md">the guide</a> · <a href="docs/VOICE.md">voice</a></sub></p>

<br>

## Mickey vs everyone

Mickey next to OpenAI Skydive, Freefall, DeepSeek, Anthropic Claude, Google Gemini, Microsoft Copilot and NVIDIA NOCA, one
switch each, with sources: **[shankaraa.github.io/mickey/compare](https://shankaraa.github.io/mickey/compare/)**.
Not affiliated with any of them.

### We were already building it

| Date | |
|---|---|
| **2 Sep 2026** | Mickey's first repository is created. One person, in India. |
| **5 Dec 2026** | Mickey is released as open source, under Apache-2.0. |
| **14 Dec 2026** | OpenAI launches Skydive, an AI that uses your computer by voice. |
| **14–25 Dec 2026** | About 1,400 new GitHub repositories with "skydive" in their name or description appear. |

Mickey wasn't a reaction to Skydive. It was months of work, done slowly because it's one person, and done differently on
purpose: **Windows and Linux first. Your screen stays on your computer. It asks before anything risky.**

<sub>Dates from GitHub's own records of when each repository was created, and from press coverage of Skydive's launch. The
repository count is a GitHub search on 25 Dec 2026. Not affiliated with OpenAI.</sub>

<br>

## Limitations

<p align="center">
  Mickey is an early alpha. It has run on real Windows 11 and Linux desktops, and on a simulated desktop for its tests,<br>
  but it will meet apps it can't handle yet. The <a href="https://github.com/Shankaraa/mickey/releases/latest">first packaged release</a> is out for Windows and Linux, and a Mac port from a contributor is in review.<br>
  <a href="docs/GUIDE.md#what-works-today">What works today</a> marks every feature as working or experimental, and the <a href="ROADMAP.md">roadmap</a> shows what comes next.
</p>

<br>

## Come and build it

<p align="center">
  <img src="assets/readme/thanks.png" alt="The Mickey pick with a pink heart on its lens." width="110">
</p>

<p align="center">
  Mickey comes from India, and it is now an offering to the open-source world.<br>
  Students, self-taught builders, designers and testers are all welcome. Most of it is ordinary, readable Python.
</p>

<p align="center">
  <a href="CONTRIBUTING.md"><b>Contribute</b></a> &nbsp;·&nbsp;
  <a href="https://github.com/Shankaraa/mickey/issues?q=is%3Aopen+label%3A%22good+first+issue%22"><b>Starter issues</b></a> &nbsp;·&nbsp;
  <a href="https://github.com/Shankaraa/mickey/discussions"><b>Say hello</b></a>
</p>

<p align="center">
  Thank you to everyone who has sent code, tests, ideas or a bug report, including<br>
  <a href="https://github.com/Shankaraa">Shankaraa</a>, <a href="https://github.com/gardemia-desing">gardemia-desing</a> and <a href="https://github.com/prashanthgit19">prashanthgit19</a>.
</p>

<br>

<p align="center">
  <sub>Apache-2.0 &nbsp;·&nbsp; <a href="docs/GUIDE.md">The guide</a> &nbsp;·&nbsp; <a href="SECURITY.md">Security</a> &nbsp;·&nbsp; <a href="ROADMAP.md">Roadmap</a></sub><br>
  <sub>The pictures on this page are illustrations drawn from code (<code>python assets/build/make_readme_art.py</code>), not a screen recording.</sub>
</p>
