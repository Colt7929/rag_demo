"""PG-1 tri-store: PostgreSQL source of truth + Chroma vectors + bm25s/jieba."""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import re
import threading
import uuid
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import bm25s
import chromadb
import jieba
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.config import get_settings
from src.core.retrieval.chunker import EvidenceChunkData, ParentChunkData, chunk_document
from src.core.retrieval.parser import ParsedDocument
from src.storage.models import Document, EvidenceChunk, ParentChunk

# Global shared GPU semaphore (RTX 4060 8 GB: single concurrent GPU task)
_LOOP_GPU_SEMAPHORES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)
gpu_semaphore = asyncio.Semaphore(1)


def get_gpu_semaphore() -> asyncio.Semaphore:
    """Return a per-event-loop Semaphore(1) safe across pytest-asyncio loops."""
    loop = asyncio.get_running_loop()
    sem = _LOOP_GPU_SEMAPHORES.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(1)
        _LOOP_GPU_SEMAPHORES[loop] = sem
    return sem

_TOKEN_FILTER_RE = re.compile(r"^[\s\W_]+$", re.UNICODE)
_LOGGER = logging.getLogger(__name__)


def _resolve_chroma_path(chroma_dir: Path) -> str:
    """Return an ASCII-safe path for Chroma hnswlib on Windows when possible."""
    resolved = chroma_dir.resolve()
    raw = str(resolved)
    if os.name != "nt" or raw.isascii():
        return raw
    try:
        rel = os.path.relpath(resolved, Path.cwd().resolve())
        if rel.isascii():
            return rel
    except ValueError:
        pass
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(raw, buf, 1024)
        if n > 0 and buf.value.isascii():
            return buf.value
    except Exception:
        pass
    _LOGGER.warning("Chroma path contains non-ASCII chars; hnswlib may fail: %s", raw)
    return raw


def tokenize_zh(text: str) -> list[str]:
    """Tokenize Chinese/mixed text with jieba for BM25 indexing and querying."""
    if not text:
        return []
    tokens = []
    for tok in jieba.lcut_for_search(text.lower()):
        t = tok.strip()
        if t and not _TOKEN_FILTER_RE.match(t):
            tokens.append(t)
    return tokens


@dataclass(frozen=True)
class _BM25Snapshot:
    retriever: Optional[bm25s.BM25]
    ev_ids: list[str]
    doc_ids: list[str]
    tokens_list: list[list[str]]


class TriStore:
    """Coordinates PostgreSQL, Chroma vector index, and CoW BM25 index."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        chroma_dir: Path,
        bm25_path: Path,
        *,
        models_cache_dir: Optional[Path] = None,
        embed_model_name: Optional[str] = None,
        reranker_model_name: Optional[str] = None,
        device: Optional[str] = None,
        embed_batch_size: int = 16,
        embedder: Any = None,
        reranker: Any = None,
        chroma_client: Any = None,
        collection_name: str = "evidence_vectors",
    ) -> None:
        settings = get_settings()
        self._sf = session_factory
        self._chroma_dir = Path(chroma_dir)
        self._bm25_path = Path(bm25_path)
        self._models_cache_dir = Path(models_cache_dir or settings.resolve_path(settings.models_cache_dir))
        self._embed_model_name = embed_model_name or settings.embed_model_name
        self._reranker_model_name = reranker_model_name or settings.reranker_model_name
        self._device = device or settings.model_device
        self._batch_size = embed_batch_size

        self._chroma_dir.mkdir(parents=True, exist_ok=True)
        self._bm25_path.parent.mkdir(parents=True, exist_ok=True)
        self._collection_name = collection_name
        chroma_path = _resolve_chroma_path(self._chroma_dir)
        self._chroma = chroma_client or chromadb.PersistentClient(path=chroma_path)
        self._collection = self._chroma.get_or_create_collection(
            name=collection_name, metadata={"hnsw:space": "cosine"}
        )
        self._embedder = embedder
        self._reranker = reranker
        self._model_lock = threading.Lock()
        self._gpu_thread_lock = threading.Lock()
        self._bm25_lock = threading.RLock()
        self._bm25_rebuild_lock = threading.Lock()
        self._bm25_snap = _BM25Snapshot(None, [], [], [])
        self._load_bm25_from_disk()


    def _has_local_hf_snapshot(self, model_name: str) -> bool:
        model_dir = self._models_cache_dir / f"models--{model_name.replace('/', '--')}"
        return (model_dir / "refs" / "main").exists()

    def _resolve_device(self) -> str:
        if self._device == "cuda":
            import torch
            return "cuda" if torch.cuda.is_available() else "cpu"
        return self._device

    def get_embedder(self) -> Any:
        if self._embedder is None:
            with self._model_lock:
                if self._embedder is None:
                    os.environ.setdefault("HF_ENDPOINT", get_settings().hf_endpoint)
                    os.environ.setdefault("HF_HOME", str(self._models_cache_dir))
                    os.environ.setdefault("HF_HUB_CACHE", str(self._models_cache_dir))
                    self._models_cache_dir.mkdir(parents=True, exist_ok=True)
                    from sentence_transformers import SentenceTransformer
                    local_only = self._has_local_hf_snapshot(self._embed_model_name)
                    self._embedder = SentenceTransformer(
                        self._embed_model_name,
                        device=self._resolve_device(),
                        cache_folder=str(self._models_cache_dir),
                        local_files_only=local_only,
                    )
        return self._embedder

    def get_reranker(self) -> Any:
        if self._reranker is None:
            with self._model_lock:
                if self._reranker is None:
                    os.environ.setdefault("HF_ENDPOINT", get_settings().hf_endpoint)
                    os.environ.setdefault("HF_HOME", str(self._models_cache_dir))
                    os.environ.setdefault("HF_HUB_CACHE", str(self._models_cache_dir))
                    self._models_cache_dir.mkdir(parents=True, exist_ok=True)
                    import torch
                    from sentence_transformers import CrossEncoder
                    local_only = self._has_local_hf_snapshot(self._reranker_model_name)
                    self._reranker = CrossEncoder(
                        self._reranker_model_name,
                        device=self._resolve_device(),
                        cache_folder=str(self._models_cache_dir),
                        local_files_only=local_only,
                        activation_fn=torch.nn.Identity(),
                    )
        return self._reranker

    def is_embedder_loaded(self) -> bool:
        return self._embedder is not None

    def is_reranker_loaded(self) -> bool:
        return self._reranker is not None


    def _build_bm25_snapshot(
        self, ev_ids: list[str], doc_ids: list[str], tokens_list: list[list[str]]
    ) -> _BM25Snapshot:
        if not ev_ids:
            return _BM25Snapshot(None, [], [], [])
        safe_tokens = [toks if toks else ["_empty_"] for toks in tokens_list]
        retriever = bm25s.BM25()
        retriever.index(safe_tokens, show_progress=False)
        return _BM25Snapshot(retriever, list(ev_ids), list(doc_ids), safe_tokens)

    def _load_bm25_from_disk(self) -> None:
        if not self._bm25_path.exists():
            return
        try:
            data = json.loads(self._bm25_path.read_text(encoding="utf-8"))
            snap = self._build_bm25_snapshot(
                data.get("ev_ids", []),
                data.get("doc_ids", []),
                data.get("tokens_list", []),
            )
            with self._bm25_lock:
                self._bm25_snap = snap
        except Exception:
            with self._bm25_lock:
                self._bm25_snap = _BM25Snapshot(None, [], [], [])

    def _persist_bm25_snapshot(self, snap: _BM25Snapshot) -> None:
        self._bm25_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._bm25_path.with_name(
            f"{self._bm25_path.stem}.{uuid.uuid4().hex}.tmp"
        )
        payload = {
            "ev_ids": snap.ev_ids,
            "doc_ids": snap.doc_ids,
            "tokens_list": snap.tokens_list,
        }
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._bm25_path)

    def get_bm25_snapshot(self) -> _BM25Snapshot:
        with self._bm25_lock:
            return self._bm25_snap

    def _encode_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        embedder = self.get_embedder()
        vecs: list[list[float]] = []
        with self._gpu_thread_lock:
            for i in range(0, len(texts), self._batch_size):
                batch = texts[i : i + self._batch_size]
                arr = embedder.encode(
                    batch, normalize_embeddings=True, show_progress_bar=False
                )
                vecs.extend([v.tolist() if hasattr(v, "tolist") else list(v) for v in arr])
        return vecs

    def warmup_models_sync(self) -> None:
        """Preload embedder and reranker into GPU/CPU memory once."""
        self.get_embedder()
        self.get_reranker()


    def rebuild_bm25_sync(self, *, include_doc_id: Optional[uuid.UUID] = None) -> int:
        """Rebuild BM25 strictly from READY PG docs (optionally plus one pending doc)."""
        with self._bm25_rebuild_lock:
            with self._sf() as session:
                cond = Document.status == "READY"
                if include_doc_id is not None:
                    cond = cond | (
                        (Document.doc_id == include_doc_id) & (Document.status == "INDEXING")
                    )
                rows = session.execute(
                    select(EvidenceChunk.ev_id, EvidenceChunk.doc_id, EvidenceChunk.content)
                    .join(Document, EvidenceChunk.doc_id == Document.doc_id)
                    .where(cond)
                ).all()
            ev_ids = [r[0] for r in rows]
            doc_ids = [str(r[1]) for r in rows]
            tokens_list = [tokenize_zh(r[2]) for r in rows]
            new_snap = self._build_bm25_snapshot(ev_ids, doc_ids, tokens_list)
            with self._bm25_lock:
                self._bm25_snap = new_snap
            self._persist_bm25_snapshot(new_snap)
            return len(ev_ids)

    def create_document_record(
        self,
        *,
        filename: str,
        file_type: str,
        sha256: str,
        parsed: ParsedDocument,
        doc_version: Optional[str] = None,
        effective_date: Optional[str] = None,
        project_id: Optional[uuid.UUID] = None,
    ) -> tuple[uuid.UUID, list[ParentChunkData], list[EvidenceChunkData]]:
        """Phase 1: Persist document (INDEXING) and 3-level chunks to PG."""
        clean_filename = filename.replace("\x00", "")
        clean_version = doc_version.replace("\x00", "") if doc_version is not None else None
        clean_date = effective_date.replace("\x00", "") if effective_date is not None else None
        with self._sf() as session:
            doc = Document(
                filename=clean_filename,
                file_type=file_type,
                sha256=sha256,
                doc_version=clean_version,
                effective_date=clean_date,
                project_id=project_id,
                status="INDEXING",
                index_stage="chunking",
                index_progress=20,
                char_count=parsed.char_count,
            )
            session.add(doc)
            session.flush()
            doc_id = doc.doc_id
            doc_seq = doc.doc_seq
            parents, evs = chunk_document(doc_seq, parsed)
            for p in parents:
                session.add(
                    ParentChunk(
                        parent_id=p.parent_id, doc_id=doc_id,
                        section_title=p.section_title, page_no=p.page_no,
                        chunk_order=p.chunk_order, content=p.content,
                        char_start=p.char_start, char_end=p.char_end,
                    )
                )
            session.flush()
            for e in evs:
                session.add(
                    EvidenceChunk(
                        ev_id=e.ev_id, parent_id=e.parent_id, doc_id=doc_id,
                        rel_start=e.rel_start, rel_end=e.rel_end, content=e.content,
                    )
                )
            session.commit()
        return doc_id, parents, evs


    def _update_doc_status(
        self,
        doc_id: uuid.UUID,
        *,
        status: str,
        index_stage: str,
        index_progress: int,
        error_message: Optional[str] = None,
    ) -> None:
        with self._sf() as session:
            doc = session.get(Document, doc_id)
            if doc is None:
                return
            doc.status = status
            doc.index_stage = index_stage
            doc.index_progress = index_progress
            doc.error_message = error_message
            session.commit()

    def _upsert_chroma_sync(self, doc_id: uuid.UUID, evs: list[EvidenceChunkData]) -> None:
        if not evs:
            return
        texts = [e.content for e in evs]
        vecs = self._encode_texts(texts)
        ids = [e.ev_id for e in evs]
        metas = [{"doc_id": str(doc_id)} for _ in evs]
        self._collection.upsert(ids=ids, embeddings=vecs, metadatas=metas)

    def _is_doc_indexing(self, doc_id: uuid.UUID) -> bool:
        with self._sf() as session:
            doc = session.get(Document, doc_id)
            return doc is not None and doc.status == "INDEXING"

    async def index_document(self, doc_id: uuid.UUID, evs: list[EvidenceChunkData]) -> None:
        """Phase 2: GPU-locked embedding upsert -> BM25 rebuild -> mark READY."""
        chroma_upserted = False
        bm25_included = False
        try:
            if not self._is_doc_indexing(doc_id):
                return
            self._update_doc_status(
                doc_id, status="INDEXING", index_stage="embedding", index_progress=45
            )
            async with get_gpu_semaphore():
                if not self._is_doc_indexing(doc_id):
                    return
                await asyncio.to_thread(self._upsert_chroma_sync, doc_id, evs)
                chroma_upserted = True
            if not self._is_doc_indexing(doc_id):
                await asyncio.to_thread(self._collection.delete, where={"doc_id": str(doc_id)})
                return
            self._update_doc_status(
                doc_id, status="INDEXING", index_stage="bm25", index_progress=80
            )
            await asyncio.to_thread(self.rebuild_bm25_sync, include_doc_id=doc_id)
            bm25_included = True
            if not self._is_doc_indexing(doc_id):
                await asyncio.to_thread(self._collection.delete, where={"doc_id": str(doc_id)})
                await asyncio.to_thread(self.rebuild_bm25_sync)
                return
            self._update_doc_status(
                doc_id, status="READY", index_stage="done", index_progress=100
            )
        except Exception as exc:
            try:
                self._update_doc_status(
                    doc_id,
                    status="FAILED",
                    index_stage="failed",
                    index_progress=0,
                    error_message=str(exc)[:1000],
                )
            except Exception:
                pass
            if chroma_upserted:
                try:
                    await asyncio.to_thread(
                        self._collection.delete, where={"doc_id": str(doc_id)}
                    )
                except Exception:
                    pass
            if bm25_included:
                try:
                    await asyncio.to_thread(self.rebuild_bm25_sync)
                except Exception:
                    pass
            raise


    async def ingest_document(
        self,
        *,
        filename: str,
        file_type: str,
        sha256: str,
        parsed: ParsedDocument,
        doc_version: Optional[str] = None,
        effective_date: Optional[str] = None,
    ) -> uuid.UUID:
        doc_id, _parents, evs = self.create_document_record(
            filename=filename,
            file_type=file_type,
            sha256=sha256,
            parsed=parsed,
            doc_version=doc_version,
            effective_date=effective_date,
        )
        await self.index_document(doc_id, evs)
        return doc_id

    async def delete_document(self, doc_id: uuid.UUID) -> bool:
        """Reverse delete: mark DELETING -> delete Chroma -> delete PG -> rebuild BM25."""
        with self._sf() as session:
            doc = session.get(Document, doc_id)
            if doc is None:
                return False
            doc.status = "DELETING"
            doc.index_stage = "deleting"
            session.commit()

        await asyncio.to_thread(
            self._collection.delete, where={"doc_id": str(doc_id)}
        )
        with self._sf() as session:
            doc = session.get(Document, doc_id)
            if doc is not None:
                session.delete(doc)
                session.commit()

        await asyncio.to_thread(self.rebuild_bm25_sync)
        return True


    def _reconcile_sync(self) -> dict[str, int]:
        with self._sf() as session:
            rows = session.execute(
                select(EvidenceChunk.ev_id, EvidenceChunk.doc_id, EvidenceChunk.content)
                .join(Document, EvidenceChunk.doc_id == Document.doc_id)
                .where(Document.status == "READY")
            ).all()
        pg_map = {r[0]: (str(r[1]), r[2]) for r in rows}
        pg_ids = set(pg_map.keys())

        existing = self._collection.get(include=[])
        chroma_ids = set(existing.get("ids") or [])
        missing_in_chroma = sorted(pg_ids - chroma_ids)
        orphans_in_chroma = sorted(chroma_ids - pg_ids)

        if orphans_in_chroma:
            self._collection.delete(ids=orphans_in_chroma)
        if missing_in_chroma:
            texts = [pg_map[eid][1] for eid in missing_in_chroma]
            vecs = self._encode_texts(texts)
            metas = [{"doc_id": pg_map[eid][0]} for eid in missing_in_chroma]
            self._collection.upsert(ids=missing_in_chroma, embeddings=vecs, metadatas=metas)

        bm25_rebuilt = 0
        if set(self.get_bm25_snapshot().ev_ids) != pg_ids:
            bm25_rebuilt = self.rebuild_bm25_sync()
        return {
            "chroma_added": len(missing_in_chroma),
            "chroma_removed": len(orphans_in_chroma),
            "bm25_rebuilt": bm25_rebuilt,
        }

    def rebuild_chroma_from_pg(self) -> int:
        """Drop and recreate the Chroma collection strictly from READY PG chunks."""
        try:
            self._chroma.delete_collection(name=self._collection_name)
        except Exception:
            pass
        self._collection = self._chroma.get_or_create_collection(
            name=self._collection_name, metadata={"hnsw:space": "cosine"}
        )
        with self._sf() as session:
            rows = session.execute(
                select(EvidenceChunk.ev_id, EvidenceChunk.doc_id, EvidenceChunk.content)
                .join(Document, EvidenceChunk.doc_id == Document.doc_id)
                .where(Document.status == "READY")
            ).all()
        if not rows:
            return 0
        ids = [r[0] for r in rows]
        metas = [{"doc_id": str(r[1])} for r in rows]
        texts = [r[2] for r in rows]
        vecs = self._encode_texts(texts)
        step = 200
        for i in range(0, len(ids), step):
            self._collection.upsert(
                ids=ids[i : i + step],
                embeddings=vecs[i : i + step],
                metadatas=metas[i : i + step],
            )
        return int(self._collection.count())

    async def reconcile_on_startup(self) -> dict[str, int]:
        """Heal BM25 and Chroma drift against PostgreSQL READY documents."""
        async with get_gpu_semaphore():
            return await asyncio.to_thread(self._reconcile_sync)
