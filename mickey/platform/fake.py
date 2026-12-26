"""A scripted fake desktop used for tests, benchmarks, the demo, and developing on machines with no usable display.

A FakeApp is a small state machine. Each screen has widgets, and clicking a widget (or pressing a key) can switch
screens or change values. Screens are drawn with PIL, so OCR, the detector, fingerprints and the world-model
encoder all run on real pixels. `a11y=False` on a widget or app simulates a legacy app with no accessibility
tree: the widget is drawn but never returned by read_tree().
"""

from __future__ import annotations

import copy
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont

from ..core.types import Element, Rect, WindowInfo
from .base import Capabilities, Platform


@dataclass
class Widget:
    role: str
    name: str
    rect: tuple[int, int, int, int]          # relative to the window
    on_click: Optional[str] = None           # next screen name
    value: str = ""
    a11y: bool = True
    enabled: bool = True
    set_value: Optional[tuple[str, str]] = None   # on click: (widget name, value)
    toggles: bool = False                    # checkbox behaviour


@dataclass
class Screen:
    name: str
    title: str
    widgets: list[Widget]
    keys: dict = field(default_factory=dict)       # combo -> next screen
    bg: tuple = (240, 240, 240)


@dataclass
class FakeApp:
    app: str
    screens: dict
    start: str
    rect: tuple = (100, 80, 900, 680)
    a11y: bool = True
    wclass: str = "FakeWindow"


class FakePlatform(Platform):
    name = "fake"
    shows_scroll = False         # its pictures don't change when the wheel turns

    def __init__(self, apps: Optional[list[FakeApp]] = None, screen_size=(1280, 800)) -> None:
        super().__init__()
        self._lock = threading.RLock()
        self.apps = apps or [demo_legacy_app(), demo_modern_app()]
        self.state = {a.app: a.start for a in self.apps}
        self.values: dict[str, dict[str, str]] = {a.app: {} for a in self.apps}
        self.focus_app = self.apps[0].app
        self.focused_widget: Optional[str] = None
        self._cursor = (640, 400)
        self._buttons_down: set = set()
        self.events: list[dict] = []
        self.hotkeys: dict = {}
        self.screen_size = screen_size
        self._monitor: Optional[Callable] = None
        self.human_moves: list[tuple[int, int]] = []    # tests inject "human" mouse movement here
        self.latency_s = 0.0

    # --- helpers ---------------------------------------------------------
    def _app(self, name: Optional[str] = None) -> FakeApp:
        name = name or self.focus_app
        return next(a for a in self.apps if a.app == name)

    def _screen(self, app: Optional[FakeApp] = None) -> Screen:
        app = app or self._app()
        return app.screens[self.state[app.app]]

    def _abs(self, app: FakeApp, r) -> Rect:
        ox, oy = app.rect[0], app.rect[1]
        return Rect(r[0] + ox, r[1] + oy, r[2] + ox, r[3] + oy)

    def widget_rect(self, name: str, app_name: Optional[str] = None) -> Optional[Rect]:
        """Ground truth for benchmarks: the absolute rect of the widget with this name on the current screen."""
        app = self._app(app_name)
        for w in self._screen(app).widgets:
            if w.name.lower() == name.lower() or name.lower() in w.name.lower():
                return self._abs(app, w.rect)
        return None

    def _widget_value(self, app: FakeApp, w: Widget) -> str:
        return self.values[app.app].get(w.name, w.value)

    def _widget_at(self, x: int, y: int) -> Optional[tuple[FakeApp, Widget]]:
        app = self._app()
        if not Rect(*app.rect).contains(x, y):
            return None
        for w in reversed(self._screen(app).widgets):
            if self._abs(app, w.rect).contains(x, y):
                return app, w
        return None

    def window_info(self, app: FakeApp) -> WindowInfo:
        return WindowInfo(handle=app.app, title=self._screen(app).title, app=app.app, rect=Rect(*app.rect),
                          pid=1000 + self.apps.index(app), wclass=app.wclass)

    # --- Platform API -----------------------------------------------------------
    def capabilities(self) -> Capabilities:
        return Capabilities(cursor_shape=True, a11y=True, screenshot=True, input=True, global_hotkey=True,
                            input_monitor=True, notes=["fake desktop"])

    def foreground_window(self) -> Optional[WindowInfo]:
        with self._lock:
            return self.window_info(self._app())

    def window_at(self, x, y):
        with self._lock:
            for a in self.apps:
                if Rect(*a.rect).contains(x, y):
                    return self.window_info(a)
            return None

    def list_windows(self):
        return [self.window_info(a) for a in self.apps]

    def focus_window(self, window) -> bool:
        with self._lock:
            if any(a.app == window.app for a in self.apps):
                self.focus_app = window.app
                return True
            return False

    def screen_rect(self) -> Rect:
        return Rect(0, 0, *self.screen_size)

    def cursor_pos(self):
        with self._lock:
            if self.human_moves:
                self._cursor = self.human_moves.pop(0)
            return self._cursor

    def cursor_shape(self) -> str:
        hit = self._widget_at(*self._cursor)
        if not hit:
            return "arrow"
        role = hit[1].role
        return {"edit": "ibeam", "link": "hand", "canvas": "crosshair"}.get(role, "arrow")

    def capture(self, rect: Optional[Rect] = None):
        with self._lock:
            img = Image.new("RGB", self.screen_size, (30, 60, 90))
            for app in sorted(self.apps, key=lambda a: a.app == self.focus_app):
                self._draw_app(img, app)
            if rect:
                img = img.crop((rect.left, rect.top, rect.right, rect.bottom))
            return img

    def _draw_app(self, img: Image.Image, app: FakeApp) -> None:
        d = ImageDraw.Draw(img)
        font = _font()
        scr = self._screen(app)
        l, t, r, b = app.rect
        d.rectangle((l, t, r, b), fill=scr.bg, outline=(90, 90, 90))
        d.rectangle((l, t, r, t + 24), fill=(0, 84, 166) if app.app == self.focus_app else (120, 120, 140))
        d.text((l + 8, t + 6), scr.title, fill=(255, 255, 255), font=font)
        for w in scr.widgets:
            R = self._abs(app, w.rect)
            box = (R.left, R.top, R.right, R.bottom)
            val = self._widget_value(app, w)
            if w.role == "button":
                d.rectangle(box, fill=(225, 225, 225) if w.enabled else (235, 235, 235), outline=(110, 110, 110))
                d.text((R.left + 8, R.top + (R.height - 11) // 2), w.name, fill=(0, 0, 0) if w.enabled else (150, 150, 150), font=font)
            elif w.role == "edit":
                d.rectangle(box, fill=(255, 255, 255), outline=(120, 120, 120))
                d.text((R.left + 4, R.top + (R.height - 11) // 2), val, fill=(0, 0, 0), font=font)
            elif w.role == "checkbox":
                d.rectangle((R.left, R.top + 2, R.left + 14, R.top + 16), fill=(255, 255, 255), outline=(60, 60, 60))
                if val == "on":
                    d.line((R.left + 3, R.top + 9, R.left + 6, R.top + 13, R.left + 12, R.top + 4), fill=(0, 0, 0), width=2)
                d.text((R.left + 20, R.top + 3), w.name, fill=(0, 0, 0), font=font)
            elif w.role in ("menuitem", "tab"):
                d.text((R.left + 4, R.top + 4), w.name, fill=(0, 0, 0), font=font)
            elif w.role == "listitem":
                d.rectangle(box, fill=(250, 250, 255), outline=(220, 220, 230))
                d.text((R.left + 6, R.top + 4), w.name, fill=(0, 0, 40), font=font)
            else:
                d.text((R.left, R.top), w.name or val, fill=(20, 20, 20), font=font)

    def read_tree(self, window, max_elements=300, max_visits=1500, timeout_ms=1500):
        with self._lock:
            app = self._app(window.app)
            if not app.a11y:
                return []
            out = []
            for w in self._screen(app).widgets:
                if not w.a11y:
                    continue
                out.append(Element(id="", role=w.role, name=w.name, rect=self._abs(app, w.rect), source="a11y",
                                   value=self._widget_value(app, w), enabled=w.enabled,
                                   focused=(self.focused_widget == w.name), native_role=w.role))
            return out[:max_elements]

    def element_at(self, x, y):
        hit = self._widget_at(x, y)
        if not hit or not hit[1].a11y or not hit[0].a11y:
            return None
        app, w = hit
        return Element(id="", role=w.role, name=w.name, rect=self._abs(app, w.rect), value=self._widget_value(app, w))

    # --- low-level input --------------------------------------------------------
    def _move(self, x, y):
        with self._lock:
            self._cursor = (x, y)

    def _button(self, button, down):
        with self._lock:
            if down:
                self._buttons_down.add(button)
                return
            self._buttons_down.discard(button)
            self.events.append({"kind": "click", "button": button, "pos": self._cursor})
            for a in self.apps:  # clicking a background window focuses it
                if Rect(*a.rect).contains(*self._cursor) and a.app != self.focus_app:
                    self.focus_app = a.app
            hit = self._widget_at(*self._cursor)
            if not hit or button != "left":
                return
            app, w = hit
            if not w.enabled:
                return
            if w.role == "edit":
                self.focused_widget = w.name
            if w.toggles:
                cur = self.values[app.app].get(w.name, w.value)
                self.values[app.app][w.name] = "" if cur == "on" else "on"
            if w.set_value:
                self.values[app.app][w.set_value[0]] = w.set_value[1]
            if w.on_click:
                self.state[app.app] = w.on_click
                self.focused_widget = None

    def _wheel(self, dx, dy):
        self.events.append({"kind": "scroll", "dx": dx, "dy": dy})

    def _type_text(self, text):
        with self._lock:
            self.events.append({"kind": "type", "text": text})
            if self.focused_widget:
                app = self._app()
                cur = self.values[app.app].get(self.focused_widget, "")
                if not cur:
                    w = next((w for w in self._screen(app).widgets if w.name == self.focused_widget), None)
                    cur = w.value if w else ""
                self.values[app.app][self.focused_widget] = cur + text

    def _key_combo(self, keys):
        with self._lock:
            combo = "+".join(keys)
            self.events.append({"kind": "key", "combo": combo})
            scr = self._screen()
            if combo in scr.keys:
                self.state[self.focus_app] = scr.keys[combo]
                self.focused_widget = None
            elif combo == "ctrl+a" and self.focused_widget:
                self.values[self.focus_app][self.focused_widget + "__sel"] = "all"
            elif combo in ("backspace", "delete") and self.focused_widget:
                app = self._app()
                if self.values[app.app].pop(self.focused_widget + "__sel", None):
                    self.values[app.app][self.focused_widget] = ""

    def register_hotkey(self, combo, callback):
        self.hotkeys[combo] = callback
        return True

    def press_hotkey(self, combo: str) -> None:
        cb = self.hotkeys.get(combo)
        if cb:
            cb()

    def _start_monitor(self, on_event):
        self._monitor = on_event
        return True

    def _stop_monitor(self):
        self._monitor = None

    # Simulated OCR: it reads the drawn text from widget geometry, with optional noise. This lets every OCR-dependent
    # path (merge, grounding, legacy-app flows) be tested on machines with no OCR engine installed.
    ocr_noise = 0.0

    def ocr(self, image, origin=(0, 0)) -> list[Element]:
        with self._lock:
            out = []
            ox, oy = origin
            w_img, h_img = image.size
            region = Rect(ox, oy, ox + w_img, oy + h_img)
            for app in self.apps:
                if app.app != self.focus_app and Rect(*app.rect).intersect(Rect(*self._app().rect)).area:
                    continue
                scr = self._screen(app)
                title_r = Rect(app.rect[0] + 8, app.rect[1] + 6, app.rect[0] + 8 + 6 * len(scr.title), app.rect[1] + 18)
                items = [(scr.title, title_r)]
                for w in scr.widgets:
                    R = self._abs(app, w.rect)
                    text = self._widget_value(app, w) if w.role == "edit" else w.name
                    if not text:
                        continue
                    if w.role == "button":
                        tr = Rect(R.left + 8, R.top + (R.height - 11) // 2, R.left + 8 + 6 * len(text), R.top + (R.height + 11) // 2)
                    elif w.role == "checkbox":
                        tr = Rect(R.left + 20, R.top + 3, R.left + 20 + 6 * len(text), R.top + 14)
                    elif w.role == "edit":
                        tr = Rect(R.left + 4, R.top + (R.height - 11) // 2, R.left + 4 + 6 * len(text), R.top + (R.height + 11) // 2)
                    else:
                        tr = Rect(R.left + 4, R.top + 4, R.left + 4 + 6 * len(text), R.top + 15)
                    items.append((text, tr))
                for text, tr in items:
                    if region.contains_rect(tr, 2):
                        out.append(Element(id="", role="text", name=_noisy(text, self.ocr_noise), rect=tr,
                                           source="ocr", confidence=0.9))
            return out

    def human_click(self, x: int, y: int) -> None:
        """Simulates a human click (used by the record-mode tests)."""
        if self._monitor:
            self._monitor({"kind": "click", "x": x, "y": y, "button": "left", "synthetic": False})
        self._move(x, y)
        self._button("left", True)
        self._button("left", False)

    def snapshot(self) -> dict:
        return {"state": dict(self.state), "values": copy.deepcopy(self.values), "focus": self.focus_app}

    def restore(self, snap: dict) -> None:
        self.state = dict(snap["state"])
        self.values = copy.deepcopy(snap["values"])
        self.focus_app = snap["focus"]
        self.focused_widget = None


def _noisy(text: str, p: float) -> str:
    if p <= 0:
        return text
    import random
    rnd = random.Random(sum(map(ord, text)))
    swaps = {"a": "o", "e": "c", "i": "l", "o": "0", "s": "5", "l": "1", "n": "m"}
    return "".join(swaps.get(c, c) if rnd.random() < p else c for c in text)


_FONT = None


def _font():
    global _FONT
    if _FONT is None:
        try:
            _FONT = ImageFont.load_default()
        except Exception:  # noqa: BLE001
            _FONT = None
    return _FONT


# --- demo apps ---------------------------------------------------------------

def demo_legacy_app() -> FakeApp:
    """An ERP-style app from about 2004 with no accessibility tree. Everything must be found from pixels."""
    W = Widget
    screens = {
        "main": Screen("main", "AcmeERP 4.2 - Main Menu", [
            W("menuitem", "File", (8, 30, 48, 50), a11y=False),
            W("menuitem", "Reports", (56, 30, 120, 50), a11y=False),
            W("button", "Invoices", (40, 90, 200, 124), on_click="invoices", a11y=False),
            W("button", "Customers", (40, 140, 200, 174), on_click="customers", a11y=False),
            W("button", "Exit", (40, 500, 140, 530), on_click="exit_confirm", a11y=False),
        ]),
        "invoices": Screen("invoices", "AcmeERP 4.2 - Invoices", [
            W("listitem", "INV-1001  Globex  $1,200.00", (20, 60, 500, 84), on_click="invoice_1001", a11y=False),
            W("listitem", "INV-1002  Initech  $310.50", (20, 86, 500, 110), on_click="invoice_1002", a11y=False),
            W("listitem", "INV-1003  Umbrella  $87.20", (20, 112, 500, 136), on_click="invoice_1003", a11y=False),
            W("button", "New Invoice", (20, 520, 160, 552), on_click="new_invoice", a11y=False),
            W("button", "Back", (680, 520, 780, 552), on_click="main", a11y=False),
        ], keys={"esc": "main"}),
        "invoice_1001": Screen("invoice_1001", "AcmeERP 4.2 - Invoice INV-1001", [
            W("text", "Customer: Globex", (20, 60, 300, 80), a11y=False),
            W("text", "Amount: $1,200.00", (20, 90, 300, 110), a11y=False),
            W("button", "Export PDF", (20, 520, 150, 552), on_click="exported", a11y=False),
            W("button", "Delete", (170, 520, 260, 552), on_click="delete_confirm", a11y=False),
            W("button", "Back", (680, 520, 780, 552), on_click="invoices", a11y=False),
        ], keys={"esc": "invoices"}),
        "invoice_1002": Screen("invoice_1002", "AcmeERP 4.2 - Invoice INV-1002", [
            W("text", "Customer: Initech", (20, 60, 300, 80), a11y=False),
            W("button", "Export PDF", (20, 520, 150, 552), on_click="exported", a11y=False),
            W("button", "Back", (680, 520, 780, 552), on_click="invoices", a11y=False),
        ], keys={"esc": "invoices"}),
        "invoice_1003": Screen("invoice_1003", "AcmeERP 4.2 - Invoice INV-1003", [
            W("text", "Customer: Umbrella", (20, 60, 300, 80), a11y=False),
            W("button", "Export PDF", (20, 520, 150, 552), on_click="exported", a11y=False),
            W("button", "Back", (680, 520, 780, 552), on_click="invoices", a11y=False),
        ], keys={"esc": "invoices"}),
        "exported": Screen("exported", "AcmeERP 4.2 - Export complete", [
            W("text", "PDF saved to C:\\Exports", (20, 60, 400, 80), a11y=False),
            W("button", "OK", (350, 300, 450, 332), on_click="invoices", a11y=False),
        ], keys={"enter": "invoices"}),
        "delete_confirm": Screen("delete_confirm", "AcmeERP 4.2 - Confirm delete", [
            W("text", "Delete this invoice permanently?", (20, 60, 400, 80), a11y=False),
            W("button", "Yes", (250, 300, 330, 332), on_click="invoices", a11y=False),
            W("button", "No", (350, 300, 430, 332), on_click="invoice_1001", a11y=False),
        ]),
        "new_invoice": Screen("new_invoice", "AcmeERP 4.2 - New Invoice", [
            W("text", "Customer", (20, 64, 100, 80), a11y=False),
            W("edit", "Customer", (110, 60, 400, 84), a11y=False),
            W("text", "Amount", (20, 104, 100, 120), a11y=False),
            W("edit", "Amount", (110, 100, 400, 124), a11y=False),
            W("checkbox", "Send by email", (110, 140, 300, 160), toggles=True, a11y=False),
            W("button", "Save", (20, 520, 120, 552), on_click="saved", a11y=False),
            W("button", "Cancel", (680, 520, 780, 552), on_click="invoices", a11y=False),
        ], keys={"esc": "invoices", "ctrl+s": "saved"}),
        "saved": Screen("saved", "AcmeERP 4.2 - Saved", [
            W("text", "Invoice saved.", (20, 60, 300, 80), a11y=False),
            W("button", "OK", (350, 300, 450, 332), on_click="invoices", a11y=False),
        ], keys={"enter": "invoices"}),
        "customers": Screen("customers", "AcmeERP 4.2 - Customers", [
            W("listitem", "Globex Corporation", (20, 60, 500, 84), a11y=False),
            W("listitem", "Initech", (20, 86, 500, 110), a11y=False),
            W("button", "Back", (680, 520, 780, 552), on_click="main", a11y=False),
        ], keys={"esc": "main"}),
        "exit_confirm": Screen("exit_confirm", "AcmeERP 4.2 - Exit", [
            W("text", "Exit AcmeERP?", (20, 60, 300, 80), a11y=False),
            W("button", "Yes", (250, 300, 330, 332), on_click="main", a11y=False),
            W("button", "No", (350, 300, 430, 332), on_click="main", a11y=False),
        ]),
    }
    return FakeApp("acmeerp.exe", screens, "main", rect=(100, 80, 900, 680), a11y=False, wclass="ThunderRT6FormDC")


def demo_modern_app() -> FakeApp:
    """A modern text editor with a full accessibility tree."""
    W = Widget
    screens = {
        "doc": Screen("doc", "Notes - untitled", [
            W("menuitem", "File", (8, 30, 48, 50), on_click="filemenu"),
            W("menuitem", "Edit", (56, 30, 100, 50)),
            W("button", "Bold", (120, 30, 170, 52)),
            W("button", "Italic", (176, 30, 226, 52)),
            W("edit", "Document", (10, 60, 590, 380)),
        ], keys={"ctrl+s": "saveas", "ctrl+o": "open"}),
        "filemenu": Screen("filemenu", "Notes - untitled", [
            W("menuitem", "New", (8, 52, 140, 72), on_click="doc"),
            W("menuitem", "Open...", (8, 74, 140, 94), on_click="open"),
            W("menuitem", "Save As...", (8, 96, 140, 116), on_click="saveas"),
            W("menuitem", "Exit", (8, 118, 140, 138), on_click="doc"),
        ], keys={"esc": "doc"}),
        "saveas": Screen("saveas", "Save As", [
            W("text", "File name:", (20, 64, 100, 80)),
            W("edit", "File name", (110, 60, 400, 84), value="untitled.txt"),
            W("button", "Save", (300, 340, 380, 370), on_click="doc_saved"),
            W("button", "Cancel", (390, 340, 470, 370), on_click="doc"),
        ], keys={"esc": "doc", "enter": "doc_saved"}),
        "open": Screen("open", "Open", [
            W("listitem", "report.txt", (20, 60, 400, 84), on_click="doc"),
            W("button", "Cancel", (390, 340, 470, 370), on_click="doc"),
        ], keys={"esc": "doc"}),
        "doc_saved": Screen("doc_saved", "Notes - saved", [
            W("menuitem", "File", (8, 30, 48, 50), on_click="filemenu"),
            W("edit", "Document", (10, 60, 590, 380)),
        ], keys={"ctrl+s": "saveas"}),
    }
    return FakeApp("notes", screens, "doc", rect=(950, 100, 1550, 500), a11y=True, wclass="NotesWindow")
