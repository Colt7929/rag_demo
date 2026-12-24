"""Declarative OpenAI-compatible multi-model gateway with cache and repair."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Generic, Optional, TypeVar

import yaml
from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.config import get_settings
from src.core.prompts.loader import RenderedPrompt
from src.storage.repositories import get_llm_cache, put_llm_cache

T = TypeVar("T", bound=BaseModel)

_THINK_RE = re.compile(r"<think>.*?(?:</think>|$)", re.IGNORECASE | re.DOTALL)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.IGNORECASE | re.DOTALL)
_RETRYABLE_STATUS = {429, 502, 503, 504}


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


@dataclass(frozen=True)
class ModelCatalog:
    models: dict[str, ModelSpec]
    presets: dict[str, dict[str, str]]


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


def load_model_catalog(path: Optional[Path] = None) -> ModelCatalog:
    cfg_path = path or get_settings().resolve_path(get_settings().models_yaml_path)
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    specs: dict[str, ModelSpec] = {}
    for item in raw.get("models", []):
        spec = ModelSpec(
            id=str(item["id"]),
            provider=str(item["provider"]),
            protocol=str(item.get("protocol", "openai_compatible")),
            base_url_env=str(item["base_url_env"]),
            api_key_env=str(item["api_key_env"]),
            input_price_per_1m=float(item.get("input_price_per_1m", 0.0)),
            output_price_per_1m=float(item.get("output_price_per_1m", 0.0)),
            supports_json_mode=bool(item.get("supports_json_mode", True)),
            description=str(item.get("description", "")),
        )
        specs[spec.id] = spec
    presets = {
        str(name): {str(k): str(v) for k, v in mapping.items()}
        for name, mapping in (raw.get("presets") or {}).items()
    }
    return ModelCatalog(models=specs, presets=presets)


def extract_json_text(raw: str) -> str:
    """Strip <think> blocks and Markdown fences, then extract outer JSON object."""
    cleaned = _THINK_RE.sub("", raw or "").strip()
    fence = _FENCE_RE.search(cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("{")
    if start == -1:
        return cleaned
    depth = 0
    in_str = False
    esc = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return cleaned[start : idx + 1]
    return cleaned[start:]


def compute_schema_hash(schema: type[BaseModel]) -> str:
    raw = json.dumps(schema.model_json_schema(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_cache_key(
    *,
    model_id: str,
    prompt_version: str,
    messages: list[dict[str, str]],
    schema_hash: str,
    temperature: float,
) -> str:
    payload = json.dumps(
        {
            "model_id": model_id,
            "prompt_version": prompt_version,
            "messages": messages,
            "schema_hash": schema_hash,
            "temperature": temperature,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_cost_cny(spec: ModelSpec, prompt_tokens: int, completion_tokens: int) -> float:
    return (
        prompt_tokens * spec.input_price_per_1m
        + completion_tokens * spec.output_price_per_1m
    ) / 1_000_000.0


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, (RateLimitError, APITimeoutError, APIConnectionError, InternalServerError, asyncio.TimeoutError)):
        return True
    status = getattr(exc, "status_code", None)
    return status in _RETRYABLE_STATUS


class ModelGateway:
    """Async OpenAI-compatible gateway with concurrency control, cache, and repair."""

    def __init__(
        self,
        catalog: Optional[ModelCatalog] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
        *,
        concurrency: Optional[int] = None,
        timeout_s: Optional[float] = None,
        max_retries: int = 2,
        client_factory: Optional[Callable[[ModelSpec], Any]] = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        settings = get_settings()
        self.catalog = catalog or load_model_catalog()
        self._sf = session_factory
        self._sem = asyncio.Semaphore(concurrency or settings.llm_concurrency)
        self._timeout_s = timeout_s if timeout_s is not None else settings.llm_timeout_s
        self._max_retries = max_retries
        self._client_factory = client_factory
        self._sleep = sleep_fn
        self._clients: dict[str, Any] = {}

    def resolve_model(self, role: str, single_model_id: Optional[str] = None) -> ModelSpec:
        if single_model_id:
            if single_model_id not in self.catalog.models:
                raise ValueError(f"Unknown model_id: {single_model_id}")
            return self.catalog.models[single_model_id]
        preset = self.catalog.presets.get("balanced", {})
        model_id = preset.get(role) or next(iter(self.catalog.models.keys()))
        if model_id not in self.catalog.models:
            raise ValueError(f"Preset model '{model_id}' for role '{role}' not found in catalog")
        return self.catalog.models[model_id]

    def _get_client(self, spec: ModelSpec) -> Any:
        key = f"{spec.provider}:{spec.base_url_env}"
        if key not in self._clients:
            if self._client_factory is not None:
                self._clients[key] = self._client_factory(spec)
            else:
                settings = get_settings()
                base_url = os.getenv(spec.base_url_env) or getattr(
                    settings, spec.base_url_env.lower(), ""
                ) or None
                api_key = os.getenv(spec.api_key_env) or getattr(
                    settings, spec.api_key_env.lower(), ""
                )
                self._clients[key] = AsyncOpenAI(
                    base_url=base_url, api_key=api_key, max_retries=0
                )
        return self._clients[key]


    async def _call_once(
        self, spec: ModelSpec, messages: list[dict[str, str]], temperature: float
    ) -> tuple[str, int, int]:
        client = self._get_client(spec)
        kwargs: dict[str, Any] = {
            "model": spec.id,
            "messages": messages,
            "temperature": temperature,
        }
        if spec.supports_json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        for attempt in range(self._max_retries + 1):
            try:
                async with self._sem:
                    resp = await asyncio.wait_for(
                        client.chat.completions.create(**kwargs),
                        timeout=self._timeout_s,
                    )
                text = resp.choices[0].message.content or ""
                usage = getattr(resp, "usage", None)
                p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
                c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
                return text, p_tok, c_tok
            except Exception as exc:
                if attempt >= self._max_retries or not _is_retryable(exc):
                    raise
                await self._sleep(0.5 * (2 ** attempt))
        raise RuntimeError("Unreachable retry state")

    def _read_cache(self, cache_key: str) -> Optional[dict[str, Any]]:
        if self._sf is None:
            return None
        with self._sf() as session:
            row = get_llm_cache(session, cache_key)
            if row is None:
                return None
            return {
                "response_json": row.response_json,
                "prompt_tokens": row.prompt_tokens,
                "completion_tokens": row.completion_tokens,
            }

    def _write_cache(self, **kwargs: Any) -> None:
        if self._sf is None:
            return
        with self._sf() as session:
            try:
                put_llm_cache(session, **kwargs)
                session.commit()
            except IntegrityError:
                session.rollback()


    async def complete_json(
        self,
        role: str,
        rendered: RenderedPrompt,
        schema: type[T],
        *,
        single_model_id: Optional[str] = None,
        use_cache: bool = True,
        temperature: Optional[float] = None,
    ) -> GatewayResult[T]:
        """Call model, strip <think>/fences, validate Pydantic, repair once if invalid."""
        spec = self.resolve_model(role, single_model_id=single_model_id)
        temp = rendered.temperature if temperature is None else temperature
        s_hash = compute_schema_hash(schema)
        c_key = compute_cache_key(
            model_id=spec.id,
            prompt_version=rendered.version,
            messages=rendered.messages,
            schema_hash=s_hash,
            temperature=temp,
        )
        t0 = time.perf_counter()
        if use_cache:
            cached = await asyncio.to_thread(self._read_cache, c_key)
            if cached is not None:
                parsed = schema.model_validate(cached["response_json"])
                p_tok = cached["prompt_tokens"]
                c_tok = cached["completion_tokens"]
                return GatewayResult(
                    data=parsed,
                    model_id=spec.id,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    estimated_cost_cny=compute_cost_cny(spec, p_tok, c_tok),
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    cache_hit=True,
                    repaired=False,
                )

        raw, p_tok, c_tok = await self._call_once(spec, rendered.messages, temp)
        repaired = False
        try:
            parsed = schema.model_validate_json(extract_json_text(raw))
        except (ValidationError, ValueError) as first_err:
            repaired = True
            repair_msgs = rendered.messages + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": f"上一次输出未通过 JSON/Schema 校验，报错：{first_err}。请仅输出严格合法的 JSON 对象。",
                },
            ]
            raw2, p2, c2 = await self._call_once(spec, repair_msgs, temp)
            p_tok += p2
            c_tok += c2
            parsed = schema.model_validate_json(extract_json_text(raw2))

        if use_cache:
            await asyncio.to_thread(
                self._write_cache,
                cache_key=c_key,
                model_id=spec.id,
                prompt_version=rendered.version,
                schema_hash=s_hash,
                temperature=temp,
                response_json=parsed.model_dump(mode="json"),
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
            )
        return GatewayResult(
            data=parsed,
            model_id=spec.id,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            estimated_cost_cny=compute_cost_cny(spec, p_tok, c_tok),
            latency_ms=int((time.perf_counter() - t0) * 1000),
            cache_hit=False,
            repaired=repaired,
        )
