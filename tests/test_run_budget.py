"""Tests for RunBudget, Anytime revision degradation, and 3-way terminal states."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from src.core.gateway.model_gateway import load_model_catalog
from src.core.gateway.types import GatewayResult, LLMTimeoutError
from src.core.orchestrator.graph import RunTimeoutError
from src.core.orchestrator.schemas import (
    DecomposeOutput,
    FaithfulnessAuditOutput,
    InlineContext,
    SynthesizerOutput,
    VerificationRequest,
    VerifierOutput,
)
from src.core.orchestrator.service import run_verification_sync
from src.storage.database import create_db_engine, init_db
from src.storage.models import VerificationRun


def _gr(data):
    return GatewayResult(
        data=data, model_id="qwen-plus", prompt_tokens=10, completion_tokens=10,
        estimated_cost_cny=0.001, latency_ms=5, cache_hit=False, repaired=False,
        theoretical_cost_cny=0.001, billed_cost_cny=0.001,
    )


@pytest.mark.asyncio
async def test_anytime_preserves_best_draft_when_revise_times_out(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'budget.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)

    syn_calls = 0

    class _FakeGW:
        catalog = load_model_catalog()

        async def complete_json(self, role, _prompt, _schema, **_kw):
            nonlocal syn_calls
            if role == "verifier":
                return _gr(VerifierOutput(rationale="ok", verdict="SUPPORTED", doc_stances=[
                    {"alias": "E1", "stance": "SUPPORTS", "applicability": "applicable"},
                ]))
            if role == "synthesizer":
                syn_calls += 1
                if syn_calls == 2:
                    raise LLMTimeoutError("修订超时", stage="total", partial=False)
                return _gr(SynthesizerOutput(
                    answer_markdown="**总学分为160学分 [E1]。**",
                    referenced_quotes=[{"alias": "E1", "quoted_span": "总学分为160学分"}],
                ))
            if role == "faithfulness_auditor":
                return _gr(FaithfulnessAuditOutput(issues=["minor wording"], passed=False))
            return _gr(DecomposeOutput(units=[]))

    req = VerificationRequest(user_input="总学分160？", force_mode="question_verify")
    inline = [InlineContext(ev_id="e1", doc_id="d1", doc_name="doc.md", content="总学分为160学分。")]
    res = await run_verification_sync(
        req, gateway=_FakeGW(), retriever=None, session_factory=sf,
        inline_contexts=inline, run_timeout_s=120.0,
    )
    assert res.status == "COMPLETED"
    assert res.audit_passed is False
    assert "160学分" in res.final_answer
    engine.dispose()


@pytest.mark.asyncio
async def test_run_timeout_and_llm_timeout_persisted_distinctly(tmp_path: Path) -> None:
    import asyncio
    engine = create_db_engine(f"sqlite:///{tmp_path / 'states.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)

    class _HangGW:
        catalog = load_model_catalog()

        async def complete_json(self, *_a, **_kw):
            await asyncio.sleep(5.0)

    req1 = VerificationRequest(user_input="hello world check", force_mode="question_verify")
    inline = [InlineContext(ev_id="e1", doc_id="d1", doc_name="doc.md", content="text")]
    with pytest.raises(RunTimeoutError):
        await run_verification_sync(
            req1, gateway=_HangGW(), retriever=None, session_factory=sf,
            inline_contexts=inline, run_timeout_s=0.1,
        )
    with sf() as s:
        row = s.query(VerificationRun).order_by(VerificationRun.created_at.desc()).first()
        assert row is not None and row.status == "TIMED_OUT"

    class _ErrGW:
        catalog = load_model_catalog()

        async def complete_json(self, *_a, **_kw):
            raise LLMTimeoutError("模型首包响应超时 (45s)", stage="first_chunk")

    req2 = VerificationRequest(user_input="another check", force_mode="question_verify")
    with pytest.raises(LLMTimeoutError):
        await run_verification_sync(
            req2, gateway=_ErrGW(), retriever=None, session_factory=sf,
            inline_contexts=inline, run_timeout_s=10.0,
        )
    with sf() as s:
        row = s.query(VerificationRun).filter(VerificationRun.user_input == "another check").first()
        assert row is not None and row.status == "FAILED" and "首包" in (row.error_message or "")
    engine.dispose()
