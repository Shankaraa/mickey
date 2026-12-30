# Running Mickey on your own model

Mickey talks to any OpenAI-compatible server, so a model on your own machine works the same as a hosted one. Nothing
leaves your computer. Switch with `mickey use <name>`; `mickey use` alone lists the presets and `mickey models` shows
what the server offers.

| Server | Start it | Then |
|---|---|---|
| **vLLM** (GPU) | `vllm serve Qwen/Qwen3-8B-Instruct --enable-auto-tool-choice --tool-call-parser hermes` | `mickey use vllm --model Qwen/Qwen3-8B-Instruct` |
| **Ollama** | `ollama serve` and `ollama pull qwen3:8b` | `mickey use ollama --model qwen3:8b` |
| **llama.cpp** (CPU) | `llama-server -m model.gguf --jinja` | `mickey use llamacpp` |
| **LM Studio** | start the local server in the Developer tab | `mickey use lmstudio` |

## Function calling

Mickey asks for each action as a native function call (`act`) when the server supports it, and falls back to plain JSON
replies when it doesn't (`llm.tool_calling`: `auto`, `on`, `off`). For vLLM, tool calling needs
`--enable-auto-tool-choice` and a `--tool-call-parser` that matches the model family (`hermes` for Qwen and most
Hermes-style models; see the vLLM docs for others). If you skip the flags, Mickey still works through the JSON path.

## Faster, with a small model for easy steps

```bash
mickey config llm.fast_model=qwen3:4b llm.fast_base_url=http://127.0.0.1:11434/v1
```

Easy steps (short screens, no recent failure) go to the fast model; harder ones go to the main model.

## Quick decisions from your model's logits

`decide.base_url` and `decide.model` point the one-token "quick decision" backend at any server that returns `logprobs`
(vLLM, llama.cpp, Ollama's OpenAI endpoint). See the README for how trust is earned per app.

## Tell us what works

Which models handled function calling, and how fast were they on your hardware? Open an issue, or add a row here.

| Model | Server | Function calling | Notes |
|---|---|---|---|
| **Qwen3 1.7B** | **Ollama 0.40.21** | Short-prompt native `tool_calls` verified at the API level; Mickey's native action path is unverified | CPU-only planning took about 40 seconds. At temperature 0, the full planner prompt sometimes returned empty content with `finish_reason=length`. `/no_think` worked in the direct API test; `think:false` did not. A reported `mickey do` run generated a plan after an empty-reply warning, then stopped at safety confirmation; no action was run. |
| **Qwen3 1.7B** | **Ollama 0.40.25** | A short forced `act` call and Mickey's planner both returned no parsed native call; the planner's JSON fallback produced a validated action on a synthetic screen | The planner chose `click` for the synthetic `Demo` button after about 79 seconds with a 120-second client timeout. No real desktop action was run. |
| *(your report here)* | | | |
