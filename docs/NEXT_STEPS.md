# Next steps, split in two

Two people can work at the same time without stepping on each other if each owns a set of files. The line between them:

- **Workstream 1, the brain:** how fast and how smart Mickey is. It owns the agent loop, the model client, memory and
  muscle memory, and the benchmarks.
- **Workstream 2, the product:** how it feels to use. It owns voice, the on-screen UI, install and first run, and the
  project's checks.

They meet in one place: **voice produces a text request and hands it to the agent as a `Task`** (`mickey/agent/loop.py`,
`Task`), and the agent reports what it is doing through its events (`Agent.emit`, kinds like `state`, `step`, `result`,
`done`). Neither side changes that contract without telling the other.

Everything below is honest about its status: ✅ done (not yet pushed if it says so), 🧪 prototype, 🌠 to do.

## Workstream 1: the brain (owner: Claude, with the maintainer)
Files: `mickey/agent/*`, `mickey/core/llm.py`, `mickey/core/providers.py`, `mickey/memory/*`, `mickey/perception/ocr.py`,
`mickey/bench/*`, `mickey/platform/*`, `tests/` for those.

1. ✅ **Instant commands** (`agent/instant.py`): scroll, pages, tabs, zoom, browser shortcuts, `press <chord>`, no model, no screen read.
2. ✅ **Memory packs** (`memory/pack.py`, `memory-packs/`): shareable, verified button cards. The library is empty on purpose.
3. 🧪 **Reuse the model connection.** Built: `core/llm.py` keeps connections open between calls and opens one while the
   screen is being read (`MICKEY_LLM_REUSE=0` turns it off; proxies use the old path). Against a local test server a call
   went from ~3.8 ms to ~1.7 ms. Against a hosted model (DeepSeek, one laptop, 8 tiny calls per run, 2 runs each way) the
   result was inconclusive: network jitter (~340-440 ms per call) was larger than any saving. Kept on because it is harmless,
   but nobody should quote a speed-up from it.
4. 🧪 **More than one action per model call.** Built, off by default (`MICKEY_MULTI=1`): the model may add up to three
   follow-up actions that use elements already on screen. Each one is used only if its target is still there with the same
   role and name and the last step worked; each still goes through the gate, confirmation and result check, and any
   failure drops the rest. In a simulated test three clicks took 1 model call instead of 3. Tried once with DeepSeek (`deepseek-chat`) on a
   simulated three-checkbox form, 2 runs each way: 3-4 model calls and ~6.3-7.1 s became 2 calls and ~3.8-3.9 s, all runs
   finished correctly. On a menu task (File, then Save As) it did nothing, correctly: the second target is not on screen
   until the first click, which is what habits are for. Only one model and four runs, so still off by default; it needs more
   models and real apps before it is on.
5. 🧪 **Muscle memory, bigger.** Built, off by default (`MICKEY_HABITS=1`; `memory/habits.py`, `agent/habit_path.py`):
   - *Shortcut habits:* a task phrase that was always answered by one key combo ("save as" -> ctrl+s) is pressed next time
     without reading the screen, after the safety gate says "allow", then checked for any visible change.
   - *Chain habits:* a phrase that was always the same 2 to 4 plain clicks (File, then Save As...) runs as one move; before each
     click, a small patch is compared with how that button looked last time, and each click is checked before the next.
   - Learned from tasks that finished and passed Mickey's own result check (not a thumbs-up), repeated the same way three
     times; Enter, Delete, Space, Y and dialog buttons like "OK" or "Continue" are never learned or pressed this way; anything that changes starts the
     count again; nothing destructive or secret is stored; `forget` wipes them. Doubt before the first action hands back to the
     careful path; doubt after it stops with a plain account of what was and wasn't done, never a retry.
   - **Known limit (found by the adversary test, not fixed):** a fast path looks at one small patch, not the whole window, so
     it cannot see a dialog that appears over the same window and button. Pressing "OK", "Continue", "Yes" and a list of
     similar words, and keys like Enter, Delete and Space, is therefore always handed back to the careful path. A list of words
     can never be complete (a button called "Save" under a delete dialog still fires). A real fix needs a cheap whole-window
     check before any fast click. That is why habits and reflexes stay off by default.
   - Measured on the simulated desktop only (`mickey bench speedups`): chain ~306-490 -> ~63-120 ms (about 4-5x), shortcut ~150-230 -> ~32-80 ms (about 3-5x; the range is two runs on two days, so it varies by machine and load),
     both with screen reads 3-4 -> 0 and model calls 3-4 -> 0. That is Mickey's own cost plus saved reads and calls, not real-app time.
     No real-app numbers yet (see item 7).
6. 🧪 **Transferable reflexes by reading the label.** A pixel hash does not survive a theme change, and it separates short
   labels poorly (measured). Reading the label on the small patch does: on 160 rendered buttons across 4 scales and 2 themes,
   94% exact as-is and 99% (159/160) when the patch is scaled to 24 px high. Speed, resolved: the earlier 270-500 ms timings were a
   cliff in the engine, not noise: RapidOCR reads a one-line crop in ~7-10 ms up to ~30 px high and ~300 ms from 32 px up (same
   images, same machine, repeated; ~30-50 ms with every CPU core busy). `perception/ocr.py` has `read_line(image, fit=True)`, which scales tall line crops to 24 px; it is
   off by default because the screen reader deliberately enlarges tiny glyphs and shrinking those would hurt. Still one laptop, one engine build, rendered Segoe UI buttons: real apps, other fonts and
   other machines are not measured. Built, off by default (`MICKEY_REFLEX_LABEL=1`): when a hot reflex's pixels no longer match, it
   still fires if the text read from the patch is exactly the control's name (4+ letters, read confidence 0.85+); place, safety gate and
   result check are unchanged, and a failed read hands back to the careful path. Tested with a stand-in reader on the simulated desktop;
   not tried on a real theme or scale change. Not done: placing the patch by fractions of the window (it uses edge distances, so a
   control that changes size with the window isn't found).
7. 🧪 **Benchmarks anyone can rerun:** `mickey bench speedups` prints careful vs fast path (time, screen reads, model calls) on the
   simulated desktop, and lists real-app measurements separately from `mickey/bench/real/*.json` (none recorded yet, and nothing
   is created for that list by the code). `mickey bench record --task ... --app ...` runs one task on the real desktop on the careful path and then on the fast paths, and writes
   the timings to a file to copy into `bench/real/` (it asks before taking the mouse; it stores no screen contents or computer name).
   Nobody has run it on a real app yet.
8. 🌠 **Input lock fixes from the real-hardware report (#8):** choose which mice to disable by what they can do, not by name,
   and refuse the lock when there is no way to stop a run. (Open for the contributor who found them.)

9. 🧪 **Stress-test fixes, and what is still open.** Two rounds of an adversary agent attacking the backend (and a validator
   re-running every attack) found and fixed: a type action on a button that pressed it past the safety gate (MCP), a crash on
   non-object JSON, cut-off model replies, a slow-drip reply that held a call open, typed secrets kept in memory and in the audit
   log, `forget` leaving data in the file, fast paths pressing Enter or "OK" over a dialog, a stale follow-up action, config values
   that broke the model client, blank tasks, and card-import errors printed as crashes. Each has a test (`tests/test_adversary_round1.py`).
   Round 3 (validator) also closed: a card with a non-text field aborting a whole import, an unbounded card import (5000 cards,
   500 characters a field), typed text inside a logged program plan, `program-demo --out` overwriting a file, and secret-field
   names in other languages plus the platform's own password flag.
   Secret detection is still a **name check**: a secret field with an unusual name, or typed text with no target, is not caught,
   and memory only drops what looks like a secret (patterns and secret-named fields), not every typed word.
   Also done since: Stop is heard during a model call (worker thread), `mickey.log` is redacted (keys, tokens, card numbers; not
   free-form passwords) and rotates at 1 MB, and "I was going in circles" says "the window I was working in is gone" when it is.
   Still open, in order of user harm:
   - **Stop is slow while a model call is in flight** (up to the call's timeout; measured 6.7 s on a 9 s call). Run the call on a
     worker thread and check the stop flag while waiting.
   - **A fast click can't see a dialog** over the same button (see habits above). Needs a cheap whole-window check.
   - **Failure messages are vague:** "I was going in circles" when the window had closed; "I needed your help" when the model
     returned garbage. Carry the real cause into the summary.
   - **Logs:** `mickey.log` is not redacted or rotated and can hold raw model replies; `forget` leaves that app's audit lines.
   - **A redacted task can't be finished** ("the password is [REDACTED]"): substitute the user's own text locally at type time.
   - **`.env` files can set any variable**, including the model URL that receives the API key.
   - Smaller: pack-text injection phrases are easy to dodge; the destructive-word matcher matches substrings ("yes", "post");
     an MCP call with no id still executes; a habit key remapped by an app update can reinforce itself.

## Workstream 2: the product (owner: the person the maintainer is bringing in)
Files: `mickey/voice.py`, `mickey/ui/*`, `mickey/app.py`, the `listen` command in `mickey/cli.py`, packaging, `.github/`,
`README.md` and `docs/` for these, `tests/` for these.

1. ✅ **Voice stops when you stop talking** (see `docs/VOICE.md`: trigger word, spoken task queue, steering a long task, learned wake word; measurements on synthetic speech only)(older note: 2026-12-17 measurements on synthetic speech, the always-listening `listen --loop`, wake word and spoken Stop) (`voice.py`: `Endpointer`, `record_until_silence`), tested on synthetic audio only.
   **Status (ws2/product, local, 2026-12-20):** Endpointer is in the maintainer's work. **Still to do: a real-microphone pass.** `mickey voice-check` (branch `ws2/product`) is ready for the person with a microphone.
   First job: try it with a real microphone, in a quiet room and a noisy one, with different voices and accents, and tune it.
2. 🧪 **Hold-to-talk hotkey**, a level meter and "listening" state in the overlay, and spoken replies (opt-in).
   **Status (ws2/product, local, 2026-12-20):** Built and tested with a fake microphone: hold `ui.talk_hotkey`, level meter, text lands in the bar, opt-in spoken replies. Real microphone not tried.
3. 🧪 **Live mode.** One always-on voice session that starts working while you are still talking, with Stop always one
   **Status (ws2/product, local, 2026-12-20):** Design note written (`docs/LIVE_MODE.md`). Building waits for the two brain-side hooks it names.
   keypress away. Needs a design note first: what is streamed, what stays on the machine, how it ends.
4. 🧪 **Talk in your own language** (Hindi, Tamil and more). Pick the speech model, test accents, keep commands clear.
   **Status (ws2/product, local, 2026-12-20):** 14 languages (`ui.language`, `mickey languages`), tested with a fake speech model only; accuracy with real speakers is not measured.
5. ✅ **A companion on screen.** A small cute cursor that flies to where Mickey is about to act. Uses the `step` event's `target_rect`.
   **Status (ws2/product, local, 2026-12-20):** The pointer is the Mickey pick, with ask/done badges. Seen flying on a real Windows screen.
6. 🧪 **First run and install.** A one-line installer, a signed Windows installer, a Linux AppImage, and a first-run flow:
   **Status (ws2/product, local, 2026-12-20):** Done and tested: `mickey dry-run`, `mickey setup`, `install.ps1` (run for real, refuses a tampered file), `install.sh`. Written but **never run**: the Windows installer and the AppImage. Signing needs a certificate.
   pick a model, a dry run on the real screen that clicks nothing, and a demo that needs no key.
7. ✅ **Checks on every change.** Code scanning, dependency review, a public security scorecard, signed releases with checksums.
   **Status (ws2/product, local, 2026-12-20):** CI, CodeQL, Scorecard, dependency review, signed provenance. Validated with actionlint; they only run after the first push.
8. 🧪 **Tests on real hardware** (Windows, Ubuntu on X11, Wayland), with results written down in the repo.
   **Status (ws2/product, local, 2026-12-20):** `docs/HARDWARE_TESTS.md` has real Windows 11 results. Ubuntu X11, Wayland and macOS: not tried.
9. 🌠 **macOS (issue #15).** Kept on the list. A contributor has three stacked pull requests open (screen, mouse, keyboard and
   **Status (ws2/product, local, 2026-12-20):** Untouched. Needs a real Mac.
   windows; the Accessibility tree; the physical-input stop, hotkey and mouse lock). They pass CI on macOS runners, but nobody
   on the team has run them on a real Mac yet, so macOS stays "in progress" until someone does and writes the result down.
10. 🧪 **A website with direct downloads.** One page, in the style of the product pages of Skydive and Freefall, where anyone can:
   **Status (ws2/product, local, 2026-12-20):** `site/` written and checked in a real browser (light and dark): download buttons read the latest release, honest model table, safety, no tracking. Deploys via `pages.yml` once Pages is switched on. **No real-hardware demo recording yet.**
   - download Mickey for **Windows, Linux and Mac** (an installer or package for each, from GitHub Releases, with checksums;
     a Mac download is listed only after it has been run on a real Mac);
   - watch a short demo video recorded on real hardware (no fake-desktop footage passed off as real);
   - see which models and APIs work today (DeepSeek, OpenAI, OpenRouter, and local servers: Ollama, vLLM, llama.cpp, LM Studio),
     each marked as tested or not tested, with the "bring your own key" and "runs fully local" paths explained;
   - read how it stays safe (the safety gate, the kill switch, what stays on the machine) and where the code is.
   Host it free (for example GitHub Pages from `docs/` or a `site/` folder), no tracking, nothing personal on it. The same honest
   rule as the README: say what works today and label the rest as vision. Depends on item 6 (installers) and item 8 (real-hardware tests).

11. 🧪 **A release pipeline, from a git tag to the website download.** So a launch is one step and every download is the same
   **Status (ws2/product, local, 2026-12-20):** `release.yml` (tests, builds, `SHA256SUMS` over everything, provenance, draft release, a manual dry run), `mickey update` (links only, off by default), `docs/LAUNCH_CHECKLIST.md` with the rollback. The Windows installer and AppImage jobs are untested on GitHub.
   thing that CI tested:
   - Push a version tag and GitHub Actions builds the Windows installer, the Linux package (AppImage) and, once it has been run on a
     real Mac, the Mac one; runs the full tests on each; writes checksums; and publishes them as a GitHub Release with notes.
   - Sign releases where we can (checksums for all, a code-signing certificate for Windows if affordable), and say plainly which
     downloads are unsigned.
   - The website reads the latest release, so its download buttons and version number update by themselves. No hand-edited links.
   - **Updates for people who already installed:** a "new version available" notice that links to the release notes and the
     checksums. It never installs anything without asking, and sends no personal data. Automatic install is a later decision.
   - A **full launch checklist**: the site live with working downloads on every listed platform, the demo video, the models/APIs
     page, the security page, a rollback (pull a bad release in minutes), and a friendly place to report problems.
   Depends on items 6, 7, 8 and 10.

## Reach: Mickey inside the AI apps people already use
The idea: people should not have to switch tools. Any AI assistant that can call tools should be able to say "Mickey, do this on
my screen" and get the real mouse and keyboard, through the same safety gate. Shared between both workstreams: the tool side
(`mickey/mcp/`) is the brain's, the listings, packaging and website pages are the product's.
1. ✅ **Today:** `mickey mcp` is an MCP server over stdio with four tools (`observe`, `find`, `act`, and opt-in `do`). It has only
   been tried by hand with a generic client, not listed anywhere, and the old review (`docs/REVIEW_2026-10-31.md`) lists
   MCP items (H7, H9) that were not marked fixed. Re-check those first.
2. 🌠 **Harden the server before promoting it:** confirmations are refused by default (the client is not the user), a stop from
   the user always wins, and every tool call is written to the audit log. Add tests with a real MCP client.
3. 🌠 **One-step setup for each assistant**, tested against the real app, one at a time: Claude (desktop app and Claude Code, as
   an MCP server and as a plugin), Codex, Perplexity, and the editors and chat apps that accept MCP tools. For each, check what
   it actually supports today, write a copy-paste config and a short guide, and mark it *tested* or *not tested*. Do not list
   one we have not run.
4. 🌠 **Better tools than raw clicks**, so the assistant needs fewer steps: `open_app`, `fill_form`, `read_screen_text`, and
   per-app tool packs built from the app maps and memory packs (item 2 of Workstream 1). The goal is a tool for the big
   desktop applications, **especially ones with no API** (old ERP and bank desktop clients, Windows-only tools), which is
   where Mickey helps and an API integration cannot. Start with five apps people really use and measure each; "almost all
   apps" is the direction, not a claim.
5. 🌠 **Mickey as an MCP client too** (issue #16): it can call other tools (files, calendar, a company's own API) while it works
   the screen, each behind the safety gate. Both directions together make Mickey the bridge between assistants and screens.
6. 🌠 **Directories and the website:** once 3 is tested, list Mickey where each assistant lists tools, and add an
   "Works with" section to the website (item 10 of Workstream 2) that shows only the tested ones.
7. 🌠 **Safety stays the point.** An assistant driving a real screen is powerful. Keep the gate, the kill switch, no-secrets,
   and an obvious on-screen sign whenever an outside assistant is in control.

## Before the weekend push (Saturday and Sunday)
The maintainer commits and pushes on weekends only. Do these in order, then push.
1. **Review the open pull requests** and say what is wanted. None has had a review yet, and CI is green on all of them.
   - macOS #29, #30, #31: merge in that order, after a line-by-line review (they are large). Not yet run on a real Mac.
   - #28 (any provider's key in `MICKEY_LLM_API_KEY`), #25 (overlay bar), #24 (Linux mouse lock, tested on real X11): useful and small.
   - #23 (openai bump): fine if CI stays green.
   - #20 (local-model timeout): waiting on the contributor to limit the 120 s timeout to local models.
2. **Rebase the maintainer's uncommitted Workstream 1 work on top of whatever merged.** The pull requests and that work both
   touch `core/llm.py`, `core/config.py` and `cli.py`; keep both sides.
3. **Run the whole test suite and wait for CI** on every platform, then commit with the usual trailers and push.
4. **Real-app timing.** Retry `mickey bench record` on an empty Notepad window (the first try failed 6 of 6 runs, so there is
   no real number yet). Only copy the file into `bench/real/` if the runs worked.
5. **Then** hand Workstream 2 to the new person, who starts from `main` after this push.

## Working together
- **Branches and weekends.** Open a pull request for everything. The maintainer pushes on weekends only, so expect merges then.
- **Start from `main` after the next weekend push.** Workstream 1's current changes touch `voice.py` and the `listen` part of
  `cli.py` only for the voice-stopping change. Pull `main` first so you start from it.
- **Shared files** (`README.md`, `ROADMAP.md`, `mickey/cli.py`): small, separate edits, and rebase before you push.
- **One thing that needs both:** live mode (2.3) needs the agent to start from a partial request. Write the design note first,
  and the brain side will add the hook.
- **Rules that never change:** nothing acts without passing the safety gate, the kill switch always works, claims in the
  README stay honest (works today vs. idea), and nothing personal goes into a shared file.
