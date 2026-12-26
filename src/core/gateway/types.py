"""Data types and errors for the pi-style multi-model gateway."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Generic, Literal, Optional, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

ThinkingLevel = Literal["off", "minimal", "low", "medium", "high", "xhigh", "max"]
THINKING_ORDER: tuple[ThinkingLevel, ...] = (
    "off", "minimal", "low", "medium", "high", "xhigh", "max"
)
THINKING_RANK: dict[str, int] = {lvl: idx for idx, lvl in enumerate(THINKING_ORDER)}

THINKING_DEFAULT_BUDGET: dict[str, int] = {
    "minimal": 128,
    "low": 256,
    "medium": 512,
    "high": 1024,
    "xhigh": 2048,
    "max": 4096,
}


class LLMTimeoutError(Exception):
    """Named timeout error with stage and message (distinct from bare TimeoutError)."""

    def __init__(self, message: str, *, stage: str = "total", partial: bool = False) -> None:
        super().__init__(message)
        self.stage = stage
        self.partial = partial


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    protocol: str = "openai_completions"
    base_url_env: str = ""
    api_key_env: str = ""
    concurrency: int = 4
    default_headers: dict[str, str] = field(default_factory=dict)

@dataclass(frozen=True)
class CompatPolicy:
    thinking_format: str = "none"
    min_thinking_level: ThinkingLevel = "off"
    max_thinking_level: ThinkingLevel = "high"
    max_tokens_field: str = "max_tokens"
    supports_json_mode: bool = True
    supports_streaming: bool = True
    supports_usage_in_streaming: bool = True
    stream_required_when_thinking: bool = False
    strip_temperature_when_thinking: bool = False
    structured_output_mode: str = "json_object"
    reasoning_history_policy: str = "strip_all"


@dataclass(frozen=True)
class RoleRouteSpec:
    model_id: str
    thinking_level: Optional[ThinkingLevel] = None
    thinking_budget: Optional[int] = None
    max_output_tokens: Optional[int] = None


@dataclass(frozen=True)
class ModelSpec:
    id: str
    provider: str
    protocol: str
    base_url_env: str
    api_key_env: str
    input_price_per_1m: float
    output_price_per_1m: float
    supports_json_mode: bool = True
    description: str = ""
    api_model_id: str = ""
    context_window: int = 65536
    max_output_tokens: int = 4096
    reasoning_capable: bool = False
    default_thinking_level: ThinkingLevel = "off"
    default_thinking_budget: Optional[int] = None
    compat: CompatPolicy = field(default_factory=CompatPolicy)

@dataclass(frozen=True)
class ModelCatalog:
    models: dict[str, ModelSpec]
    presets: dict[str, dict[str, str]]
    providers: dict[str, ProviderSpec] = field(default_factory=dict)
    preset_routes: dict[str, dict[str, RoleRouteSpec]] = field(default_factory=dict)


@dataclass(frozen=True)
class TimeoutPolicy:
    connect_s: float = 10.0
    first_chunk_s: float = 45.0
    chunk_idle_s: float = 30.0
    call_total_s: float = 120.0
    max_retry_delay_s: float = 30.0


@dataclass
class GatewayResult(Generic[T]):
    data: T
    model_id: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_cny: float
    latency_ms: int
    cache_hit: bool
    repaired: bool
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    reasoning_text: str = ""
    finish_reason: str = "stop"
    retry_count: int = 0
    theoretical_cost_cny: float = 0.0
    billed_cost_cny: float = 0.0
    effective_thinking_level: str = "off"
