"""Load and render versioned YAML + Jinja2 prompt templates."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml
from jinja2 import Environment, StrictUndefined

from src.config import get_settings


@dataclass(frozen=True)
class RenderedPrompt:
    name: str
    version: str
    temperature: float
    messages: list[dict[str, str]]


def _make_env() -> Environment:
    return Environment(undefined=StrictUndefined, autoescape=False, trim_blocks=True, lstrip_blocks=True)


def render_prompt(
    name: str,
    variables: dict[str, Any],
    *,
    prompts_dir: Optional[Path] = None,
) -> RenderedPrompt:
    """Render prompts/<name>.yaml with Jinja2 into OpenAI chat messages."""
    base_dir = prompts_dir or get_settings().resolve_path(get_settings().prompts_dir)
    path = base_dir / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Prompt template not found: {path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid prompt YAML structure in {path}")

    version = str(raw.get("version", "1.0"))
    temperature = float(raw.get("temperature", 0.0))
    env = _make_env()
    system_text = env.from_string(str(raw.get("system", ""))).render(**variables).strip()
    user_text = env.from_string(str(raw.get("user_template", ""))).render(**variables).strip()

    messages: list[dict[str, str]] = [{"role": "system", "content": system_text}]
    for shot in raw.get("few_shot") or []:
        messages.append({"role": "user", "content": str(shot["user"]).strip()})
        messages.append({"role": "assistant", "content": str(shot["assistant"]).strip()})
    messages.append({"role": "user", "content": user_text})
    return RenderedPrompt(name=name, version=version, temperature=temperature, messages=messages)
