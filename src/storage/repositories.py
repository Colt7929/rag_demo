"""Repository helpers for the 9 PostgreSQL core tables."""

from __future__ import annotations

import re
import uuid
from typing import Any, Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from src.storage.models import (
    ClaimVerdict,
    ConversationSession,
    Document,
    EvidenceChunk,
    ExecutionTrace,
    LLMCache,
    ParentChunk,
    Project,
    VerificationRun,
)


def list_documents(
    session: Session,
    status: Optional[str] = None,
    q: Optional[str] = None,
    sort: str = "created_at_desc",
    project_id: Optional[uuid.UUID] = None,
    unassigned_only: bool = False,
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
    if unassigned_only:
        stmt = stmt.where(Document.project_id.is_(None))
    elif project_id is not None:
        stmt = stmt.where(Document.project_id == project_id)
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
            "project_id": doc.project_id,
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
    reasoning_tokens: int = 0,
    cached_tokens: int = 0,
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
            reasoning_tokens=reasoning_tokens,
            cached_tokens=cached_tokens,
        )
    )


def get_ready_doc_ids_for_project(session: Session, project_id: uuid.UUID) -> list[str]:
    rows = session.execute(
        select(Document.doc_id).where(
            Document.status == "READY", Document.project_id == project_id
        )
    ).scalars()
    return sorted(str(r) for r in rows)


def get_document_item(session: Session, doc_id: uuid.UUID) -> Optional[dict[str, Any]]:
    """Fetch a single document row with aggregated parent/evidence chunk counts."""
    doc = session.get(Document, doc_id)
    if doc is None:
        return None
    pc = session.execute(
        select(func.count(ParentChunk.parent_id)).where(ParentChunk.doc_id == doc_id)
    ).scalar_one()
    ec = session.execute(
        select(func.count(EvidenceChunk.ev_id)).where(EvidenceChunk.doc_id == doc_id)
    ).scalar_one()
    return {
        "doc_id": doc.doc_id, "doc_seq": doc.doc_seq, "filename": doc.filename,
        "file_type": doc.file_type, "doc_version": doc.doc_version,
        "effective_date": doc.effective_date, "project_id": doc.project_id,
        "status": doc.status, "index_stage": doc.index_stage,
        "index_progress": doc.index_progress, "error_message": doc.error_message,
        "parent_count": int(pc), "evidence_count": int(ec),
        "char_count": doc.char_count, "created_at": doc.created_at,
    }


def list_projects(
    session: Session, project_id: Optional[uuid.UUID] = None
) -> list[dict[str, Any]]:
    """List projects with SQL-aggregated document and READY document counts."""
    counts = (
        select(
            Document.project_id,
            func.count(Document.doc_id).label("doc_count"),
            func.coalesce(
                func.sum(case((Document.status == "READY", 1), else_=0)), 0
            ).label("ready_doc_count"),
        )
        .where(Document.project_id.is_not(None))
        .group_by(Document.project_id)
        .subquery()
    )
    stmt = (
        select(
            Project,
            func.coalesce(counts.c.doc_count, 0).label("doc_count"),
            func.coalesce(counts.c.ready_doc_count, 0).label("ready_doc_count"),
        )
        .outerjoin(counts, Project.project_id == counts.c.project_id)
        .order_by(Project.created_at.desc())
    )
    if project_id is not None:
        stmt = stmt.where(Project.project_id == project_id)
    return [
        {
            "project_id": p.project_id, "name": p.name, "description": p.description,
            "doc_count": int(dc), "ready_doc_count": int(rc),
            "created_at": p.created_at,
        }
        for p, dc, rc in session.execute(stmt).all()
    ]


def make_session_title(user_input: str, max_len: int = 40) -> str:
    """Derive a concise single-line session title from the first prompt."""
    clean = re.sub(r"\s+", " ", user_input).strip()
    if len(clean) <= max_len:
        return clean or "新会话"
    return clean[: max_len - 1].rstrip() + "…"


def has_running_run_in_session(session: Session, session_id: uuid.UUID) -> bool:
    row = session.execute(
        select(VerificationRun.run_id)
        .where(
            VerificationRun.session_id == session_id,
            VerificationRun.status == "RUNNING",
        )
        .limit(1)
    ).first()
    return row is not None


def get_next_turn_index(session: Session, session_id: uuid.UUID) -> int:
    cur = session.execute(
        select(func.coalesce(func.max(VerificationRun.turn_index), 0)).where(
            VerificationRun.session_id == session_id
        )
    ).scalar_one()
    return int(cur) + 1


def list_sessions(
    session: Session,
    *,
    offset: int = 0,
    limit: int = 30,
    q: Optional[str] = None,
    project_id: Optional[uuid.UUID] = None,
    unassigned_only: bool = False,
) -> list[dict[str, Any]]:
    """List sessions with turn_count, latest_verdict, and latest summary_counts."""
    stmt = select(ConversationSession).order_by(
        ConversationSession.updated_at.desc(), ConversationSession.created_at.desc()
    )
    if unassigned_only:
        stmt = stmt.where(ConversationSession.project_id.is_(None))
    elif project_id is not None:
        stmt = stmt.where(ConversationSession.project_id == project_id)
    if q:
        stmt = stmt.where(ConversationSession.title.ilike(f"%{q}%"))
    sessions = session.execute(stmt.offset(offset).limit(limit)).scalars().all()
    if not sessions:
        return []
    sids = [s.session_id for s in sessions]
    runs = session.execute(
        select(VerificationRun)
        .where(VerificationRun.session_id.in_(sids))
        .order_by(VerificationRun.turn_index.asc(), VerificationRun.created_at.asc())
    ).scalars().all()
    runs_by_sid: dict[uuid.UUID, list[VerificationRun]] = {sid: [] for sid in sids}
    for r in runs:
        if r.session_id is not None:
            runs_by_sid[r.session_id].append(r)
    latest_ids = [rs[-1].run_id for rs in runs_by_sid.values() if rs]
    verdicts_by_run: dict[uuid.UUID, list[ClaimVerdict]] = {rid: [] for rid in latest_ids}
    if latest_ids:
        vs = session.execute(
            select(ClaimVerdict).where(ClaimVerdict.run_id.in_(latest_ids))
        ).scalars().all()
        for v in vs:
            verdicts_by_run[v.run_id].append(v)
    return [_pack_session_summary(s, runs_by_sid[s.session_id], verdicts_by_run) for s in sessions]


def _pack_session_summary(
    sess: ConversationSession,
    runs: list[VerificationRun],
    verdicts_by_run: dict[uuid.UUID, list[ClaimVerdict]],
) -> dict[str, Any]:
    latest = runs[-1] if runs else None
    counts = (
        compute_summary_counts(verdicts_by_run.get(latest.run_id, []))
        if latest is not None
        else {"total": 0, "SUPPORTED": 0, "REFUTED": 0, "CONFLICTING": 0, "INSUFFICIENT": 0}
    )
    return {
        "session_id": sess.session_id,
        "title": sess.title,
        "project_id": sess.project_id,
        "turn_count": len(runs),
        "latest_verdict": latest.overall_verdict if latest is not None else None,
        "summary_counts": counts,
        "updated_at": sess.updated_at,
    }


def recover_stale_running_runs(session: Session) -> int:
    """Mark leftover RUNNING runs from an abrupt server crash as FAILED."""
    rows = session.execute(
        select(VerificationRun).where(VerificationRun.status == "RUNNING")
    ).scalars().all()
    for r in rows:
        r.status = "FAILED"
        r.error_message = "Server restarted"
    if rows:
        session.commit()
    return len(rows)


def get_session_history_turns(
    session: Session, session_id: uuid.UUID, *, max_turns: int = 3
) -> list[dict[str, Any]]:
    """Fetch the last <=max_turns COMPLETED non-CHITCHAT turns with verdicts."""
    runs = session.execute(
        select(VerificationRun)
        .where(
            VerificationRun.session_id == session_id,
            VerificationRun.status == "COMPLETED",
            or_(
                VerificationRun.routed_intent.is_(None),
                VerificationRun.routed_intent != "CHITCHAT",
            ),
        )
        .order_by(VerificationRun.turn_index.desc(), VerificationRun.created_at.desc())
        .limit(max_turns)
    ).scalars().all()
    if not runs:
        return []
    runs.reverse()
    rids = [r.run_id for r in runs]
    vmap: dict[uuid.UUID, list[dict[str, Any]]] = {rid: [] for rid in rids}
    for v in session.execute(
        select(ClaimVerdict)
        .where(ClaimVerdict.run_id.in_(rids))
        .order_by(ClaimVerdict.seq_no.asc())
    ).scalars():
        vmap[v.run_id].append({"item_text": v.item_text, "verdict": v.verdict})
    return [
        {
            "turn_index": r.turn_index,
            "status": r.status,
            "routed_intent": r.routed_intent,
            "user_input": r.user_input,
            "verdicts": vmap[r.run_id],
        }
        for r in runs
    ]
