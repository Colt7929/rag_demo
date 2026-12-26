"""Two synthetic verifier checks. Offline unless --live --env-file PATH is given."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx
from dotenv import dotenv_values
from openai import OpenAI

from src.core.orchestrator.decision import decision_error
from src.core.orchestrator.schemas import VerifierOutput
from src.core.prompts.loader import render_prompt

URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MODEL = "qwen-flash"
CASES = (
    ("version", "V1", "SUPPORTED"),
    ("conflict", "V2", "CONFLICTING"),
)


def build_case(first_version: str):
    groups = []
    aliases = {}
    for i, (version, limit) in enumerate([(first_version, 10), ("V2", 20)], 1):
        alias = f"E{i}"
        name = f"说明{i}"
        aliases[alias] = {"doc_id": name}
        groups.append({
            "doc_name": name, "doc_version": version, "effective_date": None,
            "items": [{"alias": alias, "section_title": f"{version} > 个人版",
                       "content": f"{version} 个人版的单文件大小上限为 {limit} MB。"}],
        })
    prompt = render_prompt("verifier", {
        "item_type": "claim", "item_text": "V2 个人版的单文件大小上限为 20 MB。",
        "evidence_groups": groups,
    }, prompts_dir=Path(__file__).resolve().parents[1] / "prompts")
    return prompt, aliases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    if not args.live:
        for name, version, expected in CASES:
            prompt, _ = build_case(version)
            print(name, "prompt", prompt.version, "expected", expected, "(offline)")
        return 0
    if not args.env_file or not args.env_file.is_file():
        parser.error("Provide a separate --env-file for --live.")
    config = dotenv_values(args.env_file, interpolate=False)
    key = config.get("DASHSCOPE_API_KEY")
    if not key or (config.get("DASHSCOPE_BASE_URL") or URL).rstrip("/") != URL:
        parser.error("Missing credential or unsupported endpoint.")
    failures = 0
    # No gateway fallback, repair request, redirect or automatic retry.
    with OpenAI(api_key=key, base_url=URL, max_retries=0, timeout=25,
                http_client=httpx.Client(follow_redirects=False, timeout=25)) as client:
        for name, version, expected in CASES:
            prompt, aliases = build_case(version)
            try:
                result = client.chat.completions.create(
                    model=MODEL, messages=prompt.messages, temperature=0, max_tokens=320,
                    response_format={"type": "json_object"}, extra_body={"enable_thinking": False},
                )
            except Exception as exc:
                print(name, type(exc).__name__, getattr(exc, "status_code", None))
                return 2
            usage = result.usage
            try:
                decision = VerifierOutput.model_validate_json(result.choices[0].message.content or "")
                error = decision_error(decision, "claim", aliases)
                actual = decision.verdict
                if name == "version" and not any(
                    s.alias.strip("[]") == "E2" and s.stance == "SUPPORTS"
                    for s in decision.doc_stances
                ):
                    error = "missing_version_witness"
            except (ValueError, IndexError):
                error, actual = "invalid_response", None
            ok = actual == expected and error is None
            failures += int(not ok)
            print(json.dumps({
                "case": name, "model": MODEL, "expected": expected, "actual": actual,
                "error": error, "passed": ok, "input": usage.prompt_tokens if usage else None,
                "output": usage.completion_tokens if usage else None,
            }))
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
