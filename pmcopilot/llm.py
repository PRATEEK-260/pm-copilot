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

        _client = genai.Client(api_key=config.GEMINI_API_KEY)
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
) -> T:
    safe_mode = config.SAFE_MODE if safe_mode is None else safe_mode
    key = _cache_key(system, prompt, schema)
    cache_file = config.CACHE_DIR / f"{step}-{key}.json"
    started = time.perf_counter()

    if cache_file.exists():
        result = schema.model_validate_json(cache_file.read_text())
        _record(trace, step, schema, started, source="cache", attempts=0)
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
        resp = client.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system or None,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0,
            ),
        )
        try:
            result = schema.model_validate_json(resp.text or "")
        except ValidationError as e:
            last_error = str(e)[:800]
            continue
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(result.model_dump_json(indent=2))
        _record(trace, step, schema, started, source=config.GEMINI_MODEL, attempts=attempt)
        return result
    raise ValueError(f"LLM output for '{step}' failed validation after {MAX_RETRIES + 1} attempts: {last_error}")


def _record(trace: list | None, step: str, schema: type[BaseModel], started: float, source: str, attempts: int) -> None:
    if trace is not None:
        trace.append(
            {
                "kind": "llm",
                "step": step,
                "schema": schema.__name__,
                "source": source,
                "attempts": attempts,
                "ms": round((time.perf_counter() - started) * 1000),
            }
        )
