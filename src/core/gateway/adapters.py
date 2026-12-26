"""Protocol adapters and pi-style parameter normalization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from src.core.gateway.types import (
    THINKING_DEFAULT_BUDGET,
    THINKING_RANK,
    ModelSpec,
    ThinkingLevel,
)


@dataclass(frozen=True)
class NormalizedParams:
    effective_thinking_level: ThinkingLevel
    effective_thinking_budget: Optional[int]
    effective_max_tokens: int
    extra_body: dict[str, Any]
    temperature: Optional[float]
    structured_output_mode: str


def clamp_thinking_level(spec: ModelSpec, requested: Optional[ThinkingLevel]) -> ThinkingLevel:
    lvl: ThinkingLevel = requested if requested is not None else spec.default_thinking_level
    lo = spec.compat.min_thinking_level
    hi = spec.compat.max_thinking_level
    if not spec.reasoning_capable or spec.compat.thinking_format == "none":
        return "off"
    if THINKING_RANK[lvl] < THINKING_RANK[lo]:
        return lo
    if THINKING_RANK[lvl] > THINKING_RANK[hi]:
        return hi
    return lvl


def adjust_max_tokens_for_thinking(
    spec: ModelSpec,
    base_max_tokens: int,
    level: ThinkingLevel,
    budget: Optional[int],
) -> int:
    reserve = 512
    target = max(base_max_tokens, reserve)
    if level != "off" and budget is not None:
        target = max(target, budget + reserve)
    return min(target, spec.max_output_tokens, max(512, spec.context_window // 2))


def _build_thinking_extra_body(
    spec: ModelSpec, level: ThinkingLevel, budget: Optional[int]
) -> dict[str, Any]:
    fmt = spec.compat.thinking_format
    if fmt == "none":
        return {}
    if fmt == "deepseek":
        return {"thinking": {"type": "disabled" if level == "off" else "enabled"}}
    if fmt in ("dashscope_qwen", "dashscope_glm"):
        if level == "off":
            return {"enable_thinking": False}
        body: dict[str, Any] = {"enable_thinking": True}
        if budget is not None:
            body["thinking_budget"] = budget
        return body
    if fmt == "dashscope_always_on":
        body = {"enable_thinking": True}
        if budget is not None:
            body["thinking_budget"] = budget
        return body
    return {}


def normalize_params(
    spec: ModelSpec,
    *,
    requested_level: Optional[ThinkingLevel] = None,
    requested_budget: Optional[int] = None,
    requested_max_tokens: Optional[int] = None,
    temperature: Optional[float] = 0.0,
) -> NormalizedParams:
    level = clamp_thinking_level(spec, requested_level)
    budget: Optional[int] = None
    if level != "off":
        budget = (
            requested_budget
            if requested_budget is not None
            else (spec.default_thinking_budget or THINKING_DEFAULT_BUDGET.get(level))
        )
    base_max = requested_max_tokens or min(2048, spec.max_output_tokens)
    eff_max = adjust_max_tokens_for_thinking(spec, base_max, level, budget)
    extra_body = _build_thinking_extra_body(spec, level, budget)
    eff_temp = None if (level != "off" and spec.compat.strip_temperature_when_thinking) else temperature
    so_mode = spec.compat.structured_output_mode if spec.compat.supports_json_mode else "prompt_only"
    return NormalizedParams(
        effective_thinking_level=level,
        effective_thinking_budget=budget,
        effective_max_tokens=eff_max,
        extra_body=extra_body,
        temperature=eff_temp,
        structured_output_mode=so_mode,
    )


AdapterBuilder = Callable[[ModelSpec, list[dict[str, str]], NormalizedParams, bool], dict[str, Any]]
_ADAPTERS: dict[str, AdapterBuilder] = {}


def register_adapter(protocol: str, builder: AdapterBuilder) -> None:
    """Register a wire-protocol request builder (extensible beyond OpenAI)."""
    _ADAPTERS[protocol] = builder


def get_adapter(protocol: str) -> AdapterBuilder:
    builder = _ADAPTERS.get(protocol)
    if builder is None:
        raise ValueError(f"Unsupported model protocol adapter: {protocol!r}")
    return builder


def _build_openai_completions_kwargs(
    spec: ModelSpec,
    messages: list[dict[str, str]],
    params: NormalizedParams,
    use_stream: bool,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "model": spec.api_model_id or spec.id,
        "messages": messages,
    }
    if params.temperature is not None:
        kwargs["temperature"] = params.temperature
    kwargs[spec.compat.max_tokens_field] = params.effective_max_tokens
    if params.structured_output_mode == "json_object":
        kwargs["response_format"] = {"type": "json_object"}
    if params.extra_body:
        kwargs["extra_body"] = dict(params.extra_body)
    if use_stream:
        kwargs["stream"] = True
        if spec.compat.supports_usage_in_streaming:
            kwargs["stream_options"] = {"include_usage": True}
    return kwargs


register_adapter("openai_completions", _build_openai_completions_kwargs)
register_adapter("openai_compatible", _build_openai_completions_kwargs)
