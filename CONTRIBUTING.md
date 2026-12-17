# Contributing to Mickey

Thanks for looking at this. A few things worth knowing before you file an
issue or open a PR.

## Project status, honestly

This is a solo-maintained project and an early build. The core is Python (numpy and Pillow, plus SciPy for drawing
programs), with Windows and Linux adapters. Most of it is tested on a simulated desktop; the Windows adapter has run
on real Windows 11 apps (Notepad, Paint, Chrome) and the Linux adapter on X11. Expect rough edges.

Given the solo-maintainer reality, the most valuable contributions right now are ones that don't require deep
back-and-forth review: bug reports with a clear repro, small well-scoped fixes, and documentation corrections. Larger
changes (a new platform adapter, the safety gate, a new model provider) are welcome, but open an issue to discuss the
approach *before* investing time in a large PR. There's no guarantee it fits where the project is headed.

## Setup

```
git clone https://github.com/Shankaraa/mickey && cd mickey
pip install -e ".[all]"
```

Set a model key (any OpenAI-compatible endpoint works; DeepSeek is the default):

```
export DEEPSEEK_API_KEY=your_key_here      # Windows PowerShell: $env:DEEPSEEK_API_KEY = "your_key_here"
```

On macOS, grant Screen Recording and Accessibility to the app you launch Mickey from, then restart it.
`mickey doctor --setup-permissions` asks macOS and opens the right panes; [`docs/MACOS.md`](docs/MACOS.md) has the
details.

Run the tests on the simulated desktop. They need no display, no key and no network:

```
MICKEY_PLATFORM=fake python -m unittest discover -s tests -t .       # PowerShell: $env:MICKEY_PLATFORM = "fake"
```

Try it: `python -m mickey demo` (simulated desktop, no model needed), then `python -m mickey doctor` to see what your
machine supports. Run the app itself as a normal desktop process, not from a background job. On Windows,
`GetCursorPos` and related calls fail with "Access is denied" without a real window station.

## Art and icons

Designers are very welcome. Mickey's icons are pixel art, and you can add one without writing code.
See [`docs/ICONS.md`](docs/ICONS.md) for the style guide and how to send your work.

## Code style

- No comments explaining *what* code does. Names should do that. Comments are for the *why*: a non-obvious
  constraint, a workaround for a specific platform quirk, a decision that would otherwise look wrong on a second read.
- Don't add abstractions, config options, or error handling for cases that can't happen. This codebase is deliberately
  kept small.
- If you're fixing a bug, verify the fix against the real OS behaviour (a live window, a real click), not just "no
  exception was raised". Silent failures behind a broad `except` have hidden real bugs here before.
- Every new store or output path must keep secrets out (see `mickey/agent/safety.py`), and every action must go
  through the safety gate.

## Reporting bugs

Open a GitHub issue with:
- What you did, what you expected, what happened instead
- The app/window it happened in (this project is explicitly about
  cross-app behavior, so which app matters)
- Operating system and version (Windows or Linux, and which desktop or display server)

## Reporting a security issue

Do **not** open a public issue for a security vulnerability. See
`SECURITY.md`.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
