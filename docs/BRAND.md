# Mickey's brand

Mickey's mark is **a brown guitar pick with an M**. A pick is the small thing you hold to make something play, and Mickey is
the small thing that does the clicking and typing while you stay in charge. It points at one spot, so it works as a
pointer. The M is hand-drawn, and the yellow circle behind it is the pick's single point of light.

The mouse (the pixel mascot in `assets/mascot/`) is Mickey's **character**, used in stories, stickers and fun. The pick is
his **mark**: the app icon, the state icons, the on-screen pointer, the README header, the social card.

## The mark

| Part | Value |
|---|---|
| Pick brown | `#B07A58` |
| Light edge | white at 20 %, on the left |
| Circle gold | `#FFCE54` |
| M ink | slate `#434A54` |

- The point is up. At every size the point is the first thing you see, so the on-screen pointer can rest it exactly on a target.
- Do not recolour the pick, rotate it, add effects other than the soft shadow, or put text over it.
- Smallest size: 24 px (state icons) or 16 px (the `.ico` file). Below about 40 px the M becomes a small dark mark in a gold dot, and that is fine.
- Give it clear space of about a quarter of its width.

## States: one pick, one badge

The pick never changes. A small round badge in the bottom-right says what Mickey is doing, so colour is never the only signal
(every state also has words in the overlay).

| State | Badge | Colour |
|---|---|---|
| idle | none | |
| listening | sound bars | gold |
| thinking | three dots | cream |
| acting | play arrow | gold |
| asking / confirm | exclamation mark | orange `#FF8A4C` |
| done | tick | green `#4CC38A` |
| stopped | square | grey |
| error | cross | red `#E85A5A` |
| locked | padlock | orange |

## The interface palette

Dark surfaces use warm greys with **gold** (`#FFCE54`) as the accent and dark text on gold buttons. Light surfaces use the pick's own
brown (`#8A5A3C`) with white text. The values are in `mickey/ui/theme.py`. The orange warning colour is kept clear of
the gold on purpose, so "working" and "needs you" never look alike.

## The pointer

The on-screen companion is the pick, 64 px, with a soft shadow. It flies to each target a moment before Mickey acts
(`mickey/ui/companion.py`). The ask and done states carry the same badges as above.

## Building it

Everything that shows the pick is generated from two files in `assets/brand/` (`pick.svg` and `m-source.png`):

```bash
python assets/build/make_brand.py
```

That rebuilds the app icon, every state icon, the pointer sprites, the README banner and the social card. Change the
artwork and run it again. The generated PNGs are what ships; nothing in this script runs when Mickey does.

## Where the artwork comes from (please read before a launch)

This is the part to settle before Mickey is promoted widely, because a logo should be clearly ours:

- **The pick's outline** was traced from an SVG Repo icon (`guitar-pick-plectrum.svg`). SVG Repo licences differ from icon to
  icon, and the licence of that one has not been checked. If it is not clearly permissive, redraw the outline.
- **The M** is from `m-source.png`, supplied by the maintainer. Where it came from, and the right to use it, still need to be
  written down here.
- The mouse mascot and its art are original (see [`CREDITS.md`](../CREDITS.md)).

Until both are settled in writing, treat the mark as a working draft.
