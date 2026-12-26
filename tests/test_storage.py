"""Storage layer tests: 9 tables schema, FK cascade/SET NULL, and doc_seq monotonicity."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import inspect, select

from src.storage.database import create_db_engine, init_db
from src.storage.models import (
    Base,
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
from sqlalchemy.orm import sessionmaker


def _get_test_db_url() -> str:
    return os.getenv("TEST_DATABASE_URL") or (
        "postgresql+psycopg://postgres:ev_verify_dev@127.0.0.1:5432/evidence_verify_test"
    )


def test_exact_9_tables_and_column_constraints() -> None:
    expected = {
        "projects",
        "conversation_sessions",
        "documents",
        "parent_chunks",
        "evidence_chunks",
        "verification_runs",
        "claim_verdicts",
        "execution_traces",
        "llm_cache",
    }
    assert set(Base.metadata.tables.keys()) == expected
    assert "color" not in Base.metadata.tables["projects"].columns.keys()
    sess_cols = set(Base.metadata.tables["conversation_sessions"].columns.keys())
    assert "selected_doc_ids" not in sess_cols
    assert "project_id" in Base.metadata.tables["documents"].columns.keys()
    vr_cols = set(Base.metadata.tables["verification_runs"].columns.keys())
    assert {"session_id", "turn_index", "project_id", "suggested_questions_json"}.issubset(vr_cols)
    turn_col = Base.metadata.tables["verification_runs"].columns["turn_index"]
    assert turn_col.server_default is not None
    assert "run_source" not in vr_cols
    ev_cols = set(Base.metadata.tables["evidence_chunks"].columns.keys())
    assert ev_cols == {"ev_id", "parent_id", "doc_id", "rel_start", "rel_end", "content"}
    cv_cols = set(Base.metadata.tables["claim_verdicts"].columns.keys())
    assert "depends_on" not in cv_cols and "cited_ev_ids" not in cv_cols


def test_9_tables_and_cascade() -> None:
    """Create 9 tables in PG, verify doc_seq monotonicity and FK semantics."""
    url = _get_test_db_url()
    engine = create_db_engine(url)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception as exc:
        engine.dispose()
        if os.getenv("REQUIRE_PG") == "1":
            raise AssertionError(f"PostgreSQL required but unavailable at {url}: {exc}") from exc
        pytest.skip(f"PostgreSQL unavailable at {url}: {exc}")

    init_db(engine)
    inspector = inspect(engine)
    assert set(Base.metadata.tables.keys()).issubset(set(inspector.get_table_names()))
    turn_col_pg = [c for c in inspector.get_columns("verification_runs") if c["name"] == "turn_index"][0]
    assert turn_col_pg["default"] is not None and "1" in str(turn_col_pg["default"])

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    sha1 = f"test_{uuid.uuid4().hex}"[:64]
    sha2 = f"test_{uuid.uuid4().hex}"[:64]

    with SessionLocal() as s:
        doc1 = Document(
            filename="a.md", file_type="md", sha256=sha1, status="READY", char_count=100
        )
        s.add(doc1)
        s.flush()
        seq1 = doc1.doc_seq
        p_id = f"D{seq1}_P001"
        e_id = f"D{seq1}_P001_S001"
        s.add(ParentChunk(parent_id=p_id, doc_id=doc1.doc_id, content="hello world", chunk_order=0))
        s.add(
            EvidenceChunk(
                ev_id=e_id, parent_id=p_id, doc_id=doc1.doc_id,
                rel_start=0, rel_end=5, content="hello",
            )
        )
        s.commit()

        s.delete(doc1)
        s.commit()
        s.expire_all()
        assert s.get(ParentChunk, p_id) is None
        assert s.get(EvidenceChunk, e_id) is None

        doc2 = Document(
            filename="b.md", file_type="md", sha256=sha2, status="READY", char_count=50
        )
        s.add(doc2)
        s.commit()
        assert doc2.doc_seq > seq1
        s.delete(doc2)
        s.commit()

        proj = Project(name=f"proj_{uuid.uuid4().hex[:8]}")
        s.add(proj)
        s.flush()
        doc3 = Document(
            filename="c.md", file_type="md", sha256=f"test_{uuid.uuid4().hex}"[:64],
            project_id=proj.project_id, status="READY", char_count=20,
        )
        sess = ConversationSession(title="PG级联测试", project_id=proj.project_id)
        s.add_all([doc3, sess])
        s.flush()
        run = VerificationRun(
            session_id=sess.session_id, turn_index=1, project_id=proj.project_id,
            user_input="测试", status="COMPLETED",
        )
        s.add(run)
        s.commit()
        pid, d3id, sid, rid = proj.project_id, doc3.doc_id, sess.session_id, run.run_id

        s.execute(Project.__table__.delete().where(Project.project_id == pid))
        s.commit()
        s.expire_all()
        assert s.get(Document, d3id).project_id is None
        assert s.get(ConversationSession, sid).project_id is None

        s.execute(ConversationSession.__table__.delete().where(ConversationSession.session_id == sid))
        s.commit()
        s.expire_all()
        assert s.get(VerificationRun, rid) is None
        s.delete(s.get(Document, d3id))
        s.commit()
    engine.dispose()


def test_run_cascade_and_llm_cache_sqlite() -> None:
    """Verify run -> verdict/trace cascade and LLMCache round-trip offline."""
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as s:
        run = VerificationRun(user_input="check credits", status="RUNNING")
        s.add(run)
        s.flush()
        item_id = f"{run.run_id}_I01"
        s.add(
            ClaimVerdict(
                item_id=item_id, run_id=run.run_id, seq_no=1,
                item_text="total credits = 160", item_type="claim",
                verdict="SUPPORTED", doc_stances_json=[], rationale="ok",
            )
        )
        s.add(
            ExecutionTrace(
                run_id=run.run_id, step_index=1, node_name="intent_router",
                started_offset_ms=0, duration_ms=12,
            )
        )
        s.add(
            LLMCache(
                cache_key="a" * 64, model_id="qwen-plus", prompt_version="v1",
                schema_hash="b" * 64, temperature=0.0, response_json={"ok": True},
                prompt_tokens=10, completion_tokens=5,
            )
        )
        s.commit()

        assert s.get(LLMCache, "a" * 64).response_json == {"ok": True}
        s.delete(run)
        s.commit()
        s.expire_all()
        assert s.get(ClaimVerdict, item_id) is None
        assert s.execute(select(ExecutionTrace)).all() == []
    engine.dispose()


def test_project_set_null_and_session_cascade_sqlite() -> None:
    """Deleting a project keeps docs/sessions unassigned; deleting a session cascades runs."""
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    with SessionLocal() as s:
        proj = Project(name="2025培养方案", description="测试项目")
        s.add(proj)
        s.flush()
        doc = Document(
            filename="p.md", file_type="md", sha256="c" * 64,
            project_id=proj.project_id, status="READY", char_count=10,
        )
        sess = ConversationSession(title="修业年限", project_id=proj.project_id)
        s.add_all([doc, sess])
        s.flush()
        run = VerificationRun(
            session_id=sess.session_id, turn_index=1, project_id=proj.project_id,
            user_input="修业年限？", status="COMPLETED",
            suggested_questions_json=["学分要求呢？"],
        )
        s.add(run)
        s.flush()
        run_id = run.run_id
        doc_id = doc.doc_id
        sess_id = sess.session_id
        s.commit()

        s.delete(proj)
        s.commit()
        s.expire_all()
        kept_doc = s.get(Document, doc_id)
        kept_sess = s.get(ConversationSession, sess_id)
        assert kept_doc is not None and kept_doc.project_id is None
        assert kept_sess is not None and kept_sess.project_id is None

        s.delete(kept_sess)
        s.commit()
        s.expire_all()
        assert s.get(VerificationRun, run_id) is None
    engine.dispose()


def test_history_turns_and_stale_running_recovery_pg() -> None:
    from src.storage.repositories import get_session_history_turns, recover_stale_running_runs

    url = _get_test_db_url()
    engine = create_db_engine(url)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception as exc:
        engine.dispose()
        if os.getenv("REQUIRE_PG") == "1":
            raise AssertionError(f"PostgreSQL required but unavailable at {url}: {exc}") from exc
        pytest.skip(f"PostgreSQL unavailable at {url}: {exc}")

    init_db(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    with SessionLocal() as s:
        sess = ConversationSession(title="历史与恢复测试")
        s.add(sess)
        s.flush()
        specs = [
            (1, "COMPLETED", "QUESTION_VERIFY", "q1"),
            (2, "COMPLETED", "CHITCHAT", "hi"),
            (3, "FAILED", "QUESTION_VERIFY", "q3"),
            (4, "COMPLETED", None, "q4"),
            (5, "COMPLETED", "CLAIM_VERIFY", "q5"),
            (6, "COMPLETED", "QUESTION_VERIFY", "q6"),
            (7, "RUNNING", "QUESTION_VERIFY", "q7"),
            (8, "CANCELLED", "QUESTION_VERIFY", "q8"),
        ]
        runs = [
            VerificationRun(
                session_id=sess.session_id, turn_index=ti,
                status=st, routed_intent=ri, user_input=ui,
            )
            for ti, st, ri, ui in specs
        ]
        s.add_all(runs)
        s.flush()
        s.add(ClaimVerdict(
            item_id=f"{runs[0].run_id}_I01", run_id=runs[0].run_id, seq_no=1,
            item_text="v1", item_type="claim", verdict="SUPPORTED",
            doc_stances_json=[], rationale="ok",
        ))
        s.commit()

        hist = get_session_history_turns(s, sess.session_id, max_turns=3)
        assert [h["turn_index"] for h in hist] == [4, 5, 6]
        assert recover_stale_running_runs(s) >= 1
        s.expire_all()
        assert s.get(VerificationRun, runs[6].run_id).status == "FAILED"
        assert s.get(VerificationRun, runs[6].run_id).error_message == "Server restarted"
        assert s.get(VerificationRun, runs[7].run_id).status == "CANCELLED"
        assert s.get(VerificationRun, runs[0].run_id).status == "COMPLETED"
        s.delete(sess)
        s.commit()
    engine.dispose()


def test_insert_chunks_with_nul_control_bytes_pg() -> None:
    from src.core.retrieval.chunker import chunk_document
    from src.core.retrieval.parser import parse_document

    url = _get_test_db_url()
    engine = create_db_engine(url)
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception as exc:
        engine.dispose()
        if os.getenv("REQUIRE_PG") == "1":
            raise AssertionError(f"PostgreSQL required but unavailable at {url}: {exc}") from exc
        pytest.skip(f"PostgreSQL unavailable at {url}: {exc}")

    init_db(engine)
    raw = "# 特性\x00标题\n\nIWR1843AOP\x00支持 76GHz\x07 至 81GHz\x0c，结温 -40 至 125°C。\n".encode("utf-8")
    parsed = parse_document(raw, "md")
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    with SessionLocal() as s:
        doc = Document(
            filename="nul_test.md",
            file_type="md",
            sha256=f"nul_{uuid.uuid4().hex}"[:64],
            status="INDEXING",
            char_count=parsed.char_count,
        )
        s.add(doc)
        s.flush()
        parents, evs = chunk_document(doc.doc_seq, parsed)
        for p in parents:
            s.add(ParentChunk(
                parent_id=p.parent_id, doc_id=doc.doc_id, section_title=p.section_title,
                page_no=p.page_no, chunk_order=p.chunk_order, content=p.content,
                char_start=p.char_start, char_end=p.char_end,
            ))
        s.flush()
        for e in evs:
            s.add(EvidenceChunk(
                ev_id=e.ev_id, parent_id=e.parent_id, doc_id=doc.doc_id,
                rel_start=e.rel_start, rel_end=e.rel_end, content=e.content,
            ))
        s.commit()
        assert evs and "\x00" not in evs[0].content
        s.delete(doc)
        s.commit()
    engine.dispose()
