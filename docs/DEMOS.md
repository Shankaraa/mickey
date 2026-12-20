# Recording demos

Short clips (30–60 s, captions, no voice needed) are the best way to show people what Mickey does. Use any free
screen recorder (OBS Studio, or Game Bar with `Win+G` on Windows). Export one short GIF for the top of the README.

Only show what really works. The roadmap marks the rest as vision.

| # | Clip | How to run it | What viewers should see |
|---|---|---|---|
| 1 | **Learn once, then no AI** | `python -m mickey demo --slow` | A teacher shows one invoice export. Then a *different* invoice is done from memory, with **0 LLM calls**. |
| 2 | **It won't do something dangerous** | the third part of the same demo | A "delete" request stops at a confirmation. |
| 3 | **You stay in control** | Windows: `python demo/lockbox.py` | The glass "Mouse locked" box. Shake the mouse (ignored), press a key (unlocks). |
| 4 | **Say it, it happens** *(experimental)* | `python -m mickey listen` | Speak a simple request; see what it heard; confirm; it runs. |

The README's animated demo and screenshots are generated from the real program, not mocked up:

```bash
python assets/build/make_demo.py   # assets/demo.gif and demo.png, from the real `mickey demo` output
python assets/build/make_gallery.py    # assets/brand/ui-*.png: real screenshots of the real overlay (Windows, needs a display)
python assets/build/make_faces.py      # assets/brand/faces-*.png: the pick's faces, drawn by the app's own code
```

`--slow` pauses between parts so each point has time to land. Run each clip from a clean terminal with a large font.
