"""Unit tests for ModelRouter and LLMClient (budget cap, fallback, telemetry)."""

from typing import Any

import pytest
from pydantic import BaseModel

from newsletter.config import Settings
from newsletter.llm.client import BudgetExceededError, LLMClient
from newsletter.llm.router import ModelRouter, RoleConfig


class DummyOutput(BaseModel):
    ok: bool
    note: str


class _FakeStructured:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def invoke(self, messages: Any) -> Any:
        return self._handler(messages)


class _FakeModel:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def with_structured_output(self, schema: type[BaseModel]) -> _FakeStructured:
        return _FakeStructured(self._handler)


def _router() -> ModelRouter:
    return ModelRouter(
        {
            "defaults": {"max_retries": 1},
            "roles": {
                "writer": {"provider": "google", "model": "fake-flash", "fallback_role": "ranker"},
                "ranker": {"provider": "google", "model": "fake-lite", "fallback_role": None},
            },
        }
    )


def test_llm_client_fallback_and_telemetry() -> None:
    calls: list[str] = []

    def factory(cfg: RoleConfig, settings: Settings) -> _FakeModel:
        def handler(_messages: Any) -> DummyOutput:
            calls.append(cfg.role)
            if cfg.role == "writer":
                raise RuntimeError("primary failed")
            return DummyOutput(ok=True, note="from-fallback")

        return _FakeModel(handler)

    settings = Settings(max_llm_calls_per_run=5)
    client = LLMClient(router=_router(), settings=settings, model_factory=factory)
    out = client.invoke_structured("writer", "sys", "usr", DummyOutput)
    assert out == DummyOutput(ok=True, note="from-fallback")
    assert calls == ["writer", "ranker"]
    summary = client.tracker.summary()
    assert summary["total_calls"] == 1
    assert summary["by_role"]["writer"]["errors"] == 1
    assert summary["by_role"]["ranker"]["fallbacks"] == 1


def test_llm_client_enforces_call_budget() -> None:
    def factory(_cfg: RoleConfig, _settings: Settings) -> _FakeModel:
        return _FakeModel(lambda _m: DummyOutput(ok=True, note="ok"))

    settings = Settings(max_llm_calls_per_run=1)
    client = LLMClient(router=_router(), settings=settings, model_factory=factory)
    client.invoke_structured("ranker", "sys", "usr", DummyOutput)
    with pytest.raises(BudgetExceededError):
        client.invoke_structured("ranker", "sys", "usr", DummyOutput)
    assert client.tracker.should_skip_optional("lens", core_reserve=1)


def test_daily_quota_error_is_not_retried() -> None:
    from newsletter.llm.client import _is_retryable_error

    daily_err = RuntimeError(
        "429 RESOURCE_EXHAUSTED: generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20, requests per day"
    )
    assert _is_retryable_error(daily_err) is False
    assert _is_retryable_error(RuntimeError("503 Service Unavailable")) is True
