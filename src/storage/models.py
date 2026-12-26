"""SQLAlchemy 2.0 ORM models for the 9 PostgreSQL core tables."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Integer,
    String,
    Text,
    Uuid,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


JSONType = JSON().with_variant(JSONB, "postgresql")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ORM entities."""


class Project(Base):
    """Workspace project container for grouping documents and sessions."""

    __tablename__ = "projects"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    documents: Mapped[list["Document"]] = relationship(back_populates="project")
    sessions: Mapped[list["ConversationSession"]] = relationship(back_populates="project")


class ConversationSession(Base):
    """Multi-turn verification conversation grouping sequential runs."""

    __tablename__ = "conversation_sessions"

    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("projects.project_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    project: Mapped[Optional["Project"]] = relationship(back_populates="sessions")
    runs: Mapped[list["VerificationRun"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )


class Document(Base):
    """Source document metadata and ingestion status."""

    __tablename__ = "documents"

    doc_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    doc_seq: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=False, start=1, increment=1),
        unique=True,
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    doc_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    effective_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("projects.project_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="INDEXING", index=True)
    index_stage: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    index_progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped[Optional["Project"]] = relationship(back_populates="documents")
    parent_chunks: Mapped[list["ParentChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", passive_deletes=True
    )
    evidence_chunks: Mapped[list["EvidenceChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", passive_deletes=True
    )


class ParentChunk(Base):
    """Level-2 parent chunk (section or page, ~600-800 chars)."""

    __tablename__ = "parent_chunks"

    parent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    doc_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("documents.doc_id", ondelete="CASCADE"), nullable=False, index=True
    )
    section_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    page_no: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    chunk_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    document: Mapped["Document"] = relationship(back_populates="parent_chunks")
    evidence_chunks: Mapped[list["EvidenceChunk"]] = relationship(
        back_populates="parent", cascade="all, delete-orphan", passive_deletes=True
    )


class EvidenceChunk(Base):
    """Level-3 sentence-group evidence chunk (~180-250 chars, single source of truth)."""

    __tablename__ = "evidence_chunks"

    ev_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("parent_chunks.parent_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("documents.doc_id", ondelete="CASCADE"), nullable=False, index=True
    )
    rel_start: Mapped[int] = mapped_column(Integer, nullable=False)
    rel_end: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    document: Mapped["Document"] = relationship(back_populates="evidence_chunks")
    parent: Mapped["ParentChunk"] = relationship(back_populates="evidence_chunks")


class VerificationRun(Base):
    """Top-level record for a single verification execution."""

    __tablename__ = "verification_runs"

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid,
        ForeignKey("conversation_sessions.session_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    turn_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, nullable=True, index=True)
    user_input: Mapped[str] = mapped_column(Text, nullable=False)
    routed_intent: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING", index=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    selected_doc_ids: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    pipeline_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="full")
    model_config_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    skipped_sentences_json: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSONType, nullable=True
    )
    final_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_questions_json: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    citations_snapshot_json: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSONType, nullable=True
    )
    overall_verdict: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    audit_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    revision_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_cny: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    billed_cost_cny: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    session: Mapped[Optional["ConversationSession"]] = relationship(back_populates="runs")
    verdicts: Mapped[list["ClaimVerdict"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )
    traces: Mapped[list["ExecutionTrace"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )


class ClaimVerdict(Base):
    """Per-atomic-unit verdict produced by Stage 4."""

    __tablename__ = "claim_verdicts"

    item_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("verification_runs.run_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False)
    item_text: Mapped[str] = mapped_column(Text, nullable=False)
    item_type: Mapped[str] = mapped_column(String(32), nullable=False, default="claim")
    verdict: Mapped[str] = mapped_column(String(32), nullable=False)
    conflict_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    conflict_point: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    doc_stances_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")

    run: Mapped["VerificationRun"] = relationship(back_populates="verdicts")


class ExecutionTrace(Base):
    """Incremental node execution trace for waterfall timeline and debugging."""

    __tablename__ = "execution_traces"

    trace_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("verification_runs.run_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False)
    sub_item_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    round_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    started_offset_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rerank_top_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rewritten_query: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    top_candidates_json: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSONType, nullable=True
    )
    payload_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    run: Mapped["VerificationRun"] = relationship(back_populates="traces")


class LLMCache(Base):
    """Persistent response cache keyed by SHA-256 of full request signature."""

    __tablename__ = "llm_cache"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    schema_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    response_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    cached_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


_SQLITE_DOC_SEQ_LOCK = threading.Lock()
_SQLITE_DOC_SEQ_FALLBACK: dict[str, int] = {}


@event.listens_for(Document, "before_insert")
def _assign_sqlite_doc_seq(_mapper, connection, target: Document) -> None:
    """SQLite ignores Identity on non-PK columns; PG uses native IDENTITY."""
    if connection.dialect.name != "sqlite" or target.doc_seq is not None:
        return
    key = str(connection.engine.url)
    with _SQLITE_DOC_SEQ_LOCK:
        cur = connection.execute(
            text("SELECT COALESCE(MAX(doc_seq), 0) FROM documents")
        ).scalar_one()
        nxt = max(int(cur), _SQLITE_DOC_SEQ_FALLBACK.get(key, 0)) + 1
        _SQLITE_DOC_SEQ_FALLBACK[key] = nxt
        target.doc_seq = nxt
