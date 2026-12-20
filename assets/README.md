# Mickey's artwork

Every picture of Mickey is drawn from code, from the same black glass pick (`build/glass_pick.py`). Nothing here runs when Mickey
runs: the app's own icons live in `mickey/ui/icons/`.

| Folder | What is in it | Built by |
|---|---|---|
| `animation/` | The pick in motion. Each clip comes as an animated PNG (`.png`, for the README, where GitHub plays it) and an animated WebP (`.webp`, smaller, for the web). Both have transparent backgrounds, so one file works on a light or a dark page. | `build/make_animations.py` |
| `pick/` | A still of every state at 720 px, and at 128 px in `small/`. | `build/make_animations.py stills` |
| `readme/` | The README's pictures, in light and dark versions. | `build/make_readme_art.py` |
| `web/` | Every file the website serves. The Pages workflow copies it to `site/assets/`. | `build/make_site_art.py` |
| `source/` | The hand-made inputs: the pick's outline and the hand-drawn M. | drawn by hand |
| `build/` | The scripts. They need Pillow and numpy, at build time only. | |

## The clips in `animation/`

| Clip | What happens |
|---|---|
| `wake` | The full story, on a loop. The white M melts like liquid into a microphone, the light blooms from the middle of the lens, the mic flows into four listening bars, and the bars melt back into the M. The README's header uses it. |
| `wake-up` | Just the wake-up: the M melts into the mic, the light blooms, and it holds on the lit mic. |
| `listening` | The four bars following a voice. It loops without a seam. |
| `thinking` | The ring turning. It loops without a seam. |
| `sleep` | The lit mic melts back into the M as the light goes out. |
| `to-asking`, `to-done`, `to-error`, `to-stopped`, `to-locked`, `to-fast`, `to-heart` | Starts from the lit mic. The symbol melts into the state's symbol while the light changes to the state's colour. It holds, then melts back. |

## The states

`off` (a white M on a dark lens), `awake` (a dark mic on a white lens), `listening`, `thinking`, `asking` (orange), `done` (green),
`error` (red), `stopped`, `locked` (orange padlock), `fast` (blue bolt) and `heart` (pink, the contributors' pick).

## Rebuild

```bash
python assets/build/make_animations.py          # animation/ and pick/  (or name clips: make_animations.py wake to-done)
python assets/build/make_readme_art.py          # readme/, the social card, and animation/wake
python assets/build/make_site_art.py            # web/, then copies it into site/assets/ for a local preview
python assets/build/make_site_art.py --sync     # only the copy
python assets/build/make_brand.py               # the app's icons in mickey/ui/icons/
```

Old artwork that the current design no longer uses was moved out of the repository. It is still in the git history.
