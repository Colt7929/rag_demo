"""Hybrid retriever: BGE dense + BM25/jieba + RRF + Cross-Encoder + quota."""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np
from sqlalchemy.orm import Session, sessionmaker

from src.core.retrieval.store import TriStore, get_gpu_semaphore, tokenize_zh
from src.storage.repositories import get_evidence_by_ids, get_ready_doc_ids

RRF_K = 60
DENSE_TOP_N = 15
BM25_TOP_N = 15


def sigmoid(x: float) -> float:
    """Numerically stable sigmoid mapping Cross-Encoder logits to (0, 1)."""
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


@dataclass
class RetrievedCandidate:
    ev_id: str
    doc_id: str
    doc_name: str
    doc_version: Optional[str]
    effective_date: Optional[str]
    section_title: Optional[str]
    page_no: Optional[int]
    content: str
    dense_rank: Optional[int] = None
    bm25_rank: Optional[int] = None
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    filtered_reason: Optional[str] = None


    def to_trace_dict(self) -> dict[str, Any]:
        return {
            "ev_id": self.ev_id,
            "doc_id": self.doc_id,
            "doc_name": self.doc_name,
            "dense_rank": self.dense_rank,
            "bm25_rank": self.bm25_rank,
            "rrf_score": round(self.rrf_score, 5),
            "rerank_score": round(self.rerank_score, 4),
            "filtered_reason": self.filtered_reason,
        }


@dataclass
class RetrievalResult:
    candidates: list[RetrievedCandidate] = field(default_factory=list)
    trace_candidates: list[RetrievedCandidate] = field(default_factory=list)
    top_score: float = 0.0
    available_doc_count: int = 0


def apply_per_doc_quota(
    ranked: list[RetrievedCandidate],
    top_k: int = 5,
    per_doc_quota: Optional[int] = 3,
) -> tuple[list[RetrievedCandidate], list[RetrievedCandidate]]:
    """Select top_k candidates respecting per_doc_quota, tagging filtered items."""
    selected: list[RetrievedCandidate] = []
    doc_counts: dict[str, int] = {}
    for cand in ranked:
        if len(selected) >= top_k:
            if cand.filtered_reason is None:
                cand.filtered_reason = "top_k_cutoff"
            continue
        cnt = doc_counts.get(cand.doc_id, 0)
        if per_doc_quota is not None and cnt >= per_doc_quota:
            cand.filtered_reason = "per_doc_quota"
            continue
        cand.filtered_reason = None
        selected.append(cand)
        doc_counts[cand.doc_id] = cnt + 1
    return selected, ranked


class HybridRetriever:
    """Two-stage hybrid retriever backed by TriStore and PostgreSQL."""

    def __init__(self, store: TriStore, session_factory: sessionmaker[Session]) -> None:
        self._store = store
        self._sf = session_factory

    def _allowed_doc_ids(self, selected_doc_ids: Optional[list[str]]) -> list[str]:
        with self._sf() as session:
            ready = get_ready_doc_ids(session)
        if selected_doc_ids is None:
            return sorted(ready)
        wanted = {str(d) for d in selected_doc_ids}
        return sorted(ready & wanted)

    def _dense_search_sync(
        self, query: str, allowed_ids: list[str], top_n: int
    ) -> list[tuple[str, float]]:
        if not allowed_ids:
            return []
        q_vec = self._store._encode_texts([query])[0]
        where = (
            {"doc_id": allowed_ids[0]}
            if len(allowed_ids) == 1
            else {"doc_id": {"$in": allowed_ids}}
        )
        res = self._store._collection.query(
            query_embeddings=[q_vec],
            n_results=top_n,
            where=where,
            include=["distances"],
        )
        ids = (res.get("ids") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        return [(eid, max(0.0, 1.0 - float(dist))) for eid, dist in zip(ids, dists)]

    def _bm25_search_sync(
        self, query: str, allowed_set: set[str], top_n: int
    ) -> list[str]:
        snap = self._store.get_bm25_snapshot()
        if snap.retriever is None or not snap.ev_ids:
            return []
        q_tokens = tokenize_zh(query)
        if not q_tokens:
            return []
        # Exclude out-of-scope documents before top-k. They may occupy every global hit.
        mask = np.fromiter((d in allowed_set for d in snap.doc_ids), dtype=np.float32)
        k = min(top_n, int(mask.sum()))
        if not k:
            return []
        doc_idxs, scores = snap.retriever.retrieve(
            [q_tokens], k=k, weight_mask=mask, show_progress=False
        )
        out: list[str] = []
        for idx, score in zip(doc_idxs[0], scores[0]):
            if float(score) <= 0.0:
                continue
            i = int(idx)
            if snap.doc_ids[i] in allowed_set:
                out.append(snap.ev_ids[i])
                if len(out) >= top_n:
                    break
        return out


    def _rerank_sync(self, query: str, cands: list[RetrievedCandidate]) -> list[RetrievedCandidate]:
        if not cands:
            return []
        reranker = self._store.get_reranker()
        # Keep headings out of the verbatim source used for quoted spans and offsets.
        pairs = [
            [query, f"{c.section_title}\n{c.content}" if c.section_title else c.content]
            for c in cands
        ]
        lock = getattr(self._store, "_gpu_thread_lock", None)
        if lock is not None:
            with lock:
                raw_scores = reranker.predict(pairs)
        else:
            raw_scores = reranker.predict(pairs)
        for cand, raw in zip(cands, raw_scores):
            cand.rerank_score = sigmoid(float(raw))
        cands.sort(key=lambda c: c.rerank_score, reverse=True)
        return cands

    def _retrieve_sync(
        self,
        query: str,
        selected_doc_ids: Optional[list[str]],
        top_k: int,
        mode: str,
        per_doc_quota: Optional[int],
    ) -> RetrievalResult:
        allowed = self._allowed_doc_ids(selected_doc_ids)
        avail_count = len(allowed)
        if not allowed:
            return RetrievalResult(available_doc_count=0)
        dense_hits = self._dense_search_sync(
            query, allowed, top_k if mode == "b1_naive" else DENSE_TOP_N
        )
        bm25_hits = (
            [] if mode == "b1_naive" else self._bm25_search_sync(query, set(allowed), BM25_TOP_N)
        )
        fused: dict[str, dict[str, Any]] = {}
        for rank, (eid, sim) in enumerate(dense_hits, start=1):
            entry = fused.setdefault(
                eid, {"dense_rank": None, "bm25_rank": None, "rrf": 0.0, "sim": 0.0}
            )
            entry["dense_rank"] = rank
            entry["sim"] = sim
            entry["rrf"] += 1.0 / (RRF_K + rank)
        for rank, eid in enumerate(bm25_hits, start=1):
            entry = fused.setdefault(
                eid, {"dense_rank": None, "bm25_rank": None, "rrf": 0.0, "sim": 0.0}
            )
            entry["bm25_rank"] = rank
            entry["rrf"] += 1.0 / (RRF_K + rank)
        if not fused:
            return RetrievalResult(available_doc_count=avail_count)

        with self._sf() as session:
            pg_rows = get_evidence_by_ids(session, list(fused.keys()))
        cands: list[RetrievedCandidate] = []
        for eid, info in fused.items():
            row = pg_rows.get(eid)
            if row is None:
                continue
            cands.append(
                RetrievedCandidate(
                    ev_id=row["ev_id"], doc_id=row["doc_id"], doc_name=row["doc_name"],
                    doc_version=row["doc_version"], effective_date=row["effective_date"],
                    section_title=row["section_title"], page_no=row["page_no"],
                    content=row["content"], dense_rank=info["dense_rank"],
                    bm25_rank=info["bm25_rank"], rrf_score=info["rrf"],
                    rerank_score=info["sim"],
                )
            )
        if not cands:
            return RetrievalResult(available_doc_count=avail_count)
        if mode == "b1_naive":
            cands.sort(key=lambda c: c.rerank_score, reverse=True)
            selected, traced = apply_per_doc_quota(cands, top_k=top_k, per_doc_quota=None)
        else:
            cands.sort(key=lambda c: c.rrf_score, reverse=True)
            cands = self._rerank_sync(query, cands[: max(top_k * 4, 20)])
            selected, traced = apply_per_doc_quota(cands, top_k=top_k, per_doc_quota=per_doc_quota)
        top_score = selected[0].rerank_score if selected else 0.0
        return RetrievalResult(
            candidates=selected,
            trace_candidates=traced,
            top_score=top_score,
            available_doc_count=avail_count,
        )

    async def retrieve(
        self,
        query: str,
        selected_doc_ids: Optional[list[str]] = None,
        top_k: int = 5,
        mode: str = "hybrid",
        per_doc_quota: Optional[int] = 3,
    ) -> RetrievalResult:
        """Async non-blocking retrieval guarded by shared gpu_semaphore."""
        async with get_gpu_semaphore():
            return await asyncio.to_thread(
                self._retrieve_sync, query, selected_doc_ids, top_k, mode, per_doc_quota
            )

    async def rerank_merged(
        self,
        query: str,
        cands: list[RetrievedCandidate],
        top_k: int = 5,
        per_doc_quota: Optional[int] = 3,
    ) -> RetrievalResult:
        """Deduplicate merged CRAG rounds by ev_id, rerank, and apply quota."""
        dedup: dict[str, RetrievedCandidate] = {}
        for c in cands:
            prev = dedup.get(c.ev_id)
            if prev is None or c.rrf_score > prev.rrf_score:
                dedup[c.ev_id] = c
        merged = list(dedup.values())
        async with get_gpu_semaphore():
            ranked = await asyncio.to_thread(self._rerank_sync, query, merged)
        selected, traced = apply_per_doc_quota(ranked, top_k=top_k, per_doc_quota=per_doc_quota)
        top_score = selected[0].rerank_score if selected else 0.0
        return RetrievalResult(candidates=selected, trace_candidates=traced, top_score=top_score)
