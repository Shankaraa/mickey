# Tests on real hardware

Mickey's test suite runs on a simulated desktop. That proves the logic, not that a real screen, mouse, microphone and
window manager behave the same. This page is the honest record of what has been tried on **real** machines, and what
hasn't. If you run any of these on your machine, add a row (see the end).

Legend: ✅ worked on real hardware · ⚠️ worked with a problem (described) · ❌ failed · ⬜ not tried yet

## Windows 11 (2026-12-16)

Machine: Windows 11 Pro 10.0.26300, Python 3.13.11, Tk 8.6, 1920×1080 at 150% scaling (so Tk sees 1280×720). No
microphone path was available to this test run. No cloud model was used in any test below: nothing left the machine.

| What | Result | What was actually observed |
|---|---|---|
| `mickey doctor` | ✅ | Accessibility, screenshots, mouse and keyboard control, cursor shape, physical input monitor and global hotkey all reported working; OCR engine RapidOcr found. |
| **Dry run** (`mickey dry-run`) on the real screen | ✅ | Against a real window, planning "click Close" found the window's real Close button at (633, 214), the centre of its real rectangle (598,196)-(669,232), in 66 ms, labelled "matched on screen". **0 input calls reached the platform and the window stayed open.** The planner was the scripted stand-in (no language model); screen reading, target location and the block were real. |
| Companion pointer (the pick) | ✅ | Seen on the real Windows screen in a live overlay run: it flies to each target, parks just below-right of it with its point on the target, shows an orange "!" badge on a confirmation and a green tick when done. Drawn with per-pixel alpha and click-through. Flight times with the new sprites were not measured separately. |
| Listening pill and level meter | ✅ | Real overlay window: Mickey's listening icon, the text and a moving meter (amber at a loud peak); the meter hides when the pill hides. |
| Bar filled with what was heard | ✅ | The bar opened at the pointer with the text already in the entry. |
| Spoken replies | ✅ | The Windows built-in voice spoke, the newest sentence cut the older one, and the background process exits in about 60 ms with exit code 0. |
| One-line installer (`install.ps1`) | ✅ | Installed a locally built release into its own virtual environment; `mickey --version` ran from the new `bin\mickey.cmd`. A wheel with one byte appended was **refused** with a checksum mismatch and nothing was installed. (Run against a local `file://` release; the real GitHub release doesn't exist until the first tag.) |
| Hold-to-talk with a real microphone | ⬜ | Needs `faster-whisper` and `sounddevice` and someone at a microphone. Everything but the microphone and the speech model is tested with fakes. |
| Voice stops when you stop talking (real voices, quiet and noisy rooms) | ⬜ | Same. Tested on synthetic audio only. |
| Other languages (accuracy with real speakers) | ⬜ | Same. The language layer is tested with a fake model. |

### Finding for Workstream 1 (perception): Tk buttons have no name

Reading a plain Tkinter window on Windows 11, Mickey sees the title-bar buttons by name (Minimise, Maximise, Close) but
the window's own **"Save" button comes back with an empty name** from UI Automation (`button` at 434,272 with `''`), and
the OCR tier did not add "Save" to the list. So "click Save" can't be matched by name in a Tk app. Worth checking whether
OCR is meant to fill this in (it was installed and working per `doctor`) and why it didn't here. Not touched by the
product workstream.

## Ubuntu on X11

⬜ Not tried by this workstream yet. A GNOME/X11 report is in the repository history (pull request #22, the overlay keyboard
focus fix) but it is not a run of the checks above. Needed: `doctor`, dry run, companion, hold-to-talk toggle mode,
`install.sh` end to end.

## Wayland

⬜ Not tried. Known: the mouse lock cannot work, the global hotkey needs a desktop shortcut for `mickey toggle`, and the
cursor position is unreadable, which is why the kill switch needs the input group there.

## macOS

⬜ Not supported yet.

## Add your results

**Microphone, voice and languages:** run `mickey voice-check` (needs `pip install -e ".[voice]"`) in a quiet room and again in a
noisy one, with your own voice and accent, and paste its report. It shows how loud you are, how quiet the room is, whether anything
clipped, and when speech started and stopped. The audio stays in memory and is never sent anywhere.

Open a pull request that adds a section here with: the OS and version, Python version, display scaling, what you ran
(the command), and what you saw, in the style above. Say what was simulated and what was real. A ❌ is as valuable as a ✅.
