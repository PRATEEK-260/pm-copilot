"""The only module that talks to an LLM. Swapping Gemini for Azure OpenAI means changing this file.

- Structured output: every call returns a Pydantic model; invalid JSON is retried with the error (max 2 retries).
- Cache: every successful output is saved by a hash of its inputs. Safe mode replays the cache and never calls the API.
- Trace: each call is recorded for the "Why?" panel.
"""

import hashlib
import json
import time
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from . import config

T = TypeVar("T", bound=BaseModel)
MAX_RETRIES = 2


class LLMUnavailable(RuntimeError):
    pass


_client = None


def _get_client():
    global _client
    if _client is None:
        if not config.GEMINI_API_KEY:
            raise LLMUnavailable("GEMINI_API_KEY is not set. Add it to .env, or turn on safe mode.")
        from google import genai
        from google.genai import types

        # v1beta: system instructions and JSON-schema output are not enabled on v1.
        _client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(api_version="v1beta", timeout=REQUEST_TIMEOUT_MS))
    return _client


def _cache_key(system: str, prompt: str, schema: type[BaseModel]) -> str:
    payload = json.dumps([config.GEMINI_MODEL, system, prompt, schema.__name__, schema.model_json_schema()], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:24]


def generate_json(
    prompt: str,
    schema: type[T],
    *,
    system: str = "",
    step: str = "llm",
    trace: list | None = None,
    safe_mode: bool | None = None,
    thinking_level: str | None = None,
) -> T:
    safe_mode = config.SAFE_MODE if safe_mode is None else safe_mode
    key = _cache_key(system, prompt, schema)
    cache_file = config.CACHE_DIR / f"{step}-{key}.json"
    started = time.perf_counter()

    if cache_file.exists():
        result = schema.model_validate_json(cache_file.read_text())
        _record(trace, step, schema.__name__, started, source="cache", attempts=0)
        return result
    if safe_mode:
        raise LLMUnavailable(f"Safe mode is on and there is no cached output for step '{step}'. Run it once online first.")

    from google.genai import types

    client = _get_client()
    contents = prompt
    last_error = ""
    for attempt in range(1, MAX_RETRIES + 2):
        if last_error:
            contents = f"{prompt}\n\nYour previous answer was invalid: {last_error}\nReturn corrected JSON only."
        resp, model_used = _call_with_backoff(
            lambda model: client.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system or None,
                    response_mime_type="application/json",
                    # Full JSON Schema: keeps Pydantic constraints (gt, max_length, ...) that response_schema rejects.
                    response_json_schema=schema.model_json_schema(),
                    thinking_config=_thinking(model, thinking_level),
                    temperature=0,
                ),
            )
        )
        try:
            result = schema.model_validate_json((resp.text if resp else "") or "")
        except ValidationError as e:
            last_error = str(e)[:800]
            continue
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(result.model_dump_json(indent=2))
        _record(trace, step, schema.__name__, started, source=model_used, attempts=attempt)
        return result
    raise ValueError(f"LLM output for '{step}' failed validation after {MAX_RETRIES + 1} attempts: {last_error}")


def generate_tool_calls(
    prompt: str,
    tools: dict[str, tuple[str, type[BaseModel]]],
    *,
    system: str = "",
    step: str = "tools",
    trace: list | None = None,
    safe_mode: bool | None = None,
    thinking_level: str | None = "LOW",
) -> list[dict]:
    """Function calling. `tools` maps name -> (description, args model). The model must call at least one tool.

    Returns [{"name": ..., "args": {...}}] with args validated against each tool's model. Code executes them, never the LLM.
    Calls to unknown tools or with invalid args are retried with the error, like generate_json.
    Thinking defaults to LOW: mapping a sentence to tools is simple, and it halves latency.
    """
    safe_mode = config.SAFE_MODE if safe_mode is None else safe_mode
    spec = {name: [desc, model.model_json_schema()] for name, (desc, model) in tools.items()}
    key = hashlib.sha256(json.dumps([config.GEMINI_MODEL, system, prompt, spec], sort_keys=True).encode()).hexdigest()[:24]
    cache_file = config.CACHE_DIR / f"{step}-{key}.json"
    started = time.perf_counter()
    label = "tools: " + ", ".join(tools)

    if cache_file.exists():
        calls = json.loads(cache_file.read_text())
        _record(trace, step, label, started, source="cache", attempts=0)
        return calls
    if safe_mode:
        raise LLMUnavailable(f"Safe mode is on and there is no cached output for step '{step}'. Run it once online first.")

    from google.genai import types

    client = _get_client()
    declarations = [
        types.FunctionDeclaration(name=name, description=desc, parameters_json_schema=model.model_json_schema())
        for name, (desc, model) in tools.items()
    ]
    contents = prompt
    last_error = ""
    for attempt in range(1, MAX_RETRIES + 2):
        if last_error:
            contents = f"{prompt}\n\nYour previous tool calls were invalid: {last_error}\nCall the tools again correctly."
        resp, model_used = _call_with_backoff(
            lambda model: client.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system or None,
                    tools=[types.Tool(function_declarations=declarations)],
                    tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY")),
                    thinking_config=_thinking(model, thinking_level),
                    temperature=0,
                ),
            )
        )
        calls, errors_found = [], []
        for fc in (resp.function_calls if resp else None) or []:
            if fc.name not in tools:
                errors_found.append(f"unknown tool {fc.name}")
                continue
            try:
                args = tools[fc.name][1].model_validate(fc.args or {})
            except ValidationError as e:
                errors_found.append(f"{fc.name}: {str(e)[:400]}")
                continue
            calls.append({"name": fc.name, "args": args.model_dump(exclude_none=True)})
        if not calls and not errors_found:
            errors_found.append("no tool was called")
        if errors_found:
            last_error = "; ".join(errors_found)
            continue
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(calls, indent=2))
        _record(trace, step, label, started, source=model_used, attempts=attempt)
        return calls
    raise ValueError(f"Tool calls for '{step}' failed validation after {MAX_RETRIES + 1} attempts: {last_error}")


def embed(texts: list[str], task_type: str, *, trace: list | None = None, safe_mode: bool | None = None) -> list[list[float]]:
    """Embeddings for SOW search. Cached per text, so safe mode can replay them."""
    safe_mode = config.SAFE_MODE if safe_mode is None else safe_mode
    started = time.perf_counter()

    def path(t: str):
        key = hashlib.sha256(json.dumps([config.EMBED_MODEL, task_type, t]).encode()).hexdigest()[:24]
        return config.CACHE_DIR / "embeddings" / f"{key}.json"

    missing = [t for t in dict.fromkeys(texts) if not path(t).exists()]
    if missing:
        if safe_mode:
            raise LLMUnavailable("Safe mode is on and some embeddings are not cached. Run this step once online first.")
        from google.genai import types

        client = _get_client()
        resp, _ = _call_with_backoff(
            # One Content per text: a plain list of strings is embedded as a single input.
            lambda model: client.models.embed_content(
                model=model,
                contents=[types.Content(parts=[types.Part(text=t)]) for t in missing],
                config=types.EmbedContentConfig(task_type=task_type),
            ),
            models=[config.EMBED_MODEL],
        )
        if resp is None or len(resp.embeddings or []) != len(missing):
            raise ValueError("Embedding response does not match the number of inputs")
        (config.CACHE_DIR / "embeddings").mkdir(parents=True, exist_ok=True)
        for t, e in zip(missing, resp.embeddings):
            path(t).write_text(json.dumps(e.values))
    if trace is not None:
        trace.append({"kind": "llm", "step": f"embed ({task_type.lower()})", "schema": f"{len(texts)} text(s)",
                      "source": "cache" if not missing else config.EMBED_MODEL, "attempts": 0 if not missing else 1,
                      "ms": round((time.perf_counter() - started) * 1000)})
    return [json.loads(path(t).read_text()) for t in texts]


TRANSIENT_CODES = {429, 500, 503, 504}  # rate limit, server error, model overloaded, server deadline
BACKOFF_SECONDS = (2, 5)
REQUEST_TIMEOUT_MS = 60_000  # a hung request is retried instead of freezing the demo
COOLDOWN_SECONDS = 600  # a model that keeps failing goes to the back of the queue for this long
QUOTA_COOLDOWN_SECONDS = 3600  # a model out of daily free-tier quota is skipped for this long

_down_until: dict[str, float] = {}


LEVEL_TO_BUDGET = {"MINIMAL": 0, "LOW": 512, "MEDIUM": 4096, "HIGH": 16384}


def _thinking(model: str, level: str | None):
    """Gemini 3 models take a thinking level; 2.x models take a token budget instead."""
    if not level:
        return None
    from google.genai import types

    if model.startswith("gemini-2."):
        return types.ThinkingConfig(thinking_budget=LEVEL_TO_BUDGET.get(level.upper(), 1024))
    return types.ThinkingConfig(thinking_level=level)


def is_quota_error(e: Exception) -> bool:
    text = str(e)
    return "RESOURCE_EXHAUSTED" in text or "exceeded your current quota" in text


def model_chain() -> list[str]:
    """Main model, then fallbacks. Free-tier quotas are per model, so more models means more headroom."""
    chain = [config.GEMINI_MODEL, config.GEMINI_FALLBACK_MODEL, *config.GEMINI_EXTRA_MODELS]
    return [m for i, m in enumerate(chain) if m and m not in chain[:i]]


def _call_with_backoff(call, models: list[str] | None = None):
    """Try each model in turn: retry overload errors with backoff, skip a model whose daily quota is used up.
    Models that failed recently go last. Returns (response, model used)."""
    import httpx
    from google.genai import errors

    models = list(models) if models is not None else model_chain()
    now = time.monotonic()
    models.sort(key=lambda m: _down_until.get(m, 0) > now)  # stable: healthy models first, in order
    last_error: Exception | None = None
    for model in models:
        for wait in (*BACKOFF_SECONDS, None):
            try:
                return call(model), model
            except (errors.APIError, httpx.TimeoutException) as e:
                if isinstance(e, errors.APIError) and e.code not in TRANSIENT_CODES:
                    raise
                last_error = e
                if is_quota_error(e):  # retrying today won't help
                    _down_until[model] = time.monotonic() + QUOTA_COOLDOWN_SECONDS
                    break
                if wait is None:
                    _down_until[model] = time.monotonic() + COOLDOWN_SECONDS
                    break
                time.sleep(wait)
    if last_error is not None:
        raise last_error
    raise LLMUnavailable("No model configured")


def _record(trace: list | None, step: str, schema: str, started: float, source: str, attempts: int) -> None:
    if trace is not None:
        trace.append(
            {
                "kind": "llm",
                "step": step,
                "schema": schema,
                "source": source,
                "attempts": attempts,
                "ms": round((time.perf_counter() - started) * 1000),
            }
        )
