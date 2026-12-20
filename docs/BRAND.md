# Mickey's brand

**Meet Mickey. Say it. Mickey does it.**

Mickey's mark is **a brown guitar pick with an M, leaning a little to the left**. A pick is the small thing you hold to
make something play. Mickey is the small thing that does the clicking and typing while you stay in charge. It points at
one spot, so it works as a pointer, and the lean makes it read like one. The M is hand-drawn, and the yellow circle
behind it is the pick's single point of light.

The pick is the whole identity: the app icon, the state icons, the on-screen pointer, the README, the social card and the
animation. The earlier pixel-mouse artwork has been removed from the repository (it remains in git history) and is not
part of the brand.

## The look: soft white and soft black

Mickey is shown the way a calm, premium product is shown: a quiet backdrop, one lit object, large clean type, a close-up of the
real interface, and very little else.

- **Two themes, equal weight.** A soft white (warm paper, a whisper of peach at the edges) and a soft black (warm near-black).
  Every picture exists in both, and the README switches between them with the reader's own setting.
- **One lit object.** The pick is rendered as a physical thing at display sizes: a bevelled body lit from the top left, a
  gold disc that glows like a jewel, the M inlaid in dark ink, a soft shadow. At icon sizes it is the
  flat version (`make_brand.py`).
- **A close-up of the product.** A light or dark panel that bleeds off the edge, one highlighted row, and a label pill with a
  tiny waveform. Black on the white theme, white on the black one.
- **One accent.** Gold, used sparingly. Orange only for "needs you".
- **Restraint.** No stickers, no badges on top of badges, no starfield, no more than a handful of things on screen.

## The word "Mickey"

- **"Meet"** (and all other type) is set in a normal typeface: Bahnschrift SemiBold for headlines, Regular for text. It is a
  variable grotesk that ships with Windows; elsewhere the build falls back to Segoe UI or DejaVu.
- **"Mickey"** is Mickey's own lettering, the final one: a brush-style M that sweeps in from the left, then `ickey`, with a
  microphone for the dot of the i. The artwork is `assets/source/mickey-wordmark.png`; `assets/build/wordmark.py` lifts the ink off
  the paper and every picture and page takes the word from there (the README's title, the social card, the website's header and
  title, `assets/web/mickey-word-ink.png` and `-cream.png`). It can be wiped on from the left for an animation.
- Use the lettering for the name only. Never set other words in it.

## The mark

| Part | Value |
|---|---|
| Pick brown | `#B07A58` |
| Light edge | white at 20 %, on the left |
| Circle gold | `#FFCE54` |
| M ink | slate `#434A54` |
| Lean | 8 degrees to the left (`TILT` in `assets/build/make_brand.py`) |

- The point is up and a little left. At every size it is the first thing you see, so the on-screen pointer rests it exactly on a target.
- Do not recolour the pick, change the lean, or put text over it.
- Smallest size: 24 px (state icons) or 16 px (the `.ico`). Below about 40 px the M becomes a small dark mark in a gold dot, and that is fine.
- Give it clear space of about a quarter of its width.

## Colour

| Name | Value | Used for |
|---|---|---|
| Paper | `#FDFAF5` to `#FFFFFF` | the white theme's backdrop and panel |
| Night | `#0E0C0C` to `#2A1C14` | the black theme's backdrop |
| Ink | `#1E1611` | text on white |
| Cream | `#F6F0E9` | text on black |
| Gold | `#FFCE54` | the accent, the frame round the window being driven, the waveform |
| Pick brown | `#B07A58` | the mark; the accent on light backgrounds is a deeper `#8A5A3C` |
| Orange | `#FF8A4C` | "needs you": a question, an OK, a safety stop. Kept clear of the gold on purpose |
| Green / Red | `#4CC38A` / `#E85A5A` | done / error |

The app's own interface uses the same values (`mickey/ui/theme.py`): gold on dark, brown on light, dark text on gold buttons.

## Voice

- **Say what it does, in plain words.** Short sentences. No jargon, no hype. "Say it. Mickey does it." "Any model. You stay in charge."
- **Never claim more than works today.** The README's "works today / experimental / vision" marks apply to every image and caption too.

## States: the gold disc is the face

The pick never changes. Everything Mickey shows happens **inside the gold disc**, so the whole pointer says one thing at a glance,
and there is no corner badge to cover the pick. The disc and the M are drawn a little larger than in the first sketch, so they read when
the pick is only 32 to 64 pixels across, as a mouse pointer.

| State | What the disc shows | Disc colour |
|---|---|---|
| idle, acting | the M (the pick's own wave) | gold |
| listening | four bars that rise and fall with your voice | gold |
| thinking | a black ring that turns | gold |
| asking / confirm | an exclamation mark | orange |
| done | a tick | green |
| error | a cross | red |
| stopped | a square | gold |
| locked | a padlock | orange |

The M is a wave, so when Mickey listens the disc becomes one: four bars that follow the microphone. Colour is never the only signal:
every state also has words in the overlay. The glyph is dark on gold and white on orange, green and red.

**One drawing path.** `mickey/ui/pickface.py` draws every face, for the icon files built by `assets/build/make_brand.py` and live for
the on-screen pointer (bars from the microphone level, the ring turning, a tick when it finishes), so they can never drift apart. It
needs three small files shipped in `mickey/ui/icons/`: the pick with an empty disc, the M, and the disc's position.

## The pictures, and what they are

All of the artwork is in `assets/`. [`assets/README.md`](../assets/README.md) maps every folder and every animation clip.

| Folder | What it is |
|---|---|
| `assets/readme/` | The README's pictures (hero, how it works, what you can ask, states, practice, safety, models, start), light and dark. |
| `assets/animation/` | The pick in motion: `wake` (the README header), `wake-up`, `listening`, `thinking`, `sleep` and `to-<state>`, each as an animated PNG and an animated WebP. |
| `assets/pick/` | A still of every state, 720 px and 128 px. |
| `assets/web/` | Every file the website serves, including the social card (1280 x 640). |
| `assets/source/` | The hand-made inputs: `pick.svg`, `m-source.png`, `pick_shape.png`, `pick_m.png`. |

**These are illustrations, drawn from code, and the README says so.** The app window in them is drawn, not a
real program, and the pointer path is scripted. Do not present them as a screen recording or as a measurement. A real
recording needs a real task on a real app, with the model that was used named in the caption.

## Building it

```bash
python assets/build/make_animations.py   # assets/animation/ and assets/pick/
python assets/build/make_readme_art.py   # assets/readme/, the social card, the wake animation
python assets/build/make_site_art.py     # assets/web/ (and a local copy in site/assets/)
python assets/build/make_brand.py        # the app's icons in mickey/ui/icons/
```

Change the artwork in `assets/source/` and run them again. The generated files are what ships; nothing in these scripts runs
when Mickey does. (`assets/build/` is covered by the generic `build/` rule in `.gitignore`, so new files there need `git add -f`.)

## Where the artwork comes from

The maintainer has confirmed that the artwork is open: free for the project to use and for others to use and share. The pick's
outline began as a traced SVG Repo icon, and the M was supplied by the maintainer. If a licence question ever comes up, the
source files are `assets/source/pick.svg` and `assets/source/m-source.png`, and either can be redrawn without changing anything else.
