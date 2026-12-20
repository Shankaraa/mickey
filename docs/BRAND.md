# Mickey's brand

**Say it. Mickey does it.**

Mickey's mark is **a brown guitar pick with an M, leaning a little to the left**. A pick is the small thing you hold to
make something play. Mickey is the small thing that does the clicking and typing while you stay in charge. It points at
one spot, so it works as a pointer, and the lean makes it read like one. The M is hand-drawn, and the yellow circle
behind it is the pick's single point of light. The word "Mickey" is lettered in the same brush style (`assets/build/wordmark.py`).

The pick is the whole identity: the app icon, the state icons, the on-screen pointer, the README, the social card and the
animation. The earlier pixel-mouse artwork has been removed from the repository (it remains in git history) and is not part of the brand.

## The mark

| Part | Value |
|---|---|
| Pick brown | `#B07A58` |
| Light edge | white at 20 %, on the left |
| Circle gold | `#FFCE54` |
| M ink | slate `#434A54` |
| Lean | 8 degrees to the left (`TILT` in `assets/build/make_brand.py`) |

- The point is up and a little left. At every size it is the first thing you see, so the on-screen pointer rests it exactly on a target.
- Do not recolour the pick, change the lean, add effects other than the soft shadow, or put text over it.
- Smallest size: 24 px (state icons) or 16 px (the `.ico`). Below about 40 px the M becomes a small dark mark in a gold dot, and that is fine.
- Give it clear space of about a quarter of its width.

## Colour

| Name | Value | Used for |
|---|---|---|
| Night | `#141012` to `#3A261C` | dark backgrounds, a warm gradient |
| Gold | `#FFCE54` | the accent on dark, buttons, highlights, the frame round the window being driven |
| Pick brown | `#B07A58` | the mark; the accent on light backgrounds is a deeper `#8A5A3C` |
| Cream | `#F6F1EB` | text on dark |
| Paper | `#F7F3EE` | light backgrounds |
| Orange | `#FF8A4C` | "needs you": a question, an OK, a safety stop. Kept clear of the gold on purpose |
| Green / Red | `#4CC38A` / `#E85A5A` | done / error |

The app's own interface uses the same values (`mickey/ui/theme.py`): gold on dark, brown on light, dark text on gold buttons.

## Type and voice

- **Headlines** are set heavy and tight (Segoe UI Black in the drawn images). Body text is regular weight. In the app, system fonts.
- **Say what it does, in plain words.** Short sentences. No jargon, no hype. "Say it. Mickey does it." "Any model. You stay in charge."
- **Never claim more than works today.** The README's "works today / experimental / vision" marks apply to every image and caption too.

## States: one pick, one badge

The pick never changes. A small round badge in the bottom-right says what Mickey is doing, so colour is never the only signal
(every state also has words in the overlay).

| State | Badge | Colour |
|---|---|---|
| idle | none | |
| listening | sound bars | gold |
| thinking | three dots | cream |
| acting | play arrow | gold |
| asking / confirm | exclamation mark | orange |
| done | tick | green |
| stopped | square | grey |
| error | cross | red |
| locked | padlock | orange |

## The pointer

The on-screen companion is the pick, 64 px, with a soft shadow. It flies to each target a moment before Mickey acts
(`mickey/ui/companion.py`) and carries the same badges for "needs you" and "done".

## The pictures, and what they are

| File (`assets/brand/`) | What it is |
|---|---|
| `hero.png` | The README header and the launch image. 1600 x 800. |
| `social-preview.png` | The GitHub social card. 1280 x 640. |
| `hook.gif`, `hook.webp` | A looping animation, about 8 seconds: the pick drops in, "Mickey" is drawn on stroke by stroke, then a request becomes three clicks. |
| `how-it-works.png` | The five steps, on paper. |
| `logo-dark.png`, `logo-light.png` | The mark with the brush lettering of "Mickey", for dark and light backgrounds. |
| `mark-1024.png` | The mark alone. |

**These are illustrations, drawn from code, and the README says so under each one.** The app window in them is drawn, not a
real program, and the pointer path is scripted. Do not present them as a screen recording or as a measurement. A real
recording needs a real task on a real app, with the model that was used named in the caption.

## Building it

```bash
python assets/build/make_brand.py     # app icon, state icons, pointer sprites
python assets/build/make_promo.py     # hero, social card, how-it-works, logos, animation (uses wordmark.py for the lettering)
```

The inputs are `assets/brand/pick.svg` and `assets/brand/m-source.png`. Change the artwork and run both again. The generated
files are what ships; nothing in these scripts runs when Mickey does. (`assets/build/` is covered by the generic `build/` rule
in `.gitignore`, so new files there need `git add -f`.)

## Where the artwork comes from

The maintainer has confirmed that the artwork is open: free for the project to use and for others to use and share. The pick's
outline began as a traced SVG Repo icon, and the M was supplied by the maintainer. If a licence question ever comes up, the
source files are `assets/brand/pick.svg` and `assets/brand/m-source.png`, and either can be redrawn without changing anything else.
