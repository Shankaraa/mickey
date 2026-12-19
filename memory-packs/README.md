# Memory packs: Mickey's shared memory

A pack is what Mickey learned about an app, written as a file anyone can read, check and install. Install one and
Mickey's first visit to that app feels more like its tenth.

**This library is empty today, and that is the point of this page: it is yours to fill.** Nothing here is faked.

## Use a pack
```
mickey cards verify memory-packs/notepad.exe.json     # check it first (it also runs automatically on install)
mickey cards import memory-packs/notepad.exe.json
```
Imported cards only *suggest*. A card is trusted on your machine after the control has worked for you a few times, and a
pack can never lower the safety gate, run anything, or make a risky control look safe (Mickey decides risk from the
control's name, not from the file).

## Share what Mickey learned on your machine
```
mickey cards pack notepad.exe notepad.exe.json        # or: mickey cards pack all mine.json
```
1. **Open the file and read it.** It holds control names, what they did, and what usually came next. It never holds what you
   typed, window content, file names, paths, e-mail addresses or numbers (digits are masked).
2. Run `mickey cards verify notepad.exe.json`. It must say OK.
3. Put the file in this folder and open a pull request. CI runs the same check on every pack in the folder.

Packs are shared as **CC0** (public domain). By sending one you agree anyone may use it.

## What is not shared, and why
Muscle-memory *reflexes* (how a control looks on your screen) stay on your machine. They depend on your screen scale,
theme and app version, so each machine learns its own. See [docs/SHARED_MEMORY.md](../docs/SHARED_MEMORY.md).
