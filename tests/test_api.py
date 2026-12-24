"""API contract tests for REST endpoints, decoupled POST SSE, and doc_deleted."""

from __future__ import annotations

import asyncio
import io
import json
import re
from pathlib import Path

import httpx
import numpy as np
import pytest
from pypdf import PdfWriter
from sqlalchemy.orm import sessionmaker

from src.api.app import create_app
from src.core.gateway.model_gateway import GatewayResult
from src.core.orchestrator.schemas import (
    AtomicUnit,
    DecomposeOutput,
    FaithfulnessAuditOutput,
    IntentOutput,
    RawDocStance,
    ReferencedQuote,
    SynthesizerOutput,
    VerifierOutput,
)
from src.core.retrieval.retriever import HybridRetriever
from src.core.retrieval.store import TriStore
from src.storage.database import create_db_engine, init_db


class _FakeEmbedder:
    def encode(self, texts: list[str], normalize_embeddings: bool = True, show_progress_bar: bool = False):
        vecs = []
        for t in texts:
            v = np.ones(8, dtype=np.float32) + float(len(t) % 5) * 0.1
            vecs.append(v / np.linalg.norm(v))
        return np.array(vecs)


class _FakeReranker:
    def predict(self, pairs: list[list[str]]) -> list[float]:
        return [2.5 for _ in pairs]


def _blank_pdf_bytes() -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


class _FakeGateway:
    def __init__(
        self,
        delay_s: float = 0.0,
        started_event: asyncio.Event | None = None,
        gate_event: asyncio.Event | None = None,
    ) -> None:
        self.delay_s = delay_s
        self.started_event = started_event
        self.gate_event = gate_event

    async def complete_json(self, role, rendered, schema, **_kwargs):
        if self.started_event is not None:
            self.started_event.set()
        if self.gate_event is not None:
            await self.gate_event.wait()
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        if role == "intent_router":
            data = IntentOutput(intent="CLAIM_VERIFY")
        elif role == "decomposer":
            data = DecomposeOutput(units=[AtomicUnit(item_text="总学分160。", item_type="claim")])
        elif role == "verifier":
            data = VerifierOutput(
                verdict="SUPPORTED",
                doc_stances=[RawDocStance(alias="E1", stance="SUPPORTS")],
                rationale="ok",
            )
        elif role == "synthesizer":
            data = SynthesizerOutput(
                answer_markdown="总学分为160学分 [E1]。",
                referenced_quotes=[ReferencedQuote(alias="E1", quoted_span="总学分为160学分")],
            )
        elif role == "faithfulness_auditor":
            data = FaithfulnessAuditOutput(passed=True)
        else:
            raise AssertionError(f"Unexpected role {role}")
        return GatewayResult(
            data=data, model_id="fake", prompt_tokens=10, completion_tokens=5,
            estimated_cost_cny=0.0001, latency_ms=1, cache_hit=False, repaired=False,
        )


def _make_test_app(
    tmp_path: Path,
    delay_s: float = 0.0,
    started_event: asyncio.Event | None = None,
    gate_event: asyncio.Event | None = None,
):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'api.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "", tmp_path.name)[:40].strip("_-") or "t"
    store = TriStore(
        session_factory=sf,
        chroma_dir=tmp_path / "chroma",
        bm25_path=tmp_path / "bm25" / "index.json",
        embedder=_FakeEmbedder(),
        reranker=_FakeReranker(),
        collection_name=f"api_{safe_name}0",
    )
    retriever = HybridRetriever(store, sf)
    gw = _FakeGateway(delay_s=delay_s, started_event=started_event, gate_event=gate_event)
    app = create_app(
        session_factory=sf, store=store, retriever=retriever, gateway=gw, init_on_startup=False
    )
    return engine, app, store


@pytest.mark.asyncio
async def test_upload_validation_chunks_and_doc_deleted(tmp_path: Path) -> None:
    engine, app, store = _make_test_app(tmp_path)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Scanned PDF -> 422
        r_scan = await client.post(
            "/api/documents/upload",
            files={"file": ("scan.pdf", _blank_pdf_bytes(), "application/pdf")},
        )
        assert r_scan.status_code == 422
        assert r_scan.json()["error_code"] == "UNSUPPORTED_SCANNED_PDF"

        # Valid upload -> 202
        content = "2024版培养方案规定总学分为160学分，实践学分不少于32学分。" * 6
        r_ok = await client.post(
            "/api/documents/upload",
            files={"file": ("plan.txt", content.encode("utf-8"), "text/plain")},
            data={"doc_version": "v2024"},
        )
        assert r_ok.status_code == 202
        doc_id = r_ok.json()["doc_id"]

        # Duplicate sha256 -> 409
        r_dup = await client.post(
            "/api/documents/upload",
            files={"file": ("plan_copy.txt", content.encode("utf-8"), "text/plain")},
        )
        assert r_dup.status_code == 409
        assert r_dup.json()["detail"]["existing_doc_id"] == doc_id

        # Wait for background indexing task
        for _ in range(50):
            docs = (await client.get("/api/documents")).json()
            if docs[0]["status"] == "READY":
                break
            await asyncio.sleep(0.05)
        assert docs[0]["status"] == "READY"
        assert docs[0]["evidence_count"] >= 1

        # Chunks pagination sorted by (chunk_order, rel_start)
        chunks = (await client.get(f"/api/documents/{doc_id}/chunks?offset=0&limit=10")).json()
        assert chunks["total"] >= 1
        keys = [(c["chunk_order"], c["rel_start"]) for c in chunks["items"]]
        assert keys == sorted(keys)

        # POST SSE headers & first frame run_created
        run_id = None
        async with client.stream(
            "POST",
            "/api/verify/stream",
            json={"user_input": "总学分160。", "pipeline_mode": "full"},
        ) as resp:
            assert resp.status_code == 200
            assert "no-cache" in resp.headers.get("cache-control", "")
            assert resp.headers.get("x-accel-buffering") == "no"
            assert "gzip" not in resp.headers.get("content-encoding", "").lower()
            lines = []
            async for line in resp.aiter_lines():
                lines.append(line)
                if line.startswith("data: "):
                    env = json.loads(line[6:])
                    run_id = env["run_id"]
                    assert lines[-2] == "event: run_created"
                    break  # Simulate early disconnect right after run_created!

        assert run_id is not None
        # Wait and verify background run reached COMPLETED despite disconnect
        detail = None
        for _ in range(60):
            detail = (await client.get(f"/api/runs/{run_id}")).json()
            if detail["status"] == "COMPLETED":
                break
            await asyncio.sleep(0.05)
        assert detail is not None and detail["status"] == "COMPLETED"
        assert detail["citations"][0]["doc_deleted"] is False
        ev_id = detail["citations"][0]["ev_id"]

        # Context works before delete
        ctx_ok = await client.get(f"/api/documents/{doc_id}/context?ev_id={ev_id}")
        assert ctx_ok.status_code == 200

        # Cancelling an already-completed run must report COMPLETED, not CANCELLED
        c_done = await client.post(f"/api/runs/{run_id}/cancel")
        assert c_done.status_code == 200
        assert c_done.json()["status"] == "COMPLETED"

        # Corrupt PDF returns 422 INVALID_DOCUMENT instead of 500
        r_bad = await client.post(
            "/api/documents/upload",
            files={"file": ("broken.pdf", b"%PDF-1.4\ncorrupt", "application/pdf")},
        )
        assert r_bad.status_code == 422
        assert r_bad.json()["error_code"] == "INVALID_DOCUMENT"

        # model_preset='single' without single_model_id fails validation (422)
        r_model = await client.post(
            "/api/verify/stream",
            json={"user_input": "测试", "model_preset": "single"},
        )
        assert r_model.status_code == 422

        # Delete document -> doc_deleted dynamically true, context returns 404 DOC_DELETED
        assert (await client.delete(f"/api/documents/{doc_id}")).status_code == 204
        detail_after = (await client.get(f"/api/runs/{run_id}")).json()
        assert detail_after["citations"][0]["doc_deleted"] is True
        ctx_del = await client.get(f"/api/documents/{doc_id}/context?ev_id={ev_id}")
        assert ctx_del.status_code == 404
        assert ctx_del.json()["error_code"] == "DOC_DELETED"
    engine.dispose()


@pytest.mark.asyncio
async def test_explicit_cancel_and_system_endpoints(tmp_path: Path) -> None:
    started = asyncio.Event()
    gate = asyncio.Event()
    engine, app, _store = _make_test_app(
        tmp_path, started_event=started, gate_event=gate
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        models_resp = await client.get("/api/models")
        assert models_resp.status_code == 200
        assert len(models_resp.json()["models"]) >= 3

        health_resp = await client.get("/api/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["pg"] == "ok"

        async def _consume_stream() -> list[str]:
            lines: list[str] = []
            async with client.stream(
                "POST",
                "/api/verify/stream",
                json={"user_input": "测试取消。", "pipeline_mode": "full"},
            ) as resp:
                async for line in resp.aiter_lines():
                    if line:
                        lines.append(line)
            return lines

        stream_task = asyncio.create_task(_consume_stream())
        await asyncio.wait_for(started.wait(), timeout=5.0)
        runs = (await client.get("/api/runs")).json()
        assert len(runs) == 1 and runs[0]["status"] == "RUNNING"
        run_id = runs[0]["run_id"]

        cancel_resp = await client.post(f"/api/runs/{run_id}/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["status"] == "CANCELLED"
        lines = await asyncio.wait_for(stream_task, timeout=5.0)
        assert any("event: cancelled" == line for line in lines)
        detail = (await client.get(f"/api/runs/{run_id}")).json()
        assert detail["status"] == "CANCELLED"
    engine.dispose()
