# Mickey Lab: research notes

Ideas and findings that are not built yet. Each entry says what is known, what is a guess, and what to check next.
Nothing here is a promise or a claim for the README.

---

## 1. Several Mickey cursors at once (multi-cursor), and NVIDIA NOCA

**Question:** can Mickey spawn several cursors, each doing its own task, using NOCA?

**Short answer:** not as several real pointers on one Windows desktop, with NOCA or without it.

### What is known
- Windows has one system pointer per desktop session. There is no built-in multi-pointer feature.
- NOCA's computer controller sends real mouse and keyboard input into one desktop. Mickey's NOCA backend makes one
  `act` call at a time against one screen state, and NOCA refuses an action if that state is stale or focus moved. Two
  agents sharing one controller would fight over the same pointer and invalidate each other's state.
- Linux on X11 does have real multiple pointers (XInput2 "master pointers"), but that is a Linux feature, not NOCA's.

### What is possible (ordered by effort)
1. **Parallel work with no pointer.** Press buttons through UI Automation (the NOCA backend's `MICKEY_NOCA_SEMANTIC=1`).
   Nothing moves, so one task can work in a background window while the real pick does something else.
   Limits: only controls that expose a "press" action; no drag, no reliable scroll or typing.
2. **Several picks on screen, one hand.** Draw one pick per sub-task (own rim colour, own capsule), and let a scheduler
   hand the single real pointer to one task at a time, fast enough to feel parallel. Mostly visual. Needs a lock so two
   tasks never use the pointer at once. Reuses the existing pick design only (no new UI).
3. **True parallel pointers: one desktop per agent.** Each agent gets its own Windows session, Windows Sandbox or VM,
   each with its own NOCA controller on its own port; Mickey holds one NOCA client per desktop. The only real
   multi-cursor on Windows. Heavy, and those agents cannot touch the user's real desktop.

### Suggested first step
Option 1 plus the scheduler from option 2. No extra machines needed.

### Not verified (check before relying on any of this)
- Whether a NOCA controller can run as several instances on one machine (ports, credentials, display selection).
- Whether NOCA's API has any notion of more than one pointer.
- How state ids behave when two clients observe the same display.
Read NOCA's source and API docs (github.com/NVIDIA/NOCA) to settle these.

### Related
- `docs/noca.md` (the optional NOCA backend, PR #34)
- Safety: the kill switch and mouse lock assume one pointer. A multi-cursor design needs a per-task stop as well as the
  global one, and the confirmations and the 4-digit code for close/delete must name which task is asking.

---

## 2. Hand gestures with the third eye ("air touch")

**Idea:** the third eye's camera also reads the hand: open palm = stop, swipe = scroll, pinch = click what you look at.

### Built (first slice, untested on a real hand so far)
- `mickey/hands.py`: MediaPipe hand landmarks (21 points) turned into events by plain geometry, tested without a camera.
  Open palm held still 0.5 s = stop. Hand swiped up/down quickly = scroll. Pinch = click.
- The pinch never clicks the raw gaze point. The gaze (about 250 px accurate) picks the nearest named control from the
  window's own control list, and the click goes through the normal safety gate. If the gate says anything but "allow",
  Mickey does not click and says so at the pointer.
- Stop works even while Mickey is busy. Scroll and click wait while Mickey is working.
- Second model (7.8 MB), downloaded once and checked against a pinned SHA-256. If it fails, the eye keeps working and the
  bar says the hands are off. Turn the hands off with `ui.hand_gestures = false`.

### Decided NOT to build: pointing at the screen as a touch screen
- One webcam cannot judge how far a fingertip is from the screen, and where you point is less accurate than where you look.
- Holding an arm up tires within a minute, and talking with your hands would cause false triggers.

### To measure before claiming anything
- False triggers per hour of normal typing and talking with the hands in view.
- Palm-stop and pinch reliability by lighting and distance.
- How often the nearest control to the gaze is the one the person meant (the real accuracy of look-and-pinch).

### Open ideas
- Thumbs up / down for Mickey's yes/no questions (never for the close/delete code, which stays a number).
- Pick feedback when a gesture is recognised (rim flash), reusing the existing LED pick, no new UI.

---

## 3. Mickey One: our own small model (planned, not started)

**Idea:** fine-tune a small model on Mickey's own kind of work and publish it as **Mickey One**. No base model, data set or
licence has been chosen, and nothing has been trained.

**Its job:** turn what was said, plus the list of controls on screen, into the next actions, on the user's own computer.
The instant commands stay as they are: they need no model and are faster than any model can be.

### Order of work
1. **Offline test, 100 commands.** No network and no model, only speech recognition: move, click, open that folder, go in,
   delete, type by voice. Shows what needs no model at all.
2. **Long-task test, 100 tasks, with today's model.** Each is a series of actions given one after another, for example a long
   run of sums, or filling a spreadsheet by voice point by point until the tally is right, without touching the computer.
3. **Fine-tune on what is left:** the steps where 1 cannot help and 2 is slow or wrong.
4. **Run 1 and 2 again** with Mickey One in place of today's model, and publish both sets of numbers.

### Measured for every command and task
- Time from the end of speech to the first action, and to the finished result.
- Right or wrong, checked in the app itself, never from what Mickey says it did. Also: stuck, or asked for help.
- Model calls, and whether anything left the computer.

### To settle before training
- Training data must be written for the purpose or given by people who agreed. Nobody's screens, speech or history are used.
- The outputs of some hosted models may not be used to train another model. Check the terms before using any as data.
- The base model's licence must allow publishing a fine-tuned version.
- Test tasks stay out of the training data, or the score means nothing.
