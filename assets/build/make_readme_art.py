"""Every picture the README needs, from code, with the deep black glass pick.

    python assets/build/make_readme_art.py

Writes into assets/brand/: hero-light/dark, how-it-works-light/dark, logo-light/dark, social-preview (and assets/social-preview.png),
faces-light/dark and wake.png. It does not touch the website (site/) or the app's own icons."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_faces  # noqa: E402
import make_studio as ms  # noqa: E402


def main() -> list[Path]:
    out: list[Path] = []
    ms.OUT.mkdir(parents=True, exist_ok=True)
    for name in ("light", "dark"):
        ms.use(name)
        for stem, fn in (("hero", ms.final_scene), ("how-it-works", ms.how_it_works)):
            p = ms.OUT / f"{stem}-{name}.png"
            fn().save(p, optimize=True)
            out.append(p)
        p = ms.OUT / f"logo-{name}.png"
        ms.lockup(name == "dark").save(p)
        out.append(p)
    hero_l = Image.open(ms.OUT / "hero-light.png")
    for n in ("hero.png", "banner.png"):
        p = ms.OUT / n
        hero_l.save(p, optimize=True)
        out.append(p)
    p = ms.OUT / "social-preview.png"
    hero_l.resize((1280, 640), Image.LANCZOS).save(p, optimize=True)
    (ms.ROOT / "assets" / "social-preview.png").write_bytes(p.read_bytes())
    out.append(p)
    for theme in ("light", "dark"):
        p = ms.OUT / f"faces-{theme}.png"
        make_faces.sheet(theme).save(p, optimize=True)
        out.append(p)
    out.append(make_faces.wake())
    return out


if __name__ == "__main__":
    for p in main():
        print("wrote", p.relative_to(ms.ROOT), f"{p.stat().st_size / 1e6:.2f} MB")
