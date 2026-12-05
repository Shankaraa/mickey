"""Ready-made settings for the model servers people actually use, so switching is one command:

    mickey use vllm --model Qwen/Qwen3-8B-Instruct
    mickey use ollama --model qwen3:8b
    mickey use deepseek

Local servers (vLLM, Ollama, llama.cpp, LM Studio) speak the same OpenAI-compatible protocol Mickey already uses, so
nothing here is special-cased. A preset only fills in `llm.base_url`, `llm.model` and `llm.api_key_env`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    model: str            # a sensible default; override with --model
    api_key_env: str      # "" for local servers that need no key
    local: bool
    note: str


PROVIDERS: dict[str, Provider] = {p.name: p for p in [
    Provider("deepseek", "https://api.deepseek.com", "deepseek-chat", "DEEPSEEK_API_KEY", False,
             "Hosted, inexpensive. Set DEEPSEEK_API_KEY."),
    Provider("openai", "https://api.openai.com/v1", "gpt-4o-mini", "OPENAI_API_KEY", False,
             "Hosted. Set OPENAI_API_KEY."),
    Provider("openrouter", "https://openrouter.ai/api/v1", "deepseek/deepseek-chat", "OPENROUTER_API_KEY", False,
             "One key, many models. Set OPENROUTER_API_KEY."),
    Provider("vllm", "http://127.0.0.1:8000/v1", "", "", True,
             "Local GPU server. Start it with: vllm serve <model> --enable-auto-tool-choice --tool-call-parser hermes"),
    Provider("ollama", "http://127.0.0.1:11434/v1", "qwen3:8b", "", True,
             "Local, easy. Start it with: ollama serve  (then: ollama pull qwen3:8b)"),
    Provider("llamacpp", "http://127.0.0.1:8080/v1", "local", "", True,
             "Local, runs on a CPU. Start it with: llama-server -m <model>.gguf --jinja"),
    Provider("lmstudio", "http://127.0.0.1:1234/v1", "local", "", True,
             "Local, with a desktop app. Start its server from the Developer tab."),
]}


def apply_provider(cfg, name: str, model: str = "", base_url: str = "") -> Provider:
    """Writes the preset into `cfg.llm`. Returns the preset. Raises KeyError for an unknown name."""
    p = PROVIDERS[name.strip().lower()]
    cfg.llm.base_url = (base_url or p.base_url).rstrip("/")
    cfg.llm.model = model or p.model
    cfg.llm.api_key_env = p.api_key_env
    return p
