"""MCP server over stdio: lets other AI tools (Claude Desktop, IDE agents) use mickey as their hands and eyes.

Transport: stdio only (newline-delimited JSON-RPC 2.0), so nothing listens on the network (adversarial review:
"MCP stdio only; HTTP would need a token"). The server process is started by the client and dies with it.

Tools:
  observe  → the foreground window as numbered elements (same text the planner sees). Read-only.
  find     → ranks on-screen elements for a description ("the Save button"). Read-only.
  act      → one action on an element id from the latest observe: click / double_click / right_click / move (hover) /
             drag (to another element) / type / key / scroll. Goes through the same safety gate. CONFIRM verdicts are *refused* with the reason,
             unless the user has opted in with MICKEY_MCP_ALLOW_CONFIRM=1, because the calling model can't be
             trusted to approve its own risky actions.
  command  → an everyday command in plain words ("copy", "new folder", "next tab", "scroll down", "undo"): Mickey's
             built-in muscle memory, the shortcut that means that in the app in front. No model, no element id.
  do       → a whole task through the agent loop (plan, act, verify). Requires MICKEY_MCP_ALLOW_DO=1.

After an action Mickey watches the window and answers as soon as the app has finished redrawing (adaptive settle), so
a fast app isn't made to wait a fixed time and a slow one isn't read half-drawn. Tool annotations tell the client
which tools only read (observe, find) and which act, so a client can allow the read-only ones without asking.

The kill switch stays armed for every MCP action: the user moving the mouse stops any client.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from typing import Optional

from ..agent.audit import Audit
from ..agent.killswitch import KillSwitch, Stopped
from ..agent.planner import screen_text
from ..agent.safety import ALLOW, BLOCK, Gate, GateContext
from ..agent.settle import wait_settled
from ..agent.verify import verify
from ..core.config import load_config
from ..core.log import get_logger
from ..core.types import Action, Observation
from ..grounding import scorer
from ..perception.observer import Observer

log = get_logger("mcp")

PROTOCOL = "2024-11-05"
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")   # answered with the client's own, when it is one of these

TOOLS = [
    {"name": "observe", "description": "Describe the foreground window as a numbered list of UI elements "
                                       "(id, role, name, value, position). Call this before act.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"title": "Read the screen", "readOnlyHint": True, "openWorldHint": False}},
    {"name": "find", "description": "Rank on-screen elements matching a short description, e.g. 'Save button'.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
     "annotations": {"title": "Find a control", "readOnlyHint": True, "openWorldHint": False}},
    {"name": "act", "description": "Perform one action on an element id from the latest observe: click, double_click, "
                                   "right_click, move (hover, to open a tooltip or a menu), drag (from target to "
                                   "to_target), type, key or scroll. The reply carries the new screen. Risky actions "
                                   "are refused with a reason; ask the human to do those.",
     "inputSchema": {"type": "object", "properties": {
         "type": {"type": "string", "enum": ["click", "double_click", "right_click", "move", "drag", "type", "key",
                                             "scroll"]},
         "target": {"type": "string", "description": "element id such as e12"},
         "to_target": {"type": "string", "description": "for drag: the element id to drop on"},
         "text": {"type": "string", "description": "text to type, or a key combo such as ctrl+s"},
         "dy": {"type": "integer", "description": "scroll amount (positive = up)"}},
         "required": ["type"]},
     "annotations": {"title": "Use the mouse or keyboard", "readOnlyHint": False, "destructiveHint": True,
                     "openWorldHint": True}},
    {"name": "command", "description": "Run an everyday command in plain words in the foreground app, the way a "
                                       "power user would with a shortcut: 'copy', 'paste', 'save', 'undo', 'new "
                                       "folder', 'rename', 'next tab', 'close the menu', 'scroll down', 'zoom in'. "
                                       "Mickey picks the shortcut that means that in this app; no element id needed. "
                                       "Unknown phrases are refused, so fall back to observe + act.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
     "annotations": {"title": "Everyday command", "readOnlyHint": False, "destructiveHint": True,
                     "openWorldHint": True}},
    {"name": "do", "description": "Carry out a multi-step task in the foreground app (plan, act, verify). "
                                  "Disabled unless the user enabled it.",
     "inputSchema": {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]},
     "annotations": {"title": "Do a whole task", "readOnlyHint": False, "destructiveHint": True,
                     "openWorldHint": True}},
]


WINDOW_CHANGED = "The window changed. Observe again."
SETTLE_QUIET_S = 0.25     # nothing changed for this long: the action had no visible effect (the old fixed wait)
SETTLE_MAX_S = 2.0        # a spinner or a video never settles
REUSE_S = 0.5             # an act within this long of the last read uses that read instead of reading again (as the loop does)


def resume_path():
    from ..core.log import data_dir
    return data_dir() / "mcp.resume"


def request_resume() -> None:
    """`mickey mcp-resume`: written by a person at this computer (the data folder is theirs), never by the protocol."""
    resume_path().write_text(str(time.time()), encoding="utf-8")


def resume_requested_after(ts: float) -> bool:
    try:
        return float(resume_path().read_text(encoding="utf-8").strip() or 0) > ts > 0
    except (OSError, ValueError):
        return False


class McpServer:
    def __init__(self, platform=None, cfg=None, out=None, store=None):
        self.cfg = cfg or load_config()
        if platform is None:
            from ..platform import get_platform
            platform = get_platform(self.cfg.platform)
        self.p = platform
        self.observer = Observer(self.p, self.cfg.perception)
        self.gate = Gate(self.cfg.safety)
        self.kill = KillSwitch(self.p, self.cfg.safety.kill_on_mouse_move_px)
        self.kill.start()
        self.audit = Audit()
        self.store = store                      # optional memory Store: tells the gate whether mickey knows the app
        self.last: Optional[Observation] = None
        self._last_action: Optional[Action] = None
        self._last_ts = 0.0                     # when self.last was read (monotonic)
        # Once the user stops an MCP session it stays stopped: a client can't clear it, only the local app can
        # (clear_stop). The reason is kept so every later refusal can say why.
        self._stopped: Optional[str] = None
        self.kill.on_trip(self._on_trip)
        self.out = out or sys.stdout
        self._lock = threading.Lock()
        self.allow_confirm = os.environ.get("MICKEY_MCP_ALLOW_CONFIRM") == "1"
        self.allow_do = os.environ.get("MICKEY_MCP_ALLOW_DO") == "1"

    # ------------------------------------------------------------------------------------------- stop state
    def _on_trip(self, reason: str) -> None:
        if not self._stopped:
            self._stopped = reason or "stopped"
            self._stopped_at = time.time()

    @property
    def stopped(self) -> Optional[str]:
        """The reason the session was stopped, or None. A trip seen on the kill switch counts too."""
        if not self._stopped and self.kill.tripped:
            self._stopped = self.kill.tripped
            self._stopped_at = time.time()
        if self._stopped and resume_requested_after(getattr(self, "_stopped_at", 0.0)):
            self.clear_stop()                 # the person ran `mickey mcp-resume` on this machine after the stop
        return self._stopped

    def clear_stop(self) -> None:
        """Lets MCP clients act again after the user stopped them. For the local app only: it is never a tool, and
        nothing reachable over the protocol calls it. This is the only place that resets the kill switch."""
        self._stopped = None
        self.kill.reset()

    def _refuse_stopped(self) -> Optional[dict]:
        reason = self.stopped
        if reason:
            return self._text(f"Stopped by the user ({reason}). The person at the computer has to clear the stop in "
                              "mickey before an MCP client can act again.", True)
        return None

    def _app_known(self, obs: Observation) -> bool:
        if self.store is None or obs.window is None:
            return False
        try:
            return bool(self.store.known_app(obs.window.key()))
        except Exception as e:  # noqa: BLE001 -- unknown is the cautious answer
            log.warning("known_app failed: %s", e)
            return False

    def _ctx(self, obs: Observation) -> GateContext:
        """The gate's context, built like the agent loop's: app_known from memory (False without a store) and the
        previous MCP action, so rules such as 'Enter after typing in a terminal runs a command' still fire."""
        return GateContext(task="(mcp client)", user_text="", app_known=self._app_known(obs),
                           last_action=self._last_action)

    def _same_foreground(self, window) -> bool:
        if window is None:
            return False
        fg = self.p.foreground_window()
        return fg is not None and fg.handle == window.handle

    # ------------------------------------------------------------------------------------------- JSON-RPC plumbing
    def _send(self, obj: dict) -> None:
        with self._lock:
            self.out.write(json.dumps(obj) + "\n")
            self.out.flush()

    def handle(self, req: dict) -> Optional[dict]:
        if not isinstance(req, dict):   # a JSON-RPC batch, a number, null... must not take the server down
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
        mid = req.get("id")
        method = req.get("method", "")
        params = req.get("params")
        if not isinstance(params, dict):
            params = {}
        try:
            if method == "initialize":
                asked = params.get("protocolVersion")
                result = {"protocolVersion": asked if asked in SUPPORTED else PROTOCOL, "capabilities": {"tools": {}},
                          "serverInfo": {"name": "mickey", "version": "0.1.1"}}
            elif method in ("notifications/initialized", "initialized"):
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = self._call(params.get("name", ""), params.get("arguments") or {})
            else:
                if mid is None:
                    return None
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
        except Exception as e:  # noqa: BLE001 -- reported to the client as a tool error
            log.exception("mcp %s failed", method)
            result = {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
        if mid is None:
            return None
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    @staticmethod
    def _text(s: str, error: bool = False) -> dict:
        return {"content": [{"type": "text", "text": s}], "isError": error}

    # ------------------------------------------------------------------------------------------- tools
    def _call(self, name: str, args: dict) -> dict:
        if name == "observe":
            self.last = self.observer.observe(force=True)
            self._last_ts = time.monotonic()
            return self._text(screen_text(self.last))
        if name == "find":
            obs = self.last or self.observer.observe()
            self.last = obs
            res = scorer.score(str(args.get("query", "")), obs)
            lines = [f"{c.element.id} {c.element.label()} score={c.score:.2f}" for c in res.candidates[:5]]
            return self._text(f"decision={res.decision}\n" + ("\n".join(lines) or "(no match)"))
        if name == "act":
            return self._act(args)
        if name == "command":
            return self._command(str(args.get("text", "")))
        if name == "do":
            if not self.allow_do:
                return self._text("The user hasn't enabled whole-task control for MCP clients "
                                  "(MICKEY_MCP_ALLOW_DO=1). Use observe + act step by step.", True)
            return self._do(str(args.get("task", "")))
        return self._text(f"unknown tool {name}", True)

    def _act(self, args: dict) -> dict:
        refused = self._refuse_stopped()
        if refused:
            return refused
        if self.last is None:
            return self._text("Call observe first, so element ids refer to what's on screen.", True)
        # Input goes to whatever window is in front, so the gate must judge that window, not the one last observed.
        fg = self.p.foreground_window()
        if fg is None or self.last.window is None or fg.handle != self.last.window.handle:
            self.last = None   # old ids belong to a window that isn't in front; the client must observe again
            return self._text(WINDOW_CHANGED, True)
        if time.monotonic() - self._last_ts <= REUSE_S:
            before = self.last          # read a moment ago (observe, or the screen an action answered with): use it
        else:
            before = self.observer.observe(fg, force=True)
        if before.window is None or before.window.handle != fg.handle:
            return self._text(WINDOW_CHANGED, True)
        # ids are per observation; re-find the target in the fresh read by its identity
        a = Action(type=str(args.get("type", "")), target=args.get("target"), text=str(args.get("text", "")),
                   dy=int(args.get("dy", 0) or 0), source="mcp")
        if a.target:
            old = self.last.by_id(a.target)
            if old is None:
                return self._text(f"No element {a.target} in the last observation.", True)
            from ..perception.ids import make_locator, relocate
            el, _s = relocate(make_locator(old, self.last.elements, self.last.window.rect if self.last.window else None),
                              before.elements, before.window.rect if before.window else None)
            if el is None:
                return self._text(f"{old.label()} isn't on screen any more. Observe again.", True)
            a.target = el.id
        if a.type == "drag":
            if not a.target or not args.get("to_target"):
                return self._text("drag needs a target and a to_target.", True)
            old2 = self.last.by_id(str(args.get("to_target")))
            if old2 is None:
                return self._text(f"No element {args.get('to_target')} in the last observation.", True)
            from ..perception.ids import make_locator, relocate
            el2, _s = relocate(make_locator(old2, self.last.elements, self.last.window.rect if self.last.window else None),
                               before.elements, before.window.rect if before.window else None)
            if el2 is None:
                return self._text(f"{old2.label()} isn't on screen any more. Observe again.", True)
            a.to_target = el2.id
        if a.type in ("move", "drag") and not a.target:
            return self._text(f"{a.type} needs a target id.", True)
        v = self.gate.check(a, before, self._ctx(before))
        self.audit.write("mcp_act", action=a.to_dict(), gate=v.decision, reason=v.reason)
        if v.decision == BLOCK:
            return self._text(f"Refused: {v.reason}", True)
        if v.decision != ALLOW and not self.allow_confirm and not set(v.tags) <= {"untrusted_text"}:
            return self._text(f"Needs the human: {v.reason} Ask the user to do this step themselves.", True)
        if a.type == "type" and a.target:
            # Typing into an element that isn't focused clicks it first. That click is a real click, so it gets the same
            # judgement as one: otherwise `type` on a "Delete account" button would press it.
            tel = before.by_id(a.target)
            if tel is not None and not tel.focused:
                ck = Action(type="click", target=a.target, source="mcp")
                v2 = self.gate.check(ck, before, self._ctx(before))
                self.audit.write("mcp_act", action=ck.to_dict(), gate=v2.decision, reason=v2.reason)
                if v2.decision == BLOCK:
                    return self._text(f"Refused: {v2.reason}", True)
                if v2.decision != ALLOW and not self.allow_confirm and not set(v2.tags) <= {"untrusted_text"}:
                    return self._text(f"Needs the human: {v2.reason} Ask the user to do this step themselves.", True)
        # last check right before injecting: focus may have moved while we read the tree and ran the gate
        if not self._same_foreground(before.window):
            return self._text(WINDOW_CHANGED, True)
        refused = self._refuse_stopped()
        if refused:
            return refused
        # Without a physical input monitor or a readable cursor, nobody can interrupt coordinate/key input. Only the
        # accessibility action path (no synthetic input at all) is allowed then.
        raw_ok = bool(self.kill.can_stop_raw_input)
        self.kill.arm()
        try:
            el = before.by_id(a.target) if a.target else None
            g = self.kill.guard
            act_fn = getattr(self.p, "act_on_element", None)   # Wayland: act through accessibility, no coordinates
            if callable(act_fn) and el is not None and a.type in ("click", "type") and act_fn(el, a, g):
                pass
            elif not raw_ok:
                return self._text("This session has no way for the user to interrupt mouse or keyboard input, so "
                                  "MCP clients can only act through accessibility actions, and this element or "
                                  "action doesn't support one. Ask the user to do this step.", True)
            elif a.type in ("click", "double_click", "right_click"):
                if el is None:
                    return self._text("click needs a target id.", True)
                self.p.click(*el.center, button="right" if a.type == "right_click" else "left",
                             count=2 if a.type == "double_click" else 1, duration_ms=180, guard=g)
            elif a.type == "move":
                self.p.move_to(*el.center, duration_ms=180, guard=g)
            elif a.type == "drag":
                end = before.by_id(a.to_target)
                self.p.drag(*el.center, *end.center, guard=g)
            elif a.type == "type":
                if el is not None and not el.focused:
                    self.p.click(*el.center, duration_ms=150, guard=g)
                    time.sleep(0.08)
                self.p.type_text(a.text, guard=g)
            elif a.type == "key":
                self.p.key(a.text, guard=g)
            elif a.type == "scroll":
                pt = el.center if el else (before.window.rect.center if before.window else self.p.cursor_pos())
                self.p.scroll(*pt, 0, a.dy or -3, guard=g)
            else:
                return self._text(f"unsupported action {a.type}", True)
        except Stopped as s:
            self._on_trip(s.reason)
            return self._text(f"Stopped by the user: {s.reason}", True)
        finally:
            self.kill.disarm()
            fn = getattr(self.p, "release_all", None)
            if callable(fn):
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    log.error("release_all failed: %s", e)
        self._last_action = a
        return self._after(a, before)

    def _after(self, a: Action, before: Observation) -> dict:
        """Waits for the app's reaction (adaptive settle, like the agent loop), then reads and verifies once."""
        self.observer.invalidate()
        shot = None
        if before.screenshot is not None and before.window is not None and a.type != "move":
            try:
                st = wait_settled(lambda: self.observer.grab(before.window), before.screenshot,
                                  quiet_s=SETTLE_QUIET_S, max_s=SETTLE_MAX_S, guard=self.kill.guard)
                shot = st.shot
            except Stopped as s:
                self._on_trip(s.reason)
                return self._text(f"Stopped by the user: {s.reason}", True)
        else:
            time.sleep(SETTLE_QUIET_S)            # nothing to watch (no screenshot), or a hover: the old fixed wait
        after = self.observer.observe(before.window, force=True, shot=shot,
                                      shot_rect=before.window.rect if shot is not None and before.window else None)
        self.last = after
        self._last_ts = time.monotonic()
        chk = verify(a, before, after)
        return self._text(f"{'ok' if chk.ok else 'no visible effect'} ({chk.how})\n{screen_text(after)}", not chk.ok)

    def _command(self, text: str) -> dict:
        """Built-in muscle memory over MCP: the shortcut that means `text` in the app in front, through the same gate."""
        from ..agent import instant
        refused = self._refuse_stopped()
        if refused:
            return refused
        fg = self.p.foreground_window()
        if fg is None:
            return self._text("No window is in front.", True)
        parsed = instant.parse(text, is_browser=bool(instant.BROWSER_APPS.search(fg.app or "")), app=fg.app or "")
        if parsed is None:
            return self._text(f"'{text}' isn't one of Mickey's everyday commands. Use observe + act instead. "
                              "`mickey shortcuts` lists them.", True)
        if any(k == "key" and instant._may_answer_dialog(p) for k, p in parsed.steps):
            return self._text(f"Needs the human: {parsed.caption} could answer a dialog. Ask the user to do it.", True)
        before = self.observer.observe(fg, force=True)
        if before.window is None or before.window.handle != fg.handle:
            return self._text(WINDOW_CHANGED, True)
        cx, cy = self.p.cursor_pos()
        actions = []
        for kind, payload in parsed.steps:
            if kind == "scroll":
                pt = (cx, cy) if fg.rect.contains(cx, cy) else fg.rect.center
                actions.append(Action("scroll", point=pt, dy=payload, reason=parsed.caption, source="mcp"))
            elif kind == "right_click":
                actions.append(Action("right_click", point=(cx, cy), reason=parsed.caption, source="mcp"))
            else:
                actions.append(Action("key", text=payload, reason=parsed.caption, source="mcp"))
        for a in actions:
            v = self.gate.check(a, before, self._ctx(before))
            self.audit.write("mcp_act", action=a.to_dict(), gate=v.decision, reason=v.reason)
            if v.decision == BLOCK:
                return self._text(f"Refused: {v.reason}", True)
            if v.decision != ALLOW and not self.allow_confirm:
                return self._text(f"Needs the human: {v.reason} Ask the user to do this step themselves.", True)
        if not bool(self.kill.can_stop_raw_input):
            return self._text("This session has no way for the user to interrupt keyboard input, so commands are off. "
                              "Ask the user to do this step.", True)
        if not self._same_foreground(before.window):
            return self._text(WINDOW_CHANGED, True)
        self.kill.arm()
        try:
            g = self.kill.guard
            for i, a in enumerate(actions):
                if a.type == "scroll":
                    self.p.scroll(*a.point, 0, a.dy, guard=g)
                elif a.type == "right_click":
                    self.p.click(*a.point, button="right", duration_ms=0, guard=g)
                else:
                    self.p.key(a.text, guard=g)
                if i + 1 < len(actions):
                    time.sleep(instant.KEY_GAP_S)
        except Stopped as s:
            self._on_trip(s.reason)
            return self._text(f"Stopped by the user: {s.reason}", True)
        finally:
            self.kill.disarm()
            fn = getattr(self.p, "release_all", None)
            if callable(fn):
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    log.error("release_all failed: %s", e)
        self._last_action = actions[-1]
        r = self._after(actions[-1], before)
        body = r["content"][0]["text"]
        if body.startswith("Stopped"):
            return r
        # a shortcut often changes nothing you can see (copy, save with no changes), so, like the instant path in the
        # agent loop, it is done once pressed; the screen that follows lets the client judge the rest
        r["isError"] = False
        r["content"][0]["text"] = f"{parsed.caption}: done\n" + body.split("\n", 1)[-1]
        return r

    def _do(self, task: str) -> dict:
        from ..agent.loop import Agent, Task
        from ..agent.planner import Planner
        from ..core.llm import build_clients
        from ..memory.store import Store
        refused = self._refuse_stopped()
        if refused:
            return refused
        if not self.kill.can_stop_raw_input:
            # the agent loop drives raw coordinate/key input; without a way for the user to interrupt it, refuse
            return self._text("This session has no way for the user to interrupt mouse or keyboard input, so "
                              "whole-task control is off. Use observe + act (accessibility actions only).", True)
        main, fast, vision = build_clients(self.cfg)
        events: list[str] = []
        own_store = self.store is None
        store = Store() if own_store else self.store
        holder: dict = {}

        def emit(k: str, d: dict) -> None:
            events.append(f"{k}: {d.get('desc') or d.get('text') or d.get('summary') or ''}")
            ag = holder.get("agent")
            if ag is None:
                return
            # Enabling MICKEY_MCP_ALLOW_DO is the user's approval of the plan. Anything the agent would ask the human
            # (a risky step, a choice, a question) is declined: the MCP client is not the user.
            if k == "plan":
                ag.respond(True, d.get("prompt"))
            elif k in ("confirm", "choices") or (k == "state" and d.get("state") == "asking"):
                ag.respond(None, d.get("prompt"))

        agent = Agent(self.p, self.observer, Planner(main, vision, fast), store, self.gate, self.kill, self.audit,
                      emit=emit)
        holder["agent"] = agent
        result: dict = {}
        t = threading.Thread(target=lambda: result.update(agent.run(Task(task))), daemon=True)
        t.start()
        t.join()
        if own_store:
            store.close()
        if self.kill.tripped:
            self._on_trip(self.kill.tripped)   # a stop during the task keeps the whole session stopped
        return self._text(f"{'ok' if result.get('ok') else 'not done'}: {result.get('summary', '')}\n"
                          + "\n".join(events[-30:]), not result.get("ok"))

    # ------------------------------------------------------------------------------------------- main loop
    def serve(self, inp=None) -> int:
        inp = inp or sys.stdin
        for line in inp:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except (ValueError, RecursionError):
                self._send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            resp = self.handle(req)
            if resp is not None:
                self._send(resp)
        return 0


def main() -> int:
    # stdout carries the protocol; logs must never go there
    import logging
    logging.getLogger("mickey").handlers = [logging.StreamHandler(sys.stderr)]
    from ..memory.store import Store
    return McpServer(store=Store()).serve()     # lets the gate know which apps the user has confirmed runs in


if __name__ == "__main__":
    sys.exit(main())
