"""Orchestrator service entrypoints with incremental DB persistence."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.core.gateway.model_gateway import ModelGateway
from src.core.gateway.types import LLMTimeoutError
from src.core.orchestrator.graph import (
    EmitCallback,
    RunContext,
    RunTimeoutError,
    build_verification_graph,
)
from src.core.orchestrator.schemas import (
    InlineContext,
    VerificationRequest,
    VerificationResult,
)
from src.storage.models import ClaimVerdict, ExecutionTrace, VerificationRun


def _build_summary_counts(verdicts: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "total": len(verdicts),
        "SUPPORTED": 0,
        "REFUTED": 0,
        "CONFLICTING": 0,
        "INSUFFICIENT": 0,
    }
    for v in verdicts:
        key = v.get("verdict")
        if key in counts:
            counts[key] += 1
    return counts


def _persist_run_final_sync(
    sf: Optional[sessionmaker[Session]],
    run_id: uuid.UUID,
    *,
    status: str,
    routed_intent: Optional[str],
    overall_verdict: Optional[str],
    final_answer: Optional[str],
    citations: list[dict[str, Any]],
    verdicts: list[dict[str, Any]],
    skipped_sentences: list[dict[str, Any]],
    traces: list[dict[str, Any]],
    audit_passed: Optional[bool],
    revision_count: int,
    total_latency_ms: int,
    total_tokens: int,
    estimated_cost_cny: float,
    billed_cost_cny: float = 0.0,
    error_message: Optional[str] = None,
    suggested_questions: Optional[list[str]] = None,
) -> None:
    if sf is None:
        return
    with sf() as session:
        run = session.get(VerificationRun, run_id)
        if run is None:
            return
        run.status = status
        run.routed_intent = routed_intent
        run.overall_verdict = overall_verdict
        run.final_answer = final_answer
        run.suggested_questions_json = list(suggested_questions or [])
        run.citations_snapshot_json = citations
        run.skipped_sentences_json = skipped_sentences
        run.audit_passed = audit_passed
        run.revision_count = revision_count
        run.total_latency_ms = total_latency_ms
        run.total_tokens = total_tokens
        run.estimated_cost_cny = round(estimated_cost_cny, 6)
        run.billed_cost_cny = round(billed_cost_cny, 6)
        run.error_message = error_message

        for v in verdicts:
            existing = session.get(ClaimVerdict, v["item_id"])
            if existing is None:
                session.add(
                    ClaimVerdict(
                        item_id=v["item_id"],
                        run_id=run_id,
                        seq_no=v["seq_no"],
                        item_text=v["item_text"],
                        item_type=v["item_type"],
                        verdict=v["verdict"],
                        conflict_type=v.get("conflict_type"),
                        conflict_point=v.get("conflict_point"),
                        doc_stances_json=v.get("doc_stances", []),
                        rationale=v.get("rationale", ""),
                    )
                )
            else:
                existing.doc_stances_json = v.get("doc_stances", [])
                existing.verdict = v["verdict"]
                existing.conflict_type = v.get("conflict_type")
                existing.conflict_point = v.get("conflict_point")
                existing.rationale = v.get("rationale", "")

        if traces:
            existing_steps = set(
                session.execute(
                    select(ExecutionTrace.step_index).where(ExecutionTrace.run_id == run_id)
                ).scalars().all()
            )
            for tr in traces:
                if tr["step_index"] not in existing_steps:
                    session.add(ExecutionTrace(run_id=run_id, **tr))
                    existing_steps.add(tr["step_index"])
        session.commit()


def _persist_traces_delta_sync(
    sf: Optional[sessionmaker[Session]], run_id: uuid.UUID, traces: list[dict[str, Any]]
) -> None:
    if sf is None or not traces:
        return
    with sf() as session:
        existing_steps = set(
            session.execute(
                select(ExecutionTrace.step_index).where(ExecutionTrace.run_id == run_id)
            ).scalars().all()
        )
        added = False
        for tr in traces:
            if tr["step_index"] not in existing_steps:
                session.add(ExecutionTrace(run_id=run_id, **tr))
                existing_steps.add(tr["step_index"])
                added = True
        if added:
            session.commit()


def _persist_unit_verdict_sync(
    sf: Optional[sessionmaker[Session]], run_id: uuid.UUID, v: dict[str, Any]
) -> None:
    if sf is None:
        return
    with sf() as session:
        if session.get(ClaimVerdict, v["item_id"]) is None:
            session.add(
                ClaimVerdict(
                    item_id=v["item_id"],
                    run_id=run_id,
                    seq_no=v["seq_no"],
                    item_text=v["item_text"],
                    item_type=v["item_type"],
                    verdict=v["verdict"],
                    conflict_type=v.get("conflict_type"),
                    conflict_point=v.get("conflict_point"),
                    doc_stances_json=v.get("doc_stances", []),
                    rationale=v.get("rationale", ""),
                )
            )
            session.commit()


def _create_run_record_sync(
    sf: Optional[sessionmaker[Session]], req: VerificationRequest
) -> uuid.UUID:
    run_uuid = uuid.UUID(req.run_id) if req.run_id else uuid.uuid4()
    if sf is None:
        return run_uuid
    with sf() as session:
        if session.get(VerificationRun, run_uuid) is None:
            session.add(
                VerificationRun(
                    run_id=run_uuid,
                    user_input=req.user_input,
                    status="RUNNING",
                    selected_doc_ids=req.selected_doc_ids,
                    pipeline_mode=req.pipeline_mode,
                    model_config_json={
                        "model_preset": req.model_preset,
                        "single_model_id": req.single_model_id,
                    },
                )
            )
            session.commit()
    return run_uuid


async def run_verification_stream(
    req: VerificationRequest,
    emit_cb: Optional[EmitCallback],
    *,
    gateway: ModelGateway,
    retriever: Any,
    session_factory: Optional[sessionmaker[Session]] = None,
    inline_contexts: Optional[list[InlineContext]] = None,
    run_timeout_s: Optional[float] = None,
) -> VerificationResult:
    """Execute 6-stage pipeline, emit events, and always persist traces."""
    run_uuid = await asyncio.to_thread(_create_run_record_sync, session_factory, req)
    run_id_str = str(run_uuid)
    completed_units: list[dict[str, Any]] = []
    persisted_trace_idx = 0
    trace_lock = asyncio.Lock()
    ctx_ref: dict[str, RunContext] = {}

    async def _flush_traces() -> None:
        nonlocal persisted_trace_idx
        c = ctx_ref.get("ctx")
        if c is None or session_factory is None:
            return
        async with trace_lock:
            if persisted_trace_idx < len(c.traces):
                batch = c.traces[persisted_trace_idx:]
                await asyncio.to_thread(
                    _persist_traces_delta_sync, session_factory, run_uuid, batch
                )
                persisted_trace_idx += len(batch)

    async def _wrapped_emit(event: str, payload: dict[str, Any]) -> None:
        if event == "unit_verified":
            completed_units.append(payload)
            await asyncio.to_thread(_persist_unit_verdict_sync, session_factory, run_uuid, payload)
        await _flush_traces()
        if emit_cb is not None:
            await emit_cb(event, payload)

    ctx = RunContext(
        run_id=run_id_str,
        req=req,
        gateway=gateway,
        retriever=retriever,
        emit_cb=_wrapped_emit,
        inline_contexts=inline_contexts,
        run_timeout_s=run_timeout_s,
    )
    ctx_ref["ctx"] = ctx
    graph = build_verification_graph(ctx)
    final_state: dict[str, Any] = {}
    status = "FAILED"
    err_msg: Optional[str] = None
    try:
        try:
            final_state = await asyncio.wait_for(
                graph.ainvoke({"run_id": run_id_str}),
                timeout=max(1.0, ctx.budget.remaining_s()),
            )
        except asyncio.TimeoutError:
            raise RunTimeoutError(f"核查任务超出总预算 ({ctx.budget.total_s:.0f}s)") from None
        status = "COMPLETED"
    except asyncio.CancelledError:
        status = "CANCELLED"
        err_msg = "用户已中止核查"
        raise
    except RunTimeoutError as exc:
        status = "TIMED_OUT"
        err_msg = str(exc)[:1000]
        raise
    except LLMTimeoutError as exc:
        status = "FAILED"
        err_msg = str(exc)[:1000] or "模型响应超时，请重试"
        raise
    except Exception as exc:
        status = "FAILED"
        err_msg = str(exc)[:1000] or type(exc).__name__
        raise
    finally:
        latency_ms = ctx.now_ms()
        remaining_traces = ctx.traces[persisted_trace_idx:]
        _persist_run_final_sync(
            session_factory,
            run_uuid,
            status=status,
            routed_intent=final_state.get("routed_intent") or ctx.routed_intent,
            overall_verdict=final_state.get("overall_verdict"),
            final_answer=final_state.get("final_answer"),
            citations=final_state.get("citations", []),
            verdicts=final_state.get("verdicts", []),
            skipped_sentences=final_state.get("skipped_sentences", ctx.skipped_sentences),
            traces=remaining_traces,
            audit_passed=final_state.get("audit_passed"),
            revision_count=int(final_state.get("revision_count", 0)),
            total_latency_ms=latency_ms,
            total_tokens=ctx.total_tokens,
            estimated_cost_cny=ctx.estimated_cost_cny,
            billed_cost_cny=ctx.billed_cost_cny,
            error_message=err_msg,
            suggested_questions=final_state.get("suggested_questions", []),
        )
        persisted_trace_idx = len(ctx.traces)


    verdicts = final_state.get("verdicts", [])
    summary_counts = _build_summary_counts(verdicts)
    result = VerificationResult(
        run_id=run_id_str,
        status=status,
        routed_intent=final_state.get("routed_intent", ""),
        overall_verdict=final_state.get("overall_verdict", "INSUFFICIENT"),
        final_answer=final_state.get("final_answer", ""),
        citations=final_state.get("citations", []),
        verdicts=verdicts,
        skipped_sentences=final_state.get("skipped_sentences", []),
        traces=ctx.traces,
        audit_passed=bool(final_state.get("audit_passed", True)),
        hard_audit_passed=bool(final_state.get("hard_audit_passed", True)),
        revision_count=int(final_state.get("revision_count", 0)),
        total_latency_ms=ctx.now_ms(),
        total_tokens=ctx.total_tokens,
        estimated_cost_cny=round(ctx.estimated_cost_cny, 6),
        billed_cost_cny=round(ctx.billed_cost_cny, 6),
        step_count=len(ctx.traces),
        llm_call_count=ctx.llm_call_count,
        summary_counts=summary_counts,
        suggested_questions=list(final_state.get("suggested_questions", [])),
    )
    if emit_cb is not None:
        await emit_cb(
            "completed",
            {
                "status": "COMPLETED",
                "overall_verdict": result.overall_verdict,
                "final_answer": result.final_answer,
                "suggested_questions": result.suggested_questions,
                "citations": result.citations,
                "audit_passed": result.audit_passed,
                "revision_count": result.revision_count,
                "summary_counts": result.summary_counts,
                "total_latency_ms": result.total_latency_ms,
                "total_tokens": result.total_tokens,
                "estimated_cost_cny": result.estimated_cost_cny,
                "step_count": result.step_count,
                "llm_call_count": result.llm_call_count,
            },
        )
    return result


async def run_verification_sync(
    req: VerificationRequest,
    *,
    gateway: ModelGateway,
    retriever: Any,
    session_factory: Optional[sessionmaker[Session]] = None,
    inline_contexts: Optional[list[InlineContext]] = None,
    run_timeout_s: Optional[float] = None,
) -> VerificationResult:
    """Direct async entrypoint for offline evaluation scripts and unit tests."""
    return await run_verification_stream(
        req,
        emit_cb=None,
        gateway=gateway,
        retriever=retriever,
        session_factory=session_factory,
        inline_contexts=inline_contexts,
        run_timeout_s=run_timeout_s,
    )
