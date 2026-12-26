"""Pydantic request and response schemas for REST API (OpenAPI source)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)


class ProjectCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=255)


class ProjectUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=255)


class ProjectItem(BaseModel):
    project_id: str
    name: str
    description: Optional[str] = None
    doc_count: int = 0
    ready_doc_count: int = 0
    created_at: datetime


class DocumentUpdateRequest(BaseModel):
    project_id: Optional[str] = None
    doc_version: Optional[str] = Field(default=None, max_length=64)
    effective_date: Optional[str] = Field(default=None, max_length=32)


class DocumentUploadResponse(BaseModel):
    doc_id: str
    status: str = "INDEXING"


class DocumentItem(BaseModel):
    doc_id: str
    doc_seq: int
    filename: str
    file_type: str
    doc_version: Optional[str] = None
    effective_date: Optional[str] = None
    project_id: Optional[str] = None
    status: str
    index_stage: Optional[str] = None
    index_progress: int = 0
    error_message: Optional[str] = None
    parent_count: int = 0
    evidence_count: int = 0
    char_count: int = 0
    created_at: datetime


class ChunkItem(BaseModel):
    ev_id: str
    parent_id: str
    section_title: Optional[str] = None
    page_no: Optional[int] = None
    chunk_order: int
    rel_start: int
    rel_end: int
    content: str


class ChunkListResponse(BaseModel):
    total: int
    items: list[ChunkItem]


class EvidenceContextResponse(BaseModel):
    doc_id: str
    doc_name: str
    doc_version: Optional[str] = None
    effective_date: Optional[str] = None
    ev_id: str
    parent_id: str
    section_title: Optional[str] = None
    page_no: Optional[int] = None
    parent_content: str
    rel_start: int
    rel_end: int
    excerpt: str


class VerifyStreamRequest(BaseModel):
    user_input: str = Field(min_length=1)
    session_id: Optional[str] = None
    project_id: Optional[str] = None
    selected_doc_ids: Optional[list[str]] = None
    model_preset: str = "balanced"
    single_model_id: Optional[str] = None
    pipeline_mode: Literal["b0_direct", "b1_naive", "b2_hybrid", "b3_decompose", "full"] = "full"
    use_cache: bool = True
    force_mode: Optional[Literal["question_verify", "claim_verify"]] = None

    @model_validator(mode="after")
    def _validate_single_model(self) -> "VerifyStreamRequest":
        if self.model_preset == "single" and not self.single_model_id:
            raise ValueError("single_model_id is required when model_preset='single'")
        return self


class RunSummaryItem(BaseModel):
    run_id: str
    user_input: str
    status: str
    overall_verdict: Optional[str] = None
    summary_counts: dict[str, int] = Field(default_factory=dict)
    created_at: datetime


class CitationSnapshot(BaseModel):
    cite_index: int
    ev_id: str
    doc_id: str
    doc_name: str
    doc_version: Optional[str] = None
    effective_date: Optional[str] = None
    section_title: Optional[str] = None
    page_no: Optional[int] = None
    excerpt: str
    hard_audit_passed: bool = True
    doc_deleted: bool = False


class DocStanceItem(BaseModel):
    doc_id: str
    doc_name: str
    doc_version: Optional[str] = None
    effective_date: Optional[str] = None
    stance: Literal["SUPPORTS", "REFUTES", "NEUTRAL"]
    applicability: Optional[Literal["applicable", "excluded", "unknown"]] = None
    ev_id: str
    cite_index: Optional[int] = None
    section_title: Optional[str] = None
    page_no: Optional[int] = None
    excerpt: str
    doc_deleted: bool = False


class VerdictDetailItem(BaseModel):
    item_id: str
    seq_no: int
    item_text: str
    item_type: str
    verdict: str
    conflict_type: Optional[str] = None
    conflict_point: Optional[str] = None
    doc_stances: list[DocStanceItem] = Field(default_factory=list)
    rationale: str = ""
    execution_error: Optional[str] = None


class TraceDetailItem(BaseModel):
    trace_id: str
    step_index: int
    node_name: str
    sub_item_id: Optional[str] = None
    round_no: int
    started_offset_ms: int
    duration_ms: int
    rerank_top_score: Optional[float] = None
    rewritten_query: Optional[str] = None
    top_candidates: Optional[list[dict[str, Any]]] = None
    payload: Optional[dict[str, Any]] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    retry_count: int = 0


class RunDetailResponse(BaseModel):
    run_id: str
    session_id: Optional[str] = None
    turn_index: int = 1
    project_id: Optional[str] = None
    user_input: str
    routed_intent: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    selected_doc_ids: Optional[list[str]] = None
    pipeline_mode: str
    model_config_json: Optional[dict[str, Any]] = None
    skipped_sentences: list[dict[str, Any]] = Field(default_factory=list)
    final_answer: Optional[str] = None
    suggested_questions: list[str] = Field(default_factory=list)
    citations: list[CitationSnapshot] = Field(default_factory=list)
    overall_verdict: Optional[str] = None
    audit_passed: Optional[bool] = None
    revision_count: int = 0
    summary_counts: dict[str, int] = Field(default_factory=dict)
    total_latency_ms: Optional[int] = None
    total_tokens: int = 0
    estimated_cost_cny: float = 0.0
    billed_cost_cny: float = 0.0
    created_at: datetime
    verdicts: list[VerdictDetailItem] = Field(default_factory=list)
    traces: list[TraceDetailItem] = Field(default_factory=list)


class SessionSummaryItem(BaseModel):
    session_id: str
    title: str
    project_id: Optional[str] = None
    turn_count: int = 0
    latest_verdict: Optional[str] = None
    summary_counts: dict[str, int] = Field(default_factory=dict)
    updated_at: datetime


class SessionDetailResponse(BaseModel):
    session_id: str
    title: str
    project_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    turns: list[RunDetailResponse] = Field(default_factory=list)


class CancelResponse(BaseModel):
    run_id: str
    status: str


class ModelInfoItem(BaseModel):
    id: str
    provider: str
    protocol: str
    input_price_per_1m: float
    output_price_per_1m: float
    supports_json_mode: bool
    reasoning_capable: bool = False
    default_thinking_level: str = "off"
    description: str = ""


class PresetRoleDetail(BaseModel):
    model: str
    thinking_level: Optional[str] = None
    thinking_budget: Optional[int] = None
    max_output_tokens: Optional[int] = None


class ModelsResponse(BaseModel):
    models: list[ModelInfoItem]
    presets: dict[str, dict[str, str]]
    preset_details: dict[str, dict[str, PresetRoleDetail]] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    pg: str
    chroma: str
    bm25: str
    gpu: str
    embed_model: str
    reranker_model: str
