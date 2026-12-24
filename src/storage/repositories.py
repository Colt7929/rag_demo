"""Repository helpers for the 7 PostgreSQL core tables."""

from __future__ import annotations

import uuid
from typing import Any, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from src.storage.models import (
    ClaimVerdict,
    Document,
    EvidenceChunk,
    ExecutionTrace,
    LLMCache,
    ParentChunk,
    VerificationRun,
)


def list_documents(
    session: Session,
    status: Optional[str] = None,
    q: Optional[str] = None,
    sort: str = "created_at_desc",
) -> list[dict[str, Any]]:
    """List documents with SQL-aggregated parent and evidence chunk counts."""
    p_cnt = (
        select(ParentChunk.doc_id, func.count(ParentChunk.parent_id).label("parent_count"))
        .group_by(ParentChunk.doc_id)
        .subquery()
    )
    e_cnt = (
        select(EvidenceChunk.doc_id, func.count(EvidenceChunk.ev_id).label("evidence_count"))
        .group_by(EvidenceChunk.doc_id)
        .subquery()
    )
    stmt = (
        select(
            Document,
            func.coalesce(p_cnt.c.parent_count, 0).label("parent_count"),
            func.coalesce(e_cnt.c.evidence_count, 0).label("evidence_count"),
        )
        .outerjoin(p_cnt, Document.doc_id == p_cnt.c.doc_id)
        .outerjoin(e_cnt, Document.doc_id == e_cnt.c.doc_id)
    )

    if status:
        stmt = stmt.where(Document.status == status)
    if q:
        like_pat = f"%{q}%"
        stmt = stmt.where(
            or_(Document.filename.ilike(like_pat), Document.doc_version.ilike(like_pat))
        )
    if sort == "created_at_asc":
        stmt = stmt.order_by(Document.created_at.asc())
    elif sort == "filename_asc":
        stmt = stmt.order_by(Document.filename.asc())
    else:
        stmt = stmt.order_by(Document.created_at.desc())

    rows = session.execute(stmt).all()
    return [
        {
            "doc_id": doc.doc_id,
            "doc_seq": doc.doc_seq,
            "filename": doc.filename,
            "file_type": doc.file_type,
            "doc_version": doc.doc_version,
            "effective_date": doc.effective_date,
            "status": doc.status,
            "index_stage": doc.index_stage,
            "index_progress": doc.index_progress,
            "error_message": doc.error_message,
            "parent_count": int(pc),
            "evidence_count": int(ec),
            "char_count": doc.char_count,
            "created_at": doc.created_at,
        }
        for doc, pc, ec in rows
    ]


def get_ready_doc_ids(session: Session) -> set[str]:
    rows = session.execute(
        select(Document.doc_id).where(Document.status == "READY")
    ).scalars()
    return {str(r) for r in rows}


def get_document_chunks(
    session: Session,
    doc_id: uuid.UUID,
    offset: int = 0,
    limit: int = 100,
    q: Optional[str] = None,
) -> tuple[int, list[dict[str, Any]]]:
    """Return paginated evidence chunks sorted by (chunk_order, rel_start)."""
    base = (
        select(EvidenceChunk, ParentChunk)
        .join(ParentChunk, EvidenceChunk.parent_id == ParentChunk.parent_id)
        .where(EvidenceChunk.doc_id == doc_id)
    )
    if q:
        base = base.where(EvidenceChunk.content.ilike(f"%{q}%"))
    total = session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = session.execute(
        base.order_by(ParentChunk.chunk_order.asc(), EvidenceChunk.rel_start.asc())
        .offset(offset)
        .limit(limit)
    ).all()
    items = [
        {
            "ev_id": ev.ev_id,
            "parent_id": parent.parent_id,
            "section_title": parent.section_title,
            "page_no": parent.page_no,
            "chunk_order": parent.chunk_order,
            "rel_start": ev.rel_start,
            "rel_end": ev.rel_end,
            "content": ev.content,
        }
        for ev, parent in rows
    ]
    return int(total), items


def get_evidence_context(
    session: Session, doc_id: uuid.UUID, ev_id: str
) -> Optional[dict[str, Any]]:
    """Fetch parent full context and relative offsets for a specific evidence chunk."""
    stmt = (
        select(EvidenceChunk, ParentChunk, Document)
        .join(ParentChunk, EvidenceChunk.parent_id == ParentChunk.parent_id)
        .join(Document, EvidenceChunk.doc_id == Document.doc_id)
        .where(Document.doc_id == doc_id, EvidenceChunk.ev_id == ev_id)
    )
    row = session.execute(stmt).first()
    if row is None:
        return None
    ev, parent, doc = row
    return {
        "doc_id": str(doc.doc_id),
        "doc_name": doc.filename,
        "doc_version": doc.doc_version,
        "effective_date": doc.effective_date,
        "doc_status": doc.status,
        "ev_id": ev.ev_id,
        "parent_id": parent.parent_id,
        "section_title": parent.section_title,
        "page_no": parent.page_no,
        "parent_content": parent.content,
        "rel_start": ev.rel_start,
        "rel_end": ev.rel_end,
        "excerpt": ev.content,
    }


def get_evidence_by_ids(session: Session, ev_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Batch-fetch evidence chunks joined with parent and READY document metadata."""
    if not ev_ids:
        return {}
    stmt = (
        select(EvidenceChunk, ParentChunk, Document)
        .join(ParentChunk, EvidenceChunk.parent_id == ParentChunk.parent_id)
        .join(Document, EvidenceChunk.doc_id == Document.doc_id)
        .where(EvidenceChunk.ev_id.in_(ev_ids), Document.status == "READY")
    )
    out: dict[str, dict[str, Any]] = {}
    for ev, parent, doc in session.execute(stmt).all():
        out[ev.ev_id] = {
            "ev_id": ev.ev_id,
            "parent_id": parent.parent_id,
            "doc_id": str(doc.doc_id),
            "doc_name": doc.filename,
            "doc_version": doc.doc_version,
            "effective_date": doc.effective_date,
            "section_title": parent.section_title,
            "page_no": parent.page_no,
            "rel_start": ev.rel_start,
            "rel_end": ev.rel_end,
            "content": ev.content,
            "parent_content": parent.content,
        }
    return out


def compute_summary_counts(verdicts: list[ClaimVerdict]) -> dict[str, int]:
    counts = {
        "total": len(verdicts),
        "SUPPORTED": 0,
        "REFUTED": 0,
        "CONFLICTING": 0,
        "INSUFFICIENT": 0,
    }
    for v in verdicts:
        if v.verdict in counts:
            counts[v.verdict] += 1
    return counts


def get_llm_cache(session: Session, cache_key: str) -> Optional[LLMCache]:
    return session.get(LLMCache, cache_key)


def put_llm_cache(
    session: Session,
    *,
    cache_key: str,
    model_id: str,
    prompt_version: str,
    schema_hash: str,
    temperature: float,
    response_json: dict[str, Any],
    prompt_tokens: int,
    completion_tokens: int,
) -> None:
    if session.get(LLMCache, cache_key) is not None:
        return
    session.add(
        LLMCache(
            cache_key=cache_key,
            model_id=model_id,
            prompt_version=prompt_version,
            schema_hash=schema_hash,
            temperature=temperature,
            response_json=response_json,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
    )
