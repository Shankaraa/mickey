"""NOCA backend: mickey drives the screen through NVIDIA's NOCA computer controller.

NOCA (https://github.com/NVIDIA/NOCA, Apache-2.0) ships a standalone "computer controller": a local HTTPS service that
takes screenshots, reads the accessibility tree and sends input. Each input request is tied to a fresh observation
(a `state_id`), and the controller refuses to act when that observation is stale, the target is covered by another
window, or focus moved. Every action comes back with an honest execution status. This adapter gives mickey that
stricter input path without changing anything else.

What goes where:

    through NOCA                  click, double/right click, scroll, drag, type_text, key combos,
                                  and (opt-in, MICKEY_NOCA_SEMANTIC=1) pressing a button through accessibility
    stays on mickey's own code    hotkeys, kill switch, mouse lock, drawing strokes (path), screenshots, the
                                  accessibility tree mickey's memory is built on, window focus, secret text

Mickey still talks to the controller only over HTTP; no NOCA code is copied into this repo.

Turn it on with MICKEY_PLATFORM=noca (or config "platform": "noca") once the controller is running. Settings:

    MICKEY_NOCA_URL              default https://127.0.0.1:8000
    MICKEY_NOCA_TOKEN_FILE       default ~/.mickey/noca-creds/service-auth-token
    MICKEY_NOCA_CA_FILE          default ~/.mickey/noca-creds/server-cert.pem
    MICKEY_NOCA_KEY_INTERVAL_MS  default 30. At 0, Windows 11 Notepad garbles NOCA's Unicode-packet typing.
    MICKEY_NOCA_SEMANTIC         default 0. 1 = click buttons through UI Automation "press" when NOCA offers it.

See docs/noca.md for setup.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.log import get_logger
from ..core.types import Element, Rect, WindowInfo
from .base import Capabilities, Platform, PlatformError, parse_combo

log = get_logger("noca")

DEFAULT_URL = "https://127.0.0.1:8000"
DEFAULT_CRED_DIR = Path.home() / ".mickey" / "noca-creds"

# (method, path, json body or None, query params or None) -> decoded JSON envelope
Transport = Callable[[str, str, Optional[dict], Optional[dict]], dict]


class NocaError(PlatformError):
    """NOCA refused a request or answered with an error envelope. `code` is NOCA's error code, when it gave one."""

    def __init__(self, message: str, code: str = "", retryable: bool = False, details: Any = None):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.details = details


class NocaClient:
    """A minimal client for the computer controller's HTTPS API. Standard library only."""

    def __init__(self, url: str = DEFAULT_URL, token: str = "", ca_file: Optional[str] = None,
                 timeout_s: float = 45.0, transport: Optional[Transport] = None):
        self.url = url.rstrip("/")
        self.token = token
        self.timeout_s = timeout_s
        self._ctx = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
        self._transport = transport or self._urllib
        self._displays: Optional[list[dict]] = None

    @classmethod
    def from_env(cls, transport: Optional[Transport] = None) -> "NocaClient":
        url = os.environ.get("MICKEY_NOCA_URL", DEFAULT_URL)
        token_file = Path(os.environ.get("MICKEY_NOCA_TOKEN_FILE", DEFAULT_CRED_DIR / "service-auth-token"))
        ca_file = os.environ.get("MICKEY_NOCA_CA_FILE", str(DEFAULT_CRED_DIR / "server-cert.pem"))
        if transport is None:
            if not token_file.is_file():
                raise PlatformError(f"NOCA token file not found: {token_file}. See docs/noca.md, or set "
                                    "MICKEY_NOCA_TOKEN_FILE.")
            if not Path(ca_file).is_file():
                raise PlatformError(f"NOCA certificate not found: {ca_file}. See docs/noca.md, or set "
                                    "MICKEY_NOCA_CA_FILE.")
        token = token_file.read_text(encoding="utf-8").split()[0] if token_file.is_file() else ""
        return cls(url, token, ca_file if transport is None else None, transport=transport)

    # --- transport ---------------------------------------------------------------------------------
    def _urllib(self, method: str, path: str, body: Optional[dict], params: Optional[dict]) -> dict:
        url = self.url + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + self.token, "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, context=self._ctx, timeout=self.timeout_s) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read() or b"{}") or {"ok": False, "error": {"code": f"http_{e.code}"}}
            except ValueError:
                return {"ok": False, "error": {"code": f"http_{e.code}", "message": str(e)}}
        except (urllib.error.URLError, OSError) as e:
            raise PlatformError(f"Can't reach the NOCA controller at {self.url} ({e}). Is it running? "
                                "See docs/noca.md.") from e

    def call(self, method: str, path: str, body: Optional[dict] = None, params: Optional[dict] = None) -> dict:
        env = self._transport(method, path, body, params)
        if not env.get("ok"):
            err = env.get("error") or {}
            raise NocaError(f"NOCA {path}: {err.get('code', 'error')}: {err.get('message', '')}".rstrip(": "),
                            code=str(err.get("code", "")), retryable=bool(err.get("retryable")),
                            details=err.get("details"))
        for w in env.get("warnings") or []:
            log.debug("NOCA warning on %s: %s", path, w)
        return env.get("data") or {}

    # --- observation -------------------------------------------------------------------------------
    def ready(self) -> bool:
        return bool(self.call("GET", "/health/ready").get("ready"))

    def displays(self) -> list[dict]:
        if self._displays is None:
            self._displays = list(self.call("GET", "/screenshot/screen").get("displays") or [])
        return self._displays

    def display_for(self, x: Optional[float] = None, y: Optional[float] = None) -> str:
        ds = self.displays()
        if not ds:
            raise NocaError("NOCA reported no displays")
        if x is not None and y is not None:
            for d in ds:
                b = d.get("bounds_desktop_px") or {}
                if b.get("x", 0) <= x < b.get("x", 0) + b.get("width", 0) and \
                        b.get("y", 0) <= y < b.get("y", 0) + b.get("height", 0):
                    return d["display_id"]
        primary = [d for d in ds if d.get("primary")]
        return (primary or ds)[0]["display_id"]

    def observe(self, x: Optional[float] = None, y: Optional[float] = None) -> str:
        """A fresh visual observation of the display under (x, y). Returns its state_id. NOCA states expire in about
        30 seconds and go stale on any change NOCA knows about, so mickey observes right before every action."""
        params = {"display_id": self.display_for(x, y)}
        try:
            state = self.call("GET", "/screenshot/", params=params).get("state") or {}
        except NocaError as e:
            # Observing changes nothing, so one retry is always safe. (Actions are never retried: that could act
            # twice.) Seen with v0.0.1: a window that stops pumping messages stalls NOCA's UI Automation discovery for
            # ~10 s, and the screenshot queued behind it fails with internal_error; the next one works.
            if not (e.retryable or e.code in ("internal_error", "service_busy", "queue_full")):
                raise
            log.info("NOCA observation failed (%s); trying once more", e.code)
            state = self.call("GET", "/screenshot/", params=params).get("state") or {}
        sid = (state.get("header") or {}).get("state_id")
        if not sid:
            raise NocaError("NOCA screenshot returned no state_id")
        return sid

    # --- action ------------------------------------------------------------------------------------
    def act(self, state_id: str, actions: list[dict], deadline_ms: int = 30000) -> dict:
        """Runs one transaction and checks every action's outcome. HTTP 200 / ok:true is not success on its own:
        NOCA reports each action separately, and stops at the first one that wasn't dispatched."""
        data = self.call("POST", "/actions", {"state_id": state_id, "idempotency_key": str(uuid.uuid4()),
                                              "deadline_ms": int(deadline_ms), "actions": actions})
        results = data.get("results") or []
        if len(results) != len(actions):
            raise NocaError(f"NOCA returned {len(results)} results for {len(actions)} actions", details=data)
        for r in results:
            status = (r.get("execution") or {}).get("status")
            cleanup = (r.get("cleanup") or {}).get("status")
            if status != "dispatched":
                err = r.get("error") or {}
                raise NocaError(f"NOCA did not run action {r.get('index')} ({actions[r.get('index', 0)].get('action')})"
                                f": {status}" + (f" - {err.get('code')}: {err.get('message', '')}" if err else ""),
                                code=str(err.get("code", status or "")), details=r)
            if cleanup not in (None, "not_needed", "completed"):
                raise NocaError(f"NOCA input cleanup is {cleanup}; a key or button may still be held",
                                code="cleanup_" + str(cleanup), details=r)
        return data


def _pt(x: float, y: float) -> dict:
    return {"point": {"space": "desktop_px", "x": float(x), "y": float(y)}}


def _native_platform() -> Platform:
    import sys
    if sys.platform == "win32":
        from .windows import WindowsPlatform
        return WindowsPlatform()
    if sys.platform.startswith("linux"):
        from .linux import LinuxPlatform
        return LinuxPlatform()
    raise PlatformError(f"The NOCA backend needs a native platform for hotkeys and the kill switch; "
                        f"{sys.platform} has none yet.")


class NocaPlatform(Platform):
    """Wraps mickey's native platform. Input goes through NOCA; everything that keeps the human in charge (hotkeys,
    kill switch, mouse lock) and everything mickey's memory depends on (screenshots, accessibility tree) stays native."""

    name = "noca"

    def __init__(self, native: Optional[Platform] = None, client: Optional[NocaClient] = None,
                 key_interval_ms: Optional[int] = None, semantic: Optional[bool] = None, check: bool = True):
        super().__init__()
        self.native = native if native is not None else _native_platform()
        self.excluded_windows = self.native.excluded_windows   # one shared set: mickey's own windows
        self.client = client if client is not None else NocaClient.from_env()
        self.key_interval_ms = int(os.environ.get("MICKEY_NOCA_KEY_INTERVAL_MS", "30")
                                   if key_interval_ms is None else key_interval_ms)
        self.semantic = (os.environ.get("MICKEY_NOCA_SEMANTIC") == "1") if semantic is None else semantic
        if check and not self.client.ready():
            raise PlatformError("The NOCA controller is running but not ready. Check GET /health/ready.")

    # --- the NOCA call, with the native kill switch told to expect it ---------------------------
    def _run(self, actions: list[dict], x: Optional[float] = None, y: Optional[float] = None,
             guard: Optional[Callable[[], None]] = None, ends_at: Optional[tuple[int, int]] = None) -> dict:
        """ends_at: where NOCA leaves the pointer. Recorded before the last guard() so the kill switch's drift check
        doesn't read NOCA's own pointer move as the user taking over."""
        if guard:
            guard()
        delegate = getattr(self.native, "set_delegated_input", None)
        if callable(delegate):
            delegate(True)
        try:
            sid = self.client.observe(x, y)
            return self.client.act(sid, actions)
        finally:
            if callable(delegate):
                delegate(False)
            if ends_at is not None:
                self.note_synthetic(int(ends_at[0]), int(ends_at[1]))
            if guard:
                guard()

    # --- discovery and perception: native ----------------------------------------------------------
    def capabilities(self) -> Capabilities:
        c = self.native.capabilities()
        c.notes = list(c.notes) + [f"input via NOCA at {self.client.url}"]
        return c

    def foreground_window(self) -> Optional[WindowInfo]:
        return self.native.foreground_window()

    def window_at(self, x: int, y: int) -> Optional[WindowInfo]:
        return self.native.window_at(x, y)

    def list_windows(self) -> list[WindowInfo]:
        return self.native.list_windows()

    def refresh_window(self, window: WindowInfo) -> WindowInfo:
        return self.native.refresh_window(window)

    def focus_window(self, window: WindowInfo) -> bool:
        return self.native.focus_window(window)   # NOCA has no window-activation route

    def screen_rect(self) -> Rect:
        return self.native.screen_rect()

    def scale_factor(self) -> float:
        return self.native.scale_factor()

    def cursor_pos(self) -> tuple[int, int]:
        return self.native.cursor_pos()

    def cursor_shape(self) -> str:
        return self.native.cursor_shape()

    def capture(self, rect: Optional[Rect] = None):
        return self.native.capture(rect)

    def read_tree(self, window: WindowInfo, max_elements: int = 300, max_visits: int = 1500,
                  timeout_ms: int = 1500) -> list[Element]:
        return self.native.read_tree(window, max_elements, max_visits, timeout_ms)

    def element_at(self, x: int, y: int) -> Optional[Element]:
        return self.native.element_at(x, y)

    def release_all(self) -> None:
        self.native.release_all()

    def __getattr__(self, item):
        # Optional native extras (ocr, selected_text, ...) that only some platforms have. Only reached for names this
        # class and Platform don't define.
        native = self.__dict__.get("native")
        if native is None:
            raise AttributeError(item)
        return getattr(native, item)

    # --- low level input: native (used by move_to animation and drawing strokes) ------------------
    def _move(self, x: int, y: int) -> None:
        self.native._move(x, y)

    def _button(self, button: str, down: bool) -> None:
        self.native._button(button, down)

    def _wheel(self, dx: int, dy: int) -> None:
        self.native._wheel(dx, dy)

    def _type_text(self, text: str) -> None:
        self.native._type_text(text)

    def _key_combo(self, keys: list[str]) -> None:
        self.native._key_combo(keys)

    # --- hotkeys, monitoring, lock: native (the human stays in charge) -----------------------------
    def register_hotkey(self, combo: str, callback: Callable[[], None]) -> bool:
        return self.native.register_hotkey(combo, callback)

    def unregister_hotkeys(self) -> None:
        self.native.unregister_hotkeys()

    def set_input_lock(self, locked: bool, max_s: float = 1800.0) -> bool:
        return self.native.set_input_lock(locked, max_s)

    @property
    def input_locked(self) -> bool:
        return self.native.input_locked

    def start_input_monitor(self, on_event: Callable[[dict], None]) -> bool:
        return self.native.start_input_monitor(on_event)

    def stop_input_monitor(self, on_event: Optional[Callable[[dict], None]] = None) -> None:
        self.native.stop_input_monitor(on_event)

    def shutdown(self) -> None:
        self.native.shutdown()

    # the kill switch reads drift from the platform it was given (this one); keep one record, the native one's
    def note_synthetic(self, x: int, y: int) -> None:
        self.native.note_synthetic(x, y)

    @property
    def last_synthetic_pos(self) -> Optional[tuple[int, int]]:
        return self.native.last_synthetic_pos

    @property
    def last_synthetic_ts(self) -> float:
        return self.native.last_synthetic_ts

    def forget_synthetic_pos(self) -> None:
        self.native.forget_synthetic_pos()

    # --- high level input: NOCA --------------------------------------------------------------------
    def click(self, x: int, y: int, button: str = "left", count: int = 1, duration_ms: int = 250,
              guard: Optional[Callable[[], None]] = None) -> None:
        if duration_ms > 0:
            self.move_to(x, y, duration_ms, guard)   # natively animated, so the user can watch where it's going
        self._run([{"action": "click", "target": _pt(x, y), "button": button, "count": max(1, min(3, int(count)))}],
                  x, y, guard, ends_at=(x, y))

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 450,
             guard: Optional[Callable[[], None]] = None) -> None:
        self._run([{"action": "drag", "from": _pt(x1, y1), "to": _pt(x2, y2), "button": "left",
                    "duration_ms": max(0, int(duration_ms))}], x1, y1, guard, ends_at=(x2, y2))

    def scroll(self, x: int, y: int, dx: int, dy: int, guard: Optional[Callable[[], None]] = None) -> None:
        actions = []
        if dy:   # mickey: dy > 0 scrolls up
            actions.append({"action": "scroll", "target": _pt(x, y), "direction": "up" if dy > 0 else "down",
                            "amount": abs(int(dy))})
        if dx:
            actions.append({"action": "scroll", "target": _pt(x, y), "direction": "right" if dx > 0 else "left",
                            "amount": abs(int(dx))})
        if actions:
            self._run(actions, x, y, guard, ends_at=(x, y))

    def type_text(self, text: str, guard: Optional[Callable[[], None]] = None, secret: bool = False) -> None:
        if secret:
            # secret text never leaves this process: typed key by key by mickey itself, not sent over HTTP
            self.native.type_text(text, guard=guard, secret=True)
            return
        for i in range(0, len(text), 64):   # chunked so the kill switch can stop long text between requests
            self._run([{"action": "type_text", "target": {"focused": True}, "text": text[i:i + 64],
                        "interval_ms": self.key_interval_ms}], guard=guard)

    def key(self, combo: str, guard: Optional[Callable[[], None]] = None) -> None:
        keys = parse_combo(combo)
        if len(keys) == 1:
            action = {"action": "key_press", "target": {"focused": True}, "key": keys[0]}
        else:
            action = {"action": "hotkey", "target": {"focused": True}, "keys": keys}
        self._run([action], guard=guard)

    # --- accessibility actions (opt-in) ---------------------------------------------------------------
    def act_on_element(self, el: Element, action, guard: Callable[[], None]) -> bool:
        """With MICKEY_NOCA_SEMANTIC=1, a click on a button-like element is sent as a UI Automation "press" through
        NOCA, with no pointer movement. Returns False (use normal input) whenever that isn't clearly possible."""
        if not self.semantic or getattr(action, "type", "") != "click" or el is None:
            return False
        win = self.native.foreground_window()
        if win is None:
            return False
        try:
            guard()
            roots = self.client.call("GET", "/accessibility/windows").get("roots") or []
            roots = [r for r in roots if "semantic_action" in (r.get("capabilities") or [])
                     and (r.get("pid") == win.pid or (r.get("title") or "") == win.title)]
            if len(roots) != 1:
                return False
            state = self.client.call("POST", "/accessibility/snapshot", {
                "scope": {"type": "root", "root_id": roots[0]["root_id"]}, "view": "actionable", "retain": True,
                "max_nodes": 1000, "max_depth": 25}).get("state") or {}
            node = _match_node(state.get("outline") or [], el)
            if node is None or "press" not in (node.get("actions") or []) or node.get("protected"):
                return False
            self.client.act(state["header"]["state_id"], [{"action": "press", "target": {"ref": node["ref"]}}])
            return True
        except NocaError as e:
            log.info("NOCA semantic press not used for %s: %s", el.label(), e)
            return False


def _field(v) -> str:
    return str(v.get("value", "")) if isinstance(v, dict) and v.get("status") == "present" else ""


def _match_node(nodes: list[dict], el: Element) -> Optional[dict]:
    """The one snapshot node that is clearly this element: same name, and bounds overlapping it well."""
    best, best_iou = None, 0.0
    for n in nodes:
        b = n.get("bounds")
        if not b or _field(n.get("name")) != (el.name or ""):
            continue
        r = Rect(int(b["x"]), int(b["y"]), int(b["x"] + b["width"]), int(b["y"] + b["height"]))
        iou = r.iou(el.rect)
        if iou > best_iou:
            best, best_iou = n, iou
    return best if best_iou >= 0.6 else None
