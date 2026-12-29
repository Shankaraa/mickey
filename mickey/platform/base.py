"""The Platform interface. This is the seam between the code that runs on every OS and the code specific to each OS.

The original four functions (capture_screen, read_ui_tree, send_input, register_hotkey) are expanded into the
full set of primitives a general action agent needs. Everything above this interface works on every OS.
Implementations must be thread safe enough for one agent thread plus one UI thread.
"""

from __future__ import annotations

import inspect
import math
import random
import time
from abc import ABC, abstractmethod
from typing import Callable, Optional

from ..core.log import get_logger
from ..core.types import Element, Rect, WindowInfo

log = get_logger("platform")


class PlatformError(Exception):
    pass


class Capabilities:
    def __init__(self, **kw):
        self.cursor_shape = kw.get("cursor_shape", False)
        self.a11y = kw.get("a11y", False)
        self.screenshot = kw.get("screenshot", False)
        self.input = kw.get("input", False)               # real mouse/keyboard injection (coordinates, keys)
        self.a11y_actions = kw.get("a11y_actions", False)  # can click/type through accessibility actions only
        self.global_hotkey = kw.get("global_hotkey", False)
        self.input_monitor = kw.get("input_monitor", False)   # can watch human clicks (record mode, kill switch)
        self.notes: list[str] = list(kw.get("notes", []))

    def to_dict(self) -> dict:
        return dict(self.__dict__)


class Platform(ABC):
    name = "base"

    def __init__(self) -> None:
        self.excluded_windows: set = set()   # mickey's own windows. Never treated as a target or captured into OCR
        self._last_synthetic_pos: Optional[tuple[int, int]] = None
        self._last_synthetic_ts = 0.0

    # --- discovery --------------------------------------------------------
    @abstractmethod
    def capabilities(self) -> Capabilities: ...

    @abstractmethod
    def foreground_window(self) -> Optional[WindowInfo]: ...

    @abstractmethod
    def window_at(self, x: int, y: int) -> Optional[WindowInfo]: ...

    def list_windows(self) -> list[WindowInfo]:
        w = self.foreground_window()
        return [w] if w else []

    def refresh_window(self, window: WindowInfo) -> WindowInfo:
        """Re-reads title and rect for a window we already know (they change as the app moves between screens).
        Falls back to the stale info if the window can't be found (it may have closed; callers handle that)."""
        fg = self.foreground_window()
        if fg is not None and fg.handle == window.handle:
            return fg
        try:
            for w in self.list_windows():
                if w.handle == window.handle:
                    return w
        except Exception:  # noqa: BLE001 -- window enumeration is best-effort
            pass
        return window

    @abstractmethod
    def focus_window(self, window: WindowInfo) -> bool: ...

    def screen_rect(self) -> Rect:
        return Rect(0, 0, 1920, 1080)

    def scale_factor(self) -> float:
        return 1.0

    # --- perception -------------------------------------------------------
    @abstractmethod
    def cursor_pos(self) -> tuple[int, int]: ...

    def cursor_shape(self) -> str:
        """Tier 0 signal: arrow | ibeam | hand | wait | crosshair | resize | no | help | custom | unknown."""
        return "unknown"

    @abstractmethod
    def capture(self, rect: Optional[Rect] = None):
        """PIL.Image of the region (default: the whole screen), in physical pixels."""

    @abstractmethod
    def read_tree(self, window: WindowInfo, max_elements: int = 300, max_visits: int = 1500,
                  timeout_ms: int = 1500) -> list[Element]:
        """The flattened accessibility tree. Elements come back with id="" (perception assigns the stable IDs)."""

    def element_at(self, x: int, y: int) -> Optional[Element]:
        return None

    def act_on_element(self, el: Element, action, guard: Callable[[], None]) -> bool:
        """Acts on an element through accessibility (no coordinates). Returns False when the caller should use real
        input instead. Platforms without an accessibility action path keep this default."""
        return False

    def release_all(self) -> None:
        """Releases every key and button mickey is holding down. Called on every abort path. Default: nothing held."""
        return None

    # --- input (low level; implementations override these) ----------------------
    @abstractmethod
    def _move(self, x: int, y: int) -> None: ...

    @abstractmethod
    def _button(self, button: str, down: bool) -> None: ...

    @abstractmethod
    def _wheel(self, dx: int, dy: int) -> None: ...

    @abstractmethod
    def _type_text(self, text: str) -> None: ...

    @abstractmethod
    def _key_combo(self, keys: list[str]) -> None: ...

    # --- hotkeys / monitoring ------------------------------------------------
    @abstractmethod
    def register_hotkey(self, combo: str, callback: Callable[[], None]) -> bool:
        """Returns False if the hotkey could not be registered. The caller shows a fallback."""

    def unregister_hotkeys(self) -> None:
        pass

    def set_input_lock(self, locked: bool, max_s: float = 1800.0) -> bool:
        """Blocks *physical* mouse input (movement, buttons, wheel) so a bumped or external mouse can't disturb a long
        drawing. Keyboard input is never blocked: any key is the way out. Returns True when the lock is in force.
        Platforms that can't do this return False and the kill switch's normal mouse rules apply."""
        return False

    @property
    def input_locked(self) -> bool:
        return False

    def set_delegated_input(self, on: bool, max_s: float = 60.0) -> None:
        """Called by a backend that hands input to another local service (NOCA) around each request, so injected
        input from that service isn't mistaken for a human taking over. Default: nothing to do."""
        return None

    def start_input_monitor(self, on_event: Callable[[dict], None]) -> bool:
        """Adds a listener for human input: on_event({kind: 'click'|'key'|'move', x, y, button, key, synthetic}).
        Several listeners can be active at once (the kill switch and the recorder). Returns False if this platform
        can't observe physical input."""
        listeners = self.__dict__.setdefault("_listeners", [])
        if on_event not in listeners:
            listeners.append(on_event)
        if self.__dict__.get("_monitor_running"):
            return True
        ok = bool(self._start_monitor(self._dispatch_input))
        self._monitor_running = ok
        if not ok:
            listeners.remove(on_event)
        return ok

    def stop_input_monitor(self, on_event: Optional[Callable[[dict], None]] = None) -> None:
        """Removes one listener (or all, if none is given). The OS hook stops when no listener is left."""
        listeners = self.__dict__.setdefault("_listeners", [])
        if on_event is None:
            listeners.clear()
        elif on_event in listeners:
            listeners.remove(on_event)
        if not listeners and self.__dict__.get("_monitor_running"):
            self._monitor_running = False
            self._stop_monitor()

    def _dispatch_input(self, ev: dict) -> None:
        for fn in list(self.__dict__.get("_listeners", [])):
            try:
                fn(ev)
            except Exception as e:  # noqa: BLE001 -- one listener's bug mustn't silence the kill switch
                log.warning("input listener failed: %s", e)

    def _start_monitor(self, dispatch: Callable[[dict], None]) -> bool:
        """Platform hook: start delivering physical input events to dispatch. Optional."""
        return False

    def _stop_monitor(self) -> None:
        pass

    def shutdown(self) -> None:
        self.unregister_hotkeys()
        self.stop_input_monitor()

    # --- high level input, shared by every platform -------------------------------------
    # Pauses inside a click. The defaults suit old apps that miss a click with no gap between press and release; the
    # lean (hot) path sets them to 0 on platforms where that is safe.
    shows_scroll = True          # a scroll can be seen in the next capture
    hover_s = 0.03
    press_s = 0.03
    multi_s = 0.06

    def note_synthetic(self, x: int, y: int) -> None:
        self._last_synthetic_pos = (x, y)
        self._last_synthetic_ts = time.monotonic()

    @property
    def last_synthetic_pos(self) -> Optional[tuple[int, int]]:
        return self._last_synthetic_pos

    @property
    def last_synthetic_ts(self) -> float:
        return self._last_synthetic_ts

    def forget_synthetic_pos(self) -> None:
        """The kill switch calls this when it re-arms, so mouse use while disarmed isn't read as drift."""
        self._last_synthetic_pos = None

    def move_to(self, x: int, y: int, duration_ms: int = 0, guard: Optional[Callable[[], None]] = None) -> None:
        """Moves the cursor along an eased path. guard() is called between steps and may raise to abort (the kill switch)."""
        x, y = int(x), int(y)
        if duration_ms <= 0:
            if guard:
                guard()
            self._move(x, y)
            self.note_synthetic(x, y)
            return
        sx, sy = self.cursor_pos()
        dist = math.hypot(x - sx, y - sy)
        if dist < 2:                     # already there: gliding nowhere would still take the whole duration
            if guard:
                guard()
            return
        steps = max(2, min(60, int(dist / 12)))
        # a slight arc makes the motion readable and natural-looking (Fitts-style ease-in-out)
        mx, my = (sx + x) / 2, (sy + y) / 2
        nx, ny = -(y - sy), (x - sx)
        norm = math.hypot(nx, ny) or 1.0
        bow = min(40.0, dist * 0.08) * (1 if random.random() > 0.5 else -1)
        cx, cy = mx + nx / norm * bow, my + ny / norm * bow
        delay = duration_ms / 1000.0 / steps
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)  # smoothstep
            px = (1 - e) ** 2 * sx + 2 * (1 - e) * e * cx + e * e * x
            py = (1 - e) ** 2 * sy + 2 * (1 - e) * e * cy + e * e * y
            if guard:
                guard()
            self._move(int(round(px)), int(round(py)))
            self.note_synthetic(int(round(px)), int(round(py)))
            time.sleep(delay)
        self._move(x, y)
        self.note_synthetic(x, y)

    def click(self, x: int, y: int, button: str = "left", count: int = 1, duration_ms: int = 250,
              guard: Optional[Callable[[], None]] = None) -> None:
        self.move_to(x, y, duration_ms, guard)
        if self.hover_s:
            time.sleep(self.hover_s)
        for i in range(count):
            if guard:
                guard()
            self._button(button, True)
            try:
                if self.press_s:
                    time.sleep(self.press_s)
            finally:
                self._button(button, False)
            if i + 1 < count and self.multi_s:
                time.sleep(self.multi_s)
        self.note_synthetic(x, y)

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 450,
             guard: Optional[Callable[[], None]] = None) -> None:
        self.move_to(x1, y1, 200, guard)
        self._button("left", True)
        try:
            time.sleep(0.05)
            steps = max(8, int(math.hypot(x2 - x1, y2 - y1) / 10))
            for i in range(1, steps + 1):
                if guard:
                    guard()
                px = int(x1 + (x2 - x1) * i / steps)
                py = int(y1 + (y2 - y1) * i / steps)
                self._move(px, py)
                self.note_synthetic(px, py)
                time.sleep(duration_ms / 1000.0 / steps)
        finally:
            self._button("left", False)

    def path(self, points: list[tuple[int, int]], step_delay: float = 0.008,
             guard: Optional[Callable[[], None]] = None) -> None:
        """A continuous stroke with the button held (drawing, lasso selection)."""
        if len(points) < 2:
            return
        self.move_to(*points[0], 150, guard)
        self._button("left", True)
        try:
            for (ax, ay), (bx, by) in zip(points, points[1:]):
                n = max(2, int(math.hypot(bx - ax, by - ay) / 6))
                for i in range(1, n + 1):
                    if guard:
                        guard()
                    px, py = int(ax + (bx - ax) * i / n), int(ay + (by - ay) * i / n)
                    self._move(px, py)
                    self.note_synthetic(px, py)
                    time.sleep(step_delay)
        finally:
            self._button("left", False)

    def scroll(self, x: int, y: int, dx: int, dy: int, guard: Optional[Callable[[], None]] = None) -> None:
        self.move_to(x, y, 150, guard)
        if guard:
            guard()
        self._wheel(dx, dy)

    def type_text(self, text: str, guard: Optional[Callable[[], None]] = None, secret: bool = False) -> None:
        """secret=True marks text (passwords, tokens) that must only ever be typed key by key: it never goes through
        the clipboard or any other channel another app could read. Default behaviour is unchanged."""
        # chunked so that the kill switch can interrupt long text
        pass_secret = secret and "secret" in inspect.signature(self._type_text).parameters
        for i in range(0, len(text), 16):
            if guard:
                guard()
            if pass_secret:
                self._type_text(text[i:i + 16], secret=True)
            else:
                self._type_text(text[i:i + 16])

    def key(self, combo: str, guard: Optional[Callable[[], None]] = None) -> None:
        if guard:
            guard()
        self._key_combo(parse_combo(combo))


_KEY_ALIASES = {
    "control": "ctrl", "ctl": "ctrl", "cmd": "super", "win": "super", "windows": "super", "meta": "super",
    "option": "alt", "return": "enter", "escape": "esc", "del": "delete", "pgup": "pageup", "pgdn": "pagedown",
    "ins": "insert", "spacebar": "space", "bksp": "backspace",
}
MODIFIERS = ("ctrl", "alt", "shift", "super")


def parse_combo(combo: str) -> list[str]:
    """Turns 'Ctrl+Shift+S' into ['ctrl','shift','s']. Modifiers come first, in canonical order."""
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    if not parts and "+" in combo:
        parts = ["+"]
    parts = [_KEY_ALIASES.get(p, p) for p in parts]
    mods = [m for m in MODIFIERS if m in parts]
    keys = [p for p in parts if p not in MODIFIERS]
    if not keys:
        raise ValueError(f"no key in combo {combo!r}")
    return mods + keys
