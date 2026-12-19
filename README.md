<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/hero-light.png">
    <img src="assets/brand/hero-light.png" alt="Meet Mickey. Say it. Mickey does it. Open source, Windows and Linux, any model." width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/Shankaraa/mickey/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/Shankaraa/mickey/ci.yml?branch=main&style=flat-square&label=tests&labelColor=f2f4f8&color=3a6edc"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-3a6edc?style=flat-square&labelColor=f2f4f8"></a>
  <img alt="Windows and Linux" src="https://img.shields.io/badge/runs%20on-Windows%20%C2%B7%20Linux-3a6edc?style=flat-square&labelColor=f2f4f8">
  <a href="https://github.com/Shankaraa/mickey/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/Shankaraa/mickey?style=flat-square&labelColor=f2f4f8&color=3a6edc"></a>
</p>

<h3 align="center">A free AI helper that uses your computer for you.</h3>

<p align="center">
  Hold a key and say what you want. Mickey finds the right buttons, shows you its plan,<br>
  and clicks through it, in any app, even old ones no AI model has ever seen.
</p>

<p align="center">
  <a href="#get-started"><b>Get started</b></a> &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="docs/GUIDE.md"><b>The guide</b></a> &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="ROADMAP.md"><b>Roadmap</b></a> &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="#come-and-build-it"><b>Contribute</b></a>
</p>

<br>

<p align="center">
  <img src="assets/brand/wake.png" alt="The Mickey pick, a piece of black glass, waking up: light blooms from the middle of the lens, then a thin edge light runs from the tip round the pick." width="230">
</p>

<p align="center">
  <b>Off, it is black glass with a white M.</b><br>
  When Mickey wakes, the light blooms from the middle and runs round the edge.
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

<h3 align="center">The glow tells you what it is doing</h3>

<p align="center">
  White while it works, listens and thinks. Orange when it needs you. Green when it is done.<br>
  Red if something went wrong. Blue when muscle memory makes it fast.
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/faces-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/faces-light.png">
    <img src="assets/brand/faces-light.png" alt="The Mickey pick in ten states: off (a white M on a dark lens), awake (a dark M on a white lens), listening (four bars that follow your voice), thinking (a turning ring), asking you (an orange exclamation mark), done (a green tick), went wrong (a red cross), stopped (a square), mouse locked (an orange padlock) and fast mode (a white bolt on a blue lens)." width="100%">
  </picture>
</p>

<br>

<h3 align="center">How it works</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/how-it-works-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/how-it-works-light.png">
    <img src="assets/brand/how-it-works-light.png" alt="Five steps: hear you, see the screen, decide, the safety gate, then click and type. Move the mouse or press Esc and everything stops. What it learns stays on your computer." width="100%">
  </picture>
</p>

<p align="center">
  The second time you do a task, Mickey remembers how, and usually needs no model at all.
</p>

<br>

<h3 align="center">You stay in charge</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/safety-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/safety-light.png">
    <img src="assets/brand/safety-light.png" alt="Delete, send, pay, submit and overwrite always ask you first, and name the exact button. Esc stops it, or move the mouse. Your voice is turned into text on your computer. No screenshots unless you switch them on. With a model on your computer, nothing leaves it." width="100%">
  </picture>
</p>

<p align="center">
  Exactly what leaves your computer, and how to report a problem privately: <a href="SECURITY.md">SECURITY.md</a>
</p>

<br>

<h3 align="center">Any model</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/models-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/models-light.png">
    <img src="assets/brand/models-light.png" alt="Works with any OpenAI-compatible model. Hosted: OpenAI, DeepSeek, OpenRouter. On your computer: Ollama, vLLM, llama.cpp, LM Studio." width="100%">
  </picture>
</p>

<p align="center">
  <sub>They all speak the same protocol. None is marked tested until someone <a href="https://github.com/Shankaraa/mickey/issues/new/choose">sends a report</a>.</sub>
</p>

<br>

<h3 align="center" id="get-started">Get started</h3>

<p align="center">You need Python 3.10 or newer. The demo needs no key and touches nothing on your real screen.</p>

```bash
git clone https://github.com/Shankaraa/mickey && cd mickey
pip install -e .
python -m mickey demo     # a one-minute tour on a simulated desktop
python -m mickey setup    # pick a model, once
```

<p align="center">
  <sub>Windows and Linux installers arrive with the first release. More setup detail is in <a href="docs/GUIDE.md">the guide</a>.</sub>
</p>

<br>

<h3 align="center">Where things stand</h3>

<p align="center">
  Mickey is an early alpha. It has run on real Windows 11 and Linux desktops and on a simulated one for its tests.<br>
  It will meet apps it can't handle yet, and there is no packaged release yet. A Mac port from a contributor is in review.<br>
  What works, what is experimental and what is only an idea: <a href="docs/GUIDE.md#what-works-today">what works today</a> and the <a href="ROADMAP.md">roadmap</a>.
</p>

<br>

<h3 align="center" id="come-and-build-it">Come and build it</h3>

<p align="center">
  <img src="assets/brand/thanks.png" alt="The Mickey pick with a pink heart on its lens." width="120">
</p>

<p align="center">
  Mickey comes from India, and it is now an offering to the open-source world. Students, self-taught builders,<br>
  designers and testers are all welcome, with any amount of experience. Most of it is ordinary, readable Python.
</p>

<p align="center">
  <a href="CONTRIBUTING.md"><b>Contribute</b></a> &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="https://github.com/Shankaraa/mickey/issues?q=is%3Aopen+label%3A%22good+first+issue%22"><b>Starter issues</b></a> &nbsp;&nbsp;·&nbsp;&nbsp;
  <a href="https://github.com/Shankaraa/mickey/discussions"><b>Say hello</b></a>
</p>

<p align="center">
  Thank you to everyone who has sent code, tests, ideas or a bug report, including<br>
  <a href="https://github.com/Shankaraa">Shankaraa</a>, <a href="https://github.com/gardemia-desing">gardemia-desing</a> and <a href="https://github.com/prashanthgit19">prashanthgit19</a>.
</p>

<br>

<p align="center">
  <sub>Apache-2.0 &nbsp;·&nbsp; <a href="docs/GUIDE.md">The full guide</a> &nbsp;·&nbsp; <a href="SECURITY.md">Security</a> &nbsp;·&nbsp; <a href="ROADMAP.md">Roadmap</a></sub><br>
  <sub>The pictures on this page are illustrations drawn from code (<code>python assets/build/make_readme_art.py</code>), not a screen recording.</sub>
</p>
