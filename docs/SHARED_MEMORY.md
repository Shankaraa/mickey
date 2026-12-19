# Shared memory: a memory the whole world can contribute to 🧪

Muscle memory makes *your* Mickey faster at *your* apps. Shared memory lets what one Mickey learned help every Mickey.

## What transfers and what does not

| Kind of memory | Shared? | Why |
|---|---|---|
| **Button cards**: what each control does, what usually comes next, how risky it is | **Yes**, as a memory pack | It is about the app, not your screen |
| **App maps** (which screen leads to which) | Planned | Same reason; needs the same checks as cards |
| **Reflexes** (the pixel look behind "click without reading the screen") | **No** | They depend on your scale, theme, fonts and app version. A copied one would be wrong or, worse, almost right |
| What you typed, window content, file names, paths, e-mails, numbers | **Never** | Masked at the source and refused again by the verifier |

So a pack does not make Mickey click blind. It makes Mickey *know*: "Save As opens a dialog with a File name field", so it can
check its own work on the first try and plan with fewer wrong turns. Muscle memory (the glance-and-click speed-up) is then
earned locally, quickly, because the card already says what a good click looks like.

## Why this is safe to open up
A shared file is where something bad could hide, so the rules are strict and tested:

- **Data, never instructions.** Installing a pack cannot run anything and cannot lower the safety gate.
- **A suggestion until it works for you.** Imported cards are capped below the trust level. They become trusted only after the
  control behaves the same way on your machine.
- **A file cannot call a risky control safe.** The control's own name decides, and a file can only make a card riskier.
- **Strict verifier** (`mickey cards verify`, run on install and in CI on every contributed pack): refuses e-mail addresses, web
  addresses, paths, file names, phone numbers, secrets, control characters, oversized files, bad checksums, a license other
  than CC0, and text that reads like an instruction to the model ("ignore previous instructions", "do not ask for confirmation").
- **All or nothing.** If anything in a pack fails, nothing is installed.
- **Reviewable.** A pack is one readable JSON file. Open it and read it.

## What we still need (be honest)
- **Real packs.** The library starts empty. The first useful ones will come from people using Mickey on common apps
  (Notepad, Paint, Calculator, Excel, VS Code, a browser) on different versions of Windows and Linux.
- **Version awareness.** Apps change. Packs should say which app version they were learned on, and Mickey should weigh older packs less.
- **Reputation.** A way to see how many people's Mickey confirmed a pack worked. For now, review by hand.
- **App maps and recorded tasks** as packs, with the same verifier.
- **Whether it really helps.** We will measure it: steps and model calls with and without a pack, on the same task.

## Try it
```
mickey cards pack all mine.json
mickey cards verify mine.json
mickey cards import mine.json
```
