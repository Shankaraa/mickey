# Mickey's icons

Mickey's mark is a brown guitar pick with an M (see [`BRAND.md`](BRAND.md)). The app's icons are that one pick with a
small badge, so every state looks like Mickey and says what he is doing.

## What exists

Nine state icons at four sizes, the window and taskbar icon, and the pointer. They live in
[`mickey/ui/icons/`](../mickey/ui/icons), are shown by the overlay in `mickey/ui/overlay.py`, and are built from the
single design by [`assets/build/make_brand.py`](../assets/build/make_brand.py).

| Icon | Shown when | Badge |
|---|---|---|
| `idle` | Ready, waiting for you | none |
| `listening` | The command bar is open and Mickey is listening | sound bars |
| `thinking` | Working out a plan (also while you review it) | three dots |
| `acting` | Clicking and typing for you | play arrow |
| `asking` / `confirm` | Needs an answer or an OK from you | exclamation mark |
| `done` | Finished (also the "unlocked" icon) | tick |
| `stopped` | You stopped him | square |
| `error` | It didn't work | cross |
| `locked` | The mouse is locked | padlock |

The pointer sprites (`cursor_busy`, `cursor_ask`, `cursor_done`) are drawn by the same script.

## Changing or adding one

The icons are generated, so change the script, not the PNGs:

1. Edit `STATES` and `_badge` in `assets/build/make_brand.py`. A state needs a badge colour and a simple glyph.
2. Run `python assets/build/make_brand.py`.
3. Add the state's name to `NAMES` and `FOR_STATE` in `mickey/ui/iconset.py`. `tests/test_icons.py` checks that every state has an icon at every size.

Please open an issue first for anything that changes the mark itself: its shape, colour or lean. Those rules are in
[`BRAND.md`](BRAND.md). Pull requests that add a state, fix a badge that is hard to read at 24 px, or improve the build
script are very welcome.

## For developers: using an icon

```python
from mickey.ui import iconset
img = iconset.for_state("done", 32)      # a tkinter PhotoImage, or None if it can't be shown
```

Always keep a text fallback: a missing icon must never break the app.
