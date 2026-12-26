"""Tests for YAML prompt loader and declarative ModelGateway."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel
from sqlalchemy.orm import sessionmaker

from src.core.gateway.model_gateway import (
    ModelGateway,
    compute_cache_key,
    compute_cost_cny,
    compute_schema_hash,
    extract_json_text,
    load_model_catalog,
)
from src.core.prompts.loader import RenderedPrompt, render_prompt
from src.storage.database import create_db_engine, init_db


class SampleOut(BaseModel):
    verdict: str
    score: int


class FakeHTTPError(Exception):
    def __init__(self, status_code: int, message: str = "rate limited") -> None:
        super().__init__(message)
        self.status_code = status_code


def _make_resp(content: str, prompt_tokens: int = 100, completion_tokens: int = 50):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


def _make_fake_client(outcomes: list):
    calls: list[dict] = []

    async def create(**kwargs):
        calls.append(kwargs)
        item = outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client, calls


def test_all_prompt_templates_render_and_cove_isolation() -> None:
    p1 = render_prompt("intent_router", {"user_input": "你好"})
    p2 = render_prompt("decomposer", {"mode": "claim_verify", "user_input": "总学分160。"})
    p3 = render_prompt("query_rewriter", {"item_text": "总学分", "gap_note": "得分低"})
    p4 = render_prompt(
        "verifier",
        {
            "item_type": "claim",
            "item_text": "总学分160",
            "evidence_groups": [
                {"doc_name": "a.md", "doc_version": "v2024", "effective_date": None,
                 "items": [{"alias": "E1", "content": "160学分"}]}
            ],
        },
    )
    p5 = render_prompt(
        "synthesizer",
        {
            "user_input": "总学分",
            "revision_feedback": None,
            "verdicts": [{
                "label": "子项 1", "item_text": "总学分160", "verdict_label": "证据支持",
                "conflict_type_label": "", "conflict_point": "", "rationale": "ok",
            }],
            "evidence_items": [{"alias": "E1", "doc_name": "a.md", "doc_version": "v2024",
                                "content": "160学分"}],
        },
    )
    p6 = render_prompt(
        "faithfulness_auditor",
        {
            "verdicts": [{
                "label": "子项 1", "item_text": "总学分160",
                "verdict_label": "证据支持", "conflict_point": "",
            }],
            "evidence_items": [{"alias": "E1", "content": "160学分"}],
            "answer_markdown": "总学分为160 [E1]。",
        },
    )
    for p in (p1, p2, p3, p4, p5, p6):
        assert p.version and len(p.messages) >= 2
    assert (p1.version, p2.version, p4.version, p5.version, p6.version) == ("2.0", "2.1", "2.0", "2.2", "2.3")
    assert "追问1" not in p5.messages[0]["content"]
    assert "历史已核查命题" not in p1.messages[-1]["content"]
    assert "历史已核查命题" not in p2.messages[-1]["content"]
    for p in (p5, p6):
        full_text = "\n".join(m["content"] for m in p.messages)
        for forbidden in ("I01", "SUPPORTED", "REFUTED", "CONFLICTING", "INSUFFICIENT"):
            assert forbidden not in full_text
    # CoVe isolation: verifier prompt template must not have a draft or history slot
    verifier_path = Path(__file__).resolve().parent.parent / "prompts" / "verifier.yaml"
    verifier_yaml = verifier_path.read_text(encoding="utf-8")
    assert "draft" not in verifier_yaml.lower()
    assert "conversation_history" not in verifier_yaml.lower()
    # Turn 2 history renders only when provided
    p1_h = render_prompt("intent_router", {"user_input": "那修业年限呢？", "conversation_history": "第1轮提问：学分"})
    p2_h = render_prompt("decomposer", {"mode": "question_verify", "user_input": "那修业年限呢？", "conversation_history": "第1轮提问：学分"})
    assert "历史已核查命题" in p1_h.messages[-1]["content"]
    assert "历史已核查命题" in p2_h.messages[-1]["content"]


def test_extract_json_strips_think_and_fence() -> None:
    raw = "<think>let me reason {nested}</think>\n```json\n{\"verdict\": \"OK\", \"score\": 1}\n```"
    assert extract_json_text(raw) == '{"verdict": "OK", "score": 1}'
    unclosed = "<think>truncated {bad"
    assert extract_json_text(unclosed) == ""


@pytest.mark.asyncio
async def test_gateway_think_repair_cache_backoff_and_cost(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'gw.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)

    rendered = RenderedPrompt(
        name="demo", version="2.0", temperature=0.0,
        messages=[{"role": "user", "content": "check"}],
    )
    outcomes = [
        FakeHTTPError(429),
        _make_resp("<think>bad</think> {not json", prompt_tokens=50, completion_tokens=20),
        _make_resp('```json\n{"verdict": "SUPPORTED", "score": 9}\n```', 60, 30),
        _make_resp('{"verdict": "REFUTED", "score": 1}', 10, 10),
    ]
    client, calls = _make_fake_client(outcomes)
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    gw = ModelGateway(
        catalog=load_model_catalog(),
        session_factory=sf,
        client_factory=lambda _spec: client,
        sleep_fn=fake_sleep,
    )
    res1 = await gw.complete_json("verifier", rendered, SampleOut, single_model_id="qwen-plus")
    assert res1.data.verdict == "SUPPORTED" and res1.data.score == 9
    assert res1.repaired is True and res1.cache_hit is False
    assert len(sleeps) == 1 and sleeps[0] == 0.5
    assert len(calls) == 3  # 429 + bad json + repair
    spec = gw.catalog.models["qwen-plus"]
    assert res1.estimated_cost_cny == pytest.approx(compute_cost_cny(spec, 110, 50))

    # Cache hit
    res2 = await gw.complete_json("verifier", rendered, SampleOut, single_model_id="qwen-plus")
    assert res2.cache_hit is True and res2.data.verdict == "SUPPORTED"
    assert len(calls) == 3

    # use_cache=False bypasses cache
    res3 = await gw.complete_json(
        "verifier", rendered, SampleOut, single_model_id="qwen-plus", use_cache=False
    )
    assert res3.cache_hit is False and res3.data.verdict == "REFUTED"
    assert len(calls) == 4
    engine.dispose()


def test_cache_key_sensitive_to_version_schema_temperature() -> None:
    msgs = [{"role": "user", "content": "hi"}]
    sh = compute_schema_hash(SampleOut)
    k1 = compute_cache_key(model_id="m", prompt_version="1.0", messages=msgs, schema_hash=sh, temperature=0.0)
    k2 = compute_cache_key(model_id="m", prompt_version="1.1", messages=msgs, schema_hash=sh, temperature=0.0)
    k3 = compute_cache_key(model_id="m", prompt_version="1.0", messages=msgs, schema_hash=sh, temperature=0.5)
    assert len({k1, k2, k3}) == 3


def test_write_cache_handles_duplicate_key_race(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'dup.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    gw = ModelGateway(catalog=load_model_catalog(), session_factory=sf)
    payload = dict(
        cache_key="c" * 64,
        model_id="qwen-plus",
        prompt_version="1.0",
        schema_hash="d" * 64,
        temperature=0.0,
        response_json={"ok": True},
        prompt_tokens=1,
        completion_tokens=1,
    )
    gw._write_cache(**payload)
    gw._write_cache(**payload)
    engine.dispose()


def test_pi_param_normalization_clamps_minimax_and_disables_deepseek() -> None:
    from src.core.gateway.adapters import normalize_params

    cat = load_model_catalog()
    mm = normalize_params(cat.models["MiniMax-M2.5"], requested_level="off")
    assert mm.effective_thinking_level == "low"
    assert mm.extra_body.get("enable_thinking") is True
    assert mm.effective_max_tokens >= (mm.effective_thinking_budget or 0) + 512

    dp = normalize_params(cat.models["deepseek-flash"], requested_level="off")
    assert dp.extra_body == {"thinking": {"type": "disabled"}}

    qm = normalize_params(cat.models["qwen-max"], requested_level="high")
    assert qm.effective_thinking_level == "off" and qm.extra_body == {}


def test_cache_key_isolated_by_thinking_params() -> None:
    msgs = [{"role": "user", "content": "hi"}]
    sh = compute_schema_hash(SampleOut)
    k_off = compute_cache_key(
        model_id="glm-5.2", prompt_version="2.0", messages=msgs, schema_hash=sh,
        temperature=0.0, thinking_level="off",
    )
    k_low = compute_cache_key(
        model_id="glm-5.2", prompt_version="2.0", messages=msgs, schema_hash=sh,
        temperature=0.0, thinking_level="low", thinking_budget=512,
    )
    assert k_off != k_low


@pytest.mark.asyncio
async def test_gateway_streaming_timeout_retry_and_truncation_repair() -> None:
    import asyncio
    from src.core.gateway.types import LLMTimeoutError, TimeoutPolicy

    class _FakeStream:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._chunks:
                raise StopAsyncIteration
            item = self._chunks.pop(0)
            if isinstance(item, float):
                await asyncio.sleep(item)
                raise StopAsyncIteration
            return item

    def _chunk(c="", r="", fr=None, p=0, ct=0, rt=0):
        u = SimpleNamespace(
            prompt_tokens=p, completion_tokens=ct,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=rt),
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ) if (p or ct) else None
        return SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=c, reasoning_content=r), finish_reason=fr)],
            usage=u,
        )

    # 1. Truncated finish_reason="length" triggers thinking=off repair
    calls1: list[dict] = []
    outcomes1 = [
        _FakeStream([_chunk(r="long think", fr="length", p=10, ct=100, rt=100)]),
        _FakeStream([_chunk(c='{"verdict": "SUPPORTED", "score": 5}', fr="stop", p=10, ct=12)]),
    ]

    async def create1(**kw):
        calls1.append(kw)
        return outcomes1.pop(0)

    c1 = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create1)))
    gw1 = ModelGateway(
        catalog=load_model_catalog(),
        client_factory=lambda _s: c1,
        timeout_policy=TimeoutPolicy(connect_s=2, first_chunk_s=2, chunk_idle_s=2, call_total_s=5),
    )
    rendered = RenderedPrompt(name="t", version="1.0", temperature=0.0, messages=[{"role": "user", "content": "x"}])
    res = await gw1.complete_json("verifier", rendered, SampleOut, single_model_id="glm-5.2", thinking_level="low", use_cache=False)
    assert res.repaired is True and res.reasoning_tokens == 100 and res.data.score == 5
    assert calls1[1]["extra_body"] == {"enable_thinking": False}

    # 2. First-chunk timeout retries once then raises LLMTimeoutError
    attempts = 0

    async def create2(**_kw):
        nonlocal attempts
        attempts += 1
        await asyncio.sleep(0.3)

    c2 = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create2)))
    gw2 = ModelGateway(
        catalog=load_model_catalog(),
        client_factory=lambda _s: c2,
        max_retries=1,
        sleep_fn=lambda _s: asyncio.sleep(0),
        timeout_policy=TimeoutPolicy(connect_s=0.1, first_chunk_s=0.05, chunk_idle_s=0.1, call_total_s=0.5),
    )
    with pytest.raises(LLMTimeoutError):
        await gw2.complete_json("verifier", rendered, SampleOut, single_model_id="qwen-plus", use_cache=False)
    assert attempts == 2
