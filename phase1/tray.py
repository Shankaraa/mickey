"""
Tray icon reflecting AI-mode on/off. Runs on a background thread -- unlike
pywebview (see overlay.py), pystray's Windows backend doesn't require the
main thread, since it just runs its own Win32 message loop on whatever
thread calls icon.run().
"""

import threading

import pystray
from PIL import Image, ImageDraw


def _make_icon_image(color):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((8, 8, 56, 56), fill=color)
    return img


_ICON_OFF = _make_icon_image((90, 90, 90, 255))
_ICON_ON = _make_icon_image((60, 170, 255, 255))


class Tray:
    def __init__(self, on_toggle=None, on_quit=None):
        self._on_toggle = on_toggle
        self._on_quit = on_quit
        self._ai_mode = False
        self._icon = pystray.Icon(
            "mickey.ai",
            _ICON_OFF,
            "mickey.ai (AI mode off)",
            menu=pystray.Menu(
                pystray.MenuItem("Toggle AI mode (Ctrl+Space)", self._toggle),
                pystray.MenuItem("Quit", self._quit),
            ),
        )

    def _toggle(self, icon=None, item=None):
        self._ai_mode = not self._ai_mode
        self._icon.icon = _ICON_ON if self._ai_mode else _ICON_OFF
        self._icon.title = f"mickey.ai (AI mode {'on' if self._ai_mode else 'off'})"
        if self._on_toggle:
            self._on_toggle(self._ai_mode)

    def _quit(self, icon=None, item=None):
        if self._on_quit:
            self._on_quit()
        self._icon.stop()

    def toggle(self):
        """Let external callers (the global hotkey) drive the same toggle
        pystray's menu item uses, so there's one source of truth for state."""
        self._toggle()

    def run_in_background(self):
        threading.Thread(target=self._icon.run, daemon=True).start()


if __name__ == "__main__":
    import time

    def _on_toggle(is_on):
        print("AI mode:", is_on, flush=True)

    tray = Tray(on_toggle=_on_toggle)
    tray.run_in_background()
    print("Tray running -- right-click the icon in the system tray to test. 20s...", flush=True)
    time.sleep(2)
    tray.toggle()  # prove programmatic toggle works too
    time.sleep(18)
    print("Done.", flush=True)
