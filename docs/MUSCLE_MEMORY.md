# Muscle memory 🧪

*Experimental. Phases 1 and 2 are in: Mickey learns reflexes, and can use them, if you turn it on with `MICKEY_REFLEX=1`. It is off by default.*

When you reach for the TV remote in a dark room, you don't think. Your hand already knows where it is. A blind person
finds a walking stick the same way. A first-person-shooter player flicks to a target before the brain has finished
"deciding". That isn't reasoning. It's **muscle memory**: a very familiar movement that has become a reflex.

Mickey today is the careful kind of helper. Every step it reads the whole screen, finds the button *by meaning*
("the Close button"), then clicks. That's right for a new app. It's wasteful for a button that has been in the same
corner a thousand times.

## The idea

A **reflex** remembers *where* a control is and *how it looks*, so that one day Mickey could use a very familiar
control the way a hand finds a remote: with a quick glance, not a full read of the screen.

| Step | What happens | Status |
|---|---|---|
| **Learn** | Every verified click on a plain control updates its reflex: where it sits (measured from the nearest window edges, so a top-right Close button stays "top-right" when you resize), its size, the window titles it was seen in, and a compact fingerprint of how it looks. | ✅ phase 1 |
| **Get hot** | A control is *hot* only after about five clean uses in a row, in the same place, with the same look, and with at least 95% success. | ✅ phase 1 |
| **Forget** | If the control moves or is redrawn, the count starts again at once. Every use shrinks the weight of older ones (×0.9). | ✅ phase 1 |
| **Fire** | For a one-step task that names a hot control ("click Save"), grab only a small patch of screen where the control should be. If it looks the same as always, click. If not, hand back to the careful path. | ✅ phase 2, opt-in |
| **Check** | Right after, check with another small patch (the control changed, the window title changed, or another window came forward). If it can't confirm, it says so, weakens the reflex and **never clicks again on its own**. | ✅ phase 2 |
| **Chunks** | Short sequences that become one reflex ("open menu → Save As → type the name"), checked at each step. Like pressing the AC remote *because* you thought "too warm". | 🌠 phase 3 |
| **Aim** | Tiny corrections that make repeated clicks more exact, like practising aim in a shooter. | 🌠 phase 4 |

## Is it worth it? We measured

On a real Windows app (Calculator, 82 accessibility elements), on one laptop:

| What | Time |
|---|---|
| Reading the whole screen (every step does this, and again to verify) | about **660 ms** (first read 1.2 s), almost all of it the accessibility tree |
| Grabbing a small patch around one control | about **90 ms** |
| Learning a reflex (phase 1), once warm | under **1 ms**; the first step of a session pays about 27 ms once |

A step reads the screen twice, so reading alone is about 1.3 s per step, before any model call. A reflex that checks one
small patch before and after could cost about 0.2 s. That's the prize. It's one machine and one app, so please measure
yours: `python -m mickey reflex` after some runs, and tell us what you find.

## Phase 2 on a real app

Windows Calculator, the "Open Navigation" button, on one laptop, after seven normal runs had made it a hot reflex:

| | Careful path | Reflex |
|---|---|---|
| Time for "click Open Navigation" | about **2.9 s** | about **0.67 s** |
| Full reads of the screen | 3 | **0** |
| Confirmed it worked | 7 of 7 | 3 of 3 |

About four times faster, with one patch before and one after instead of three full reads. One laptop, one app: it shows
the idea works, it doesn't prove a number for your machine. Try it yourself:

```
set MICKEY_REFLEX=1            (Windows)   |   export MICKEY_REFLEX=1   (Linux)
python -m mickey do "click Save"            # after it has clicked Save several times, and it worked each time
python -m mickey reflex                     # READY = would fire; HOT = used a lot but not detailed enough
```

A telling result from the same experiment: Calculator's digit keys never became reflexes. Clicking "Five" changes
only the display, so Mickey often couldn't confirm the click, and a control that isn't confirmed 95% of the time is not
allowed to become a reflex. That is the rule working, not a bug.

## When it will, and won't, fire

It fires only if **all** of these are true, and otherwise the careful path runs as normal (nothing has been clicked):

- `MICKEY_REFLEX=1` is set, and the task is a plain one-step click ("click", "press" or "open" a named control)
- exactly **one** hot reflex has that name in this window, and this window's title is one it was learned under
- it's a button, menu item, tab or link (never a checkbox, a text field, or anything that a second click would undo)
- the window is in front, and the small patch looks the same as it always did. A fingerprint that is mostly flat can
  never fire, so a cover of one flat colour can't pass for the control
- the safety gate says a plain "allow" and the kill switch hasn't been pressed

## Safety rules (not optional)

- **Never** for anything the safety gate calls destructive (delete, send, pay...), and never for a name that looks like
  a secret.
- **Never** for text fields. Only clicks on plain controls.
- It stores geometry, a hash of brightness differences (it can't be turned back into a picture), and the control's
  redacted name. Never typed text. Never a screenshot.
- When a reflex fires, the same safety gate, kill switch and audit log apply, and the result is still checked. Anything
  but a plain "allow" from the gate hands back to the careful path.
- After it clicks, it **never retries**. If it can't confirm the click, or an error happens, it reports that and stops:
  a second click could undo the first, and only the careful path should decide that.
- See it, wipe it: `mickey reflex` lists what has been learned, `mickey reflex forget <app>` wipes an app's reflexes.

## Try it

```
python -m mickey reflex            # every app: controls seen, which are hot
python -m mickey reflex notepad.exe
python -m mickey reflex forget notepad.exe
```

The code is `mickey/memory/reflex.py`, with tests in `tests/test_reflex.py`.

## Help wanted

Phase 3 (chunks, short sequences that fire as one) and a benchmark on more apps are open. If you like measuring, UI
automation or computer vision, try phase 2 on an app you use and tell us what fired, what didn't, and whether it ever
clicked wrong (it shouldn't). Open a Discussion or an issue and say hello.
