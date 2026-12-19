"""One client for any OpenAI-compatible chat endpoint, written with only the standard library.

It replaces the three copied DeepSeek clients in phase1/. It handles timeouts, retries with backoff, JSON-mode
replies (with a fallback that pulls out a {...} block when a model ignores JSON mode), streaming, and images.
"""

from __future__ import annotations

import base64
import http.client
import select
import io
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterator, Optional

from .log import get_logger

log = get_logger("llm")


class LLMError(Exception):
    pass


class ToolsUnsupported(LLMError):
    """The endpoint (or model) doesn't support native function calling."""


def parse_tool_calls(body: dict) -> list[dict]:
    """The function calls in a chat-completions reply. Arguments arrive as a JSON string; a call whose arguments
    aren't valid JSON is skipped (so a half-formed call never turns into an action)."""
    msg = (body.get("choices") or [{}])[0].get("message") or {}
    out: list[dict] = []
    for c in msg.get("tool_calls") or []:
        fn = (c or {}).get("function") or {}
        raw = fn.get("arguments")
        try:
            args = json.loads(raw) if isinstance(raw, str) and raw.strip() else (raw or {})
        except ValueError:
            continue
        if fn.get("name") and isinstance(args, dict):
            out.append({"name": str(fn["name"]), "arguments": args})
    return out


def _needs_proxy(url: str) -> bool:
    """True when the system says to reach this address through a proxy (the plain urllib path handles those)."""
    try:
        parts = urllib.parse.urlsplit(url)
        if urllib.request.getproxies().get(parts.scheme) and not urllib.request.proxy_bypass(parts.hostname or ""):
            return True
    except Exception:  # noqa: BLE001
        return True
    return False


def _has_unread(conn: http.client.HTTPConnection) -> bool:
    """True when an idle connection has bytes waiting (or has been closed): it must not be reused."""
    sock = getattr(conn, "sock", None)
    if sock is None:
        return False
    try:
        return bool(select.select([sock], [], [], 0)[0])
    except (OSError, ValueError):
        return True


class _Reply:
    """What `_request` returns on the kept-open path: reads like urlopen's reply (context manager, .read(), lines).
    The connection goes back to the pool only when the whole reply was read; otherwise it is dropped."""

    def __init__(self, client: "LLMClient", conn: http.client.HTTPConnection, resp: http.client.HTTPResponse):
        self._client, self._conn, self._resp = client, conn, resp
        self._deadline = time.monotonic() + max(2 * client.timeout_s, 5.0)   # the socket timeout is per read; this is overall

    def read(self, *a):
        try:
            if a:
                return self._resp.read(*a)
            # in chunks, so a server that trickles one byte at a time can't keep the call alive past the deadline
            parts = []
            while True:
                chunk = self._resp.read1(8192)   # one socket read at a time, so the deadline is checked between them
                if not chunk:
                    if self._resp.length:      # the server closed before sending all it promised
                        raise http.client.IncompleteRead(b"".join(parts), self._resp.length)
                    return b"".join(parts)
                parts.append(chunk)
                if time.monotonic() > self._deadline:
                    raise socket.timeout("the reply took too long to arrive")
        except http.client.HTTPException as e:   # IncompleteRead and friends: same family as a dropped connection
            raise urllib.error.URLError(e) from e

    def __iter__(self):
        return iter(self._resp)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        # older Pythons leave a fully read reply open (length 0) instead of closed
        if self._resp.length == 0 and not self._resp.isclosed():
            self._resp.close()      # the connection can't send again until its reply is closed
        done = self._resp.isclosed()
        if exc[0] is None and done and not self._resp.will_close:
            self._client._give_back(self._conn)
        else:
            self._conn.close()
        return False


class LLMClient:
    def __init__(self, base_url: str, model: str, api_key: str, timeout_s: float = 20.0, max_retries: int = 2):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.reuse_connection = os.environ.get("MICKEY_LLM_REUSE", "1") != "0"
        self._idle: list[http.client.HTTPConnection] = []   # open connections waiting for the next call
        self._idle_lock = threading.Lock()

    @property
    def available(self) -> bool:
        local = any(h in self.base_url for h in ("localhost", "127.0.0.1", "0.0.0.0"))
        return bool(self.model) and (bool(self.api_key) or local)

    def _scrub(self, text: str) -> str:
        """Error bodies can echo the request back; never let the key travel into a message or a log."""
        return text.replace(self.api_key, "***") if self.api_key and len(self.api_key) > 6 else text

    def _url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return self.base_url + "/chat/completions"
        return self.base_url + "/chat/completions"

    def _request(self, payload: dict, stream: bool = False):
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = self._url()
        if not self.reuse_connection or _needs_proxy(url):
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            return urllib.request.urlopen(req, timeout=self.timeout_s)
        return self._send_kept(url, data, headers)

    # -- one connection kept open between calls (saves the TCP + TLS handshake on every step) --

    def _connect(self, url: str) -> http.client.HTTPConnection:
        parts = urllib.parse.urlsplit(url)
        cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        return cls(parts.hostname, parts.port, timeout=self.timeout_s)

    def warm(self) -> None:
        """Open a connection now (in the background), so the first real call doesn't pay for the handshake.
        Never raises: if it can't connect, the first real call will report why."""
        def go() -> None:
            try:
                url = self._url()
                if not self.available or not self.reuse_connection or _needs_proxy(url):
                    return
                with self._idle_lock:
                    if self._idle:
                        return
                conn = self._connect(url)
                conn.connect()
                self._give_back(conn)
            except Exception:  # noqa: BLE001 - warming is best-effort
                pass
        threading.Thread(target=go, daemon=True, name="mickey-llm-warm").start()

    def _give_back(self, conn: http.client.HTTPConnection) -> None:
        with self._idle_lock:
            if len(self._idle) < 4:
                self._idle.append(conn)
                return
        conn.close()

    def close(self) -> None:
        with self._idle_lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()

    def _send_kept(self, url: str, data: bytes, headers: dict):
        parts = urllib.parse.urlsplit(url)
        target = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
        for attempt in (0, 1):
            with self._idle_lock:
                conn = self._idle.pop() if self._idle else None
            if conn is not None and _has_unread(conn):   # the server closed it, or sent bytes nobody asked for
                conn.close()
                conn = None
            reused = conn is not None
            if conn is None:
                conn = self._connect(url)
            try:
                conn.request("POST", target, body=data, headers=headers)
                resp = conn.getresponse()
            except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError,
                    ConnectionAbortedError, http.client.CannotSendRequest, http.client.BadStatusLine) as e:
                conn.close()
                if reused and attempt == 0:
                    continue      # the server closed an idle connection: open a new one and send again
                raise urllib.error.URLError(e) from e
            except (socket.timeout, TimeoutError):
                conn.close()
                raise
            except (OSError, http.client.HTTPException) as e:
                conn.close()
                if isinstance(e, ConnectionError):
                    raise
                raise urllib.error.URLError(e) from e
            if resp.status >= 300:
                body = resp.read()
                if resp.will_close:
                    conn.close()
                else:
                    self._give_back(conn)
                raise urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, io.BytesIO(body))
            return _Reply(self, conn, resp)
        raise urllib.error.URLError("could not reach the model server")

    def chat(self, messages: list[dict], *, json_mode: bool = False, max_tokens: int = 800,
             temperature: float = 0.0, model: Optional[str] = None) -> str:
        if not self.available:
            raise LLMError("No language model is configured. Set DEEPSEEK_API_KEY, or another key/endpoint, in the config.")
        payload = {"model": model or self.model, "messages": messages, "max_tokens": max_tokens,
                   "temperature": temperature}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                with self._request(payload) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                content = (body.get("choices") or [{}])[0].get("message", {}).get("content") or ""
                if content.strip():
                    return content
                last = LLMError(f"empty reply (finish_reason={(body.get('choices') or [{}])[0].get('finish_reason')})")
                payload["max_tokens"] = min(int(payload["max_tokens"] * 2), 4000)  # reasoning models can use up the token budget
            except urllib.error.HTTPError as e:
                detail = self._scrub(e.read().decode("utf-8", "replace"))[:300]
                last = LLMError(f"HTTP {e.code}: {detail}")
                if e.code == 400 and json_mode and "response_format" in payload:
                    payload.pop("response_format")  # some local servers reject JSON mode
                elif e.code in (401, 403, 404):
                    break
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
                last = LLMError(f"network: {e}")
            except ValueError as e:
                last = LLMError(f"bad response: {e}")
            log.warning("llm attempt %d failed: %s", attempt + 1, last)
            time.sleep(min(2.0, 0.4 * (2 ** attempt)))
        raise LLMError(str(last))

    def chat_tools(self, messages: list[dict], tools: list[dict], *, max_tokens: int = 1800,
                   temperature: float = 0.0, model: Optional[str] = None, force: Optional[str] = None) -> list[dict]:
        """Native function calling. Returns the calls the model made, as [{"name": str, "arguments": dict}].

        `tools` is the OpenAI `tools` list. `force` names a function the model must call. Raises `ToolsUnsupported`
        when the server doesn't do function calling (so the caller can fall back to JSON replies), and LLMError for
        everything else. An empty list means the model answered in plain text instead of calling anything."""
        if not self.available:
            raise LLMError("No language model is configured.")
        payload = {"model": model or self.model, "messages": messages, "max_tokens": max_tokens,
                   "temperature": temperature, "tools": tools,
                   "tool_choice": {"type": "function", "function": {"name": force}} if force else "auto"}
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                with self._request(payload) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                return parse_tool_calls(body)
            except urllib.error.HTTPError as e:
                detail = self._scrub(e.read().decode("utf-8", "replace"))[:300]
                if e.code in (400, 404, 422) and re.search(r"tool|function", detail, re.I):
                    raise ToolsUnsupported(f"HTTP {e.code}: {detail}") from e
                last = LLMError(f"HTTP {e.code}: {detail}")
                if e.code in (400, 401, 403, 404):
                    break
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
                last = LLMError(f"network: {e}")
            except ValueError as e:
                last = LLMError(f"bad response: {e}")
            log.warning("llm tool attempt %d failed: %s", attempt + 1, last)
            time.sleep(min(2.0, 0.4 * (2 ** attempt)))
        raise LLMError(str(last))

    def list_models(self) -> list[str]:
        """Model names the server offers (GET /v1/models: vLLM, Ollama, llama.cpp, LM Studio, OpenAI, ...)."""
        root = self.base_url
        for tail in ("/chat/completions",):
            if root.endswith(tail):
                root = root[: -len(tail)]
        url = root.rstrip("/") + ("/models" if root.rstrip("/").endswith("/v1") else "/v1/models")
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=min(self.timeout_s, 8)) as r:
                body = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ValueError) as e:
            raise LLMError(f"couldn't list models at {url}: {e}") from e
        return [str(m.get("id")) for m in (body.get("data") or []) if isinstance(m, dict) and m.get("id")]

    def first_token_probs(self, messages: list[dict], top: int = 20, model: Optional[str] = None) -> dict[str, float]:
        """One forward pass, no decoding: the probabilities of the first answer token's top alternatives.
        This is how open models give a typed answer (the SemIf/so1 approach). It needs a server that returns
        `logprobs` (llama.cpp server, vLLM, Ollama's OpenAI endpoint, DeepSeek's chat API, OpenAI)."""
        if not self.available:
            raise LLMError("No language model is configured.")
        payload = {"model": model or self.model, "messages": messages, "max_tokens": 1, "temperature": 0.0,
                   "logprobs": True, "top_logprobs": min(20, max(1, top))}
        try:
            with self._request(payload) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            return parse_top_logprobs(body)
        except urllib.error.HTTPError as e:
            raise LLMError(f"HTTP {e.code}: {self._scrub(e.read().decode('utf-8', 'replace'))[:200]}") from e
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            raise LLMError(f"network: {e}") from e
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise LLMError(f"this endpoint doesn't return logprobs: {e}") from e

    def chat_json(self, messages: list[dict], **kw) -> dict:
        text = self.chat(messages, json_mode=True, **kw)
        return parse_json_loose(text)

    def stream(self, messages: list[dict], max_tokens: int = 400) -> Iterator[str]:
        if not self.available:
            raise LLMError("No language model is configured.")
        payload = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": True}
        try:
            resp = self._request(payload, stream=True)
        except Exception as e:  # noqa: BLE001 - reported, not hidden
            raise LLMError(f"stream failed: {e}") from e
        with resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    delta = json.loads(chunk)["choices"][0].get("delta", {}).get("content")
                except (ValueError, KeyError, IndexError):
                    continue
                if delta:
                    yield delta


def parse_top_logprobs(body: dict) -> dict[str, float]:
    """Reads the first output token's alternatives from a chat-completions response. Tokens are stripped of
    whitespace, and probabilities of tokens that strip to the same text are added together."""
    import math
    choice = body["choices"][0]
    lp = choice.get("logprobs") or {}
    content = lp.get("content")
    if content:
        first = content[0]
        alts = first.get("top_logprobs") or [{"token": first["token"], "logprob": first["logprob"]}]
        pairs = [(a["token"], a["logprob"]) for a in alts]
    elif lp.get("top_logprobs"):                       # legacy completions shape: [{token: logprob, ...}]
        pairs = list(lp["top_logprobs"][0].items())
    else:
        raise KeyError("no logprobs in the response")
    out: dict[str, float] = {}
    for tok, l in pairs:
        t = str(tok).strip()
        if t:
            out[t] = out.get(t, 0.0) + math.exp(float(l))
    return out


def parse_json_loose(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        v = json.loads(text)
        if isinstance(v, dict):
            return v
    except ValueError:
        pass
    # The first complete object wins: models sometimes add prose or several objects after it.
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            v, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(v, dict):
            return v
    raise LLMError(f"model did not return JSON: {text[:200]!r}")


def image_part(image, max_side: int = 1280) -> dict:
    """A PIL image turned into an OpenAI-style image_url content part (JPEG, downscaled)."""
    img = image.convert("RGB")
    scale = min(1.0, max_side / max(img.size))
    if scale < 1.0:
        img = img.resize((int(img.width * scale), int(img.height * scale)))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}


def build_clients(cfg) -> tuple[LLMClient, Optional[LLMClient], Optional[LLMClient]]:
    """Returns the (main, fast, vision) clients. fast and vision are None when not configured."""
    is_local = any(h in cfg.llm.base_url for h in ("localhost", "127.0.0.1", "0.0.0.0"))
    actual_timeout = max(cfg.llm.timeout_s, 120.0) if is_local else cfg.llm.timeout_s
    main = LLMClient(cfg.llm.base_url, cfg.llm.model, cfg.api_key(), actual_timeout, cfg.llm.max_retries)
    fast = None
    if cfg.llm.fast_model:
        fast = LLMClient(cfg.llm.fast_base_url or cfg.llm.base_url, cfg.llm.fast_model,
                         cfg.api_key(cfg.llm.fast_api_key_env) if cfg.llm.fast_api_key_env else cfg.api_key(),
                         min(actual_timeout, 8.0), 1)
    vision = None
    if cfg.llm.vision_model and cfg.safety.send_screenshots_to_cloud:
        vision = LLMClient(cfg.llm.base_url, cfg.llm.vision_model, cfg.api_key(), actual_timeout + 10,
                           cfg.llm.max_retries)
    return main, fast, vision
