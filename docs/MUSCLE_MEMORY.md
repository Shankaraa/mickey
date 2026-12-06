# Muscle memory 🧪

*Experimental. Phase 1 (learning) is in. Nothing is clicked from memory yet.*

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
| **Learn** | Every verified click on a plain control updates its reflex: where it sits (measured from the nearest window edges, so a top-right Close button stays "top-right" when you resize), its size, and a 64-bit fingerprint of its pixels. | ✅ phase 1 |
| **Get hot** | A control is *hot* only after about five clean uses in a row, in the same place, with the same look, and with at least 95% success. | ✅ phase 1 |
| **Forget** | If the control moves or is redrawn, the count starts again at once. Every use shrinks the weight of older ones (×0.9). | ✅ phase 1 |
| **Fire** | For a hot control, grab only a small patch of screen. If the fingerprint matches, click. If not, fall back to the careful path. | 🌠 phase 2 |
| **Check** | Right after, check the expected effect. If it failed, the reflex weakens. | 🌠 phase 2 |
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

## Safety rules (not optional)

- **Never** for anything the safety gate calls destructive (delete, send, pay...), and never for a name that looks like
  a secret.
- **Never** for text fields. Only clicks on plain controls.
- It stores geometry, a hash of brightness differences (it can't be turned back into a picture), and the control's
  redacted name. Never typed text. Never a screenshot.
- When a reflex fires (phase 2), the safety gate, the kill switch and the audit log all still apply, and the result is
  still checked.
- See it, wipe it: `mickey reflex` lists what has been learned, `mickey reflex forget <app>` wipes an app's reflexes.

## Try it

```
python -m mickey reflex            # every app: controls seen, which are hot
python -m mickey reflex notepad.exe
python -m mickey reflex forget notepad.exe
```

The code is `mickey/memory/reflex.py`, with tests in `tests/test_reflex.py`.

## Help wanted

Phase 2 is the interesting one: the small-patch check, the fast click, and a benchmark that proves it's faster *and*
never fires on the wrong thing. If you like measuring, UI automation, or computer vision, this is a great place to
start. Open a Discussion or an issue and say hello.
