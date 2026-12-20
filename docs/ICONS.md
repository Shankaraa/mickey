# Mickey's icons (and how designers can add more)

Mickey's mark is a brown guitar pick with an M (see [`BRAND.md`](BRAND.md)). The app's state icons, the window icon and
the on-screen pointer are the pick with a small badge, built from one design by
[`assets/build/make_brand.py`](../assets/build/make_brand.py). **Mickey the pixel mouse is the mascot**, and his art is
kept in [`assets/mascot/`](../assets/mascot) (his old state icons are in `assets/mascot/states/`).
**We would love more Mickey-the-mouse art from people who draw** (moods, seasons, stickers). You do not need to write
any code. Note that the mouse is no longer what the app's own icons show.

## What exists today

Nine state icons, one for each thing Mickey can be doing. They live in
[`mickey/ui/icons/`](../mickey/ui/icons) and are shown by the overlay in `mickey/ui/overlay.py`.

| Icon | Shown when |
|---|---|
| `idle` | Ready, waiting for you |
| `listening` | The command bar is open and Mickey is listening (mic in hand) |
| `thinking` | Working out a plan (also used while you review it) |
| `acting` | Clicking and typing for you |
| `asking` / `confirm` | Needs an answer or an OK from you |
| `done` | Finished (also the "unlocked" icon) |
| `stopped` | You stopped him |
| `error` | It didn't work |
| `locked` | The mouse is locked (a padlock in his hands) |

There is also `mickey.ico` and `mickey_256.png` for the app and taskbar icon. A preview of the whole set is in
[`assets/icons-preview-dark.png`](../assets/icons-preview-dark.png) and
[`assets/icons-preview-light.png`](../assets/icons-preview-light.png).

## Ideas we'd love (pick one, or bring your own)

- A **Linux, Windows or macOS app icon** that looks great at 16, 32 and 48 px
- Moods: sleepy, excited, surprised, shy, proud, sneezing, eating cheese
- Seasonal Mickeys (Diwali, Christmas, Halloween, Lunar New Year)
- A **light-theme** version where the white gloves stand out more
- **Smart TV and phone** icon shapes (square, round, adaptive), for when Mickey reaches Android
- A sticker pack, an emoji set, a loading animation, a favicon

## The look (please keep it consistent)

- **Pixel art**, drawn on a 40 × 40 grid, shown with nearest-neighbour scaling (no blur, no anti-aliasing on the art).
- **Palette:** the mouse is cocoa brown (`#B07E60` fur, `#92624A` shade, `#3C221E` outline), cream belly `#F4E2CE`,
  pink ears and feet `#FA8C96`, **white gloves with a teal cuff** `#3CD2BE`, and a teal cable tail with a plug.
  Other colours (notes, hearts, sparkles) should be soft and few.
- **Every Mickey has:** round ears with pink insides, big glossy eyes, blush cheeks, a tiny computer-mouse nose
  (pink, with a teal scroll bead), white gloves, a cable tail. Keep those and he stays Mickey.
- **Cute, never creepy or edgy.** If you wonder whether it is too much, it probably is.
- **Original only.** No Disney or other characters, no fan-art of existing mascots, no AI-generated images you do not
  have the right to share.

## How to contribute

1. Make your icon as a transparent PNG at 40 × 40 (and optionally 80 × 80, the same art at 2x).
2. Open a pull request that adds it to `assets/icons-contrib/` (or open an
   [Icon contribution issue](../../issues/new?template=icon_contribution.yml) with the file attached first, if you
   would like feedback before you finish).
3. Say which state or idea it is for, and that **you made it and agree to share it under the project's license**.
4. We review it kindly. If it fits the style, we add it to the app and credit you in [`CREDITS.md`](../CREDITS.md).

The icons are generated from code by [`assets/build/make_icons.py`](../assets/build/make_icons.py) using the mascot in
[`assets/build/cocoa.py`](../assets/build/cocoa.py). Hand-drawn art is just as welcome as code. If you want to make a
new pose in code, copy one of the `pose_*` functions in `cocoa.py`.

## For developers: using an icon

```python
from mickey.ui import iconset
img = iconset.for_state("done", 32)      # a tkinter PhotoImage, or None if it can't be shown
```

Always keep a text fallback: a missing icon must never break the app. `tests/test_icons.py` checks that every state
has an icon at every size.
