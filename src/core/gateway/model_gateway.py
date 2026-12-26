"""Pi-style multi-model gateway with 4D activity timeout, streaming, and cache."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

import httpx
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
from src.core.gateway.adapters import NormalizedParams, get_adapter, normalize_params
from src.core.gateway.catalog import load_model_catalog
from src.core.gateway.types import (
    CompatPolicy,
    GatewayResult,
    LLMTimeoutError,
    ModelCatalog,
    ModelSpec,
    ProviderSpec,
    RoleRouteSpec,
    ThinkingLevel,
    TimeoutPolicy,
)
from src.core.prompts.loader import RenderedPrompt
from src.storage.repositories import get_llm_cache, put_llm_cache

_THINK_RE = re.compile(r"<think>.*?(?:</think>|$)", re.IGNORECASE | re.DOTALL)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.IGNORECASE | re.DOTALL)
_RETRYABLE_STATUS = {429, 502, 503, 504}


@dataclass
class _CallOutput:
    content: str
    reasoning_text: str
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    cached_tokens: int
    finish_reason: str
    retry_count: int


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
    api_model_id: Optional[str] = None,
    thinking_level: str = "off",
    thinking_budget: Optional[int] = None,
    max_output_tokens: Optional[int] = None,
    structured_output_mode: str = "json_object",
) -> str:
    body: dict[str, Any] = {
        "model_id": model_id,
        "api_model_id": api_model_id or model_id,
        "prompt_version": prompt_version,
        "messages": messages,
        "schema_hash": schema_hash,
        "temperature": temperature,
        "thinking_level": thinking_level,
        "thinking_budget": thinking_budget,
        "max_output_tokens": max_output_tokens,
        "structured_output_mode": structured_output_mode,
    }
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def compute_cost_cny(spec: ModelSpec, prompt_tokens: int, completion_tokens: int) -> float:
    return (
        prompt_tokens * spec.input_price_per_1m
        + completion_tokens * spec.output_price_per_1m
    ) / 1_000_000.0


def _extract_usage_counts(usage: Any) -> tuple[int, int, int, int]:
    if usage is None:
        return 0, 0, 0, 0
    p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
    c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
    c_det = getattr(usage, "completion_tokens_details", None)
    r_tok = int(getattr(c_det, "reasoning_tokens", 0) or 0) if c_det else 0
    p_det = getattr(usage, "prompt_tokens_details", None)
    cached = int(getattr(p_det, "cached_tokens", 0) or 0) if p_det else 0
    if not cached:
        cached = int(getattr(usage, "prompt_cache_hit_tokens", 0) or 0)
    return p_tok, c_tok, r_tok, cached


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, LLMTimeoutError):
        return not exc.partial and exc.stage in ("connect", "first_chunk")
    if isinstance(exc, (RateLimitError, APITimeoutError, APIConnectionError, InternalServerError)):
        return True
    if isinstance(exc, asyncio.TimeoutError):
        return True
    return getattr(exc, "status_code", None) in _RETRYABLE_STATUS


def _retry_delay_s(attempt: int, exc: Exception, max_delay_s: float) -> float:
    base = 0.5 * (2 ** attempt)
    resp = getattr(exc, "response", None)
    hdrs = getattr(resp, "headers", None) if resp is not None else None
    ra = hdrs.get("retry-after") if hdrs else None
    if ra:
        try:
            base = max(base, float(ra))
        except ValueError:
            pass
    return min(base, max_delay_s)


class ModelGateway:
    """Pi-style multi-model gateway with per-provider semaphores and 4D timeouts."""

    def __init__(
        self,
        catalog: Optional[ModelCatalog] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
        *,
        concurrency: Optional[int] = None,
        timeout_s: Optional[float] = None,
        timeout_policy: Optional[TimeoutPolicy] = None,
        max_retries: int = 2,
        client_factory: Optional[Callable[[ModelSpec], Any]] = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        settings = get_settings()
        self.catalog = catalog or load_model_catalog()
        self._sf = session_factory
        self._default_conc = concurrency or settings.llm_concurrency
        self._timeout_policy = timeout_policy or TimeoutPolicy(
            connect_s=settings.llm_connect_timeout_s,
            first_chunk_s=timeout_s if timeout_s is not None else settings.llm_first_chunk_timeout_s,
            chunk_idle_s=timeout_s if timeout_s is not None else settings.llm_chunk_idle_timeout_s,
            call_total_s=timeout_s if timeout_s is not None else settings.llm_call_total_timeout_s,
            max_retry_delay_s=settings.max_retry_delay_s,
        )
        self._max_retries = max_retries
        self._client_factory = client_factory
        self._sleep = sleep_fn
        self._clients: dict[str, Any] = {}
        self._provider_sems: dict[str, asyncio.Semaphore] = {}

    def resolve_route(
        self,
        role: str,
        *,
        preset_name: str = "balanced",
        single_model_id: Optional[str] = None,
    ) -> tuple[ModelSpec, RoleRouteSpec]:
        if single_model_id:
            if single_model_id not in self.catalog.models:
                raise ValueError(f"Unknown model_id: {single_model_id}")
            return self.catalog.models[single_model_id], RoleRouteSpec(model_id=single_model_id)
        if preset_name not in self.catalog.preset_routes:
            raise ValueError(f"Unknown model_preset: {preset_name}")
        routes = self.catalog.preset_routes[preset_name]
        route = routes.get(role)
        if route is None:
            raise ValueError(f"Role '{role}' not configured in preset '{preset_name}'")
        spec = self.catalog.models.get(route.model_id)
        if spec is None:
            raise ValueError(f"Preset model '{route.model_id}' for role '{role}' not found in catalog")
        return spec, route

    def resolve_model(
        self,
        role: str,
        single_model_id: Optional[str] = None,
        *,
        preset_name: str = "balanced",
    ) -> ModelSpec:
        spec, _ = self.resolve_route(role, preset_name=preset_name, single_model_id=single_model_id)
        return spec

    def _get_provider_sem(self, spec: ModelSpec) -> asyncio.Semaphore:
        sem = self._provider_sems.get(spec.provider)
        if sem is None:
            prov = self.catalog.providers.get(spec.provider)
            limit = prov.concurrency if prov else self._default_conc
            sem = asyncio.Semaphore(max(1, limit))
            self._provider_sems[spec.provider] = sem
        return sem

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
                prov = self.catalog.providers.get(spec.provider)
                tp = self._timeout_policy
                self._clients[key] = AsyncOpenAI(
                    base_url=base_url,
                    api_key=api_key,
                    max_retries=0,
                    default_headers=dict(prov.default_headers) if prov and prov.default_headers else None,
                    timeout=httpx.Timeout(
                        connect=tp.connect_s, read=tp.call_total_s, write=30.0, pool=15.0
                    ),
                )
        return self._clients[key]

    async def aclose(self) -> None:
        for client in list(self._clients.values()):
            closer = getattr(client, "close", None)
            if callable(closer):
                res = closer()
                if asyncio.iscoroutine(res):
                    await res
        self._clients.clear()

    async def _consume_stream(
        self, stream: Any, tp: TimeoutPolicy, deadline: float
    ) -> tuple[str, str, int, int, int, int, str]:
        if not hasattr(stream, "__aiter__"):
            text = stream.choices[0].message.content or ""
            msg = stream.choices[0].message
            r_text = getattr(msg, "reasoning_content", None) or ""
            fr = getattr(stream.choices[0], "finish_reason", None) or "stop"
            p, c, r, cached = _extract_usage_counts(getattr(stream, "usage", None))
            return text, r_text, p, c, r, cached, fr

        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        p_tok = c_tok = r_tok = cached = 0
        fr = "stop"
        got_semantic = False
        last_semantic_at = time.monotonic()
        aiter = stream.__aiter__()
        while True:
            now = time.monotonic()
            rem = deadline - now
            if rem <= 0:
                raise LLMTimeoutError(
                    f"模型单次调用超过总时限 ({tp.call_total_s:.0f}s)",
                    stage="total",
                    partial=got_semantic,
                )
            stage_limit = tp.chunk_idle_s if got_semantic else tp.first_chunk_s
            wait_s = min(rem, stage_limit - (now - last_semantic_at))
            if wait_s <= 0:
                stage = "chunk_idle" if got_semantic else "first_chunk"
                raise LLMTimeoutError(
                    f"模型输出停滞超过 {tp.chunk_idle_s:.0f}s"
                    if got_semantic
                    else f"模型首包响应超时 ({tp.first_chunk_s:.0f}s)",
                    stage=stage,
                    partial=got_semantic,
                )
            try:
                chunk = await asyncio.wait_for(aiter.__anext__(), timeout=wait_s)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                stage = "chunk_idle" if got_semantic else "first_chunk"
                msg = (
                    f"模型输出停滞超过 {tp.chunk_idle_s:.0f}s"
                    if got_semantic
                    else f"模型首包响应超时 ({tp.first_chunk_s:.0f}s)"
                )
                raise LLMTimeoutError(msg, stage=stage, partial=got_semantic) from None
            if getattr(chunk, "choices", None):
                ch = chunk.choices[0]
                d = getattr(ch, "delta", None)
                if d is not None:
                    dc = getattr(d, "content", None)
                    dr = getattr(d, "reasoning_content", None)
                    if dc:
                        content_parts.append(dc)
                        got_semantic = True
                        last_semantic_at = time.monotonic()
                    if dr:
                        reasoning_parts.append(dr)
                        got_semantic = True
                        last_semantic_at = time.monotonic()
                if getattr(ch, "finish_reason", None):
                    fr = ch.finish_reason
            if getattr(chunk, "usage", None) is not None:
                p_tok, c_tok, r_tok, cached = _extract_usage_counts(chunk.usage)
        return "".join(content_parts), "".join(reasoning_parts), p_tok, c_tok, r_tok, cached, fr

    async def _call_once(
        self,
        spec: ModelSpec,
        messages: list[dict[str, str]],
        params: NormalizedParams,
        *,
        budget_remaining_s: Optional[float] = None,
    ) -> _CallOutput:
        client = self._get_client(spec)
        sem = self._get_provider_sem(spec)
        tp = self._timeout_policy
        use_stream = spec.compat.supports_streaming or (
            params.effective_thinking_level != "off" and spec.compat.stream_required_when_thinking
        )
        builder = get_adapter(spec.protocol)
        kwargs = builder(spec, messages, params, use_stream)
        retries = 0

        for attempt in range(self._max_retries + 1):
            total_s = tp.call_total_s
            if budget_remaining_s is not None:
                total_s = min(total_s, max(1.0, budget_remaining_s))
            deadline = time.monotonic() + total_s
            try:
                async with sem:
                    create_wait = min(tp.first_chunk_s, max(1.0, deadline - time.monotonic()))
                    try:
                        stream = await asyncio.wait_for(
                            client.chat.completions.create(**kwargs), timeout=create_wait
                        )
                    except asyncio.TimeoutError:
                        raise LLMTimeoutError(
                            f"模型首包响应超时 ({create_wait:.0f}s)", stage="first_chunk", partial=False
                        ) from None
                    c, r_txt, p, ct, rt, cached, fr = await self._consume_stream(stream, tp, deadline)
                return _CallOutput(c, r_txt, p, ct, rt, cached, fr, retries)
            except Exception as exc:
                if attempt >= self._max_retries or not _is_retryable(exc):
                    raise
                delay = _retry_delay_s(attempt, exc, tp.max_retry_delay_s)
                if budget_remaining_s is not None and budget_remaining_s - delay < 5.0:
                    raise
                retries += 1
                await self._sleep(delay)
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
                "reasoning_tokens": int(getattr(row, "reasoning_tokens", 0) or 0),
                "cached_tokens": int(getattr(row, "cached_tokens", 0) or 0),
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
        schema: type[Any],
        *,
        model_preset: str = "balanced",
        single_model_id: Optional[str] = None,
        use_cache: bool = True,
        temperature: Optional[float] = None,
        thinking_level: Optional[ThinkingLevel] = None,
        thinking_budget: Optional[int] = None,
        max_output_tokens: Optional[int] = None,
        budget_remaining_s: Optional[float] = None,
    ) -> GatewayResult[Any]:
        """Call model with normalized thinking params, cache isolation, and safe repair."""
        spec, route = self.resolve_route(
            role, preset_name=model_preset, single_model_id=single_model_id
        )
        temp = rendered.temperature if temperature is None else temperature
        params = normalize_params(
            spec,
            requested_level=thinking_level or route.thinking_level,
            requested_budget=thinking_budget if thinking_budget is not None else route.thinking_budget,
            requested_max_tokens=max_output_tokens or route.max_output_tokens,
            temperature=temp,
        )
        s_hash = compute_schema_hash(schema)
        c_key = compute_cache_key(
            model_id=spec.id,
            api_model_id=spec.api_model_id or spec.id,
            prompt_version=rendered.version,
            messages=rendered.messages,
            schema_hash=s_hash,
            temperature=temp,
            thinking_level=params.effective_thinking_level,
            thinking_budget=params.effective_thinking_budget,
            max_output_tokens=params.effective_max_tokens,
            structured_output_mode=params.structured_output_mode,
        )
        t0 = time.perf_counter()
        if use_cache:
            cached = await asyncio.to_thread(self._read_cache, c_key)
            if cached is not None:
                parsed = schema.model_validate(cached["response_json"])
                p_tok, c_tok = cached["prompt_tokens"], cached["completion_tokens"]
                t_cost = compute_cost_cny(spec, p_tok, c_tok)
                return GatewayResult(
                    data=parsed, model_id=spec.id, prompt_tokens=p_tok,
                    completion_tokens=c_tok, estimated_cost_cny=t_cost,
                    theoretical_cost_cny=t_cost, billed_cost_cny=0.0,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    cache_hit=True, repaired=False,
                    reasoning_tokens=cached["reasoning_tokens"],
                    cached_tokens=cached["cached_tokens"],
                    effective_thinking_level=params.effective_thinking_level,
                )

        out = await self._call_once(
            spec, rendered.messages, params, budget_remaining_s=budget_remaining_s
        )
        p_tok, c_tok = out.prompt_tokens, out.completion_tokens
        r_tok, cached_tok = out.reasoning_tokens, out.cached_tokens
        retries = out.retry_count
        r_text = out.reasoning_text
        fr = out.finish_reason
        repaired = False
        try:
            if not out.content.strip() and fr == "length":
                raise ValueError("Output truncated (finish_reason=length)")
            parsed = schema.model_validate_json(extract_json_text(out.content))
        except (ValidationError, ValueError) as first_err:
            repaired = True
            repair_params = normalize_params(
                spec,
                requested_level="off",
                requested_max_tokens=min(spec.max_output_tokens, params.effective_max_tokens * 2),
                temperature=temp,
            )
            if fr == "length":
                repair_msgs = rendered.messages
            else:
                repair_msgs = rendered.messages + [
                    {"role": "assistant", "content": out.content or "{}"},
                    {"role": "user", "content": f"上一次输出未通过 JSON/Schema 校验，报错：{first_err}。请仅输出严格合法的 JSON 对象。"},
                ]
            out2 = await self._call_once(
                spec, repair_msgs, repair_params, budget_remaining_s=budget_remaining_s
            )
            p_tok += out2.prompt_tokens
            c_tok += out2.completion_tokens
            r_tok += out2.reasoning_tokens
            cached_tok += out2.cached_tokens
            retries += out2.retry_count
            r_text = r_text or out2.reasoning_text
            fr = out2.finish_reason
            parsed = schema.model_validate_json(extract_json_text(out2.content))

        if use_cache:
            await asyncio.to_thread(
                self._write_cache, cache_key=c_key, model_id=spec.id,
                prompt_version=rendered.version, schema_hash=s_hash, temperature=temp,
                response_json=parsed.model_dump(mode="json"),
                prompt_tokens=p_tok, completion_tokens=c_tok,
                reasoning_tokens=r_tok, cached_tokens=cached_tok,
            )
        t_cost = compute_cost_cny(spec, p_tok, c_tok)
        return GatewayResult(
            data=parsed, model_id=spec.id, prompt_tokens=p_tok, completion_tokens=c_tok,
            estimated_cost_cny=t_cost, theoretical_cost_cny=t_cost, billed_cost_cny=t_cost,
            latency_ms=int((time.perf_counter() - t0) * 1000), cache_hit=False,
            repaired=repaired, reasoning_tokens=r_tok, cached_tokens=cached_tok,
            reasoning_text=r_text, finish_reason=fr, retry_count=retries,
            effective_thinking_level=params.effective_thinking_level,
        )
