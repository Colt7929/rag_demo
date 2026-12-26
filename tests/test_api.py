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
                doc_stances=[RawDocStance(alias="E1", stance="SUPPORTS", applicability="applicable")],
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
async def test_handoff_prepares_once_and_runs_scoped_case(tmp_path, monkeypatch):
    from scripts import handoff

    docs, cases = handoff.load_pack()
    assert len(docs) == 8 and len(cases) == 12
    assert cases["C01"]["claim"] == cases["C02"]["claim"]
    assert cases["C08"]["groups"] == [["A", "B"], ["E"]]
    monkeypatch.setattr(handoff, "OUTPUT", tmp_path / "saved")
    engine, app, _ = _make_test_app(tmp_path)
    alias = None

    async def mock_complete(self, role, rendered, schema, **kwargs):
        nonlocal alias
        if role == "decomposer":
            data = DecomposeOutput(units=[AtomicUnit(item_text=cases["C01"]["claim"])])
        elif role == "verifier":
            evidence = rendered.messages[-1]["content"]
            assert "团队版" not in evidence
            alias = re.search(r"\[(E\d+)\][^\n]*20 MB", evidence)[1]
            data = VerifierOutput(verdict="SUPPORTED", doc_stances=[
                RawDocStance(alias=alias, stance="SUPPORTS", applicability="applicable")
            ])
        elif role == "synthesizer":
            data = SynthesizerOutput(
                answer_markdown=f"单文件上传上限为 20 MB [{alias}]。",
                referenced_quotes=[ReferencedQuote(alias=alias, quoted_span="单文件上传上限为 20 MB")],
            )
        elif role == "faithfulness_auditor":
            data = FaithfulnessAuditOutput(passed=True)
        else:
            raise AssertionError(role)
        return GatewayResult(data=data, model_id="mock", prompt_tokens=5, completion_tokens=5,
                             estimated_cost_cny=0, latency_ms=1, cache_hit=False, repaired=False)

    monkeypatch.setattr(_FakeGateway, "complete_json", mock_complete)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        pid = await handoff.resolve_docs(client, docs, True)
        assert pid == await handoff.resolve_docs(client, docs, True)
        assert pid == await handoff.resolve_docs(client, docs, False)
        assert len((await client.get("/api/documents")).json()) == len(docs)
        await handoff.run_one(client, pid, docs, cases["C01"])
    saved, = handoff.OUTPUT.glob("C01-*.json")
    detail = json.loads(saved.read_text(encoding="utf8"))
    assert detail["selected_doc_ids"] == [docs[k]["doc_id"] for k in ("A", "B")]
    assert detail["citations"][0]["ev_id"] == docs["B"]["ev_id"]
    engine.dispose()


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
                    assert env["payload"]["session_id"]
                    assert env["payload"]["turn_index"] == 1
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
        assert detail["session_id"] is not None
        assert detail["turn_index"] == 1
        assert detail["project_id"] is None
        assert detail["suggested_questions"] == []
        assert detail["citations"][0]["doc_deleted"] is False
        assert detail["verdicts"][0]["doc_stances"][0]["applicability"] == "applicable"
        assert detail["verdicts"][0]["execution_error"] is None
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

        # A known empty collection never enters the model call we intend to cancel.
        uploaded = await client.post(
            "/api/documents/upload",
            files={"file": ("cancel.txt", ("用于取消测试的文档。" * 10).encode(), "text/plain")},
        )
        assert uploaded.status_code == 202
        for _ in range(50):
            if (await client.get("/api/documents")).json()[0]["status"] == "READY":
                break
            await asyncio.sleep(0.05)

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


@pytest.mark.asyncio
async def test_project_crud_upload_and_doc_patch(tmp_path: Path) -> None:
    engine, app, _store = _make_test_app(tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_p = await client.post("/api/projects", json={"name": "培养方案", "description": "对比"})
        assert r_p.status_code == 201
        pid = r_p.json()["project_id"]
        assert (await client.post("/api/projects", json={"name": "培养方案"})).status_code == 409

        r_bad_up = await client.post(
            "/api/documents/upload",
            files={"file": ("x.txt", "内容足够长。" * 10, "text/plain")},
            data={"project_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert r_bad_up.status_code == 404
        assert r_bad_up.json()["error_code"] == "PROJECT_NOT_FOUND"

        r_up = await client.post(
            "/api/documents/upload",
            files={"file": ("p1.txt", "2025培养方案总学分160。".encode("utf-8") * 5, "text/plain")},
            data={"project_id": pid, "doc_version": "v1"},
        )
        assert r_up.status_code == 202
        did = r_up.json()["doc_id"]
        for _ in range(50):
            docs = (await client.get(f"/api/documents?project_id={pid}")).json()
            if docs and docs[0]["status"] == "READY":
                break
            await asyncio.sleep(0.05)
        assert len(docs) == 1 and docs[0]["project_id"] == pid
        assert (await client.get("/api/documents?project_id=unassigned")).json() == []
        assert (await client.get("/api/documents?project_id=bad-uuid")).status_code == 422

        projs = (await client.get("/api/projects")).json()
        assert projs[0]["doc_count"] == 1 and projs[0]["ready_doc_count"] == 1
        r_ren = await client.patch(f"/api/projects/{pid}", json={"name": "本科方案"})
        assert r_ren.status_code == 200 and r_ren.json()["name"] == "本科方案"
        r_null_name = await client.patch(f"/api/projects/{pid}", json={"name": None})
        assert r_null_name.status_code == 422
        assert r_null_name.json()["error_code"] == "INVALID_PROJECT_NAME"
        r_bad_fmt = await client.post(
            "/api/documents/upload",
            files={"file": ("z.txt", "内容足够长。" * 10, "text/plain")},
            data={"project_id": "bad-uuid"},
        )
        assert r_bad_fmt.status_code == 422
        assert r_bad_fmt.json()["error_code"] == "INVALID_PROJECT_ID"
        r_bad_dp = await client.patch(f"/api/documents/{did}", json={"project_id": "bad-uuid"})
        assert r_bad_dp.status_code == 422
        assert r_bad_dp.json()["error_code"] == "INVALID_PROJECT_ID"
        r_ws_dp = await client.patch(f"/api/documents/{did}", json={"project_id": "   "})
        assert r_ws_dp.status_code == 200 and r_ws_dp.json()["project_id"] is None
        assert (await client.patch(f"/api/documents/{did}", json={"project_id": pid})).status_code == 200

        r_dp = await client.patch(
            f"/api/documents/{did}",
            json={"doc_version": "v2", "effective_date": "2025-09-01"},
        )
        assert r_dp.status_code == 200 and r_dp.json()["status"] == "READY"
        assert r_dp.json()["doc_version"] == "v2" and r_dp.json()["effective_date"] == "2025-09-01"
        assert r_dp.json()["project_id"] == pid

        r_un = await client.patch(f"/api/documents/{did}", json={"project_id": None})
        assert r_un.status_code == 200 and r_un.json()["project_id"] is None
        assert len((await client.get("/api/documents?project_id=unassigned")).json()) == 1
        assert (await client.patch(f"/api/documents/{did}", json={"project_id": pid})).status_code == 200

        assert (await client.delete(f"/api/projects/{pid}")).status_code == 204
        unassigned = (await client.get("/api/documents?project_id=unassigned")).json()
        assert len(unassigned) == 1 and unassigned[0]["doc_id"] == did
        assert unassigned[0]["status"] == "READY"
    engine.dispose()


@pytest.mark.asyncio
async def test_sessions_busy_and_empty_project_scope(tmp_path: Path) -> None:
    started = asyncio.Event()
    gate = asyncio.Event()
    engine, app, _store = _make_test_app(tmp_path, started_event=started, gate_event=gate)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        empty_pid = (await client.post("/api/projects", json={"name": "空项目"})).json()["project_id"]
        other_pid = (await client.post("/api/projects", json={"name": "其他项目"})).json()["project_id"]
        r_up = await client.post(
            "/api/documents/upload",
            files={"file": ("o.txt", "其他文档内容总学分160。".encode("utf-8") * 5, "text/plain")},
            data={"project_id": other_pid},
        )
        other_did = r_up.json()["doc_id"]
        for _ in range(50):
            if (await client.get("/api/documents")).json()[0]["status"] == "READY":
                break
            await asyncio.sleep(0.05)

        async def _run_sse(payload: dict) -> dict:
            first_env = {}
            async with client.stream("POST", "/api/verify/stream", json=payload) as resp:
                assert resp.status_code == 200
                async for line in resp.aiter_lines():
                    if line.startswith("data: "):
                        env = json.loads(line[6:])
                        if not first_env:
                            first_env = env["payload"]
            return first_env

        # Turn 1 scoped to EMPTY project -> selected_doc_ids MUST be [], NOT None!
        t1_meta = await asyncio.wait_for(
            _run_sse({"user_input": "空项目核查？", "project_id": empty_pid}), timeout=5.0
        )
        assert not started.is_set()
        sessions = (await client.get(f"/api/sessions?project_id={empty_pid}")).json()
        assert len(sessions) == 1 and sessions[0]["turn_count"] == 1
        sid = sessions[0]["session_id"]

        assert t1_meta["session_id"] == sid and t1_meta["turn_index"] == 1
        d1 = (await client.get(f"/api/runs/{t1_meta['run_id']}")).json()
        assert d1["selected_doc_ids"] == []
        assert d1["project_id"] == empty_pid

        # Block a non-empty, explicitly scoped turn to test concurrent requests.
        scoped = {"session_id": sid, "selected_doc_ids": [other_did]}
        t2_task = asyncio.create_task(_run_sse({"user_input": "追问", **scoped}))
        await asyncio.wait_for(started.wait(), timeout=5.0)
        r_busy = await client.post(
            "/api/verify/stream",
            json={"user_input": "并发追问", "session_id": sid},
        )
        assert r_busy.status_code == 409
        assert r_busy.json()["error_code"] == "SESSION_BUSY"

        gate.set()
        t2_meta = await asyncio.wait_for(t2_task, timeout=5.0)
        assert t2_meta["turn_index"] == 2
        d2 = (await client.get(f"/api/runs/{t2_meta['run_id']}")).json()
        assert d2["selected_doc_ids"] == [other_did]

        detail = (await client.get(f"/api/sessions/{sid}")).json()
        assert [t["turn_index"] for t in detail["turns"]] == [1, 2]
        assert len((await client.get("/api/sessions?q=空项目")).json()) == 1
        assert (await client.get("/api/sessions?project_id=bad-uuid")).status_code == 422
        assert (await client.get("/api/sessions?project_id=unassigned")).json() == []
        r_bad_vs = await client.post(
            "/api/verify/stream", json={"user_input": "无效项目", "project_id": "bad-uuid"}
        )
        assert r_bad_vs.status_code == 422
        assert r_bad_vs.json()["error_code"] == "INVALID_PROJECT_ID"

        # Cancel active run -> immediate follow-up on same session MUST succeed (no 409)
        started.clear()
        gate.clear()
        t3_task = asyncio.create_task(_run_sse({"user_input": "可取消轮次", **scoped}))
        await asyncio.wait_for(started.wait(), timeout=5.0)
        runs_live = (await client.get("/api/runs")).json()
        rid3 = [r["run_id"] for r in runs_live if r["status"] == "RUNNING"][0]
        assert (await client.post(f"/api/runs/{rid3}/cancel")).json()["status"] == "CANCELLED"
        t4_task = asyncio.create_task(_run_sse({"user_input": "取消后立即追问", "session_id": sid}))
        await asyncio.sleep(0.05)
        gate.set()
        t4_meta = await asyncio.wait_for(t4_task, timeout=5.0)
        assert t4_meta["turn_index"] == 4
        await asyncio.wait_for(t3_task, timeout=5.0)

        # DELETE active run -> cancels task & releases session lock immediately
        started.clear()
        gate.clear()
        t5_task = asyncio.create_task(_run_sse({"user_input": "将被删除", **scoped}))
        await asyncio.wait_for(started.wait(), timeout=5.0)
        runs_live = (await client.get("/api/runs")).json()
        rid5 = [r["run_id"] for r in runs_live if r["status"] == "RUNNING"][0]
        assert (await client.delete(f"/api/runs/{rid5}")).status_code == 204
        t6_task = asyncio.create_task(_run_sse({"user_input": "删除后立即追问", "session_id": sid}))
        await asyncio.sleep(0.05)
        gate.set()
        t6_meta = await asyncio.wait_for(t6_task, timeout=5.0)
        assert t6_meta["turn_index"] == 5
        await asyncio.wait_for(t5_task, timeout=5.0)

        assert (await client.delete(f"/api/sessions/{sid}")).status_code == 204
        assert (await client.get(f"/api/sessions/{sid}")).status_code == 404
        assert (await client.get(f"/api/runs/{t1_meta['run_id']}")).status_code == 404
    engine.dispose()


@pytest.mark.asyncio
async def test_stale_running_recovered_on_startup(tmp_path: Path) -> None:
    from src.storage.models import ConversationSession, VerificationRun

    engine = create_db_engine(f"sqlite:///{tmp_path / 'stale.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    store = TriStore(
        session_factory=sf, chroma_dir=tmp_path / "chroma",
        bm25_path=tmp_path / "bm25" / "index.json",
        embedder=_FakeEmbedder(), reranker=_FakeReranker(), collection_name="stale_col",
    )
    app = create_app(
        session_factory=sf, store=store, retriever=HybridRetriever(store, sf),
        gateway=_FakeGateway(), init_on_startup=True,
    )
    with sf() as s:
        sess = ConversationSession(title="重启恢复测试")
        s.add(sess)
        s.flush()
        stale = VerificationRun(
            session_id=sess.session_id, turn_index=1,
            user_input="卡住的任务", status="RUNNING", pipeline_mode="full",
        )
        s.add(stale)
        s.commit()
        sid = str(sess.session_id)
        stale_id = stale.run_id

    async with app.router.lifespan_context(app):
        with sf() as s:
            row = s.get(VerificationRun, stale_id)
            assert row is not None
            assert row.status == "FAILED"
            assert row.error_message == "Server restarted"

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            async with client.stream(
                "POST", "/api/verify/stream",
                json={"user_input": "你好", "session_id": sid},
            ) as resp:
                assert resp.status_code == 200
                body = await resp.aread()
                assert b"event: run_created" in body
    engine.dispose()


@pytest.mark.asyncio
async def test_two_turn_sse_history_and_suggested_questions(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []

    class _TrackingGateway:
        async def complete_json(self, role, rendered, schema, **_kwargs):
            calls.append((role, rendered.messages[-1]["content"]))
            if role == "intent_router":
                data = IntentOutput(intent="QUESTION_VERIFY")
            elif role == "decomposer":
                data = DecomposeOutput(units=[AtomicUnit(item_text="总学分160学分。", item_type="claim")])
            elif role == "verifier":
                data = VerifierOutput(
                    verdict="SUPPORTED", rationale="ok",
                    doc_stances=[RawDocStance(alias="E1", stance="SUPPORTS", applicability="applicable")],
                )
            elif role == "synthesizer":
                data = SynthesizerOutput(
                    answer_markdown="**总学分为160学分 [E1]。**",
                    referenced_quotes=[ReferencedQuote(alias="E1", quoted_span="总学分为160学分")],
                    suggested_questions=["实践学分具体要求是多少？", "必修课占比有没有限制？"],
                )
            elif role == "faithfulness_auditor":
                data = FaithfulnessAuditOutput(passed=True)
            else:
                raise AssertionError(role)
            return GatewayResult(
                data=data, model_id="fake", prompt_tokens=10, completion_tokens=5,
                estimated_cost_cny=0.0001, latency_ms=1, cache_hit=False, repaired=False,
            )

    engine = create_db_engine(f"sqlite:///{tmp_path / 'two_turn.db'}")
    init_db(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    store = TriStore(
        session_factory=sf, chroma_dir=tmp_path / "chroma",
        bm25_path=tmp_path / "bm25" / "index.json",
        embedder=_FakeEmbedder(), reranker=_FakeReranker(), collection_name="two_turn_col",
    )
    app = create_app(
        session_factory=sf, store=store, retriever=HybridRetriever(store, sf),
        gateway=_TrackingGateway(), init_on_startup=False,
    )
    from src.core.retrieval.parser import parse_document
    await store.ingest_document(
        filename="plan.txt", file_type="txt", sha256="sha_2t_1",
        parsed=parse_document("2024版培养方案总学分为160学分。".encode("utf-8"), "txt"),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        async def _collect(payload: dict) -> tuple[dict, dict]:
            ev_meta, ev_done = {}, {}
            async with client.stream("POST", "/api/verify/stream", json=payload) as r:
                assert r.status_code == 200
                cur = None
                async for line in r.aiter_lines():
                    if line.startswith("event: "):
                        cur = line[7:]
                    elif line.startswith("data: "):
                        data = json.loads(line[6:])
                        if cur == "run_created":
                            ev_meta = data["payload"]
                        elif cur == "completed":
                            ev_done = data["payload"]
            return ev_meta, ev_done

        m1, d1 = await _collect({"user_input": "总学分是多少？"})
        sid = m1["session_id"]
        assert "历史已核查命题" not in dict(calls)["intent_router"]
        assert d1["suggested_questions"] == ["实践学分具体要求是多少？", "必修课占比有没有限制？"]
        calls.clear()
        m2, d2 = await _collect({"user_input": "那修业年限呢？", "session_id": sid})
        call_map = dict(calls)
        assert "历史已核查命题" in call_map["intent_router"] and "证据支持" in call_map["intent_router"]
        assert "历史已核查命题" in call_map["decomposer"] and "历史已核查命题" not in call_map["verifier"]
        assert "历史已核查命题" not in call_map["synthesizer"]
        assert "历史已核查命题" not in call_map["faithfulness_auditor"]
        assert d2["suggested_questions"] == ["实践学分具体要求是多少？", "必修课占比有没有限制？"]
        assert (await client.get(f"/api/runs/{m2['run_id']}")).json()["suggested_questions"] == d2["suggested_questions"]
        turns = (await client.get(f"/api/sessions/{sid}")).json()["turns"]
        assert [t["suggested_questions"] for t in turns] == [d1["suggested_questions"], d2["suggested_questions"]]
    engine.dispose()
