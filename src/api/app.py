"""FastAPI application: REST endpoints, decoupled POST SSE, and SPA hosting."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.api.schemas import (
    CancelResponse,
    ChunkListResponse,
    DocumentItem,
    DocumentUpdateRequest,
    DocumentUploadResponse,
    EvidenceContextResponse,
    HealthResponse,
    ModelInfoItem,
    ModelsResponse,
    PresetRoleDetail,
    ProjectCreateRequest,
    ProjectItem,
    ProjectUpdateRequest,
    RunDetailResponse,
    RunSummaryItem,
    SessionDetailResponse,
    SessionSummaryItem,
    VerifyStreamRequest,
)
from src.config import get_settings
from src.core.gateway.model_gateway import ModelGateway, load_model_catalog
from src.core.gateway.types import LLMTimeoutError
from src.core.orchestrator.graph import RunTimeoutError
from src.core.orchestrator.helpers import build_conversation_history
from src.core.orchestrator.schemas import VerificationRequest
from src.core.orchestrator.service import run_verification_stream
from src.core.retrieval.parser import (
    ALLOWED_EXTENSIONS,
    DocumentParseError,
    FileTooLargeError,
    ScannedPDFError,
    UnsupportedFileTypeError,
    parse_document,
)
from src.core.retrieval.retriever import HybridRetriever
from src.core.retrieval.store import TriStore
from src.storage.database import get_session_factory, init_db
from src.storage.models import (
    ClaimVerdict,
    ConversationSession,
    Document,
    ExecutionTrace,
    Project,
    VerificationRun,
)
from src.storage.repositories import (
    compute_summary_counts,
    get_document_chunks,
    get_document_item,
    get_evidence_context,
    get_next_turn_index,
    get_ready_doc_ids,
    get_ready_doc_ids_for_project,
    get_session_history_turns,
    has_running_run_in_session,
    list_documents,
    list_projects,
    list_sessions,
    make_session_title,
    recover_stale_running_runs,
)


def _json_error(
    status_code: int, error_code: str, message: str, detail: Optional[dict[str, Any]] = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error_code": error_code, "message": message, "detail": detail or {}},
    )


def _format_sse(event: str, *, seq: int, run_id: str, ts_offset_ms: int, payload: dict[str, Any]) -> str:
    body = json.dumps(
        {"seq": seq, "run_id": run_id, "ts_offset_ms": ts_offset_ms, "payload": payload},
        ensure_ascii=False,
    )
    return f"event: {event}\ndata: {body}\n\n"


def _parse_uuid(raw: str) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _parse_project_filter(
    raw: Optional[str],
) -> tuple[Optional[uuid.UUID], bool, Optional[JSONResponse]]:
    if not raw:
        return None, False, None
    if raw == "unassigned":
        return None, True, None
    parsed = _parse_uuid(raw)
    if parsed is None:
        return None, False, _json_error(422, "INVALID_PROJECT_ID", "无效的项目 ID。")
    return parsed, False, None


def _resolve_project_ref(
    db: Session, raw: Optional[str]
) -> tuple[Optional[uuid.UUID], Optional[JSONResponse]]:
    if raw is None:
        return None, None
    cleaned = raw.strip()
    if not cleaned:
        return None, None
    parsed = _parse_uuid(cleaned)
    if parsed is None:
        return None, _json_error(422, "INVALID_PROJECT_ID", "无效的项目 ID。")
    if db.get(Project, parsed) is None:
        return None, _json_error(404, "PROJECT_NOT_FOUND", "所属项目不存在。")
    return parsed, None


def _release_active_run(
    state: AppState, run_id: str, session_id: Optional[uuid.UUID]
) -> None:
    if session_id is not None:
        sid = str(session_id)
        if state.active_sessions.get(sid) == run_id:
            state.active_sessions.pop(sid, None)
    task = state.active_runs.get(run_id)
    if task is not None and not task.done():
        task.cancel()


def _to_doc_item(row: dict[str, Any]) -> DocumentItem:
    pid = row.get("project_id")
    return DocumentItem(
        **{
            **row,
            "doc_id": str(row["doc_id"]),
            "project_id": str(pid) if pid is not None else None,
        }
    )


def _to_project_item(row: dict[str, Any]) -> ProjectItem:
    return ProjectItem(**{**row, "project_id": str(row["project_id"])})


class AppState:
    def __init__(
        self,
        *,
        session_factory: Optional[sessionmaker[Session]] = None,
        store: Optional[TriStore] = None,
        retriever: Optional[HybridRetriever] = None,
        gateway: Optional[ModelGateway] = None,
        run_timeout_s: Optional[float] = None,
    ) -> None:
        settings = get_settings()
        self.sf = session_factory
        self.store = store
        self.retriever = retriever
        self.gateway = gateway
        self.explicit_run_timeout_s = run_timeout_s
        self.run_timeout_s = run_timeout_s if run_timeout_s is not None else settings.run_timeout_s
        self.active_runs: dict[str, asyncio.Task[Any]] = {}
        self.active_sessions: dict[str, str] = {}
        self.bg_tasks: set[asyncio.Task[Any]] = set()
        self.run_queues: dict[str, asyncio.Queue[Optional[tuple[str, dict[str, Any]]]]] = {}

    def ensure_initialized(self) -> None:
        settings = get_settings()
        if self.sf is None:
            init_db()
            self.sf = get_session_factory()
        if self.store is None:
            self.store = TriStore(
                session_factory=self.sf,
                chroma_dir=settings.resolve_path(settings.chroma_dir),
                bm25_path=settings.resolve_path(settings.bm25_path),
            )
        if self.retriever is None:
            self.retriever = HybridRetriever(self.store, self.sf)
        if self.gateway is None:
            self.gateway = ModelGateway(session_factory=self.sf)


def create_app(
    *,
    session_factory: Optional[sessionmaker[Session]] = None,
    store: Optional[TriStore] = None,
    retriever: Optional[HybridRetriever] = None,
    gateway: Optional[ModelGateway] = None,
    run_timeout_s: Optional[float] = None,
    init_on_startup: bool = True,
) -> FastAPI:
    state = AppState(
        session_factory=session_factory,
        store=store,
        retriever=retriever,
        gateway=gateway,
        run_timeout_s=run_timeout_s,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if init_on_startup:
            state.ensure_initialized()
            if state.sf is not None:
                try:
                    with state.sf() as session:
                        recover_stale_running_runs(session)
                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "Failed to recover stale RUNNING runs on startup: %s", exc
                    )
            if state.store is not None:
                try:
                    await state.store.reconcile_on_startup()
                except Exception:
                    pass
                warm = asyncio.create_task(asyncio.to_thread(state.store.warmup_models_sync))
                state.bg_tasks.add(warm)
                warm.add_done_callback(state.bg_tasks.discard)
        yield
        pending = [t for t in list(state.active_runs.values()) + list(state.bg_tasks) if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        if state.gateway is not None and hasattr(state.gateway, "aclose"):
            await state.gateway.aclose()

    app = FastAPI(title="Evidence Verification Agent API", version="1.0.0", lifespan=lifespan)
    app.state.container = state

    def _get_session():
        if state.sf is None:
            state.ensure_initialized()
        assert state.sf is not None
        session = state.sf()
        try:
            yield session
        finally:
            session.close()

    _register_project_routes(app, state, _get_session)
    _register_document_routes(app, state, _get_session)
    _register_session_routes(app, state, _get_session)
    _register_verify_and_run_routes(app, state, _get_session)
    _register_system_and_static_routes(app, state)
    return app


def _register_project_routes(app: FastAPI, _state: AppState, get_db) -> None:
    @app.get("/api/projects", response_model=list[ProjectItem])
    def get_projects(db: Session = Depends(get_db)):
        return [_to_project_item(r) for r in list_projects(db)]

    @app.post("/api/projects", response_model=ProjectItem, status_code=201)
    def create_project(body: ProjectCreateRequest, db: Session = Depends(get_db)):
        name = body.name.strip()
        if not name:
            return _json_error(422, "INVALID_PROJECT_NAME", "项目名称不能为空。")
        if db.execute(select(Project).where(Project.name == name)).scalar_one_or_none() is not None:
            return _json_error(409, "DUPLICATE_PROJECT", f"项目“{name}”已存在。")
        desc = body.description.strip() if body.description is not None else None
        proj = Project(name=name, description=desc or None)
        db.add(proj)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return _json_error(409, "DUPLICATE_PROJECT", f"项目“{name}”已存在。")
        row = list_projects(db, project_id=proj.project_id)[0]
        return _to_project_item(row)

    @app.patch("/api/projects/{project_id}", response_model=ProjectItem)
    def update_project(project_id: str, body: ProjectUpdateRequest, db: Session = Depends(get_db)):
        parsed = _parse_uuid(project_id)
        proj = db.get(Project, parsed) if parsed is not None else None
        if proj is None:
            return _json_error(404, "PROJECT_NOT_FOUND", "项目不存在。")
        fields = body.model_fields_set
        if "name" in fields:
            if body.name is None:
                return _json_error(422, "INVALID_PROJECT_NAME", "项目名称不能为空。")
            name = body.name.strip()
            if not name:
                return _json_error(422, "INVALID_PROJECT_NAME", "项目名称不能为空。")
            dup = db.execute(
                select(Project).where(Project.name == name, Project.project_id != proj.project_id)
            ).scalar_one_or_none()
            if dup is not None:
                return _json_error(409, "DUPLICATE_PROJECT", f"项目“{name}”已存在。")
            proj.name = name
        if "description" in fields:
            desc = body.description.strip() if body.description is not None else None
            proj.description = desc or None
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return _json_error(409, "DUPLICATE_PROJECT", "项目名称已存在。")
        return _to_project_item(list_projects(db, project_id=proj.project_id)[0])

    @app.delete("/api/projects/{project_id}", status_code=204)
    def delete_project(project_id: str, db: Session = Depends(get_db)):
        parsed = _parse_uuid(project_id)
        proj = db.get(Project, parsed) if parsed is not None else None
        if proj is None:
            return _json_error(404, "PROJECT_NOT_FOUND", "项目不存在。")
        db.delete(proj)
        db.commit()
        return Response(status_code=204)


def _register_document_routes(app: FastAPI, state: AppState, get_db) -> None:
    settings = get_settings()

    @app.post(
        "/api/documents/upload",
        response_model=DocumentUploadResponse,
        status_code=202,
    )
    async def upload_document(
        file: UploadFile = File(...),
        doc_version: Optional[str] = Form(default=None),
        effective_date: Optional[str] = Form(default=None),
        project_id: Optional[str] = Form(default=None),
        db: Session = Depends(get_db),
    ):
        state.ensure_initialized()
        parsed_project_id, proj_err = _resolve_project_ref(db, project_id)
        if proj_err is not None:
            return proj_err
        filename = file.filename or "untitled.txt"
        ext = Path(filename).suffix.lower().lstrip(".")
        if ext not in ALLOWED_EXTENSIONS:
            return _json_error(
                422,
                "UNSUPPORTED_FILE_TYPE",
                f"不支持的文件格式: .{ext}（仅支持 .md, .txt, 文本型 .pdf）",
            )
        raw_bytes = await file.read(settings.max_upload_bytes + 1)
        if len(raw_bytes) > settings.max_upload_bytes:
            return _json_error(
                422,
                "FILE_TOO_LARGE",
                f"文件大小超过上限 {settings.max_upload_bytes // (1024 * 1024)} MB。",
            )
        try:
            parsed = parse_document(
                raw_bytes,
                ext,
                max_bytes=settings.max_upload_bytes,
                min_pdf_chars_per_page=settings.min_pdf_chars_per_page,
            )
        except ScannedPDFError as exc:
            return _json_error(
                422, "UNSUPPORTED_SCANNED_PDF", str(exc),
                {"avg_chars_per_page": exc.avg_chars_per_page, "page_count": exc.page_count},
            )
        except UnsupportedFileTypeError as exc:
            return _json_error(422, "UNSUPPORTED_FILE_TYPE", str(exc))
        except FileTooLargeError as exc:
            return _json_error(422, "FILE_TOO_LARGE", str(exc))
        except DocumentParseError as exc:
            return _json_error(422, "INVALID_DOCUMENT", str(exc))

        sha = hashlib.sha256(raw_bytes).hexdigest()
        existing = db.execute(select(Document).where(Document.sha256 == sha)).scalar_one_or_none()
        if existing is not None:
            return _json_error(
                409, "DUPLICATE_DOCUMENT", "该文档已存在于知识库中。",
                {"existing_doc_id": str(existing.doc_id)},
            )
        assert state.store is not None
        doc_id, _parents, evs = state.store.create_document_record(
            filename=filename, file_type=ext, sha256=sha, parsed=parsed,
            doc_version=doc_version, effective_date=effective_date,
            project_id=parsed_project_id,
        )
        task = asyncio.create_task(state.store.index_document(doc_id, evs))
        state.bg_tasks.add(task)
        task.add_done_callback(state.bg_tasks.discard)
        return DocumentUploadResponse(doc_id=str(doc_id), status="INDEXING")


    @app.get("/api/documents", response_model=list[DocumentItem])
    def get_documents(
        status: Optional[str] = Query(default=None),
        sort: str = Query(default="created_at_desc"),
        q: Optional[str] = Query(default=None),
        project_id: Optional[str] = Query(default=None),
        db: Session = Depends(get_db),
    ):
        pid, unassigned_only, err = _parse_project_filter(project_id)
        if err is not None:
            return err
        rows = list_documents(
            db, status=status, q=q, sort=sort, project_id=pid, unassigned_only=unassigned_only
        )
        return [_to_doc_item(r) for r in rows]

    @app.patch("/api/documents/{doc_id}", response_model=DocumentItem)
    def update_document(doc_id: str, body: DocumentUpdateRequest, db: Session = Depends(get_db)):
        parsed_id = _parse_uuid(doc_id)
        doc = db.get(Document, parsed_id) if parsed_id is not None else None
        if doc is None:
            return _json_error(404, "DOC_NOT_FOUND", "文档不存在。")
        fields = body.model_fields_set
        if "project_id" in fields:
            pid, proj_err = _resolve_project_ref(db, body.project_id)
            if proj_err is not None:
                return proj_err
            doc.project_id = pid
        if "doc_version" in fields:
            ver = body.doc_version.strip() if body.doc_version is not None else None
            doc.doc_version = ver or None
        if "effective_date" in fields:
            eff = body.effective_date.strip() if body.effective_date is not None else None
            doc.effective_date = eff or None
        db.commit()
        row = get_document_item(db, parsed_id)
        assert row is not None
        return _to_doc_item(row)

    @app.delete("/api/documents/{doc_id}", status_code=204)
    async def remove_document(doc_id: str):
        state.ensure_initialized()
        parsed_id = _parse_uuid(doc_id)
        if parsed_id is None:
            return _json_error(404, "DOC_NOT_FOUND", "文档不存在。")
        assert state.store is not None
        deleted = await state.store.delete_document(parsed_id)
        if not deleted:
            return _json_error(404, "DOC_NOT_FOUND", "文档不存在。")
        return Response(status_code=204)

    @app.get("/api/documents/{doc_id}/context", response_model=EvidenceContextResponse)
    def get_context(doc_id: str, ev_id: str = Query(...), db: Session = Depends(get_db)):
        parsed_id = _parse_uuid(doc_id)
        if parsed_id is None:
            return _json_error(404, "DOC_DELETED", "原文档已被删除。")
        doc = db.get(Document, parsed_id)
        if doc is None or doc.status != "READY":
            return _json_error(404, "DOC_DELETED", "原文档已被删除或不可用。")
        ctx = get_evidence_context(db, parsed_id, ev_id)
        if ctx is None:
            return _json_error(404, "EVIDENCE_NOT_FOUND", "未找到对应的证据片段。")
        ctx.pop("doc_status", None)
        return EvidenceContextResponse(**ctx)

    @app.get("/api/documents/{doc_id}/chunks", response_model=ChunkListResponse)
    def get_chunks(
        doc_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
        q: Optional[str] = Query(default=None),
        db: Session = Depends(get_db),
    ):
        parsed_id = _parse_uuid(doc_id)
        if parsed_id is None:
            return _json_error(404, "DOC_NOT_FOUND", "文档不存在。")
        if db.get(Document, parsed_id) is None:
            return _json_error(404, "DOC_NOT_FOUND", "文档不存在。")
        total, items = get_document_chunks(db, parsed_id, offset=offset, limit=limit, q=q)
        return ChunkListResponse(total=total, items=items)


def _build_run_detail_response(
    run: VerificationRun,
    ready_ids: set[str],
    verdicts: list[ClaimVerdict],
    traces: list[ExecutionTrace],
) -> RunDetailResponse:
    citations = [
        {**c, "doc_deleted": str(c.get("doc_id", "")) not in ready_ids}
        for c in (run.citations_snapshot_json or [])
    ]
    unit_errors = {
        t.sub_item_id: t.payload_json["execution_error"]
        for t in traces if t.sub_item_id and (t.payload_json or {}).get("execution_error")
    }
    verdict_items = [
        {
            "item_id": v.item_id, "seq_no": v.seq_no, "item_text": v.item_text,
            "item_type": v.item_type, "verdict": v.verdict,
            "conflict_type": v.conflict_type, "conflict_point": v.conflict_point,
            "doc_stances": [
                {**st, "doc_deleted": str(st.get("doc_id", "")) not in ready_ids}
                for st in (v.doc_stances_json or [])
            ],
            "rationale": v.rationale, "execution_error": unit_errors.get(v.item_id),
        }
        for v in verdicts
    ]
    trace_items = [
        {
            "trace_id": str(tr.trace_id), "step_index": tr.step_index,
            "node_name": tr.node_name, "sub_item_id": tr.sub_item_id,
            "round_no": tr.round_no, "started_offset_ms": tr.started_offset_ms,
            "duration_ms": tr.duration_ms, "rerank_top_score": tr.rerank_top_score,
            "rewritten_query": tr.rewritten_query, "top_candidates": tr.top_candidates_json,
            "payload": tr.payload_json, "prompt_tokens": tr.prompt_tokens,
            "completion_tokens": tr.completion_tokens,
            "reasoning_tokens": int(getattr(tr, "reasoning_tokens", 0) or 0),
            "retry_count": int(getattr(tr, "retry_count", 0) or 0),
        }
        for tr in traces
    ]
    return RunDetailResponse(
        run_id=str(run.run_id),
        session_id=str(run.session_id) if run.session_id is not None else None,
        turn_index=run.turn_index,
        project_id=str(run.project_id) if run.project_id is not None else None,
        user_input=run.user_input, routed_intent=run.routed_intent, status=run.status,
        error_message=run.error_message, selected_doc_ids=run.selected_doc_ids,
        pipeline_mode=run.pipeline_mode, model_config_json=run.model_config_json,
        skipped_sentences=run.skipped_sentences_json or [],
        final_answer=run.final_answer,
        suggested_questions=list(run.suggested_questions_json or []),
        citations=citations, overall_verdict=run.overall_verdict,
        audit_passed=run.audit_passed, revision_count=run.revision_count,
        summary_counts=compute_summary_counts(verdicts),
        total_latency_ms=run.total_latency_ms, total_tokens=run.total_tokens,
        estimated_cost_cny=run.estimated_cost_cny,
        billed_cost_cny=float(getattr(run, "billed_cost_cny", 0.0) or 0.0),
        created_at=run.created_at,
        verdicts=verdict_items, traces=trace_items,
    )


def _register_session_routes(app: FastAPI, state: AppState, get_db) -> None:
    @app.get("/api/sessions", response_model=list[SessionSummaryItem])
    def get_sessions(
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=30, ge=1, le=200),
        q: Optional[str] = Query(default=None),
        project_id: Optional[str] = Query(default=None),
        db: Session = Depends(get_db),
    ):
        pid, unassigned_only, err = _parse_project_filter(project_id)
        if err is not None:
            return err
        rows = list_sessions(
            db, offset=offset, limit=limit, q=q, project_id=pid, unassigned_only=unassigned_only
        )
        return [
            SessionSummaryItem(
                **{
                    **r,
                    "session_id": str(r["session_id"]),
                    "project_id": str(r["project_id"]) if r["project_id"] is not None else None,
                }
            )
            for r in rows
        ]

    @app.get("/api/sessions/{session_id}", response_model=SessionDetailResponse)
    def get_session_detail(session_id: str, db: Session = Depends(get_db)):
        parsed = _parse_uuid(session_id)
        sess = db.get(ConversationSession, parsed) if parsed is not None else None
        if sess is None:
            return _json_error(404, "SESSION_NOT_FOUND", "会话不存在。")
        ready_ids = get_ready_doc_ids(db)
        runs = db.execute(
            select(VerificationRun)
            .where(VerificationRun.session_id == parsed)
            .order_by(VerificationRun.turn_index.asc(), VerificationRun.created_at.asc())
        ).scalars().all()
        rids = [r.run_id for r in runs]
        vmap: dict[uuid.UUID, list[ClaimVerdict]] = {rid: [] for rid in rids}
        tmap: dict[uuid.UUID, list[ExecutionTrace]] = {rid: [] for rid in rids}
        if rids:
            for v in db.execute(
                select(ClaimVerdict).where(ClaimVerdict.run_id.in_(rids))
                .order_by(ClaimVerdict.seq_no.asc())
            ).scalars():
                vmap[v.run_id].append(v)
            for tr in db.execute(
                select(ExecutionTrace).where(ExecutionTrace.run_id.in_(rids))
                .order_by(ExecutionTrace.step_index.asc())
            ).scalars():
                tmap[tr.run_id].append(tr)
        turns = [_build_run_detail_response(r, ready_ids, vmap[r.run_id], tmap[r.run_id]) for r in runs]
        return SessionDetailResponse(
            session_id=str(sess.session_id), title=sess.title,
            project_id=str(sess.project_id) if sess.project_id is not None else None,
            created_at=sess.created_at, updated_at=sess.updated_at, turns=turns,
        )

    @app.delete("/api/sessions/{session_id}", status_code=204)
    def delete_session(session_id: str, db: Session = Depends(get_db)):
        parsed = _parse_uuid(session_id)
        sess = db.get(ConversationSession, parsed) if parsed is not None else None
        if sess is None:
            return _json_error(404, "SESSION_NOT_FOUND", "会话不存在。")
        active_rid = state.active_sessions.pop(str(parsed), None)
        if active_rid is not None:
            task = state.active_runs.get(active_rid)
            if task is not None and not task.done():
                task.cancel()
        db.delete(sess)
        db.commit()
        return Response(status_code=204)


def _register_verify_and_run_routes(app: FastAPI, state: AppState, get_db) -> None:
    @app.post("/api/verify/stream")
    async def verify_stream(body: VerifyStreamRequest, request: Request):
        state.ensure_initialized()
        assert state.sf is not None and state.gateway is not None and state.retriever is not None
        cat = getattr(state.gateway, "catalog", None)
        if body.model_preset == "single":
            if body.single_model_id and cat is not None and body.single_model_id not in cat.models:
                return _json_error(
                    422,
                    "INVALID_MODEL",
                    f"未知模型 ID: {body.single_model_id}",
                    {"single_model_id": body.single_model_id},
                )
        elif cat is not None and body.model_preset not in cat.presets:
            return _json_error(
                422,
                "INVALID_MODEL_PRESET",
                f"未知模型预设: {body.model_preset}",
                {"model_preset": body.model_preset},
            )
        run_uuid = uuid.uuid4()
        run_id = str(run_uuid)
        conversation_history: Optional[str] = None
        has_ready_docs = False
        with state.sf() as session:
            req_pid, proj_err = _resolve_project_ref(session, body.project_id)
            if proj_err is not None:
                return proj_err
            has_ready_docs = bool(get_ready_doc_ids(session))
            if body.session_id:
                sess_uuid = _parse_uuid(body.session_id)
                sess = session.get(ConversationSession, sess_uuid) if sess_uuid else None
                if sess is None:
                    return _json_error(404, "SESSION_NOT_FOUND", "会话不存在。")
                sess_id = str(sess.session_id)
                if sess_id in state.active_sessions or has_running_run_in_session(session, sess.session_id):
                    return _json_error(409, "SESSION_BUSY", "该会话当前有正在执行的核查任务，请稍候或先停止。")
                prior_turns = get_session_history_turns(session, sess.session_id, max_turns=3)
                conversation_history = build_conversation_history(prior_turns)
                turn_index = get_next_turn_index(session, sess.session_id)
                effective_pid = req_pid if req_pid is not None else sess.project_id
                sess.updated_at = datetime.now(timezone.utc)
            else:
                effective_pid = req_pid
                sess = ConversationSession(
                    title=make_session_title(body.user_input), project_id=effective_pid
                )
                session.add(sess)
                session.flush()
                sess_uuid = sess.session_id
                sess_id = str(sess_uuid)
                turn_index = 1
            if body.selected_doc_ids is not None:
                resolved_doc_ids: Optional[list[str]] = list(body.selected_doc_ids)
            elif effective_pid is not None:
                resolved_doc_ids = get_ready_doc_ids_for_project(session, effective_pid)
            else:
                resolved_doc_ids = None
            session.add(
                VerificationRun(
                    run_id=run_uuid, session_id=sess_uuid, turn_index=turn_index,
                    project_id=effective_pid, user_input=body.user_input, status="RUNNING",
                    selected_doc_ids=resolved_doc_ids, pipeline_mode=body.pipeline_mode,
                    model_config_json={"model_preset": body.model_preset, "single_model_id": body.single_model_id},
                )
            )
            session.commit()
        state.active_sessions[sess_id] = run_id

        queue: asyncio.Queue[Optional[tuple[str, dict[str, Any]]]] = asyncio.Queue()
        state.run_queues[run_id] = queue
        t0 = time.perf_counter()

        completed_count = 0

        async def _emit(event: str, payload: dict[str, Any]) -> None:
            nonlocal completed_count
            if event == "unit_verified":
                completed_count += 1
            q = state.run_queues.get(run_id)
            if q is not None:
                await q.put((event, payload))

        async def _runner() -> None:
            req = VerificationRequest(
                run_id=run_id,
                session_id=sess_id,
                user_input=body.user_input,
                selected_doc_ids=resolved_doc_ids,
                model_preset=body.model_preset,
                single_model_id=body.single_model_id,
                pipeline_mode=body.pipeline_mode,
                use_cache=body.use_cache,
                force_mode=body.force_mode,
                conversation_history=conversation_history,
                has_ready_docs=has_ready_docs,
            )
            try:
                await run_verification_stream(
                    req,
                    emit_cb=_emit,
                    gateway=state.gateway,
                    retriever=state.retriever,
                    session_factory=state.sf,
                    run_timeout_s=state.explicit_run_timeout_s,
                )
            except asyncio.CancelledError:
                await _emit(
                    "cancelled",
                    {"status": "CANCELLED", "completed_units": completed_count},
                )
                with state.sf() as session:
                    run = session.get(VerificationRun, run_uuid)
                    if run is not None and run.status == "RUNNING":
                        run.status = "CANCELLED"
                        session.commit()
            except RunTimeoutError as exc:
                await _emit(
                    "timeout",
                    {
                        "status": "TIMED_OUT",
                        "completed_units": completed_count,
                        "message": str(exc) or "核查任务超出总预算。",
                        "retryable": True,
                    },
                )
            except LLMTimeoutError as exc:
                await _emit(
                    "error",
                    {"error_code": "LLM_TIMEOUT", "message": str(exc), "retryable": True},
                )
            except Exception as exc:
                await _emit(
                    "error",
                    {
                        "error_code": "PIPELINE_ERROR",
                        "message": str(exc) or type(exc).__name__,
                        "retryable": False,
                    },
                )
            finally:
                state.active_runs.pop(run_id, None)
                if state.active_sessions.get(sess_id) == run_id:
                    state.active_sessions.pop(sess_id, None)
                q = state.run_queues.get(run_id)
                if q is not None:
                    await q.put(None)

        task = asyncio.create_task(_runner())
        state.active_runs[run_id] = task


        async def _event_gen():
            seq = 1
            yield _format_sse(
                "run_created",
                seq=seq,
                run_id=run_id,
                ts_offset_ms=int((time.perf_counter() - t0) * 1000),
                payload={
                    "run_id": run_id,
                    "session_id": sess_id,
                    "turn_index": turn_index,
                    "status": "RUNNING",
                },
            )
            idle_ticks = 0
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        idle_ticks += 1
                        if idle_ticks >= 15:
                            idle_ticks = 0
                            yield ": keepalive\n\n"
                        continue
                    idle_ticks = 0
                    if item is None:
                        break
                    seq += 1
                    ev_name, ev_payload = item
                    yield _format_sse(
                        ev_name,
                        seq=seq,
                        run_id=run_id,
                        ts_offset_ms=int((time.perf_counter() - t0) * 1000),
                        payload=ev_payload,
                    )
            finally:
                # Detach queue only — NEVER cancel the background task on disconnect.
                state.run_queues.pop(run_id, None)

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream; charset=utf-8",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )


    @app.get("/api/runs", response_model=list[RunSummaryItem])
    def list_runs(
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=30, ge=1, le=200),
        q: Optional[str] = Query(default=None),
        db: Session = Depends(get_db),
    ):
        stmt = select(VerificationRun).order_by(VerificationRun.created_at.desc())
        if q:
            stmt = stmt.where(
                or_(
                    VerificationRun.user_input.ilike(f"%{q}%"),
                    VerificationRun.final_answer.ilike(f"%{q}%"),
                )
            )
        runs = db.execute(stmt.offset(offset).limit(limit)).scalars().all()
        run_ids = [r.run_id for r in runs]
        verdicts_by_run: dict[uuid.UUID, list[ClaimVerdict]] = {rid: [] for rid in run_ids}
        if run_ids:
            all_verdicts = db.execute(
                select(ClaimVerdict).where(ClaimVerdict.run_id.in_(run_ids))
            ).scalars().all()
            for v in all_verdicts:
                verdicts_by_run[v.run_id].append(v)
        out: list[RunSummaryItem] = []
        for r in runs:
            out.append(
                RunSummaryItem(
                    run_id=str(r.run_id),
                    user_input=r.user_input[:200],
                    status=r.status,
                    overall_verdict=r.overall_verdict,
                    summary_counts=compute_summary_counts(verdicts_by_run[r.run_id]),
                    created_at=r.created_at,
                )
            )
        return out


    @app.get("/api/runs/{run_id}", response_model=RunDetailResponse)
    def get_run_detail(run_id: str, db: Session = Depends(get_db)):
        parsed_id = _parse_uuid(run_id)
        if parsed_id is None:
            return _json_error(404, "RUN_NOT_FOUND", "核查记录不存在。")
        run = db.get(VerificationRun, parsed_id)
        if run is None:
            return _json_error(404, "RUN_NOT_FOUND", "核查记录不存在。")
        ready_ids = get_ready_doc_ids(db)
        verdicts = db.execute(
            select(ClaimVerdict)
            .where(ClaimVerdict.run_id == parsed_id)
            .order_by(ClaimVerdict.seq_no.asc())
        ).scalars().all()
        traces = db.execute(
            select(ExecutionTrace)
            .where(ExecutionTrace.run_id == parsed_id)
            .order_by(ExecutionTrace.step_index.asc())
        ).scalars().all()
        return _build_run_detail_response(run, ready_ids, list(verdicts), list(traces))

    @app.post("/api/runs/{run_id}/cancel", response_model=CancelResponse)
    async def cancel_run(run_id: str, db: Session = Depends(get_db)):
        parsed_id = _parse_uuid(run_id)
        if parsed_id is None:
            return _json_error(404, "RUN_NOT_FOUND", "核查记录不存在。")
        run = db.get(VerificationRun, parsed_id)
        if run is None:
            return _json_error(404, "RUN_NOT_FOUND", "核查记录不存在。")
        _release_active_run(state, run_id, run.session_id)
        if run.status == "RUNNING":
            run.status = "CANCELLED"
            db.commit()
        return CancelResponse(run_id=run_id, status=run.status)

    @app.delete("/api/runs/{run_id}", status_code=204)
    def delete_run(run_id: str, db: Session = Depends(get_db)):
        parsed_id = _parse_uuid(run_id)
        if parsed_id is None:
            return _json_error(404, "RUN_NOT_FOUND", "核查记录不存在。")
        run = db.get(VerificationRun, parsed_id)
        if run is None:
            return _json_error(404, "RUN_NOT_FOUND", "核查记录不存在。")
        _release_active_run(state, run_id, run.session_id)
        db.delete(run)
        db.commit()
        return Response(status_code=204)


def _register_system_and_static_routes(app: FastAPI, state: AppState) -> None:
    @app.get("/api/models", response_model=ModelsResponse)
    def get_models():
        cat = getattr(state.gateway, "catalog", None) or load_model_catalog()
        items = [
            ModelInfoItem(
                id=m.id, provider=m.provider, protocol=m.protocol,
                input_price_per_1m=m.input_price_per_1m,
                output_price_per_1m=m.output_price_per_1m,
                supports_json_mode=m.supports_json_mode,
                reasoning_capable=m.reasoning_capable,
                default_thinking_level=m.default_thinking_level,
                description=m.description,
            )
            for m in cat.models.values()
        ]
        preset_details = {
            pname: {
                role: PresetRoleDetail(
                    model=rt.model_id,
                    thinking_level=rt.thinking_level,
                    thinking_budget=rt.thinking_budget,
                    max_output_tokens=rt.max_output_tokens,
                )
                for role, rt in routes.items()
            }
            for pname, routes in cat.preset_routes.items()
        }
        return ModelsResponse(models=items, presets=cat.presets, preset_details=preset_details)

    @app.get("/api/health", response_model=HealthResponse)
    def get_health():
        pg_ok = "error"
        if state.sf is not None:
            try:
                with state.sf() as session:
                    session.execute(select(1))
                pg_ok = "ok"
            except Exception:
                pg_ok = "error"
        chroma_ok = "ok" if state.store is not None else "uninitialized"
        bm25_ok = (
            "ok" if (state.store is not None and state.store.get_bm25_snapshot() is not None)
            else "uninitialized"
        )
        try:
            import torch
            gpu_ok = "ok" if torch.cuda.is_available() else "cpu"
        except Exception:
            gpu_ok = "unknown"
        embed_ok = (
            "ok" if (state.store is not None and state.store.is_embedder_loaded()) else "lazy"
        )
        rerank_ok = (
            "ok" if (state.store is not None and state.store.is_reranker_loaded()) else "lazy"
        )
        return HealthResponse(
            pg=pg_ok, chroma=chroma_ok, bm25=bm25_ok,
            gpu=gpu_ok, embed_model=embed_ok, reranker_model=rerank_ok,
        )

    dist_dir = get_settings().resolve_path(get_settings().frontend_dist_dir)
    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets = dist_dir / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        dist_root = dist_dir.resolve()

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                return _json_error(404, "NOT_FOUND", "API 路径不存在。")
            if full_path:
                candidate = (dist_root / full_path).resolve()
                if candidate.is_relative_to(dist_root) and candidate.is_file():
                    return FileResponse(str(candidate))
            return FileResponse(str(dist_root / "index.html"))


app = create_app(init_on_startup=True)
