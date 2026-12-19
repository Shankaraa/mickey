<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/hero-light.png">
    <img src="assets/brand/hero-light.png" alt="Meet Mickey. Say it. Mickey does it. Open source, Windows and Linux, any model." width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/Shankaraa/mickey/actions/workflows/ci.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Shankaraa/mickey/ci.yml?branch=main&style=flat-square&label=tests&labelColor=f2f4f8&color=3a6edc"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-3a6edc?style=flat-square&labelColor=f2f4f8"></a>
  <img alt="Windows and Linux" src="https://img.shields.io/badge/runs%20on-Windows%20%C2%B7%20Linux-3a6edc?style=flat-square&labelColor=f2f4f8">
  <a href="https://github.com/Shankaraa/mickey/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/Shankaraa/mickey?style=flat-square&labelColor=f2f4f8&color=3a6edc"></a>
</p>

<p align="center">
  <a href="#how-mickey-works">How it works</a> &nbsp;·&nbsp;
  <a href="#what-you-can-ask">What you can ask</a> &nbsp;·&nbsp;
  <a href="#you-stay-in-charge">Safety</a> &nbsp;·&nbsp;
  <a href="#limitations">Limitations</a> &nbsp;·&nbsp;
  <a href="#get-started">Get started</a> &nbsp;·&nbsp;
  <a href="#come-and-build-it">Contribute</a>
</p>

<br>

Mickey is **a free, open-source AI helper that uses your computer for you.** Hold a key, say what you want, and watch it happen on your own screen: Mickey finds the right buttons, shows you its plan, and clicks through it.

It works the way a person does, by **looking, pointing, clicking and typing**, so it works in apps that have no API, including old business apps that no AI model has ever seen. **The second time you do a task, it remembers how**, and usually needs no model at all.

<br>

<p align="center">
  <img src="assets/brand/wake.png" alt="The Mickey pick, a piece of black glass, waking up: light blooms from the middle of the lens, then a thin edge light runs from the tip round the pick." width="230">
</p>

<br>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/cards-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/cards-light.png">
    <img src="assets/brand/cards-light.png" alt="Any app: it looks, points, clicks and types like a person, so an app does not need an API. Any model: hosted, or running on your own computer; you choose, and your key stays yours. You stay in charge: it asks before it deletes, sends or pays; move the mouse or press Esc and everything stops." width="100%">
  </picture>
</p>

<br>

<h3 id="how-mickey-works">How Mickey works</h3>

Every request goes through the same five steps, and every action passes one safety gate before it touches your screen.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/how-it-works-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/how-it-works-light.png">
    <img src="assets/brand/how-it-works-light.png" alt="Five steps: hear you, see the screen, decide, the safety gate, then click and type. Move the mouse or press Esc and everything stops. What it learns stays on your computer." width="100%">
  </picture>
</p>

<br>

<h3 id="what-you-can-ask">What you can ask</h3>

**Do a task.** "Export invoice INV-1003 as PDF." It plans, shows you the plan, and clicks through it.<br>
**Repeat a task.** Ask for INV-1004 next time and it runs **from memory, with zero model calls**.<br>
**Show you how.** `mickey guide "where is Export"` points at the control and says why, and never clicks.<br>
**Try it safely first.** `mickey dry-run "click Save"` plans on your real screen and shows where it would click, without clicking.

<br>

<h3>The glow tells you what it is doing</h3>

You never have to look away from your work. The lens on the pointer and a thin glow round its edge share one colour: white while it works, listens and thinks, **orange when it needs you**, green when it is done, red if something went wrong.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/faces-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/faces-light.png">
    <img src="assets/brand/faces-light.png" alt="The Mickey pick in ten states: off (a white M on a dark lens), awake (a dark M on a white lens), listening (four bars that follow your voice), thinking (a turning ring), asking you (an orange exclamation mark), done (a green tick), went wrong (a red cross), stopped (a square), mouse locked (an orange padlock) and fast mode (a white bolt on a blue lens)." width="100%">
  </picture>
</p>

<br>

<h3>Faster with practice</h3>

Controls it clicks again and again become reflexes, and the lens turns blue when one fires. On Windows Calculator, on one laptop, a click went from **about 2.9 s to about 0.67 s**. It is experimental and off by default (`MICKEY_REFLEX=1`), and it checks twice before it acts. [How we measured](docs/MUSCLE_MEMORY.md).

<br>

<h3 id="you-stay-in-charge">You stay in charge</h3>

Mickey moves a real mouse, so safety comes first. **Delete, send, pay, submit and overwrite always ask you first**, and name the exact button. Move the mouse or press Esc and everything stops.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/safety-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/safety-light.png">
    <img src="assets/brand/safety-light.png" alt="Delete, send, pay, submit and overwrite always ask you first, and name the exact button. Esc stops it, or move the mouse. Your voice is turned into text on your computer. No screenshots unless you switch them on. With a model on your computer, nothing leaves it." width="100%">
  </picture>
</p>

Exactly what leaves your computer, and how to report a problem privately, is in [SECURITY.md](SECURITY.md).

<br>

<h3>Any model</h3>

Use a hosted model with your own key, or **one running on your own computer, which needs no key at all**. Anything that speaks the OpenAI-compatible protocol works.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/models-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/models-light.png">
    <img src="assets/brand/models-light.png" alt="Hosted: OpenAI, DeepSeek, OpenRouter. On your computer: Ollama, vLLM, llama.cpp, LM Studio." width="100%">
  </picture>
</p>

None of these is marked tested until someone [sends a report](https://github.com/Shankaraa/mickey/issues/new/choose).

<br>

<h3 id="limitations">Limitations</h3>

Mickey is an early alpha. It has run on real Windows 11 and Linux desktops, and on a simulated desktop for its tests, but it will meet apps it can't handle yet. There is no packaged release, voice has not been tried with many real microphones, and painting is still rough. [What works today](docs/GUIDE.md#what-works-today) lists every feature as working or experimental.

<br>

<h3 id="get-started">Get started</h3>

You need Python 3.10 or newer. The demo needs no key and touches nothing on your real screen.

```bash
git clone https://github.com/Shankaraa/mickey && cd mickey
pip install -e .
python -m mickey demo     # a one-minute tour on a simulated desktop
python -m mickey setup    # pick a model, once
```

Windows and Linux installers arrive with the first release. Setup in detail, configuration and the reference are in [the guide](docs/GUIDE.md).

<br>

<h3>Looking ahead</h3>

A Mac port from a contributor is in review. Next come signed installers, more real apps tried and reported, and muscle memory on more of them. Every idea is marked works today, experimental or vision on the [roadmap](ROADMAP.md).

<br>

<h3 id="come-and-build-it">Come and build it</h3>

<p align="center">
  <img src="assets/brand/thanks.png" alt="The Mickey pick with a pink heart on its lens." width="110">
</p>

Mickey comes from India, and it is now an offering to the open-source world. Students, self-taught builders, designers and testers are all welcome, with any amount of experience: most of it is ordinary, readable Python. Start with the [contributing guide](CONTRIBUTING.md), pick a [starter issue](https://github.com/Shankaraa/mickey/issues?q=is%3Aopen+label%3A%22good+first+issue%22), or [say hello](https://github.com/Shankaraa/mickey/discussions).

Thank you to everyone who has sent code, tests, ideas or a bug report, including [Shankaraa](https://github.com/Shankaraa), [gardemia-desing](https://github.com/gardemia-desing) and [prashanthgit19](https://github.com/prashanthgit19).

<br>

<p align="center">
  <sub>Apache-2.0 &nbsp;·&nbsp; <a href="docs/GUIDE.md">The guide</a> &nbsp;·&nbsp; <a href="SECURITY.md">Security</a> &nbsp;·&nbsp; <a href="ROADMAP.md">Roadmap</a></sub><br>
  <sub>The pictures on this page are illustrations drawn from code (<code>python assets/build/make_readme_art.py</code>), not a screen recording.</sub>
</p>
