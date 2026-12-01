"""Retry and fallback rules in llm.py, with fake API errors (no network)."""

import pytest
from google.genai import errors

from pmcopilot import config, llm


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "GEMINI_MODEL", "main")
    monkeypatch.setattr(config, "GEMINI_FALLBACK_MODEL", "backup")
    monkeypatch.setattr(config, "GEMINI_EXTRA_MODELS", [])
    monkeypatch.setattr(llm, "_down_until", {})


def overloaded():
    return errors.APIError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})


def test_falls_back_then_prefers_fallback_during_cooldown():
    tried = []

    def call(model):
        tried.append(model)
        if model == "main":
            raise overloaded()
        return "ok"

    assert llm._call_with_backoff(call) == ("ok", "backup")
    assert tried == ["main", "main", "main", "backup"]
    tried.clear()
    assert llm._call_with_backoff(call) == ("ok", "backup")
    assert tried == ["backup"]  # main is skipped while it cools down


def test_non_transient_error_is_raised_at_once():
    def call(model):
        raise errors.APIError(400, {"error": {"code": 400, "message": "bad", "status": "INVALID_ARGUMENT"}})

    with pytest.raises(errors.APIError):
        llm._call_with_backoff(call)


def test_daily_quota_skips_the_model_at_once():
    tried = []

    def call(model):
        tried.append(model)
        if model == "main":
            raise errors.APIError(429, {"error": {"code": 429, "message": "You exceeded your current quota",
                                                  "status": "RESOURCE_EXHAUSTED"}})
        return "ok"

    assert llm._call_with_backoff(call) == ("ok", "backup")
    assert tried == ["main", "backup"]  # no retries on a model that is out for the day


def test_all_models_out_raises_the_last_error():
    def call(model):
        raise overloaded()

    with pytest.raises(errors.APIError):
        llm._call_with_backoff(call)
