"""Tests for the LangGraph 6-stage verification pipeline and 5 ablation modes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from scripts.score_evidence import score_unit
from src.core.gateway.model_gateway import GatewayResult
from src.core.gateway.types import LLMTimeoutError
from src.core.orchestrator.evidence import comparison_targets, select_evidence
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


@pytest.mark.parametrize("cached,repair,retries,attempts", [(True, False, 0, 0), (False, True, 2, 4)])
async def test_trace_separates_model_request_attempts_from_logical_calls(cached, repair, retries, attempts):
    class Gateway:
        async def complete_json(self, *args, **kwargs):
            return GatewayResult(
                data=IntentOutput(intent="CHITCHAT", direct_reply="你好"), model_id="mock",
                prompt_tokens=15, completion_tokens=4, estimated_cost_cny=0.01, latency_ms=1,
                cache_hit=cached, repaired=repair, retry_count=retries,
                billed_cost_cny=0 if cached else 0.01,
            )

    res = await run_verification_sync(VerificationRequest(user_input="聊两句"),
                                      gateway=Gateway(), retriever=None)
    assert res.llm_call_count == 1 and res.total_tokens == 19
    trace = res.traces[0]["payload_json"]["llm"]
    assert trace["request_attempts_estimate"] == attempts
    assert trace["cache_hit"] is cached and trace["repaired"] is repair
    assert trace["model_id"] == "mock" and trace["prompt_version"] == "2.0"
    assert trace["uncached_cost_cny"] == res.billed_cost_cny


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


@pytest.mark.parametrize("budget,rounds", [(20, 1), (120, 2)])
async def test_crag_low_score_round2_short_circuits_insufficient(budget, rounds) -> None:
    low_cand = RetrievedCandidate(
        ev_id="D1_P001_S001", doc_id="d1", doc_name="a.md",
        doc_version="v1", effective_date=None, section_title=None,
        page_no=None, content="无关内容。", rerank_score=0.20,
    )
    r_low = RetrievalResult(
        candidates=[low_cand], trace_candidates=[low_cand], top_score=0.20, available_doc_count=1
    )

    def handler(role, _rendered, _n):
        if role == "intent_router":
            return IntentOutput(intent="CLAIM_VERIFY")
        if role == "decomposer":
            return DecomposeOutput(units=[AtomicUnit(item_text="总学分160。", item_type="claim")])
        if role == "query_rewriter":
            return RewriteOutput(rewritten_query="毕业总学分 培养方案")
        if role == "synthesizer":
            assert "无关内容" not in str(_rendered.messages)
            return SynthesizerOutput(answer_markdown="证据不足。", referenced_quotes=[])
        if role == "faithfulness_auditor":
            return FaithfulnessAuditOutput(passed=True)
        raise AssertionError(f"Unexpected role: {role}")

    gw = FakeGateway(handler)
    ret = FakeRetriever(r_low, r_low)
    res = await run_verification_sync(
        VerificationRequest(user_input="总学分160。", pipeline_mode="full"),
        gateway=gw, retriever=ret, run_timeout_s=budget,
    )
    assert "verifier" not in gw.calls
    assert "synthesizer" not in gw.calls and "faithfulness_auditor" not in gw.calls
    assert not res.citations
    assert len(ret.calls) == rounds and gw.calls.count("query_rewriter") == rounds - 1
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
                doc_stances=[RawDocStance(alias="E1", stance="SUPPORTS", applicability="applicable")],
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
            assert "HIDDEN_EVIDENCE" not in str(_rendered.messages)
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
        inline_contexts=[InlineContext("X", "D", "test", "HIDDEN_EVIDENCE")],
    )
    assert ret.calls == []
    assert gw.calls == ["ablation_direct"]
    assert res.citations == []
    assert res.overall_verdict == "SUPPORTED"


def _hit(i, doc, version, body, score=0.95):
    return RetrievedCandidate(str(i), doc, doc, version, None, None, None, body, rerank_score=score)


def test_weak_target_only_counts_after_qualified_hit():
    hits = [_hit(1, "a", "V1", "大小上限"), _hit(2, "b", "V2", "其他内容", 0.08)]
    result = RetrievalResult(hits, hits, 0.95, 2)
    _, first = select_evidence(result, ["V1", "V2"], low_conf=0.38)
    assert first["missing_targets"] == ["V2"]
    _, merged = select_evidence(result, ["V1", "V2"], low_conf=0.38, prior_hits={"2"})
    assert merged["missing_targets"] == []


def test_reselect_before_top_k_preserves_scope_and_provenance():
    pool = [_hit(i, "A", "V1", f"第{i}项") for i in range(3)]
    pool += [_hit(3, "B", "V10", "甲"), _hit(4, "B", "V10", "乙"),
             _hit(5, "B", "V10", "乙"), _hit(6, "C", "V2", "乙", 0.81)]
    r = RetrievalResult(pool[:5], pool, 0.95, 3)
    out, info = select_evidence(r, ["V1", "V2"])
    assert info["selected_ev_ids"] == ["0", "1", "2", "3", "6"]
    assert info["duplicate_count"] == 1 and not info["missing_targets"]
    assert out.trace_candidates[5].filtered_reason == "duplicate"
    assert pool[5].filtered_reason is None
    assert select_evidence(r, ["V1", "V3"])[1]["missing_targets"] == ["V3"]
    assert comparison_targets("V10 与 V2", ["V1", "V2"]) == []
    assert comparison_targets("V1 与 V2", ["V1", "V2"]) == ["V1", "V2"]


@pytest.mark.parametrize("policy,seconds,want_second", [
    ("targeted", 120, True), ("targeted", 20, False),
    ("original", 120, False), ("reselect", 120, False),
])
async def test_high_score_with_missing_side(policy, seconds, want_second):
    query = "V1 与 V2 的存储上限是否相同？"
    old = _hit(1, "A", "V1", "上限为1GB")
    new = _hit(2, "B", "V2", "上限为2GB", 0.80)

    class TwoRounds(FakeRetriever):
        async def rerank_merged(self, query, cands, **kwargs):
            assert {c.ev_id for c in cands} == {"1", "2"}
            return RetrievalResult([old], [old, new], old.rerank_score)

    def handler(role, rendered, _n):
        if role == "decomposer":
            return DecomposeOutput(units=[AtomicUnit(
                item_text=query, item_type="question", comparison_targets=["V1", "V2"],
            )])
        if role == "verifier":
            assert ("上限为2GB" in rendered.messages[-1]["content"]) == want_second
            return VerifierOutput(verdict="INSUFFICIENT")
        if role == "synthesizer":
            return SynthesizerOutput(answer_markdown="证据不足")
        if role == "faithfulness_auditor":
            return FaithfulnessAuditOutput(passed=True)
        raise AssertionError(role)

    ret = TwoRounds(RetrievalResult([old], [old], 0.95, 2), RetrievalResult([new], [new], 0.8, 2))
    res = await run_verification_sync(
        VerificationRequest(user_input=query, force_mode="question_verify", evidence_policy=policy),
        gateway=FakeGateway(handler), retriever=ret, run_timeout_s=seconds,
    )
    assert len(ret.calls) == 1 + int(want_second)
    counts = score_unit(vars(res), 1, [["1", "2"]])
    assert counts["first_complete_at_5"] is False
    assert counts["final_complete_at_5"] is want_second
    tr = [t for t in res.traces if t["node_name"].startswith("retriever")]
    assert tr[0]["payload_json"]["budget_skipped"] == (seconds == 20)
    if want_second:
        assert "V2" in ret.calls[1][0] and "V1" not in ret.calls[1][0]
        assert tr[0]["payload_json"]["missing_targets"] == ["V2"]
        assert tr[1]["payload_json"]["selected_ev_ids"] == ["1", "2"]
        assert tr[1]["prompt_tokens"] == 0


@pytest.mark.parametrize("variant,expected_error,passes", [
    ("conflict", None, True),
    ("same_doc", "missing_or_inconsistent_sources", False),
    ("unknown", "unknown_alias", False),
    ("different_scope", "inapplicable_stance", False),
    ("no_detail", "missing_conflict_detail", False),
    ("one_citation", None, False),
    ("no_citation", None, False),
])
async def test_conflict_requires_two_applicable_documents_and_citations(variant, expected_error, passes):
    inline = [
        InlineContext("one", "d1", "a", "存储配额为20GB。", section_title="V2 > 个人版"),
        InlineContext("two", "d1" if variant == "same_doc" else "d2", "b", "存储配额为30GB。"),
    ]

    def handler(role, rendered, _n):
        if role == "verifier":
            assert "V2 > 个人版" in rendered.messages[-1]["content"]
            return VerifierOutput(
                verdict="CONFLICTING", conflict_type="numeric_scope",
                conflict_point=None if variant == "no_detail" else "20GB与30GB",
                doc_stances=[
                    RawDocStance(alias="E1", stance="SUPPORTS", applicability="applicable"),
                    RawDocStance(alias="E9" if variant == "unknown" else "E2", stance="REFUTES",
                                 applicability="excluded" if variant == "different_scope" else "applicable"),
                ],
            )
        if role == "synthesizer":
            assert "V2 > 个人版" in rendered.messages[-1]["content"]
            count = {"no_citation": 0, "one_citation": 1}.get(variant, 2)
            return SynthesizerOutput(
                answer_markdown="规定有冲突。" + "".join(["20GB [E1]", "30GB [E2]"][:count]),
                referenced_quotes=[ReferencedQuote(alias=f"E{i}", quoted_span=ev.content)
                                   for i, ev in enumerate(inline[:count], 1)],
            )
        if role == "faithfulness_auditor":
            return FaithfulnessAuditOutput(passed=True)
        raise AssertionError(role)

    gw = FakeGateway(handler)
    res = await run_verification_sync(
        VerificationRequest(user_input="个人版存储配额为20GB。", force_mode="claim_verify"),
        gateway=gw, retriever=None, inline_contexts=inline,
    )
    assert res.audit_passed is passes and res.hard_audit_passed is passes
    assert res.verdicts[0]["execution_error"] == expected_error
    if expected_error:
        assert gw.calls == ["verifier"] and not res.citations
        assert res.overall_verdict == "INSUFFICIENT" and "未完成" in res.final_answer
        assert res.traces[-1]["payload_json"]["execution_error"] == expected_error
    else:
        assert res.overall_verdict == "CONFLICTING"
        assert res.revision_count == int(not passes)


async def test_partial_timeout_is_flagged_and_does_not_leak_evidence():
    def handler(role, rendered, count):
        if role == "decomposer":
            return DecomposeOutput(units=[AtomicUnit(item_text="甲"), AtomicUnit(item_text="乙")])
        if role == "verifier":
            if count == 1:
                raise LLMTimeoutError("测试", stage="first_chunk")
            return VerifierOutput(verdict="INSUFFICIENT")
        if role == "synthesizer":
            assert "超时来源" not in str(rendered.messages)
            assert "核查未完成" in str(rendered.messages)
            return SynthesizerOutput(answer_markdown="甲核查未完成，乙缺少证据。")
        if role == "faithfulness_auditor":
            return FaithfulnessAuditOutput(passed=True)
        raise AssertionError(role)

    hits = [_hit(1, "A", "V1", "超时来源")]
    res = await run_verification_sync(
        VerificationRequest(user_input="甲和乙", force_mode="claim_verify"),
        gateway=FakeGateway(handler), retriever=FakeRetriever(RetrievalResult(hits, hits, 0.95, 1)),
    )
    assert not res.audit_passed and len(res.verdicts) == 2
    assert [v.get("execution_error") for v in res.verdicts] == ["LLMTimeoutError", None]
    assert any(t["node_name"] == "unit_error" for t in res.traces)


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

    # Changing a negation, stitching spans or leaving the quote detached must fail.
    for quote in ("实践学分不多于32学分", "毕业要求总学分...不少于32学分"):
        assert not hard_audit_quotes("结论 [E1]", [ReferencedQuote(alias="E1", quoted_span=quote)], alias_map)[0]
    assert not hard_audit_quotes("结论", [ReferencedQuote(alias="E1", quoted_span="总学分为160学分")], alias_map)[0]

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


@pytest.mark.asyncio
async def test_empty_scope_short_circuits_with_zero_llm_calls() -> None:
    def handler(role, _r, _n):
        if role == "decomposer":
            return DecomposeOutput(units=[AtomicUnit(item_text="总学分160。", item_type="claim")])
        raise AssertionError(f"Unexpected LLM role on empty scope: {role}")

    gw = FakeGateway(handler)
    ret = FakeRetriever(RetrievalResult(available_doc_count=0))

    res_offline = await run_verification_sync(
        VerificationRequest(
            user_input="总学分160。", force_mode="claim_verify", pipeline_mode="full"
        ),
        gateway=gw, retriever=ret,
    )
    assert gw.calls == ["decomposer"]
    assert res_offline.overall_verdict == "INSUFFICIENT"
    assert res_offline.suggested_questions == []

    gw.calls.clear()
    res_empty_kb = await run_verification_sync(
        VerificationRequest(
            user_input="总学分160。", force_mode="claim_verify", pipeline_mode="full",
            session_id="s1", has_ready_docs=False,
        ),
        gateway=gw, retriever=ret,
    )
    assert gw.calls == []
    assert res_empty_kb.suggested_questions == []

    gw.calls.clear()
    res_empty_proj = await run_verification_sync(
        VerificationRequest(
            user_input="总学分160。", force_mode="claim_verify", pipeline_mode="full",
            session_id="s1", has_ready_docs=True,
        ),
        gateway=gw, retriever=ret,
    )
    assert gw.calls == ["decomposer"]
    assert 1 <= len(res_empty_proj.suggested_questions) <= 3


def test_build_conversation_history_and_sanitize_markdown() -> None:
    from src.core.orchestrator.helpers import (
        build_conversation_history,
        sanitize_answer_markdown,
    )

    assert build_conversation_history([]) is None
    assert build_conversation_history([{"status": "FAILED", "routed_intent": "CLAIM_VERIFY", "user_input": "x"}]) is None
    assert build_conversation_history([{"status": "COMPLETED", "routed_intent": "CHITCHAT", "user_input": "hi"}]) is None

    long_q = "问" * 200
    turns = [
        {"turn_index": i, "status": "COMPLETED", "routed_intent": "QUESTION_VERIFY",
         "user_input": f"{i}-{long_q}",
         "verdicts": [{"item_text": f"命题{i}内容" + "字" * 60, "verdict": "SUPPORTED"}]}
        for i in range(1, 6)
    ]
    turns.append({"turn_index": 6, "status": "COMPLETED", "routed_intent": "CHITCHAT", "user_input": "谢谢"})
    hist = build_conversation_history(turns)
    assert hist is not None
    assert len(hist) <= 800
    assert "第1轮" not in hist and "第2轮" not in hist
    assert "第3轮" in hist and "第5轮" in hist
    assert "谢谢" not in hist
    assert "证据支持" in hist and "SUPPORTED" not in hist

    # Overflow >800 chars MUST preserve the newest turn(s) and drop oldest turns first
    big_turns = [
        {"turn_index": i, "status": "COMPLETED", "routed_intent": "QUESTION_VERIFY",
         "user_input": f"Q{i}-" + "问" * 150,
         "verdicts": [{"item_text": f"命题{i}\n换行" + "证" * 150, "verdict": "SUPPORTED"} for _ in range(2)]}
        for i in (3, 4, 5)
    ]
    big_hist = build_conversation_history(big_turns)
    assert big_hist is not None and len(big_hist) <= 800
    assert "第5轮" in big_hist and "命题5 换行" in big_hist
    assert "第3轮" not in big_hist
    # Single turn exceeding max_total_chars truncates cleanly to <=max_total_chars
    one_big = build_conversation_history([big_turns[-1]], max_total_chars=120)
    assert one_big is not None and len(one_big) <= 120 and one_big.endswith("…")
    assert build_conversation_history(big_turns, max_total_chars=0) is None

    raw = "### 核查结论（定向修订）： **支持 PDF/API/SQL/TCP 协议核查 [E1]。**\n正文保持 API 与 SQL 不变。"
    cleaned = sanitize_answer_markdown(raw)
    assert not cleaned.startswith("### 核查结论（定向修订）")
    for term in ("PDF", "API", "SQL", "TCP"):
        assert term in cleaned
    assert sanitize_answer_markdown("核查结论（定向修订）: 保留 API") == "保留 API"
    mid_body = "首段。\n### 核查结论（定向修订）：保留中段标题。"
    assert sanitize_answer_markdown(mid_body) == mid_body
    untouched = "普通段落：保留 PDF、API、SQL 和 TCP。"
    assert sanitize_answer_markdown(untouched) == untouched


@pytest.mark.asyncio
async def test_cove_history_and_symbol_isolation_and_mode_gated_suggestions() -> None:
    seen_prompts: dict[str, str] = {}
    marker = "HIST_MARKER_2023_CREDITS"

    def handler(role, rendered, _n):
        seen_prompts[role] = "\n".join(m["content"] for m in rendered.messages)
        if role == "intent_router":
            return IntentOutput(intent="QUESTION_VERIFY")
        if role == "decomposer":
            return DecomposeOutput(units=[AtomicUnit(item_text="2023级修业年限是多少？", item_type="question")])
        if role == "verifier":
            return VerifierOutput(
                verdict="SUPPORTED",
                doc_stances=[RawDocStance(alias="E1", stance="SUPPORTS", applicability="applicable")],
                rationale="2023版适用。",
            )
        if role == "synthesizer":
            return SynthesizerOutput(
                answer_markdown="### 核查结论（定向修订）：**修业年限为4年（PDF/API 可查） [E1]。**",
                referenced_quotes=[ReferencedQuote(alias="E1", quoted_span="修业年限为4年")],
                suggested_questions=[
                    " 2025级修业年限有变化吗？ ", "2025级修业年限有变化吗？", "弹性学习年限最长几年？",
                ],
            )
        if role == "faithfulness_auditor":
            return FaithfulnessAuditOutput(passed=True)
        if role == "ablation_direct":
            return AblationDirectOutput(verdict="SUPPORTED", answer_markdown="ok", referenced_quotes=[])
        raise AssertionError(f"Unexpected role: {role}")

    cand = RetrievedCandidate(
        ev_id="D1_P001_S001", doc_id="d1", doc_name="a.pdf",
        doc_version="2023", effective_date="2023-09-01", section_title=None,
        page_no=1, content="本科基本修业年限为4年。", rerank_score=0.92,
    )
    ret = FakeRetriever(RetrievalResult(candidates=[cand], trace_candidates=[cand], top_score=0.92, available_doc_count=1))
    gw = FakeGateway(handler)
    res_full = await run_verification_sync(
        VerificationRequest(
            user_input="那修业年限呢？", pipeline_mode="full",
            session_id="sess-1", conversation_history=marker, has_ready_docs=True,
        ),
        gateway=gw, retriever=ret,
    )
    assert marker in seen_prompts["intent_router"]
    assert marker in seen_prompts["decomposer"]
    for isolated in ("verifier", "synthesizer", "faithfulness_auditor"):
        assert marker not in seen_prompts[isolated]
    for isolated in ("synthesizer", "faithfulness_auditor"):
        for enum_tok in (
            "_I01", "SUPPORTED", "REFUTED", "CONFLICTING", "INSUFFICIENT",
            "temporal_version", "numeric_scope", "factual_opposite",
        ):
            assert enum_tok not in seen_prompts[isolated]
    assert "(a.pdf 2023 2023-09-01)" in seen_prompts["faithfulness_auditor"]
    assert "### 核查结论（定向修订）" not in seen_prompts["faithfulness_auditor"]
    assert not res_full.final_answer.startswith("### 核查结论（定向修订）")
    assert "PDF/API" in res_full.final_answer
    assert res_full.suggested_questions == [
        "2025级修业年限有变化吗？", "弹性学习年限最长几年？",
    ]
    # Offline (session_id=None) and ablation modes return []
    res_offline = await run_verification_sync(
        VerificationRequest(user_input="那修业年限呢？", pipeline_mode="full", session_id=None),
        gateway=gw, retriever=ret,
    )
    assert res_offline.suggested_questions == []
    res_ab = await run_verification_sync(
        VerificationRequest(
            user_input="那修业年限呢？", pipeline_mode="b3_decompose",
            session_id="sess-1", has_ready_docs=True,
        ),
        gateway=gw, retriever=ret,
    )
    assert res_ab.suggested_questions == []
    # CHITCHAT static prompts depend on has_ready_docs
    res_chat_docs = await run_verification_sync(
        VerificationRequest(user_input="你好", session_id="sess-1", has_ready_docs=True),
        gateway=gw, retriever=ret,
    )
    res_chat_empty = await run_verification_sync(
        VerificationRequest(user_input="你好", session_id="sess-1", has_ready_docs=False),
        gateway=gw, retriever=ret,
    )
    assert 1 <= len(res_chat_docs.suggested_questions) <= 3
    assert res_chat_empty.suggested_questions == []
