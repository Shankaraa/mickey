"""Shows the mouse lock for ~12 seconds so it can be recorded. Windows only.

Shake your mouse: it's ignored. Press any key: it unlocks and the box says so.
"""
import time

from mickey.core.config import load_config
from mickey.platform import get_platform


def main() -> int:
    p = get_platform(load_config().platform)
    if not p.set_input_lock(True, max_s=12):
        print("The mouse lock needs Windows (and the input hook). Nothing was locked.")
        return 2
    print("Mouse locked for up to 12 seconds. Shake it. Press any key to unlock.")
    try:
        end = time.monotonic() + 12
        while time.monotonic() < end and p.input_locked:
            time.sleep(0.1)
    finally:
        p.set_input_lock(False)
    print("Unlocked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
