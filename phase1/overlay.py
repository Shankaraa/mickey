"""
Always-on-top, frameless input/narration overlay that follows the cursor
while AI mode is on. Built with pywebview.

Constraint discovered while building this : pywebview
requires webview.start() to run on the real OS main thread -- it cannot be
threaded off. So Overlay does NOT own a thread: `create()` builds the window
(call once, from the main thread), and `run_forever()` is the blocking call
that owns the main thread for the life of the app. Everything else (tray
icon, hotkey listener) has to run on background threads instead, and talks
to the already-created window via the thread-safe-ish move_to/set_narration/
show/hide methods below.
"""

import threading
import time

import win32gui
import webview

_HTML = """
<!doctype html>
<html>
<head>
<style>
  body { margin: 0; font-family: sans-serif; background: rgba(20,20,20,0.92); color: #eee;
         border-radius: 8px; padding: 8px 10px; box-sizing: border-box; }
  input { width: 100%; box-sizing: border-box; font-size: 14px; padding: 6px 8px; border-radius: 5px;
          border: 1px solid #555; background: #111; color: #eee; outline: none; }
  #narration { margin-top: 6px; font-size: 13px; color: #9fd; min-height: 1.2em; }
</style>
</head>
<body>
  <input id="q" placeholder="Ask a question about this app... (Enter to submit)" autofocus />
  <div id="narration"></div>
  <script>
    const input = document.getElementById('q');
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && input.value.trim()) {
        window.pywebview.api.submit(input.value.trim());
        input.value = '';
      }
    });
    function setNarration(text) {
      document.getElementById('narration').innerText = text;
    }
  </script>
</body>
</html>
"""

WIDTH = 340
HEIGHT = 70


class _Api:
    def __init__(self, on_submit):
        self._on_submit = on_submit

    def submit(self, text):
        if self._on_submit:
            self._on_submit(text)


class Overlay:
    def __init__(self, on_submit=None):
        self._api = _Api(on_submit)
        self._window = None
        self._scale = 1.0  # see calibrate()

    def create(self):
        """Build the window. Must be called from the main thread, before run_forever()."""
        self._window = webview.create_window(
            "mickey.ai",
            html=_HTML,
            js_api=self._api,
            width=WIDTH,
            height=HEIGHT,
            frameless=True,
            on_top=True,
            easy_drag=False,
            hidden=True,
        )
        return self._window

    def calibrate(self):
        """
        On some systems, pywebview's window.move() doesn't land at the
        requested screen position 1:1 -- observed a clean proportional scale
        on this machine (requesting (300,300) landed at (450,450), i.e.
        exactly 1.5x, at 100% system DPI -- a DPI-virtualization quirk in
        pywebview's underlying window layer, not an actual display scale
        issue). Measures the real relationship once at startup by moving to
        a known probe point and reading back the actual window rect via
        Win32, so move_to() self-corrects on whatever machine this runs on
        instead of hardcoding one system's constant. Call once, after the
        window exists (inside run_forever's ready_callback).
        """
        probe = 400
        try:
            self._window.move(probe, probe)
            time.sleep(0.15)
            hwnd = win32gui.FindWindow(None, self._window.title)
            left, _top, _right, _bottom = win32gui.GetWindowRect(hwnd)
            if left > 0:
                self._scale = left / probe
        except Exception:
            self._scale = 1.0  # no correction if calibration itself fails

    def run_forever(self, ready_callback=None):
        """Blocks the calling thread for the life of the app. MUST be called
        from the main thread. `ready_callback` runs once the window is up,
        on a webview-managed thread -- safe place to wire hotkeys/tray."""
        webview.start(func=ready_callback)

    def move_to(self, x, y):
        if self._window:
            self._window.move(int(x / self._scale), int(y / self._scale))

    def set_narration(self, text):
        if self._window:
            safe = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
            self._window.evaluate_js(f'setNarration("{safe}")')

    def get_hwnd(self):
        """The overlay's own OS window handle, for callers that need to make
        sure they're not accidentally treating the overlay itself as the
        user's target app (see app.py's focus-race-condition fix)."""
        try:
            return win32gui.FindWindow(None, self._window.title) or None
        except Exception:
            return None

    def hide(self):
        if self._window:
            self._window.hide()

    def show(self):
        if self._window:
            self._window.show()
            # show() alone doesn't reliably grab keyboard focus -- without
            # this, keystrokes kept going to whatever app was focused before
            # (e.g. Notepad's document) instead of this window's input box.
            # Windows normally blocks background processes from stealing
            # foreground focus, but allows it when called in direct response
            # to recent user input (our global hotkey press), which is the
            # case here.
            try:
                hwnd = win32gui.FindWindow(None, self._window.title)
                if hwnd:
                    win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass


if __name__ == "__main__":
    def _on_submit(text):
        print("submitted:", text, flush=True)
        overlay.set_narration(f"You asked: {text}")

    overlay = Overlay(on_submit=_on_submit)
    overlay.create()

    def _after_ready():
        print("Overlay ready.", flush=True)
        overlay.move_to(200, 200)
        overlay.show()
        overlay.set_narration("Overlay spike running -- type something and press Enter.")

        def _closer():
            time.sleep(15)
            print("Closing.", flush=True)
            try:
                overlay._window.destroy()
            except Exception:
                pass

        threading.Thread(target=_closer, daemon=True).start()

    overlay.run_forever(ready_callback=_after_ready)
    print("Done.", flush=True)
