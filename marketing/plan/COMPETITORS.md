# Who Mickey is compared with, and what "first" we can honestly say

*Facts as of 18 Dec 2026. GitHub numbers come straight from GitHub's API (created date, stars, licence). Closed-source dates come from press and comparison pages found by search, so they are less certain. Nothing here has been published to the site yet.*

## 1. "World's first": we cannot say it, and we do not need to

Computer-use agents that look at the screen and click are years old, and many are open source. A claim of "world's first" would be false and the first person to check GitHub would say so. It would also undo the honest tone the site and README are built on.

Examples that are older than Mickey (created dates from GitHub):

| Project | Created | What it is |
|---|---|---|
| OpenInterpreter | 14 Jul 2023 | Open-source agent that runs on your computer |
| OpenAdapt | 12 Apr 2023 | Open-source computer-use harness |
| Claude Computer Use (Anthropic, closed) | Oct 2024 (public beta) | Works across desktop apps |
| UI-TARS-desktop (ByteDance) | 19 Jan 2025 | Open-source multimodal desktop agent |
| trycua/cua | 31 Jan 2025 | Open-source drivers for computer-use agents |
| Samz31012006/Computer-Use-Agent-V1 | 24 Sep 2026 | Windows agent, "control your PC by voice or text". It even predates Mickey, so we cannot claim "first voice agent" either |

### What we *can* say, because GitHub itself shows it

- **Mickey's repository was created on 5 Dec 2026** (GitHub: 2026-12-05 14:54 UTC) and has been public since, under Apache-2.0.
- **That is before OpenAI Skydive launched** (14 Dec 2026, per press coverage).
- **That is before Freefall's repository** (created 15 Dec 2026 00:03 UTC, per GitHub) **and before Opendive's** (15 Dec 2026).

Safe wording, with the dates visible:

> Mickey's repository was created on 5 Dec 2026, nine days before Skydive launched and ten days before Freefall's repository appeared. Dates are from GitHub.

Do **not** write "first", "world's first", "original" or "Skydive was copied from us". Being earlier is a fact. Being first in the world is not. Commit dates alone prove little, because anyone can set them, so cite GitHub's "created" date (it is what GitHub records) and link the repository.

One correction to the site: the comparison row currently says Freefall "14 Dec 2026". GitHub's repository date is 15 Dec 2026 (00:03 UTC, which is the evening of 14 Dec in the US). A row called "Repository created" with GitHub's UTC dates would be exact: Mickey 5 Dec, Freefall 15 Dec, Skydive "closed source" (no repository).

## 2. Open-source projects on GitHub worth comparing with

Stars are a popularity signal, not a quality signal. Mickey has 10 and says so.

| Project | Created | Stars | Licence | Note |
|---|---|---|---|---|
| browser-use/browser-use | 31 Oct 2024 | 123,814 | MIT | Browser agents, not the whole desktop |
| OpenInterpreter | 14 Jul 2023 | 69,090 | Apache-2.0 | Coding-style agent |
| bytedance/UI-TARS-desktop | 19 Jan 2025 | 39,604 | Apache-2.0 | Multimodal desktop agent stack |
| trycua/cua | 31 Jan 2025 | 36,285 | MIT | Computer-use drivers, sandboxes |
| **walidboulanouar/freefall** | **15 Dec 2026** | **28,009** | MIT | The Skydive alternative, Mac-first |
| microsoft/OmniParser | 20 Sep 2024 | 25,688 | CC-BY-4.0 | Screen parsing for GUI agents |
| anthropics/claude-quickstarts | 29 Aug 2024 | 22,756 | MIT | Includes a computer-use demo |
| simular-ai/Agent-S | 9 Oct 2024 | 13,236 | Apache-2.0 | Computer-use agent framework |
| accomplish-ai/coworker | 14 Jan 2026 | 10,757 | none listed | Desktop agent |
| microsoft/UFO | 8 Jan 2024 | 10,256 | MIT | Windows UI agent |
| AmberSahdev/Open-Interface | 25 Jan 2024 | 2,758 | GPL-3.0 | Control a computer with LLMs |
| e2b-dev/open-computer-use | 31 Oct 2024 | 2,430 | Apache-2.0 | Computer use on E2B desktops |
| showlab/computer_use_ootb | 23 Oct 2024 | 1,978 | Apache-2.0 | Windows and macOS GUI agent |
| OpenAdaptAI/OpenAdapt | 12 Apr 2023 | 1,935 | MIT | Computer-use harness |
| mediar-ai/fazm | 4 Mar 2026 | 359 | none listed | macOS voice-controlled agent |
| BOT-HARI-01/opendive | 15 Dec 2026 | 103 | MIT | Cross-platform Skydive alternative |
| gtt116/enikk | 3 Jun 2026 | 79 | MIT | Windows computer-use agent |

Skydive-style newcomers created **after** Mickey (all small): Zipline (15 Dec 2026), Divewind (16 Dec), Veripane (16 Dec, "voice and screen control"), VooDo (12 Dec). They show the space is filling fast, so being earlier will not stay a talking point for long.

## 3. Closed-source products

| Product | Maker | When | Where it runs | Note |
|---|---|---|---|---|
| Skydive | OpenAI | 14 Dec 2026 (press) | macOS; Pro and Business Premium per press | The comparison on the site already covers it |
| Claude Computer Use | Anthropic | Oct 2024 public beta | Desktop apps via API | General computer use |
| Operator, then ChatGPT agent | OpenAI | Jan 2025; Operator folded into ChatGPT agent Jul 2025 and shut Aug 2025 | Browser | Sources differ on the exact launch day |
| Project Mariner | Google | 11 Dec 2024 | Chrome extension prototype | Tied to the AI Ultra plan |
| Comet | Perplexity | Jul 2025 | Browser | iOS added Mar 2026 |
| Manus, Microsoft Copilot Actions and Copilot Vision | Manus; Microsoft | Not found | Not found | Check before listing them |

## 4. Where Mickey stands against all of them (only what the repo and site already support)

**Stronger or different:**
- Voice and screen together, on **Windows and Linux** (Mac port in review).
- A safety gate: asks before it deletes, sends, pays or overwrites; Esc stops everything.
- Any model, including one on your own computer.
- A measured experiment, "muscle memory" (about 2.9 s to 0.67 s on one click, one laptop, off by default).
- Apache-2.0, with a cursor and disc design of its own.

**Behind:**
- 10 stars against 28,009 (Freefall) and tens of thousands for the older projects.
- Early alpha, no installer or release yet, speech experimental, most model providers untested.
- No benchmarks yet (marked "coming soon").

## 5. What I suggest changing on the site and README (not done; say if you want it)

1. Replace the three-column table with a wider "Compare" section: Mickey, Freefall, Opendive, UI-TARS-desktop, Claude Computer Use, Skydive, each from GitHub's API or a dated source.
2. Swap the "Public since" row for **"Repository created"** with GitHub's dates, and add one plain sentence: *"Mickey's repository was created on 5 Dec 2026 (GitHub), before Skydive launched and before Freefall's repository."*
3. Keep "Not checked" for any cell we cannot verify, and date every row.
4. A new page, "Open-source computer-use agents compared", so a visitor searching for "computer use agent open source" finds a fair, dated list in which Mickey is one entry, not the winner.
