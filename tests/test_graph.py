"""Tests for the LangGraph 6-stage verification pipeline and 5 ablation modes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from src.core.gateway.model_gateway import GatewayResult
from src.core.orchestrator.helpers import (
    aggregate_overall_verdict,
    hard_audit_quotes,
    quote_overlap_score,
)
from src.core.orchestrator.schemas import (
    AblationDirectOutput,
    AtomicUnit,
    DecomposeOutput,
    FaithfulnessAuditOutput,
    InlineContext,
    IntentOutput,
    PIPELINE_CONFIGS,
    RawDocStance,
    ReferencedQuote,
    RewriteOutput,
    SynthesizerOutput,
    VerificationRequest,
    VerifierOutput,
)
from src.core.orchestrator.service import run_verification_sync
from src.core.retrieval.retriever import RetrievalResult, RetrievedCandidate
from src.storage.database import create_db_engine, init_db
from src.storage.models import ExecutionTrace


class FakeGateway:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[str] = []

    async def complete_json(self, role, rendered, schema, **_kwargs):
        self.calls.append(role)
        data = self._handler(role, rendered, self.calls.count(role))
        return GatewayResult(
            data=data, model_id="fake-model", prompt_tokens=10, completion_tokens=5,
            estimated_cost_cny=0.0001, latency_ms=1, cache_hit=False, repaired=False,
        )


class FakeRetriever:
    def __init__(self, r1: RetrievalResult, r2: RetrievalResult | None = None) -> None:
        self._r1 = r1
        self._r2 = r2 or r1
        self.calls: list[tuple[str, str, int | None]] = []

    async def retrieve(self, query, selected_doc_ids=None, top_k=5, mode="hybrid", per_doc_quota=3):
        self.calls.append((query, mode, per_doc_quota))
        return self._r1 if len(self.calls) == 1 else self._r2

    async def rerank_merged(self, query, cands, top_k=5, per_doc_quota=3):
        return self._r2


def test_overall_verdict_priority_and_truth_table() -> None:
    assert aggregate_overall_verdict(["SUPPORTED", "CONFLICTING", "REFUTED"]) == "CONFLICTING"
    assert aggregate_overall_verdict(["SUPPORTED", "REFUTED"]) == "REFUTED"
    assert aggregate_overall_verdict(["SUPPORTED", "SUPPORTED"]) == "SUPPORTED"
    assert aggregate_overall_verdict(["INSUFFICIENT"]) == "INSUFFICIENT"
    assert aggregate_overall_verdict(["SUPPORTED", "INSUFFICIENT"]) == "PARTIALLY_SUPPORTED"

    assert PIPELINE_CONFIGS["b0_direct"].retrieval_mode is None
    assert PIPELINE_CONFIGS["b1_naive"].retrieval_mode == "b1_naive"
    assert PIPELINE_CONFIGS["b2_hybrid"].decompose_and_crag is False
    assert PIPELINE_CONFIGS["b3_decompose"].decompose_and_crag is True
    assert PIPELINE_CONFIGS["b3_decompose"].per_doc_quota is None
    assert PIPELINE_CONFIGS["b3_decompose"].cove_verifier is False
    assert PIPELINE_CONFIGS["full"].per_doc_quota == 3
    assert PIPELINE_CONFIGS["full"].cove_verifier is True
    assert PIPELINE_CONFIGS["full"].double_audit is True


@pytest.mark.asyncio
async def test_chitchat_zero_retrieval_and_direct_reply() -> None:
    gw = FakeGateway(lambda *_a: None)
    ret = FakeRetriever(RetrievalResult())
    res = await run_verification_sync(
        VerificationRequest(user_input="你好！"),
        gateway=gw, retriever=ret,
    )
    assert res.overall_verdict == "CHITCHAT"
    assert res.routed_intent == "CHITCHAT"
    assert res.final_answer != ""
    assert ret.calls == []
    assert gw.calls == []


@pytest.mark.asyncio
async def test_crag_low_score_round2_short_circuits_insufficient() -> None:
    low_cand = RetrievedCandidate(
        ev_id="D1_P001_S001", doc_id="d1", doc_name="a.md",
        doc_version="v1", effective_date=None, section_title=None,
        page_no=None, content="无关内容。", rerank_score=0.20,
    )
    r_low = RetrievalResult(candidates=[low_cand], trace_candidates=[low_cand], top_score=0.20)

    def handler(role, _rendered, _n):
        if role == "intent_router":
            return IntentOutput(intent="CLAIM_VERIFY")
        if role == "decomposer":
            return DecomposeOutput(units=[AtomicUnit(item_text="总学分160。", item_type="claim")])
        if role == "query_rewriter":
            return RewriteOutput(rewritten_query="毕业总学分 培养方案")
        if role == "synthesizer":
            return SynthesizerOutput(answer_markdown="证据不足。", referenced_quotes=[])
        if role == "faithfulness_auditor":
            return FaithfulnessAuditOutput(passed=True)
        raise AssertionError(f"Unexpected role: {role}")

    gw = FakeGateway(handler)
    ret = FakeRetriever(r_low, r_low)
    res = await run_verification_sync(
        VerificationRequest(user_input="总学分160。", pipeline_mode="full"),
        gateway=gw, retriever=ret,
    )
    assert "verifier" not in gw.calls
    assert "query_rewriter" in gw.calls
    assert res.verdicts[0]["verdict"] == "INSUFFICIENT"
    assert res.overall_verdict == "INSUFFICIENT"


@pytest.mark.asyncio
async def test_synthesizer_fabricated_quote_revises_once_then_flags_failed(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'graph.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)

    inline = [
        InlineContext(
            ev_id="FE_01", doc_id="doc-fe", doc_name="faitheval.txt",
            content="The 2024 plan requires 160 total credits.",
        )
    ]

    def handler(role, _rendered, _n):
        if role == "verifier":
            return VerifierOutput(
                verdict="SUPPORTED",
                doc_stances=[RawDocStance(alias="E1", stance="SUPPORTS")],
                rationale="Matches.",
            )
        if role == "synthesizer":
            return SynthesizerOutput(
                answer_markdown="Plan requires 999 credits [E1] and ghost [E9].",
                referenced_quotes=[ReferencedQuote(alias="E1", quoted_span="completely wrong text")],
            )
        if role == "faithfulness_auditor":
            return FaithfulnessAuditOutput(passed=True)
        raise AssertionError(f"Unexpected role: {role}")

    gw = FakeGateway(handler)
    ret = FakeRetriever(RetrievalResult())
    res = await run_verification_sync(
        VerificationRequest(
            user_input="The plan requires 160 credits.",
            force_mode="claim_verify",
            pipeline_mode="full",
        ),
        gateway=gw, retriever=ret, session_factory=sf, inline_contexts=inline,
    )
    assert ret.calls == []  # inline_contexts bypassed retrieval
    assert res.revision_count == 1
    assert gw.calls.count("synthesizer") == 2
    assert res.hard_audit_passed is False
    assert res.audit_passed is False
    assert "[[cite:1]]" in res.final_answer
    assert res.citations[0]["hard_audit_passed"] is False
    assert res.verdicts[0]["doc_stances"][0]["cite_index"] == 1
    with sf() as s:
        assert s.query(ExecutionTrace).count() >= 3
    engine.dispose()


@pytest.mark.asyncio
async def test_b0_direct_ablation_uses_no_retrieval() -> None:
    def handler(role, _rendered, _n):
        if role == "ablation_direct":
            return AblationDirectOutput(
                verdict="SUPPORTED", answer_markdown="Direct answer.", referenced_quotes=[], rationale="ok"
            )
        raise AssertionError(f"Unexpected role: {role}")

    gw = FakeGateway(handler)
    ret = FakeRetriever(RetrievalResult())
    res = await run_verification_sync(
        VerificationRequest(
            user_input="总学分160。", force_mode="claim_verify", pipeline_mode="b0_direct"
        ),
        gateway=gw, retriever=ret,
    )
    assert ret.calls == []
    assert gw.calls == ["ablation_direct"]
    assert res.citations == []
    assert res.overall_verdict == "SUPPORTED"


def test_hard_audit_overlap_threshold() -> None:
    alias_map = {"E1": {"ev_id": "D1_P001_S001", "doc_id": "d1", "doc_name": "a.md",
                        "content": "本科生毕业要求总学分为160学分，实践学分不少于32学分。"}}
    assert quote_overlap_score("总学分为１６０学分", alias_map["E1"]["content"]) == 1.0
    ok, issues, _ = hard_audit_quotes(
        "结论 [E1]",
        [ReferencedQuote(alias="E1", quoted_span="总学分为 160 学分")],
        alias_map,
    )
    assert ok is True and issues == []

    # Scattered char match must not pass ("总学分16" + "5" from "35")
    scattered = {"E1": {"ev_id": "D1", "doc_id": "d1", "doc_name": "a.md",
                        "content": "2022版总学分160，实践学分35。"}}
    assert quote_overlap_score("总学分165", scattered["E1"]["content"]) < 0.85

    # Single-digit tampering inside a long quote must fail hard_audit_quotes
    tamper_ok, tamper_issues, tamper_map = hard_audit_quotes(
        "结论 [E1]",
        [ReferencedQuote(alias="E1", quoted_span="本科生毕业要求总学分为165学分")],
        alias_map,
    )
    assert tamper_ok is False and tamper_map["E1"] is False and tamper_issues

    # Inline citation omitted from referenced_quotes must fail hard_audit_quotes
    omit_ok, omit_issues, omit_map = hard_audit_quotes("结论 [E1]", [], alias_map)
    assert omit_ok is False and omit_map["E1"] is False and omit_issues

    # Empty or single-char trivial quotes must fail hard_audit_quotes
    short_ok, short_issues, short_map = hard_audit_quotes(
        "结论 [E1]",
        [ReferencedQuote(alias="E1", quoted_span="为")],
        alias_map,
    )
    assert short_ok is False and short_map["E1"] is False and short_issues


@pytest.mark.asyncio
async def test_flush_traces_failure_does_not_lose_or_duplicate(
    tmp_path: Path, monkeypatch
) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker
    from src.core.orchestrator import service as svc
    from src.storage.database import create_db_engine, init_db
    from src.storage.models import ExecutionTrace, VerificationRun

    engine = create_db_engine(f"sqlite:///{tmp_path / 'trace.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)

    real_delta = svc._persist_traces_delta_sync
    calls = {"n": 0}

    def flaky_delta(s_factory, run_id, batch):
        calls["n"] += 1
        if calls["n"] == 1:
            real_delta(s_factory, run_id, batch[:1])
            raise RuntimeError("simulated transient db error")
        return real_delta(s_factory, run_id, batch)

    monkeypatch.setattr(svc, "_persist_traces_delta_sync", flaky_delta)

    def handler(role: str, _rendered, _count: int):
        if role == "intent_router":
            return IntentOutput(intent="CHITCHAT", direct_reply="你好！")
        raise AssertionError(f"Unexpected role: {role}")

    with pytest.raises(RuntimeError, match="simulated transient db error"):
        await run_verification_sync(
            VerificationRequest(user_input="你好呀"),
            gateway=FakeGateway(handler),
            retriever=FakeRetriever(RetrievalResult()),
            session_factory=sf,
        )

    assert calls["n"] >= 1
    with sf() as s:
        runs = s.execute(select(VerificationRun)).scalars().all()
        assert len(runs) == 1 and runs[0].status == "FAILED"
        traces = s.execute(
            select(ExecutionTrace).where(ExecutionTrace.run_id == runs[0].run_id)
        ).scalars().all()
        step_indices = [t.step_index for t in traces]
        assert len(step_indices) >= 1
        assert len(step_indices) == len(set(step_indices))
    engine.dispose()
