"""A read-only macOS probe: permissions, windows, cursor, and one screenshot.

    python demo/macos_probe.py
    python demo/macos_probe.py --out /tmp/mickey.png

It never clicks or types. Use it when filling an "App report" issue on macOS.
"""

import argparse
import sys

from mickey.core.types import Rect
from mickey.platform import get_platform


def main() -> int:
    if sys.platform != "darwin":
        print("This probe is for macOS. On another system use `mickey doctor`.")
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="mickey-macos-probe.png")
    args = ap.parse_args()

    p = get_platform("macos")
    try:
        c = p.capabilities()
        print(f"screen recording  {'yes' if c.screenshot else 'no'}")
        print(f"mouse/keyboard    {'yes' if c.input else 'no'}")
        for note in c.notes:
            print(f"note              {note}")
        fg = p.foreground_window()
        print(f"foreground        {fg}")
        print(f"windows           {len(p.list_windows())}")
        for w in p.list_windows()[:10]:
            print(f"  {w.app:<24} {w.title[:50]!r} {w.rect}")
        print(f"cursor            {p.cursor_pos()}")
        print(f"screen            {p.screen_rect()}")
        if fg is not None:
            r = fg.rect
        else:
            x, y = p.cursor_pos()
            r = Rect(max(0, x - 200), max(0, y - 100), x + 200, y + 100)
        img = p.capture(r)
        if img is None:
            print("screenshot        no (grant Screen Recording to the app you launch this from)")
        else:
            img.save(args.out)
            print(f"screenshot        {args.out} ({img.width}x{img.height})")
        return 0
    finally:
        p.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
