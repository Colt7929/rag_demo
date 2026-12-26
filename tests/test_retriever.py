"""Tests for TriStore and HybridRetriever using isolated SQLite + Chroma temp dirs."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from sqlalchemy.orm import sessionmaker

from src.core.retrieval.parser import parse_document
from src.core.retrieval.retriever import HybridRetriever, apply_per_doc_quota, sigmoid
from src.core.retrieval.store import TriStore, tokenize_zh
from src.storage.database import create_db_engine, init_db
from src.storage.models import Document


class FakeEmbedder:
    def encode(self, texts: list[str], normalize_embeddings: bool = True, show_progress_bar: bool = False):
        vecs = []
        for t in texts:
            v = np.zeros(8, dtype=np.float32)
            for i, ch in enumerate(t):
                v[i % 8] += ord(ch) % 13 + 1.0
            norm = float(np.linalg.norm(v)) or 1.0
            vecs.append(v / norm if normalize_embeddings else v)
        return np.array(vecs)


class FakeReranker:
    def predict(self, pairs: list[list[str]]) -> list[float]:
        scores = []
        for q, d in pairs:
            overlap = sum(1 for tok in tokenize_zh(q) if tok in d.lower())
            scores.append(float(overlap * 1.5 - 0.5))
        return scores


class FailingChromaCollection:
    def upsert(self, **_kwargs) -> None:
        raise RuntimeError("simulated chroma failure")

    def delete(self, **_kwargs) -> None:
        pass

    def get(self, **_kwargs) -> dict:
        return {"ids": []}


class FailingChromaClient:
    def get_or_create_collection(self, **_kwargs):
        return FailingChromaCollection()


def _setup_store(tmp_path: Path, *, chroma_client=None, col_name: str = "test_col"):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    store = TriStore(
        session_factory=sf,
        chroma_dir=tmp_path / "chroma",
        bm25_path=tmp_path / "bm25" / "index.json",
        embedder=FakeEmbedder(),
        reranker=FakeReranker(),
        chroma_client=chroma_client,
        collection_name=col_name,
    )
    return engine, sf, store


def test_nested_headings_supply_context_without_changing_source() -> None:
    text = "# 2024版\n## 本科\n学分160。\n## 硕士\n学分42。\n# 附件\n说明。"
    sections = parse_document(text.encode(), "md").sections
    assert [(s.section_title, s.text) for s in sections] == [
        ("2024版 > 本科", "学分160。"), ("2024版 > 硕士", "学分42。"), ("附件", "说明。"),
    ]


def test_bm25_masks_out_of_scope_before_ranking(tmp_path: Path) -> None:
    engine, _, store = _setup_store(tmp_path, chroma_client=FailingChromaClient())
    snap = store._build_bm25_snapshot(
        [str(i) for i in range(6)], ["other"] * 5 + ["allowed"],
        [["学分"] * 5] * 5 + [["学分", "要求", "本科"]],
    )
    with patch.object(store, "get_bm25_snapshot", return_value=snap):
        retriever = HybridRetriever(store, None)
        assert retriever._bm25_search_sync("学分", {"allowed"}, 1) == ["5"]
        assert retriever._bm25_search_sync("学分", {"absent"}, 1) == []
    engine.dispose()


def test_jieba_tokenization_and_sigmoid() -> None:
    toks = tokenize_zh("2024版培养方案总学分为160学分。")
    assert "培养" in toks or "培养方案" in toks
    assert "学分" in toks
    assert abs(sigmoid(0.0) - 0.5) < 1e-9
    assert 0.99 < sigmoid(10.0) < 1.0
    assert 0.0 < sigmoid(-10.0) < 0.01


@pytest.mark.asyncio
async def test_ingest_failure_marks_failed_and_no_bm25_pollution(tmp_path: Path) -> None:
    engine, sf, store = _setup_store(tmp_path, chroma_client=FailingChromaClient())
    parsed = parse_document("毕业总学分要求160学分，实践学分32学分。".encode("utf-8"), "txt")
    with pytest.raises(RuntimeError, match="simulated chroma failure"):
        await store.ingest_document(
            filename="fail.txt", file_type="txt", sha256="sha_fail_1", parsed=parsed
        )
    with sf() as s:
        doc = s.query(Document).filter_by(sha256="sha_fail_1").one()
        assert doc.status == "FAILED"
    assert store.get_bm25_snapshot().ev_ids == []
    engine.dispose()


@pytest.mark.asyncio
async def test_hybrid_retrieve_quota_delete_and_reconcile(tmp_path: Path) -> None:
    engine, sf, store = _setup_store(tmp_path, col_name="hybrid_test")
    # Doc 1 has 5 chunks matching "学分" to trigger per_doc_quota=3
    doc1_body = "\n\n".join(
        f"第{i}条规定：本科生毕业总学分为160学分，第{i}部分实践学分不少于32学分。"
        + "补充说明本条规定适用于2024级全体全日制本科学生，必须严格执行相关培养要求。" * 4
        for i in range(1, 6)
    )
    doc2_body = "2022版培养方案规定：本科生毕业总学分为165学分，实践教学学分为30学分。"
    p1 = parse_document(doc1_body.encode("utf-8"), "txt")
    p2 = parse_document(doc2_body.encode("utf-8"), "txt")

    d1 = await store.ingest_document(filename="v2024.txt", file_type="txt", sha256="s1", parsed=p1)
    d2 = await store.ingest_document(filename="v2022.txt", file_type="txt", sha256="s2", parsed=p2)

    retriever = HybridRetriever(store, sf)
    orig_to_thread = asyncio.to_thread
    called = {"count": 0}

    async def spy_to_thread(fn, *args, **kwargs):
        called["count"] += 1
        return await orig_to_thread(fn, *args, **kwargs)

    with patch("src.core.retrieval.retriever.asyncio.to_thread", side_effect=spy_to_thread):
        res = await retriever.retrieve(
            "毕业总学分要求", selected_doc_ids=None, top_k=5, mode="hybrid", per_doc_quota=3
        )
    assert called["count"] == 1
    assert len(res.candidates) <= 5
    d1_count = sum(1 for c in res.candidates if c.doc_id == str(d1))
    assert d1_count <= 3
    if len(res.trace_candidates) > len(res.candidates):
        assert any(c.filtered_reason == "per_doc_quota" for c in res.trace_candidates)
    assert all(0.0 < c.rerank_score < 1.0 for c in res.candidates)

    # Simulate BM25 drift and verify startup reconciliation rebuilds it
    store._bm25_path.write_text("{}", encoding="utf-8")
    store._load_bm25_from_disk()
    assert store.get_bm25_snapshot().ev_ids == []
    stats = await store.reconcile_on_startup()
    assert stats["bm25_rebuilt"] > 0

    # Empty explicit scope reports available_doc_count == 0
    res_empty = await retriever.retrieve("2022版培养方案", selected_doc_ids=[], top_k=5, mode="hybrid")
    assert res_empty.available_doc_count == 0 and res_empty.candidates == []

    # Delete d2 and verify it is excluded from subsequent retrievals
    assert await store.delete_document(d2) is True
    res2 = await retriever.retrieve("2022版培养方案", top_k=5, mode="hybrid")
    assert res2.available_doc_count == 1
    assert all(c.doc_id != str(d2) for c in res2.candidates)
    engine.dispose()


def test_apply_per_doc_quota_tags_filtered_reason() -> None:
    from src.core.retrieval.retriever import RetrievedCandidate

    cands = [
        RetrievedCandidate(
            ev_id=f"D1_P001_S00{i}", doc_id="doc-1", doc_name="a.md",
            doc_version=None, effective_date=None, section_title=None,
            page_no=None, content=f"text {i}", rerank_score=0.9 - i * 0.05,
        )
        for i in range(1, 5)
    ] + [
        RetrievedCandidate(
            ev_id="D2_P001_S001", doc_id="doc-2", doc_name="b.md",
            doc_version=None, effective_date=None, section_title=None,
            page_no=None, content="other doc", rerank_score=0.5,
        )
    ]
    selected, traced = apply_per_doc_quota(cands, top_k=4, per_doc_quota=3)
    assert [c.ev_id for c in selected] == [
        "D1_P001_S001", "D1_P001_S002", "D1_P001_S003", "D2_P001_S001"
    ]
    dropped = [c for c in traced if c.ev_id == "D1_P001_S004"][0]
    assert dropped.filtered_reason == "per_doc_quota"


@pytest.mark.asyncio
async def test_index_failure_after_bm25_rolls_back_chroma_and_bm25(tmp_path: Path) -> None:
    engine, sf, store = _setup_store(tmp_path, col_name="rollback_col")
    parsed = parse_document("毕业总学分要求160学分，实践学分32学分。".encode("utf-8"), "txt")
    doc_id, _parents, evs = store.create_document_record(
        filename="rb.txt", file_type="txt", sha256="sha_rb_1", parsed=parsed
    )
    orig_update = store._update_doc_status

    def fail_on_ready(did, **kwargs):
        if kwargs.get("status") == "READY":
            raise RuntimeError("simulated ready update failure")
        return orig_update(did, **kwargs)

    with patch.object(store, "_update_doc_status", side_effect=fail_on_ready):
        with pytest.raises(RuntimeError, match="simulated ready update failure"):
            await store.index_document(doc_id, evs)

    with sf() as s:
        assert s.get(Document, doc_id).status == "FAILED"
    assert store.get_bm25_snapshot().ev_ids == []
    assert store._collection.get(include=[])["ids"] == []
    engine.dispose()
