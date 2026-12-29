"""Configuration. Defaults come from code, then a JSON file (~/.config/mickey/config.json or %APPDATA%\\mickey\\config.json),
then environment variables. It deliberately uses JSON so it needs no extra dependencies.
A `.env` file in the repo root is read too.
"""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .log import get_logger

log = get_logger("config")


@dataclass
class LLMConfig:
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-chat"
    api_key_env: str = "DEEPSEEK_API_KEY"
    fast_model: str = ""                 # e.g. a local llama.cpp model: fast_base_url=http://127.0.0.1:8080/v1
    fast_base_url: str = ""
    fast_api_key_env: str = ""
    vision_model: str = ""               # e.g. "deepseek-v4-flash-vision-exp"; empty means no cloud vision
    timeout_s: float = 20.0
    max_retries: int = 2
    tool_calling: str = "auto"           # auto | on | off. Use the model's native function calling for actions (falls back to JSON)


@dataclass
class SafetyConfig:
    auto_run_safe_plans: bool = False    # off by default: every plan waits for Enter (adversarial review A3)
    lock_mouse: bool = True              # block physical mouse input during long drawings; any key unlocks and stops
    auto_approve_programs: bool = False  # opt-in: skip the separate consent card for long drawing/typing programs
    auto_run_after_trust: int = 3        # after this many confirmed runs of the same app and task, auto-run is offered
    countdown_ms: int = 1200
    kill_on_mouse_move_px: int = 12
    send_screenshots_to_cloud: bool = False   # privacy default: screenshots stay local unless enabled
    redact_secrets_in_prompts: bool = True
    max_steps_per_task: int = 0          # 0 = no cap. The kill switch, the stuck-loop guard and the safety gate still apply
    blocked_apps: list = field(default_factory=lambda: ["keepassxc", "keepass.exe", "1password.exe", "bitwarden"])
    guide_only_apps: list = field(default_factory=list)
    allow_keys: list = field(default_factory=list)


@dataclass
class PerceptionConfig:
    ocr: str = "auto"                    # auto | rapidocr | tesseract | off
    detector: str = "heuristic"          # heuristic | onnx:<path> | off
    max_elements: int = 300
    max_tree_visits: int = 1500
    tree_timeout_ms: int = 1500
    cache_windows: int = 32


@dataclass
class WorldConfig:
    enabled: bool = True                 # the world model is still only used per app once it beats the kNN baseline on held-out episodes
    latent_dim: int = 48                 # PCA-whitened size of the frozen state features
    hidden: int = 128
    min_transitions: int = 40
    ood_percentile: float = 95.0
    train_epochs: int = 300


@dataclass
class SpeedConfig:
    """The latency profile.
    adaptive (on by default, every profile): after an action, watch the window instead of sleeping. Mickey looks again
    as soon as the app has reacted and finished redrawing; when nothing changes it waits settle_ms, as before, so a
    slow app is never read half-drawn. A window that never holds still (a video) gets at most 0.5 s per step.
    lean (off by default) = no cursor animation, memory writes in the background, and the click gaps below."""
    lean: bool = False
    pacing_ms: float = 0.0               # gap between move/press/release in lean mode; raise it if an app misses clicks
    settle_ms: int = 250                 # fixed wait (off lean), or the "nothing changed" wait (lean, adaptive)
    adaptive: bool = True                # watch the window and stop waiting once it has reacted and held still
    settle_max_ms: int = 2000            # adaptive: never wait longer than this for an app that keeps changing


@dataclass
class DecideConfig:
    """Fast typed decisions (decide/). Each backend acts only once calibration shows it's precise for an app."""
    enabled: bool = True
    backends: str = "head,logits"        # head = local numpy decision head; logits = an open model's first-token logprobs
    base_url: str = ""                   # for logits: any OpenAI-compatible server with logprobs, e.g. http://127.0.0.1:8080/v1
    model: str = ""                      # e.g. a Qwen3 4B GGUF in llama-server. Empty = the logits backend is off
    api_key_env: str = ""
    threshold: float = 0.85              # calibrated confidence needed to act
    max_options: int = 20
    timeout_s: float = 3.0


@dataclass
class UIConfig:
    hotkey: str = "alt+m"                # M for Mickey. Ctrl+Space collides with IME toggles and editor autocomplete (review #33)
    hotkey_also: str = "ctrl+shift+space"  # the earlier hotkey keeps working; "" turns it off
    hotkey_open: str = "ctrl+m"            # one more way to bring up the chat bar; "" turns it off
    double_tap_ctrl: bool = True         # tap Ctrl twice to call Mickey (Windows; see mickey/ui/doubletap.py)
    hand_gestures: bool = True           # with the third eye on: open palm = stop, swipe = scroll, pinch = click what you look at
    pick_pointer: bool = True            # while Mickey runs, your pointer is the pick (Windows; restored when it quits)
    pick_style: str = "friendly"         # how the Mickey pick talks: friendly | professional | genz | cheeky | calm (mickey/ui/attitude.py)
    tray: bool = True                   # the pick by the clock: click to ask, right-click for the menu (Windows)
    shell: str = "auto"                  # auto | tk | terminal
    theme: str = "auto"                  # auto | dark | light
    reduce_motion: bool = False
    narrate_voice: bool = False          # speak short replies out loud (opt-in; see mickey/speak.py)
    companion: bool = True               # the small pointer that flies to each target before Mickey acts
    talk_hotkey: str = "ctrl+shift+m"    # hold to talk (needs the voice extras); "" turns it off
    language: str = "en"                 # the language you speak to Mickey: en, hi, ta, ... or auto (mickey languages)
    check_updates: bool = False          # on start, check GitHub for a newer release and show a notice (never installs; off by default)
    talk_autorun: bool = False           # run what was heard at once instead of putting it in the bar first


@dataclass
class VoiceConfig:
    listen_while_working: bool = False   # open the microphone while a task runs, so "Mickey, ..." can steer it. Off until you turn it on.
    stt: str = "local"                   # local | openai | groq | a server address. Only "local" keeps your voice on this computer.
    stt_model: str = "tiny.en"           # faster-whisper model for stt=local
    speak: bool = False                  # say replies out loud
    require_wake_word: bool = True       # act only when you say "Mickey" (stop and pause always work)
    awake_minutes: float = 5.0           # always-listen: after "Mickey" or a command, this long without needing the name; 0 = say it every time


@dataclass
class FilesConfig:
    save_dir: str = ""                   # where Mickey saves a new file when you don't name a folder; "" = the app's own choice


@dataclass
class Config:
    llm: LLMConfig = field(default_factory=LLMConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    perception: PerceptionConfig = field(default_factory=PerceptionConfig)
    world: WorldConfig = field(default_factory=WorldConfig)
    decide: DecideConfig = field(default_factory=DecideConfig)
    speed: SpeedConfig = field(default_factory=SpeedConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    files: FilesConfig = field(default_factory=FilesConfig)
    platform: str = "auto"               # auto | windows | linux | fake | noca
    log_level: str = "INFO"

    def api_key(self, env_name: str | None = None) -> str:
        """MICKEY_LLM_API_KEY is provider-neutral, so using another platform never means renaming the key to
        DEEPSEEK_API_KEY. An explicit env_name (fast/vision/decide) is looked up as given."""
        if env_name is None:
            return os.environ.get("MICKEY_LLM_API_KEY") or os.environ.get(self.llm.api_key_env, "")
        return os.environ.get(env_name, "")

    def to_dict(self) -> dict:
        return asdict(self)


def config_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return Path(os.environ.get("MICKEY_CONFIG", base / "mickey" / "config.json"))


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            v = v.strip().strip('"').strip("'")
            os.environ.setdefault(k, v)
    except OSError as e:
        log.warning("could not read %s: %s", path, e)


_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off", "")


def _non_negative(key: str, n: int) -> int:
    if n < 0 and key.endswith(("max_steps_per_task", "countdown_ms", "kill_on_mouse_move_px")):
        raise ValueError(f"{key}: must not be negative, got {n}")
    return n


def coerce(default, v, key: str = ""):
    """`v` converted to the type of `default` (a config file or a `key=value` string may hold "false", "3", "a,b").
    Raises ValueError when it can't be converted, so a wrong value is never stored as a different type."""
    if isinstance(default, bool):
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)) and v in (0, 1):
            return bool(v)
        if isinstance(v, str) and v.strip().lower() in _TRUE + _FALSE:
            return v.strip().lower() in _TRUE
        raise ValueError(f"{key}: expected true/false, got {v!r}")
    if isinstance(default, int):
        if isinstance(v, bool):
            raise ValueError(f"{key}: expected a whole number, got {v!r}")
        if isinstance(v, float) and v.is_integer():
            return _non_negative(key, int(v))
        if isinstance(v, (int, str)):
            try:
                return _non_negative(key, int(str(v).strip()))
            except ValueError as e:
                if "must not be negative" in str(e):
                    raise
        raise ValueError(f"{key}: expected a whole number, got {v!r}")
    if isinstance(default, float):
        if isinstance(v, bool):
            raise ValueError(f"{key}: expected a number, got {v!r}")
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{key}: expected a number, got {v!r}") from None
        if not math.isfinite(f):
            raise ValueError(f"{key}: expected a normal number, got {v!r}")
        if key.endswith("timeout_s") and f <= 0:
            raise ValueError(f"{key}: must be more than 0 seconds, got {v!r}")
        return f
    if isinstance(default, list):
        if isinstance(v, list):
            if "apps" in key or "keys" in key:
                return [str(x) for x in v if x is not None and not isinstance(x, (dict, list))]
            return [str(x) if not isinstance(x, (int, float, bool)) else x for x in v]
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        raise ValueError(f"{key}: expected a list, got {v!r}")
    if isinstance(default, str):
        if isinstance(v, (dict, list)):
            raise ValueError(f"{key}: expected text, got {v!r}")
        text = v if isinstance(v, str) else str(v)
        if key.endswith("base_url") and text.strip() and not text.strip().lower().startswith(("http://", "https://")):
            raise ValueError(f"{key}: must start with http:// or https://, got {text[:40]!r}")
        return text
    return v


def _merge(dc, data, prefix: str = "") -> None:
    """Applies a parsed config file onto dataclass `dc`. Unknown keys and values of the wrong shape are skipped with
    a warning (the default stays), so one bad entry never replaces a whole section or crashes start-up."""
    if not isinstance(data, dict):
        log.warning("config section %r should be an object, got %s; defaults used", prefix.rstrip(".") or "(root)",
                    type(data).__name__)
        return
    for k, v in data.items():
        key = f"{prefix}{k}"
        if not isinstance(k, str) or k.startswith("_") or k not in getattr(dc, "__dataclass_fields__", {}):
            log.warning("unknown config key %r ignored", key)
            continue
        cur = getattr(dc, k)
        if hasattr(cur, "__dataclass_fields__"):
            _merge(cur, v, key + ".")
            continue
        try:
            setattr(dc, k, coerce(cur, v, key))
        except (ValueError, TypeError, AttributeError) as e:
            log.warning("config value ignored: %s", e)


def file_config(path: Path | None = None) -> Config:
    """Defaults plus the config file only, without environment overrides (what `mickey config k=v` edits and saves,
    so an environment variable set for one session never gets written into the file)."""
    cfg = Config()
    p = path or config_path()
    if p.is_file():
        try:
            _merge(cfg, json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, AttributeError, RecursionError) as e:
            log.error("config file %s is invalid, so the defaults are used: %s", p, e)
            cfg = Config()
    return cfg


def set_value(cfg: Config, key: str, raw: str) -> object:
    """Sets dotted `key` (an existing leaf such as safety.max_steps_per_task) from the string `raw`, converted to the
    default's type. Raises KeyError for a key that doesn't exist or names a whole section, ValueError for a bad value."""
    parts = key.split(".")
    node = cfg
    for p_ in parts[:-1]:
        if p_.startswith("_") or p_ not in getattr(node, "__dataclass_fields__", {}):
            raise KeyError(key)
        node = getattr(node, p_)
        if not hasattr(node, "__dataclass_fields__"):
            raise KeyError(key)
    leaf = parts[-1]
    if leaf.startswith("_") or leaf not in getattr(node, "__dataclass_fields__", {}):
        raise KeyError(key)
    cur = getattr(node, leaf)
    if hasattr(cur, "__dataclass_fields__"):
        raise KeyError(key)          # a section can't be replaced by a value
    val = coerce(cur, raw, key)
    setattr(node, leaf, val)
    return val


def load_config(path: Path | None = None) -> Config:
    repo = Path(__file__).resolve().parents[2]
    for p in (repo / ".env", config_path().parent / ".env"):
        _load_dotenv(p)
    cfg = file_config(path)
    env_map = {
        "MICKEY_PLATFORM": ("platform", None),
        "MICKEY_LLM_BASE_URL": ("base_url", cfg.llm),
        "MICKEY_LLM_MODEL": ("model", cfg.llm),
        "MICKEY_FAST_MODEL": ("fast_model", cfg.llm),
        "MICKEY_FAST_BASE_URL": ("fast_base_url", cfg.llm),
        "MICKEY_VISION_MODEL": ("vision_model", cfg.llm),
        "MICKEY_DECIDE_BASE_URL": ("base_url", cfg.decide),
        "MICKEY_DECIDE_MODEL": ("model", cfg.decide),
        "MICKEY_DECIDE_BACKENDS": ("backends", cfg.decide),
    }
    if os.environ.get("MICKEY_LEAN") in ("0", "1"):
        cfg.speed.lean = os.environ["MICKEY_LEAN"] == "1"
    if os.environ.get("MICKEY_SEND_SCREENSHOTS") in ("0", "1"):
        cfg.safety.send_screenshots_to_cloud = os.environ["MICKEY_SEND_SCREENSHOTS"] == "1"
    for env, (attr, obj) in env_map.items():
        if os.environ.get(env):
            setattr(obj or cfg, attr, os.environ[env])
    return cfg


def save_config(cfg: Config, path: Path | None = None) -> Path:
    p = path or config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg.to_dict(), indent=2), encoding="utf-8")
    return p
