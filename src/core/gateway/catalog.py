"""YAML loader for the 4-layer pi-style model catalog."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import yaml

from src.config import get_settings
from src.core.gateway.types import (
    CompatPolicy,
    ModelCatalog,
    ModelSpec,
    ProviderSpec,
    RoleRouteSpec,
)


def _parse_compat(raw: dict[str, Any], supports_json_fallback: bool) -> CompatPolicy:
    return CompatPolicy(
        thinking_format=str(raw.get("thinking_format", "none")),
        min_thinking_level=raw.get("min_thinking_level", "off"),
        max_thinking_level=raw.get("max_thinking_level", "high"),
        max_tokens_field=str(raw.get("max_tokens_field", "max_tokens")),
        supports_json_mode=bool(raw.get("supports_json_mode", supports_json_fallback)),
        supports_streaming=bool(raw.get("supports_streaming", True)),
        supports_usage_in_streaming=bool(raw.get("supports_usage_in_streaming", True)),
        stream_required_when_thinking=bool(raw.get("stream_required_when_thinking", False)),
        strip_temperature_when_thinking=bool(raw.get("strip_temperature_when_thinking", False)),
        structured_output_mode=str(raw.get("structured_output_mode", "json_object")),
        reasoning_history_policy=str(raw.get("reasoning_history_policy", "strip_all")),
    )


def load_model_catalog(path: Optional[Path] = None) -> ModelCatalog:
    cfg_path = path or get_settings().resolve_path(get_settings().models_yaml_path)
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    providers: dict[str, ProviderSpec] = {}
    for pid, pcfg in (raw.get("providers") or {}).items():
        providers[str(pid)] = ProviderSpec(
            id=str(pid),
            protocol=str(pcfg.get("protocol", "openai_completions")),
            base_url_env=str(pcfg.get("base_url_env", "")),
            api_key_env=str(pcfg.get("api_key_env", "")),
            concurrency=int(pcfg.get("concurrency", 4)),
            default_headers={str(k): str(v) for k, v in (pcfg.get("default_headers") or {}).items()},
        )
    specs: dict[str, ModelSpec] = {}
    for item in raw.get("models") or []:
        provider_id = str(item["provider"])
        prov = providers.get(provider_id)
        compat = _parse_compat(item.get("compat") or {}, bool(item.get("supports_json_mode", True)))
        model_id = str(item["id"])
        specs[model_id] = ModelSpec(
            id=model_id,
            provider=provider_id,
            protocol=str(item.get("protocol") or (prov.protocol if prov else "openai_completions")),
            base_url_env=str(item.get("base_url_env") or (prov.base_url_env if prov else "")),
            api_key_env=str(item.get("api_key_env") or (prov.api_key_env if prov else "")),
            input_price_per_1m=float(item.get("input_price_per_1m", 0.0)),
            output_price_per_1m=float(item.get("output_price_per_1m", 0.0)),
            supports_json_mode=compat.supports_json_mode,
            description=str(item.get("description", "")),
            api_model_id=str(item.get("api_model_id") or model_id),
            context_window=int(item.get("context_window", 65536)),
            max_output_tokens=int(item.get("max_output_tokens", 4096)),
            reasoning_capable=bool(item.get("reasoning_capable", False)),
            default_thinking_level=item.get("default_thinking_level", "off"),
            default_thinking_budget=item.get("default_thinking_budget"),
            compat=compat,
        )
    presets: dict[str, dict[str, str]] = {}
    preset_routes: dict[str, dict[str, RoleRouteSpec]] = {}
    for name, mapping in (raw.get("presets") or {}).items():
        flat: dict[str, str] = {}
        routes: dict[str, RoleRouteSpec] = {}
        for role, val in (mapping or {}).items():
            if isinstance(val, dict):
                mid = str(val["model"])
                routes[str(role)] = RoleRouteSpec(
                    model_id=mid,
                    thinking_level=val.get("thinking_level"),
                    thinking_budget=val.get("thinking_budget"),
                    max_output_tokens=val.get("max_output_tokens"),
                )
            else:
                mid = str(val)
                routes[str(role)] = RoleRouteSpec(model_id=mid)
            flat[str(role)] = mid
        presets[str(name)] = flat
        preset_routes[str(name)] = routes
    return ModelCatalog(models=specs, presets=presets, providers=providers, preset_routes=preset_routes)
