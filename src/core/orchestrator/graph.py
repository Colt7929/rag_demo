"""LangGraph 6-stage concurrent verification state machine."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional, TypedDict

from langgraph.graph import END, StateGraph

from src.config import get_settings
from src.core.gateway.model_gateway import ModelGateway
from src.core.gateway.types import LLMTimeoutError
from src.core.orchestrator.decision import citation_issues, decision_error
from src.core.orchestrator.evidence import comparison_targets, select_evidence, targeted_query
from src.core.orchestrator.helpers import (
    CHITCHAT_SUGGESTIONS,
    EMPTY_SCOPE_SUGGESTIONS,
    aggregate_overall_verdict,
    canonicalize_citations,
    entity_coverage_ratio,
    format_verdicts_for_prompt,
    hard_audit_quotes,
    normalize_alias,
    rule_route_intent,
    sanitize_answer_markdown,
    sanitize_suggested_questions,
)
from src.core.orchestrator.schemas import (
    AblationDirectOutput,
    DecomposeOutput,
    FaithfulnessAuditOutput,
    InlineContext,
    IntentOutput,
    PIPELINE_CONFIGS,
    RewriteOutput,
    SynthesizerOutput,
    VerificationRequest,
    VerifierOutput,
)
from src.core.prompts.loader import render_prompt
from src.core.retrieval.retriever import RetrievedCandidate

EmitCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


class GraphState(TypedDict, total=False):
    run_id: str
    routed_intent: str
    router_method: str
    direct_reply: str
    units: list[dict[str, Any]]
    skipped_sentences: list[dict[str, Any]]
    verdicts: list[dict[str, Any]]
    final_answer: str
    citations: list[dict[str, Any]]
    overall_verdict: str
    audit_passed: bool
    hard_audit_passed: bool
    revision_count: int
    suggested_questions: list[str]


class RunTimeoutError(Exception):
    """Raised when the overall run budget is exhausted with no deliverable draft."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class RunBudget:
    """Monotonic per-run time budget shared by online SSE and offline evaluation."""

    def __init__(self, total_s: float) -> None:
        self.total_s = max(1.0, float(total_s))
        self._deadline = time.monotonic() + self.total_s

    def remaining_s(self) -> float:
        return max(0.0, self._deadline - time.monotonic())

    def can_afford(self, min_s: float) -> bool:
        return self.remaining_s() >= min_s


class RunContext:
    """Mutable per-run context keeping heavy objects out of LangGraph state."""

    def __init__(
        self,
        *,
        run_id: str,
        req: VerificationRequest,
        gateway: ModelGateway,
        retriever: Any,
        emit_cb: Optional[EmitCallback] = None,
        inline_contexts: Optional[list[InlineContext]] = None,
        high_conf: Optional[float] = None,
        low_conf: Optional[float] = None,
        entity_cov_min: Optional[float] = None,
        run_timeout_s: Optional[float] = None,
    ) -> None:
        settings = get_settings()
        self.run_id = run_id
        self.req = req
        self.cfg = PIPELINE_CONFIGS[req.pipeline_mode]
        self.gateway = gateway
        self.retriever = retriever
        self.emit_cb = emit_cb
        self.inline_contexts = inline_contexts
        self.single_model_id = req.single_model_id if req.model_preset == "single" else None
        self.budget = RunBudget(
            run_timeout_s if run_timeout_s is not None else self._default_budget_s(settings)
        )
        self.high_conf = settings.crag_high_conf if high_conf is None else high_conf
        self.low_conf = settings.crag_low_conf if low_conf is None else low_conf
        self.entity_cov_min = (
            settings.crag_entity_coverage_min if entity_cov_min is None else entity_cov_min
        )
        self.t0 = time.perf_counter()
        self.traces: list[dict[str, Any]] = []
        self.alias_map: dict[str, dict[str, Any]] = {}
        self.ev_to_alias: dict[str, str] = {}
        self.total_tokens = 0
        self.estimated_cost_cny = 0.0
        self.billed_cost_cny = 0.0
        self.llm_call_count = 0
        self.routed_intent: Optional[str] = None
        self.skipped_sentences: list[dict[str, Any]] = []
        self.empty_scope_units: set[str] = set()
        self._step_seq = 0

    def _default_budget_s(self, settings: Any) -> float:
        if self.req.model_preset == "reasoning_balanced":
            return float(settings.reasoning_run_timeout_s)
        if self.single_model_id:
            cat = getattr(self.gateway, "catalog", None)
            spec = cat.models.get(self.single_model_id) if cat else None
            if spec is not None and spec.reasoning_capable:
                return float(settings.reasoning_run_timeout_s)
        return float(settings.run_timeout_s)

    async def complete_json(self, role: str, prompt: Any, schema: type[Any]) -> Any:
        rem = self.budget.remaining_s()
        if rem <= 1.0:
            raise RunTimeoutError(f"核查任务超出总预算 ({self.budget.total_s:.0f}s)")
        return await self.gateway.complete_json(
            role,
            prompt,
            schema,
            model_preset=self.req.model_preset,
            single_model_id=self.single_model_id,
            use_cache=self.req.use_cache,
            budget_remaining_s=rem,
        )


    def now_ms(self) -> int:
        return int((time.perf_counter() - self.t0) * 1000)

    async def emit(self, event: str, payload: dict[str, Any]) -> None:
        if self.emit_cb is not None:
            await self.emit_cb(event, payload)

    def record_llm(self, result: Any) -> None:
        self.total_tokens += result.prompt_tokens + result.completion_tokens
        self.estimated_cost_cny += result.estimated_cost_cny
        self.billed_cost_cny += float(getattr(result, "billed_cost_cny", result.estimated_cost_cny))
        self.llm_call_count += 1

    def add_trace(
        self,
        node_name: str,
        *,
        started_offset_ms: int,
        sub_item_id: Optional[str] = None,
        round_no: int = 1,
        rerank_top_score: Optional[float] = None,
        rewritten_query: Optional[str] = None,
        top_candidates: Optional[list[dict[str, Any]]] = None,
        payload: Optional[dict[str, Any]] = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        reasoning_tokens: int = 0,
        retry_count: int = 0,
    ) -> None:
        self._step_seq += 1
        self.traces.append(
            {
                "step_index": self._step_seq,
                "node_name": node_name,
                "sub_item_id": sub_item_id,
                "round_no": round_no,
                "started_offset_ms": started_offset_ms,
                "duration_ms": max(0, self.now_ms() - started_offset_ms),
                "rerank_top_score": rerank_top_score,
                "rewritten_query": rewritten_query,
                "top_candidates_json": top_candidates,
                "payload_json": payload,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "reasoning_tokens": reasoning_tokens,
                "retry_count": retry_count,
            }
        )

    def register_evidence(self, item: dict[str, Any]) -> str:
        ev_id = item["ev_id"]
        if ev_id in self.ev_to_alias:
            return self.ev_to_alias[ev_id]
        alias = f"E{len(self.alias_map) + 1}"
        self.ev_to_alias[ev_id] = alias
        self.alias_map[alias] = item
        return alias


def _cand_to_dict(c: RetrievedCandidate) -> dict[str, Any]:
    return {
        "ev_id": c.ev_id,
        "doc_id": c.doc_id,
        "doc_name": c.doc_name,
        "doc_version": c.doc_version,
        "effective_date": c.effective_date,
        "section_title": c.section_title,
        "page_no": c.page_no,
        "content": c.content,
    }


def _inline_to_dict(ic: InlineContext) -> dict[str, Any]:
    return {
        "ev_id": ic.ev_id,
        "doc_id": ic.doc_id,
        "doc_name": ic.doc_name,
        "doc_version": ic.doc_version,
        "effective_date": ic.effective_date,
        "section_title": ic.section_title,
        "page_no": ic.page_no,
        "content": ic.content,
    }


def build_verification_graph(ctx: RunContext):
    """Build and compile the LangGraph StateGraph for a single run."""

    def _suggestions_enabled() -> bool:
        return ctx.req.pipeline_mode == "full" and ctx.req.session_id is not None

    known_empty = (
        ctx.inline_contexts is None and ctx.cfg.retrieval_mode is not None
        and (ctx.req.selected_doc_ids == [] or ctx.req.has_ready_docs is False)
    )

    async def node_intent_router(state: GraphState) -> GraphState:
        started = ctx.now_ms()
        if ctx.req.force_mode:
            intent = ctx.req.force_mode.upper()
            method, reply, p_tok, c_tok, r_tok, retries = "rule", "", 0, 0, 0, 0
        else:
            rule_hit = rule_route_intent(ctx.req.user_input)
            if rule_hit == "CHITCHAT":
                intent, method = "CHITCHAT", "rule"
                reply = "你好！我可以帮你多文档核查事实陈述或解答需溯源的问题。请直接输入要核查的内容。"
                p_tok, c_tok, r_tok, retries = 0, 0, 0, 0
            elif known_empty:
                intent = "QUESTION_VERIFY" if ctx.req.user_input.endswith(("?", "？")) else "CLAIM_VERIFY"
                method, reply, p_tok, c_tok, r_tok, retries = "rule", "", 0, 0, 0, 0
            else:
                ir_vars: dict[str, Any] = {"user_input": ctx.req.user_input}
                if ctx.req.conversation_history:
                    ir_vars["conversation_history"] = ctx.req.conversation_history
                prompt = render_prompt("intent_router", ir_vars)
                res = await ctx.complete_json("intent_router", prompt, IntentOutput)
                ctx.record_llm(res)
                intent, method = res.data.intent, "llm"
                reply = res.data.direct_reply if intent == "CHITCHAT" else ""
                p_tok, c_tok = res.prompt_tokens, res.completion_tokens
                r_tok = getattr(res, "reasoning_tokens", 0)
                retries = getattr(res, "retry_count", 0)
        ctx.routed_intent = intent
        ctx.add_trace(
            "intent_router", started_offset_ms=started,
            payload={"routed_intent": intent, "router_method": method},
            prompt_tokens=p_tok, completion_tokens=c_tok,
            reasoning_tokens=r_tok, retry_count=retries,
        )
        await ctx.emit(
            "intent_routed",
            {"routed_intent": intent, "router_method": method, "direct_reply": reply},
        )
        return {"routed_intent": intent, "router_method": method, "direct_reply": reply}


    async def node_chitchat_finish(state: GraphState) -> GraphState:
        suggestions = (
            list(CHITCHAT_SUGGESTIONS[:3])
            if _suggestions_enabled() and bool(ctx.req.has_ready_docs)
            else []
        )
        return {
            "final_answer": state.get("direct_reply", ""),
            "citations": [],
            "verdicts": [],
            "skipped_sentences": [],
            "overall_verdict": "CHITCHAT",
            "audit_passed": True,
            "hard_audit_passed": True,
            "revision_count": 0,
            "suggested_questions": suggestions,
        }

    async def node_decomposer(state: GraphState) -> GraphState:
        started = ctx.now_ms()
        intent = state["routed_intent"]
        item_type = "question" if intent == "QUESTION_VERIFY" else "claim"
        if known_empty or not ctx.cfg.decompose_and_crag or ctx.inline_contexts is not None:
            units = [{
                "item_id": f"{ctx.run_id}_I01",
                "seq_no": 1,
                "item_text": ctx.req.user_input,
                "item_type": item_type,
            }]
            skipped: list[dict[str, Any]] = []
            p_tok = c_tok = r_tok = retries = 0
        else:
            mode = "question_verify" if intent == "QUESTION_VERIFY" else "claim_verify"
            dec_vars: dict[str, Any] = {"mode": mode, "user_input": ctx.req.user_input}
            if ctx.req.conversation_history:
                dec_vars["conversation_history"] = ctx.req.conversation_history
            prompt = render_prompt("decomposer", dec_vars)
            res = await ctx.complete_json("decomposer", prompt, DecomposeOutput)
            ctx.record_llm(res)
            p_tok, c_tok = res.prompt_tokens, res.completion_tokens
            r_tok = getattr(res, "reasoning_tokens", 0)
            retries = getattr(res, "retry_count", 0)
            raw_units = res.data.units[:5] or []
            if not raw_units:
                units = [{
                    "item_id": f"{ctx.run_id}_I01", "seq_no": 1,
                    "item_text": ctx.req.user_input, "item_type": item_type,
                }]
            else:
                units = [
                    {
                        "item_id": f"{ctx.run_id}_I{idx:02d}",
                        "seq_no": idx,
                        "item_text": u.item_text,
                        "item_type": u.item_type,
                        "comparison_targets": comparison_targets(u.item_text, u.comparison_targets),
                    }
                    for idx, u in enumerate(raw_units, start=1)
                ]
            skipped = [s.model_dump() for s in res.data.skipped_sentences]
        ctx.skipped_sentences = skipped
        ctx.add_trace(
            "decomposer", started_offset_ms=started,
            payload={"unit_count": len(units), "skipped_count": len(skipped)},
            prompt_tokens=p_tok, completion_tokens=c_tok,
            reasoning_tokens=r_tok, retry_count=retries,
        )
        await ctx.emit("decomposed", {"units": units, "skipped_sentences": skipped})
        return {"units": units, "skipped_sentences": skipped}


    async def _retrieve_with_crag(unit: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        """Run round-1 retrieval + optional CRAG 3-zone rewrite & round-2 merge."""
        item_id = unit["item_id"]
        query = unit["item_text"]
        if ctx.cfg.retrieval_mode is None:
            return [], False
        if ctx.inline_contexts is not None:
            return [_inline_to_dict(ic) for ic in ctx.inline_contexts], False
        if known_empty:
            ctx.empty_scope_units.add(item_id)
            return [], True

        started = ctx.now_ms()
        await ctx.emit(
            "unit_status",
            {"item_id": item_id, "stage": "retrieving_r1", "original_query": query,
             "rewritten_query": None, "rerank_top_score": None},
        )
        r1 = await ctx.retriever.retrieve(
            query,
            selected_doc_ids=ctx.req.selected_doc_ids,
            top_k=5,
            mode=ctx.cfg.retrieval_mode,
            per_doc_quota=ctx.cfg.per_doc_quota,
        )
        policy = ctx.req.evidence_policy if ctx.cfg.mode == "full" else "original"
        targets = unit.get("comparison_targets", [])
        info = {}
        if policy != "original":
            r1, info = select_evidence(r1, targets, quota=ctx.cfg.per_doc_quota)
        missing = info.get("missing_targets", [])
        empty = r1.available_doc_count == 0 and not r1.candidates
        trigger = None
        gap_note = ""
        if empty or not ctx.cfg.decompose_and_crag:
            pass
        elif policy == "targeted" and missing:
            trigger = "missing_target"
        elif r1.top_score < ctx.low_conf:
            trigger = "low_score"
            gap_note = f"首轮最高重排分 {r1.top_score:.2f} 低于低阈值 {ctx.low_conf:.2f}"
        elif r1.top_score < ctx.high_conf:
            cov = entity_coverage_ratio(query, [c.content for c in r1.candidates[:3]])
            if cov < ctx.entity_cov_min:
                trigger = "low_entity_coverage"
                gap_note = f"灰区得分 {r1.top_score:.2f} 且前3证据核心实体覆盖率仅 {cov:.2f}"
        skip = bool(trigger and not ctx.budget.can_afford(35.0))
        ctx.add_trace(
            "retriever_r1", started_offset_ms=started, sub_item_id=item_id, round_no=1,
            rerank_top_score=round(r1.top_score, 4),
            top_candidates=[c.to_trace_dict() for c in r1.trace_candidates[:8]],
            payload={**info, "policy": policy, "available_doc_count": r1.available_doc_count,
                     "trigger": trigger, "budget_skipped": skip,
                     "selected_ev_ids": [c.ev_id for c in r1.candidates]},
        )
        if empty:
            ctx.empty_scope_units.add(item_id)
            return [], True
        if not trigger or skip:
            return [_cand_to_dict(c) for c in r1.candidates], False

        rw_started = ctx.now_ms()
        rw_res = None
        if trigger == "missing_target":
            rewritten = targeted_query(query, targets, missing)
        else:
            rw_prompt = render_prompt("query_rewriter", {"item_text": query, "gap_note": gap_note})
            rw_res = await ctx.complete_json("query_rewriter", rw_prompt, RewriteOutput)
            ctx.record_llm(rw_res)
            rewritten = rw_res.data.rewritten_query
        await ctx.emit(
            "unit_status",
            {"item_id": item_id, "stage": "rewriting_r2", "original_query": query,
             "rewritten_query": rewritten, "rerank_top_score": round(r1.top_score, 4)},
        )
        r2 = await ctx.retriever.retrieve(
            rewritten,
            selected_doc_ids=ctx.req.selected_doc_ids,
            top_k=5,
            mode=ctx.cfg.retrieval_mode,
            per_doc_quota=ctx.cfg.per_doc_quota,
        )
        if policy != "original":
            r2, _ = select_evidence(r2, targets, quota=ctx.cfg.per_doc_quota)
        merged = await ctx.retriever.rerank_merged(
            query,
            list(r1.candidates) + list(r2.candidates),
            top_k=5,
            per_doc_quota=ctx.cfg.per_doc_quota,
        )
        merge_info = {}
        if policy != "original":
            merged.available_doc_count = r1.available_doc_count
            merged, merge_info = select_evidence(merged, targets, quota=ctx.cfg.per_doc_quota)
        ctx.add_trace(
            "retriever_r2", started_offset_ms=rw_started, sub_item_id=item_id, round_no=2,
            rerank_top_score=round(merged.top_score, 4), rewritten_query=rewritten,
            top_candidates=[c.to_trace_dict() for c in merged.trace_candidates[:8]],
            payload={**merge_info, "trigger": trigger, "r2_ev_ids": [c.ev_id for c in r2.candidates],
                     "selected_ev_ids": [c.ev_id for c in merged.candidates]},
            prompt_tokens=getattr(rw_res, "prompt_tokens", 0),
            completion_tokens=getattr(rw_res, "completion_tokens", 0),
            reasoning_tokens=getattr(rw_res, "reasoning_tokens", 0),
            retry_count=getattr(rw_res, "retry_count", 0),
        )
        short_circuit = merged.top_score < ctx.low_conf
        return [_cand_to_dict(c) for c in merged.candidates], short_circuit


    def _build_doc_stances(
        raw_stances: list[Any], local_alias_map: dict[str, dict[str, Any]]
    ) -> list[dict[str, Any]]:
        stances: list[dict[str, Any]] = []
        for rs in raw_stances:
            alias = normalize_alias(rs.alias)
            meta = local_alias_map.get(alias)
            if meta is None:
                continue
            stances.append(
                {
                    "doc_id": meta["doc_id"],
                    "doc_name": meta["doc_name"],
                    "doc_version": meta.get("doc_version"),
                    "effective_date": meta.get("effective_date"),
                    "stance": rs.stance,
                    "applicability": rs.applicability,
                    "ev_id": meta["ev_id"],
                    "cite_index": None,
                    "section_title": meta.get("section_title"),
                    "page_no": meta.get("page_no"),
                    "excerpt": meta["content"],
                    "doc_deleted": False,
                }
            )
        return stances

    async def _verify_single_unit(unit: dict[str, Any]) -> tuple[dict[str, Any], Optional[AblationDirectOutput]]:
        item_id = unit["item_id"]
        unit_t0 = ctx.now_ms()
        ev_dicts, short_circuit = await _retrieve_with_crag(unit)
        if short_circuit:
            is_empty = item_id in ctx.empty_scope_units
            rationale = (
                "当前选定范围内没有已就绪的文档，无法执行证据核查。"
                if is_empty
                else "经两轮检索与改写补检，证据重排得分仍低于最低置信阈值，短路判为证据不足。"
            )
            verdict = {
                "item_id": item_id, "seq_no": unit["seq_no"],
                "item_text": unit["item_text"], "item_type": unit["item_type"],
                "verdict": "INSUFFICIENT", "conflict_type": None,
                "conflict_point": None, "doc_stances": [],
                "rationale": rationale,
            }
            dur = max(0, ctx.now_ms() - unit_t0)
            await ctx.emit("unit_verified", {**verdict, "duration_ms": dur})
            return verdict, None

        local_alias_map = {ctx.register_evidence(ed): ed for ed in ev_dicts}
        v_started = ctx.now_ms()
        await ctx.emit(
            "unit_status",
            {"item_id": item_id, "stage": "verifying", "original_query": unit["item_text"],
             "rewritten_query": None, "rerank_top_score": None},
        )
        if not ctx.cfg.cove_verifier:
            ev_items = [
                {"alias": a, "doc_name": m["doc_name"], "content": m["content"]}
                for a, m in local_alias_map.items()
            ]
            ab_prompt = render_prompt(
                "ablation_direct",
                {"mode": ctx.cfg.mode, "user_input": unit["item_text"], "evidence_items": ev_items},
            )
            ab_res = await ctx.complete_json("ablation_direct", ab_prompt, AblationDirectOutput)
            ctx.record_llm(ab_res)
            ctx.add_trace(
                "ablation_direct", started_offset_ms=v_started, sub_item_id=item_id,
                payload={"verdict": ab_res.data.verdict},
                prompt_tokens=ab_res.prompt_tokens, completion_tokens=ab_res.completion_tokens,
                reasoning_tokens=getattr(ab_res, "reasoning_tokens", 0),
                retry_count=getattr(ab_res, "retry_count", 0),
            )
            verdict = {
                "item_id": item_id, "seq_no": unit["seq_no"],
                "item_text": unit["item_text"], "item_type": unit["item_type"],
                "verdict": ab_res.data.verdict, "conflict_type": None,
                "conflict_point": None, "doc_stances": [],
                "rationale": ab_res.data.rationale,
            }
            dur = max(0, ctx.now_ms() - unit_t0)
            await ctx.emit("unit_verified", {**verdict, "duration_ms": dur})
            return verdict, ab_res.data

        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for alias, meta in local_alias_map.items():
            grouped[meta["doc_id"]].append({"alias": alias, **meta})
        evidence_groups = [
            {
                "doc_name": items[0]["doc_name"],
                "doc_version": items[0].get("doc_version"),
                "effective_date": items[0].get("effective_date"),
                "items": [{"alias": x["alias"], "content": x["content"],
                           "section_title": x.get("section_title")} for x in items],
            }
            for items in grouped.values()
        ]
        v_prompt = render_prompt(
            "verifier",
            {
                "item_type": unit["item_type"],
                "item_text": unit["item_text"],
                "evidence_groups": evidence_groups,
            },
        )
        v_res = await ctx.complete_json("verifier", v_prompt, VerifierOutput)
        ctx.record_llm(v_res)
        error = decision_error(v_res.data, unit["item_type"], local_alias_map)
        decision = v_res.data if not error else VerifierOutput(
            verdict="INSUFFICIENT", rationale="核查未完成，模型返回的证据与裁决不一致。",
        )
        ctx.add_trace(
            "verifier", started_offset_ms=v_started, sub_item_id=item_id,
            payload={"verdict": decision.verdict, "proposed": v_res.data.verdict,
                     "conflict_type": decision.conflict_type, "execution_error": error,
                     "stances": [
                         {"ev_id": local_alias_map.get(normalize_alias(s.alias), {}).get("ev_id"),
                          "applicability": s.applicability, "stance": s.stance}
                         for s in v_res.data.doc_stances
                     ]},
            prompt_tokens=v_res.prompt_tokens, completion_tokens=v_res.completion_tokens,
            reasoning_tokens=getattr(v_res, "reasoning_tokens", 0),
            retry_count=getattr(v_res, "retry_count", 0),
        )
        verdict = {
            "item_id": item_id, "seq_no": unit["seq_no"],
            "item_text": unit["item_text"], "item_type": unit["item_type"],
            "verdict": decision.verdict, "conflict_type": decision.conflict_type,
            "conflict_point": decision.conflict_point,
            "doc_stances": _build_doc_stances(decision.doc_stances, local_alias_map),
            "rationale": decision.rationale, "execution_error": error,
        }
        dur = max(0, ctx.now_ms() - unit_t0)
        await ctx.emit("unit_verified", {**verdict, "duration_ms": dur})
        return verdict, None


    ablation_outputs: list[AblationDirectOutput] = []

    async def node_retrieve_and_verify(state: GraphState) -> GraphState:
        units = state.get("units", [])
        timeouts: list[Exception] = []

        async def _safe_unit(u: dict[str, Any]):
            start = ctx.now_ms()
            try:
                return await _verify_single_unit(u)
            except (LLMTimeoutError, RunTimeoutError) as exc:
                timeouts.append(exc)
                ctx.add_trace(
                    "unit_error", started_offset_ms=start, sub_item_id=u["item_id"],
                    payload={"execution_error": type(exc).__name__},
                )
                if len(units) == 1:
                    raise
                verdict = {
                    "item_id": u["item_id"], "seq_no": u["seq_no"],
                    "item_text": u["item_text"], "item_type": u["item_type"],
                    "verdict": "INSUFFICIENT", "conflict_type": None,
                    "conflict_point": None, "doc_stances": [],
                    "execution_error": type(exc).__name__,
                    "rationale": "该子项核查超时，未完成核查。",
                }
                await ctx.emit("unit_verified", {**verdict, "duration_ms": ctx.now_ms() - start})
                return verdict, None

        results = await asyncio.gather(*(_safe_unit(u) for u in units))
        if timeouts and len(timeouts) == len(units):
            raise timeouts[0]
        verdicts: list[dict[str, Any]] = []
        for v, ab in results:
            verdicts.append(v)
            if ab is not None:
                ablation_outputs.append(ab)
        verdicts.sort(key=lambda x: x["seq_no"])
        return {"verdicts": verdicts}

    async def node_synthesizer_audit(state: GraphState) -> GraphState:
        verdicts = state.get("verdicts", [])
        overall = aggregate_overall_verdict([v["verdict"] for v in verdicts])
        all_empty_scope = bool(verdicts) and all(
            v.get("item_id") in ctx.empty_scope_units for v in verdicts
        )
        if all_empty_scope:
            suggestions = (
                list(EMPTY_SCOPE_SUGGESTIONS[:3])
                if _suggestions_enabled() and bool(ctx.req.has_ready_docs)
                else []
            )
            return {
                "final_answer": (
                    "当前选定范围内没有已就绪的文档，无法执行证据核查。"
                    "请先上传并等待文档完成索引，或切换到包含就绪文档的范围后重试。"
                ),
                "citations": [], "verdicts": verdicts,
                "overall_verdict": "INSUFFICIENT", "audit_passed": True,
                "hard_audit_passed": True, "revision_count": 0,
                "suggested_questions": suggestions,
            }

        incomplete = [v for v in verdicts if v.get("execution_error")]
        if incomplete and len(incomplete) == len(verdicts):
            return {
                "final_answer": incomplete[0]["rationale"] + "请重试。",
                "citations": [], "verdicts": verdicts, "overall_verdict": "INSUFFICIENT",
                "audit_passed": False, "hard_audit_passed": False, "revision_count": 0,
                "suggested_questions": [],
            }
        if ctx.cfg.double_audit and not ctx.alias_map and overall == "INSUFFICIENT":
            # No evidence survived retrieval. There is no factual answer to generate.
            return {
                "final_answer": "未检索到足以核查的证据，请补充材料或检查文档范围。",
                "citations": [], "verdicts": verdicts, "overall_verdict": overall,
                "audit_passed": not incomplete, "hard_audit_passed": True, "revision_count": 0,
                "suggested_questions": [],
            }
        if not ctx.cfg.double_audit:
            if ablation_outputs:
                raw_md = "\n\n".join(a.answer_markdown for a in ablation_outputs)
                raw_quotes = [q for a in ablation_outputs for q in a.referenced_quotes]
                hard_ok, _issues, alias_ok = hard_audit_quotes(raw_md, raw_quotes, ctx.alias_map)
                final_md, citations, ev_to_cite = canonicalize_citations(
                    sanitize_answer_markdown(raw_md), ctx.alias_map, alias_ok
                )
            else:
                final_md, citations, ev_to_cite, hard_ok = (
                    "证据不足，无法得出确定结论。", [], {}, True
                )
            for v in verdicts:
                for st in v.get("doc_stances", []):
                    st["cite_index"] = ev_to_cite.get(st["ev_id"])
            return {
                "final_answer": final_md, "citations": citations, "verdicts": verdicts,
                "overall_verdict": overall, "audit_passed": hard_ok and not incomplete,
                "hard_audit_passed": hard_ok, "revision_count": 0,
                "suggested_questions": [],
            }

        # Do not expose rejected or timed-out units' evidence to the final answer.
        usable = {s["ev_id"] for v in verdicts for s in v["doc_stances"]
                  if s["applicability"] != "excluded"}
        sources = {a: m for a, m in ctx.alias_map.items() if m["ev_id"] in usable}
        evidence_items = [{"alias": a, **m} for a, m in sources.items()]
        prompt_verdicts = format_verdicts_for_prompt(verdicts)
        for v, prompt_v in zip(verdicts, prompt_verdicts):
            prompt_v["aliases"] = [
                ctx.ev_to_alias[s["ev_id"]] for s in v["doc_stances"]
                if s["applicability"] != "excluded"
            ]
        revision_count = 0
        revision_feedback: Optional[str] = None
        hard_ok = False
        audit_ok = False
        alias_ok: dict[str, bool] = {}
        syn_out: Optional[SynthesizerOutput] = None
        cleaned_md = ""

        best_draft: Optional[tuple[SynthesizerOutput, str, bool, dict[str, bool]]] = None

        for attempt in range(2):
            stage = "revising" if attempt == 1 else "synthesizing"
            await ctx.emit(
                "audit_status",
                {"stage": stage, "revision_no": attempt, "note": revision_feedback or ""},
            )
            s_t0 = ctx.now_ms()
            s_prompt = render_prompt(
                "synthesizer",
                {
                    "user_input": ctx.req.user_input,
                    "revision_feedback": revision_feedback,
                    "suggestions_enabled": _suggestions_enabled(),
                    "verdicts": prompt_verdicts,
                    "evidence_items": evidence_items,
                },
            )
            try:
                s_res = await ctx.complete_json("synthesizer", s_prompt, SynthesizerOutput)
            except (LLMTimeoutError, RunTimeoutError) as exc:
                if attempt == 1 and best_draft is not None:
                    syn_out, cleaned_md, hard_ok, alias_ok = best_draft
                    audit_ok = False
                    ctx.add_trace(
                        "synthesizer_revise", started_offset_ms=s_t0,
                        payload={"revision_no": 1, "degraded_from_revise": True, "reason": str(exc)},
                    )
                    break
                raise
            ctx.record_llm(s_res)
            syn_out = s_res.data
            cleaned_md = sanitize_answer_markdown(syn_out.answer_markdown)
            ctx.add_trace(
                "synthesizer" if attempt == 0 else "synthesizer_revise",
                started_offset_ms=s_t0,
                payload={"revision_no": attempt},
                prompt_tokens=s_res.prompt_tokens, completion_tokens=s_res.completion_tokens,
                reasoning_tokens=getattr(s_res, "reasoning_tokens", 0),
                retry_count=getattr(s_res, "retry_count", 0),
            )

            await ctx.emit(
                "audit_status",
                {"stage": "hard_auditing", "revision_no": attempt, "note": ""},
            )
            _, hard_issues, alias_ok = hard_audit_quotes(
                cleaned_md, syn_out.referenced_quotes, sources
            )
            cited = {sources[a]["ev_id"] for a, valid in alias_ok.items() if valid}
            hard_issues.extend(citation_issues(verdicts, cited))
            hard_ok = not hard_issues

            await ctx.emit(
                "audit_status",
                {"stage": "faithfulness_checking", "revision_no": attempt, "note": ""},
            )
            f_t0 = ctx.now_ms()
            f_prompt = render_prompt(
                "faithfulness_auditor",
                {
                    "verdicts": prompt_verdicts,
                    "evidence_items": evidence_items,
                    "answer_markdown": cleaned_md,
                },
            )
            try:
                f_res = await ctx.complete_json(
                    "faithfulness_auditor", f_prompt, FaithfulnessAuditOutput
                )
            except (LLMTimeoutError, RunTimeoutError) as exc:
                if best_draft is None:
                    raise
                syn_out, cleaned_md, hard_ok, alias_ok = best_draft
                audit_ok = False
                ctx.add_trace(
                    "faithfulness_auditor", started_offset_ms=f_t0,
                    payload={"revision_no": attempt, "execution_error": type(exc).__name__},
                )
                break
            ctx.record_llm(f_res)
            ctx.add_trace(
                "faithfulness_auditor", started_offset_ms=f_t0,
                payload={"passed": f_res.data.passed, "hard_ok": hard_ok, "revision_no": attempt,
                         "hard_issues": hard_issues},
                prompt_tokens=f_res.prompt_tokens, completion_tokens=f_res.completion_tokens,
                reasoning_tokens=getattr(f_res, "reasoning_tokens", 0),
                retry_count=getattr(f_res, "retry_count", 0),
            )
            all_issues = hard_issues + list(f_res.data.issues)
            audit_ok = hard_ok and f_res.data.passed
            best_draft = (syn_out, cleaned_md, hard_ok, dict(alias_ok))
            if audit_ok or attempt == 1:
                break
            if not ctx.budget.can_afford(45.0):
                ctx.add_trace(
                    "synthesizer_revise", started_offset_ms=ctx.now_ms(),
                    payload={"revision_no": 1, "skipped_low_budget": True, "remaining_s": round(ctx.budget.remaining_s(), 1)},
                )
                break
            revision_count = 1
            revision_feedback = "；".join(all_issues) or "请严格忠实原文并修复引用。"

        final_md, citations, ev_to_cite = canonicalize_citations(cleaned_md, sources, alias_ok)
        suggestions = (
            sanitize_suggested_questions(syn_out.suggested_questions, max_items=3)
            if (_suggestions_enabled() and syn_out is not None)
            else []
        )
        for v in verdicts:
            for st in v.get("doc_stances", []):
                st["cite_index"] = ev_to_cite.get(st["ev_id"])
        return {
            "final_answer": final_md, "citations": citations, "verdicts": verdicts,
            "overall_verdict": overall, "audit_passed": audit_ok and not incomplete,
            "hard_audit_passed": hard_ok, "revision_count": revision_count,
            "suggested_questions": suggestions,
        }

    def _route_after_intent(state: GraphState) -> str:
        return "chitchat_finish" if state.get("routed_intent") == "CHITCHAT" else "decomposer"

    graph = StateGraph(GraphState)
    graph.add_node("intent_router", node_intent_router)
    graph.add_node("chitchat_finish", node_chitchat_finish)
    graph.add_node("decomposer", node_decomposer)
    graph.add_node("retrieve_and_verify", node_retrieve_and_verify)
    graph.add_node("synthesizer_audit", node_synthesizer_audit)
    graph.set_entry_point("intent_router")
    graph.add_conditional_edges(
        "intent_router", _route_after_intent,
        {"chitchat_finish": "chitchat_finish", "decomposer": "decomposer"},
    )
    graph.add_edge("chitchat_finish", END)
    graph.add_edge("decomposer", "retrieve_and_verify")
    graph.add_edge("retrieve_and_verify", "synthesizer_audit")
    graph.add_edge("synthesizer_audit", END)
    return graph.compile()
