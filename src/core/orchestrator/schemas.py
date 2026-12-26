"""Pydantic schemas and dataclasses for the 6-stage verification orchestrator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

IntentType = Literal["CHITCHAT", "QUESTION_VERIFY", "CLAIM_VERIFY"]
VerdictType = Literal["SUPPORTED", "REFUTED", "CONFLICTING", "INSUFFICIENT"]
OverallVerdictType = Literal[
    "SUPPORTED", "REFUTED", "CONFLICTING", "INSUFFICIENT", "PARTIALLY_SUPPORTED", "CHITCHAT"
]
ConflictType = Literal["temporal_version", "numeric_scope", "factual_opposite"]
StanceType = Literal["SUPPORTS", "REFUTES", "NEUTRAL"]
PipelineMode = Literal["b0_direct", "b1_naive", "b2_hybrid", "b3_decompose", "full"]


class IntentOutput(BaseModel):
    reason: str = ""
    intent: IntentType
    confidence: float = 0.9
    direct_reply: str = ""


class AtomicUnit(BaseModel):
    item_text: str
    item_type: Literal["question", "claim"] = "claim"
    comparison_targets: list[str] = Field(default_factory=list)


class SkippedSentence(BaseModel):
    text: str
    reason: str


class DecomposeOutput(BaseModel):
    units: list[AtomicUnit] = Field(default_factory=list)
    skipped_sentences: list[SkippedSentence] = Field(default_factory=list)


class RewriteOutput(BaseModel):
    rewritten_query: str
    key_entities: list[str] = Field(default_factory=list)


class RawDocStance(BaseModel):
    alias: str
    stance: StanceType
    applicability: Literal["applicable", "excluded", "unknown"] = "unknown"


class VerifierOutput(BaseModel):
    rationale: str = ""
    doc_stances: list[RawDocStance] = Field(default_factory=list)
    verdict: VerdictType
    conflict_type: Optional[ConflictType] = None
    conflict_point: Optional[str] = None


class ReferencedQuote(BaseModel):
    alias: str
    quoted_span: str


class SynthesizerOutput(BaseModel):
    answer_markdown: str
    referenced_quotes: list[ReferencedQuote] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list, max_length=3)


class FaithfulnessAuditOutput(BaseModel):
    issues: list[str] = Field(default_factory=list)
    passed: bool


class AblationDirectOutput(BaseModel):
    rationale: str = ""
    verdict: VerdictType
    answer_markdown: str
    referenced_quotes: list[ReferencedQuote] = Field(default_factory=list)


@dataclass(frozen=True)
class PipelineConfig:
    mode: PipelineMode
    retrieval_mode: Optional[str]
    decompose_and_crag: bool
    per_doc_quota: Optional[int]
    cove_verifier: bool
    double_audit: bool


PIPELINE_CONFIGS: dict[str, PipelineConfig] = {
    "b0_direct": PipelineConfig("b0_direct", None, False, None, False, False),
    "b1_naive": PipelineConfig("b1_naive", "b1_naive", False, None, False, False),
    "b2_hybrid": PipelineConfig("b2_hybrid", "hybrid", False, None, False, False),
    "b3_decompose": PipelineConfig("b3_decompose", "hybrid", True, None, False, False),
    "full": PipelineConfig("full", "hybrid", True, 3, True, True),
}


@dataclass
class VerificationRequest:
    user_input: str
    selected_doc_ids: Optional[list[str]] = None
    model_preset: str = "balanced"
    single_model_id: Optional[str] = None
    pipeline_mode: PipelineMode = "full"
    use_cache: bool = True
    force_mode: Optional[Literal["question_verify", "claim_verify"]] = None
    run_id: Optional[str] = None
    session_id: Optional[str] = None
    conversation_history: Optional[str] = None
    has_ready_docs: Optional[bool] = None
    # Offline ablation only. Keep the HTTP surface and other pipeline modes unchanged.
    evidence_policy: Literal["original", "reselect", "targeted"] = "targeted"


@dataclass
class InlineContext:
    """Bypass-retrieval evidence snippet used by FaithEval offline benchmark."""

    ev_id: str
    doc_id: str
    doc_name: str
    content: str
    doc_version: Optional[str] = None
    effective_date: Optional[str] = None
    section_title: Optional[str] = None
    page_no: Optional[int] = None


@dataclass
class VerificationResult:
    run_id: str
    status: str
    routed_intent: str
    overall_verdict: str
    final_answer: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    verdicts: list[dict[str, Any]] = field(default_factory=list)
    skipped_sentences: list[dict[str, Any]] = field(default_factory=list)
    traces: list[dict[str, Any]] = field(default_factory=list)
    audit_passed: bool = True
    hard_audit_passed: bool = True
    revision_count: int = 0
    total_latency_ms: int = 0
    total_tokens: int = 0
    estimated_cost_cny: float = 0.0
    billed_cost_cny: float = 0.0
    step_count: int = 0
    llm_call_count: int = 0
    summary_counts: dict[str, int] = field(default_factory=dict)
    suggested_questions: list[str] = field(default_factory=list)
