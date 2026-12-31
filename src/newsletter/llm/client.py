"""Unified LLM call wrapper: budget cap, retries, fallback, telemetry, graceful degradation."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from newsletter.config import Settings, get_settings
from newsletter.llm.router import ModelRouter, RoleConfig

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Stages that may be skipped first under budget pressure.
OPTIONAL_STAGE_ORDER = ("illustrator", "judge_2", "lens")


class BudgetExceededError(RuntimeError):
    """Raised when `MAX_LLM_CALLS_PER_RUN` is reached for a non-optional role."""


def _is_retryable_error(exc: BaseException) -> bool:
    """Detect transient rate-limit/server errors, but fail fast on DAILY quota exhaustion."""
    msg = str(exc).lower()
    if "per day" in msg or "requests per day" in msg or "free_tier_requests" in msg:
        return False
    return any(
        token in msg
        for token in ("429", "resource_exhausted", "rate limit", "503", "500", "timeout", "temporarily")
    )


@dataclass
class RoleUsage:
    """Per-role call, token, cached-token, and latency telemetry."""

    calls: int = 0
    errors: int = 0
    fallbacks: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    latency_ms: float = 0.0


@dataclass
class LLMUsageTracker:
    """Tracks total calls, per-model caps, pacing, and real token stats across a single run."""

    max_calls: int
    total_calls: int = 0
    by_role: dict[str, RoleUsage] = field(default_factory=dict)
    by_model: dict[str, int] = field(default_factory=dict)
    last_call_ts: dict[str, float] = field(default_factory=dict)

    def _bucket(self, role: str) -> RoleUsage:
        if role not in self.by_role:
            self.by_role[role] = RoleUsage()
        return self.by_role[role]

    def can_call(self, reserve: int = 1) -> bool:
        return (self.total_calls + reserve) <= self.max_calls

    def model_under_cap(self, model: str | None, cap: int | None) -> bool:
        if not model or cap is None:
            return True
        return self.by_model.get(model, 0) < cap

    def remaining(self) -> int:
        return max(0, self.max_calls - self.total_calls)

    def should_skip_optional(self, stage: str, core_reserve: int = 10) -> bool:
        """Suggest skipping optional stages when approaching the call cap."""
        if stage not in OPTIONAL_STAGE_ORDER:
            return False
        return self.remaining() < core_reserve

    def record(
        self,
        role: str,
        latency_ms: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_tokens: int = 0,
        model: str | None = None,
        fallback_used: bool = False,
    ) -> None:
        self.total_calls += 1
        bucket = self._bucket(role)
        bucket.calls += 1
        bucket.latency_ms += latency_ms
        bucket.input_tokens += input_tokens
        bucket.output_tokens += output_tokens
        bucket.cached_tokens += cached_tokens
        if model:
            self.by_model[model] = self.by_model.get(model, 0) + 1
            self.last_call_ts[model] = time.monotonic()
        if fallback_used:
            bucket.fallbacks += 1

    def record_error(self, role: str) -> None:
        self._bucket(role).errors += 1

    def summary(self) -> dict[str, Any]:
        return {
            "total_calls": self.total_calls,
            "max_calls": self.max_calls,
            "remaining": self.remaining(),
            "by_model": dict(self.by_model),
            "by_role": {
                role: {
                    "calls": u.calls,
                    "errors": u.errors,
                    "fallbacks": u.fallbacks,
                    "input_tokens": u.input_tokens,
                    "output_tokens": u.output_tokens,
                    "cached_tokens": u.cached_tokens,
                    "latency_ms": round(u.latency_ms, 1),
                }
                for role, u in self.by_role.items()
            },
        }


def build_chat_model(role_cfg: RoleConfig, settings: Settings) -> Any:
    """Instantiate the LangChain chat model for a resolved RoleConfig."""
    if not role_cfg.model:
        raise ValueError(f"Role '{role_cfg.role}' has no model configured.")

    if role_cfg.provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        kwargs: dict[str, Any] = {
            "model": role_cfg.model,
            "google_api_key": settings.google_api_key,
            "temperature": role_cfg.temperature,
            "max_output_tokens": role_cfg.max_output_tokens,
            "max_retries": 1,
        }
        if role_cfg.thinking_budget is not None:
            kwargs["thinking_budget"] = role_cfg.thinking_budget
        return ChatGoogleGenerativeAI(**kwargs)

    if role_cfg.provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=role_cfg.model,
            api_key=settings.groq_api_key,
            temperature=role_cfg.temperature,
            max_tokens=role_cfg.max_output_tokens,
        )

    raise ValueError(f"Unsupported LLM provider '{role_cfg.provider}' for role '{role_cfg.role}'.")


class LLMClient:
    """Single entry point for all structured LLM calls in the pipeline."""

    def __init__(
        self,
        router: ModelRouter | None = None,
        settings: Settings | None = None,
        model_factory: Callable[[RoleConfig, Settings], Any] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.router = router or ModelRouter.from_yaml(self.settings.config_dir)
        self.model_factory = model_factory or build_chat_model
        self.tracker = LLMUsageTracker(max_calls=self.settings.max_llm_calls_per_run)

    def _invoke_once(
        self,
        role_cfg: RoleConfig,
        system: str,
        user: str,
        schema: type[T],
    ) -> tuple[T, int, int, int]:
        from langchain_core.messages import HumanMessage, SystemMessage

        # RPM pacing for tight 5-RPM free-tier models.
        if role_cfg.model and role_cfg.min_interval_seconds > 0:
            last_ts = self.tracker.last_call_ts.get(role_cfg.model)
            if last_ts is not None:
                wait = role_cfg.min_interval_seconds - (time.monotonic() - last_ts)
                if wait > 0:
                    time.sleep(wait)

        llm = self.model_factory(role_cfg, self.settings)
        use_raw = False
        try:
            structured = llm.with_structured_output(schema, include_raw=True)
            use_raw = True
        except TypeError:
            structured = llm.with_structured_output(schema)

        @retry(
            retry=retry_if_exception(_is_retryable_error),
            stop=stop_after_attempt(int(self.router.defaults.get("max_retries", 2))),
            wait=wait_exponential(multiplier=1, min=1, max=16),
            reraise=True,
        )
        def _call() -> Any:
            return structured.invoke(
                [SystemMessage(content=system), HumanMessage(content=user)]
            )

        raw_out = _call()
        if use_raw and isinstance(raw_out, dict) and "parsed" in raw_out:
            parsed: T = raw_out["parsed"]
            if parsed is None:
                raise ValueError(f"Structured output parsing failed: {raw_out.get('parsing_error')}")
            msg = raw_out.get("raw")
            usage = getattr(msg, "usage_metadata", None) or {}
            in_tok = int(usage.get("input_tokens") or 0)
            out_tok = int(usage.get("output_tokens") or 0)
            details = usage.get("input_token_details") or {}
            cached_tok = int(details.get("cache_read") or 0)
            return parsed, in_tok, out_tok, cached_tok
        return raw_out, 0, 0, 0

    def invoke_structured(
        self,
        role: str,
        system: str,
        user: str,
        schema: type[T],
        *,
        allow_fallback: bool = True,
    ) -> T:
        """Execute a structured LLM call with budget enforcement, retry, and fallback."""
        role_cfg = self.router.get(role)
        if not role_cfg.enabled or not role_cfg.model:
            raise RuntimeError(f"Role '{role}' is disabled or has no model configured.")

        if not self.tracker.can_call(1):
            raise BudgetExceededError(
                f"MAX_LLM_CALLS_PER_RUN ({self.tracker.max_calls}) reached before calling role '{role}'."
            )

        # Try primary role, then walk the fallback chain (cycle-guarded) so daily 20-RPD caps
        # on Flash models gracefully degrade to Flash-Lite without crashing the run.
        visited: set[str] = {role}
        current_role = role
        last_exc: Exception | None = None

        while True:
            cfg = self.router.get(current_role)
            is_fallback = current_role != role
            if not cfg.enabled or not cfg.model:
                break
            if not self.tracker.can_call(1):
                if last_exc is not None:
                    raise last_exc
                raise BudgetExceededError(
                    f"MAX_LLM_CALLS_PER_RUN ({self.tracker.max_calls}) reached before calling role '{current_role}'."
                )

            if not self.tracker.model_under_cap(cfg.model, cfg.max_calls_per_run):
                nxt = self.router.get_fallback(current_role) if allow_fallback else None
                if nxt is None or nxt.role in visited:
                    raise BudgetExceededError(
                        f"Per-model call cap ({cfg.max_calls_per_run}) reached for {cfg.model}."
                    )
                logger.info(
                    "Model cap reached for role=%s (%s, cap=%s); routing to fallback=%s (%s)",
                    current_role,
                    cfg.model,
                    cfg.max_calls_per_run,
                    nxt.role,
                    nxt.model,
                )
                visited.add(nxt.role)
                current_role = nxt.role
                continue

            start = time.perf_counter()
            try:
                result, in_tok, out_tok, cached_tok = self._invoke_once(cfg, system, user, schema)
                elapsed_ms = (time.perf_counter() - start) * 1000
                self.tracker.record(
                    current_role,
                    elapsed_ms,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cached_tokens=cached_tok,
                    model=cfg.model,
                    fallback_used=is_fallback,
                )
                logger.debug(
                    "LLM call ok role=%s model=%s in=%d out=%d cached=%d latency_ms=%.1f fallback=%s",
                    current_role,
                    cfg.model,
                    in_tok,
                    out_tok,
                    cached_tok,
                    elapsed_ms,
                    is_fallback,
                )
                return result
            except Exception as exc:
                self.tracker.record_error(current_role)
                last_exc = exc
                if not allow_fallback:
                    raise
                nxt = self.router.get_fallback(current_role)
                if nxt is None or nxt.role in visited:
                    raise
                logger.warning(
                    "LLM role=%s (%s) failed (%s); falling back to role=%s (%s)",
                    current_role,
                    cfg.model,
                    exc,
                    nxt.role,
                    nxt.model,
                )
                visited.add(nxt.role)
                current_role = nxt.role

        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"No enabled model available for role '{role}'.")
