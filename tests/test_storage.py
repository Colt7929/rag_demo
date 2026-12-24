"""Storage layer tests: 7 tables schema, FK cascade, and doc_seq monotonicity."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import inspect, select

from src.storage.database import create_db_engine, init_db
from src.storage.models import (
    Base,
    ClaimVerdict,
    Document,
    EvidenceChunk,
    ExecutionTrace,
    LLMCache,
    ParentChunk,
    VerificationRun,
)
from sqlalchemy.orm import sessionmaker


def _get_test_db_url() -> str:
    return os.getenv("TEST_DATABASE_URL") or os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://postgres:ev_verify_dev@127.0.0.1:5432/evidence_verify",
    )


def test_exact_7_tables_and_column_constraints() -> None:
    expected = {
        "documents",
        "parent_chunks",
        "evidence_chunks",
        "verification_runs",
        "claim_verdicts",
        "execution_traces",
        "llm_cache",
    }
    assert set(Base.metadata.tables.keys()) == expected

    ev_cols = set(Base.metadata.tables["evidence_chunks"].columns.keys())
    assert ev_cols == {"ev_id", "parent_id", "doc_id", "rel_start", "rel_end", "content"}

    cv_cols = set(Base.metadata.tables["claim_verdicts"].columns.keys())
    assert "depends_on" not in cv_cols
    assert "cited_ev_ids" not in cv_cols

    vr_cols = set(Base.metadata.tables["verification_runs"].columns.keys())
    assert "run_source" not in vr_cols


def test_7_tables_and_cascade() -> None:
    """Create tables in PG, verify doc_seq monotonicity and FK ON DELETE CASCADE."""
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
