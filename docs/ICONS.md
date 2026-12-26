# Mickey's icons

Mickey's mark is a black-glass guitar pick with a white M on its lens (see [`BRAND.md`](BRAND.md)). The app's icons are
that one pick with the lens doing the talking, so every state looks like Mickey and says what it is doing.

## What exists

Nine state icons at four sizes, the window and taskbar icon, and the on-screen pointer. They live in
[`mickey/ui/icons/`](../mickey/ui/icons), are shown by the overlay in `mickey/ui/overlay.py`, and are drawn by
[`mickey/ui/pickface.py`](../mickey/ui/pickface.py) (built into files by [`assets/build/make_brand.py`](../assets/build/make_brand.py)).
The pick is always the same; **what changes is the lens**.

| Icon | Shown when | On the lens |
|---|---|---|
| `idle` | Ready, waiting for you | the M |
| `listening` | The command bar is open and Mickey is listening | four bars (they move with your voice on the pointer) |
| `thinking` | Working out a plan (also while you review it) | a ring (it turns on the pointer) |
| `acting` | Clicking and typing for you | the M |
| `asking` / `confirm` | Needs an answer or an OK from you | "!" on an orange lens |
| `done` | Finished (also the "unlocked" icon) | a tick on a green lens |
| `stopped` | You stopped him | a square |
| `error` | It didn't work | a cross on a red lens |
| `locked` | The mouse is locked | a padlock on an orange lens |
| `fast` | A practised reflex fired | a bolt on a blue lens |
| `eye` | The third eye is on | an eye on a teal lens |

## Changing or adding one

The icons are generated, so change the code, not the PNGs:

1. Add the face to `_glyph` in `mickey/ui/pickface.py` (a shape drawn from the disc's centre and radius) and to `FACES`.
2. Add the state's name to `STATES` in `assets/build/make_brand.py`, and to `NAMES` and `FOR_STATE` in `mickey/ui/iconset.py`.
3. Run `python assets/build/make_brand.py`. `tests/test_pickface.py` checks that every face is different and stays inside the lens, and
   `tests/test_icons.py` that every state has an icon at every size.

Please open an issue first for anything that changes the mark itself: its shape, colour or lean. Those rules are in
[`BRAND.md`](BRAND.md). Pull requests that add a face, make one read better at 24 px, or improve the build script are very welcome.

## For developers: using an icon

```python
from mickey.ui import iconset
img = iconset.for_state("done", 32)      # a tkinter PhotoImage, or None if it can't be shown
```

Always keep a text fallback: a missing icon must never break the app.
