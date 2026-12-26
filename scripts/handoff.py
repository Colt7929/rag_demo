"""Prepare synthetic fixtures or run one explicit localhost test. Default is offline."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from uuid import UUID

import httpx

from scripts.score_evidence import score_unit
from src.core.retrieval.chunker import chunk_document
from src.core.retrieval.parser import parse_document

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "docs/thesis/dev-set"
OUTPUT = ROOT / "data/eval_outputs/handoff"
PROJECT = "毕设联调 · 合成样例 01"


def load_pack():
    pack = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
    docs = pack["documents"]
    for idx, doc in enumerate(docs.values(), 1):
        raw = (FIXTURES / "sources" / doc["file"]).read_text(encoding="utf-8").encode()
        parents, evs = chunk_document(idx, parse_document(raw, "md"))
        if len(parents) != 1 or len(evs) != 1 or " > " not in (parents[0].section_title or ""):
            raise ValueError(f"Expected one nested section and one evidence ID in {doc['file']}")
        doc.update(raw=raw, section=parents[0].section_title, content=evs[0].content)
    cases = {c["id"]: c for c in pack["cases"]}
    if len(cases) != len(pack["cases"]):
        raise ValueError("Duplicate case ID")
    for case in cases.values():
        scope = set(case["scope"])
        groups = case["groups"]
        if (not scope or not scope <= docs.keys() or any(not g or not set(g) <= scope for g in groups)
                or (not groups and case["expected"] != "INSUFFICIENT")):
            raise ValueError(f"Invalid case scope or groups in {case['id']}")
    return docs, cases


async def resolve_docs(client, docs, prepare):
    projects = (await client.get("/api/projects")).raise_for_status().json()
    project = next((p for p in projects if p["name"] == PROJECT), None)
    if not project:
        if not prepare:
            raise ValueError("Run --prepare first.")
        project = (await client.post("/api/projects", json={"name": PROJECT})).raise_for_status().json()
    pid = project["project_id"]

    async def listing():
        r = await client.get("/api/documents", params={"project_id": pid})
        return {d["filename"]: d for d in r.raise_for_status().json()}

    current = await listing()
    if prepare:
        for doc in docs.values():
            name = doc["file"]
            if name in current:
                continue
            response = await client.post(
                "/api/documents/upload", files={"file": (name, doc["raw"], "text/markdown")},
                data={"project_id": pid, "doc_version": doc["version"]},
            )
            if response.status_code == 409:
                raise ValueError(f"{name} already exists elsewhere. Check the isolated test database.")
            response.raise_for_status()

    for _ in range(180):
        current = await listing()
        rows = [current.get(doc["file"]) for doc in docs.values()]
        if not all(rows) or any(d["status"] == "FAILED" for d in rows):
            raise ValueError("Missing or failed fixture. Inspect indexing before proceeding.")
        if all(d["status"] == "READY" for d in rows):
            break
        await asyncio.sleep(1)
    else:
        raise ValueError("Indexing still pending. Check the server and re-run --prepare later.")

    for doc in docs.values():
        row = current[doc["file"]]
        r = await client.get(f"/api/documents/{row['doc_id']}/chunks")
        chunks = r.raise_for_status().json()["items"]
        if (len(chunks) != 1 or row["doc_version"] != doc["version"]
                or chunks[0]["content"] != doc["content"] or chunks[0]["section_title"] != doc["section"]):
            raise ValueError(f"Unexpected indexed content, version or heading in {doc['file']}")
        doc.update(doc_id=row["doc_id"], ev_id=chunks[0]["ev_id"])
    return pid


def build_request(pid, docs, case):
    return {
        "project_id": pid,
        "selected_doc_ids": [docs[k]["doc_id"] for k in case["scope"]],
        "user_input": case["claim"], "force_mode": "claim_verify",
        "pipeline_mode": "full", "model_preset": "single", "single_model_id": "qwen-flash",
        "use_cache": True,
    }


async def run_one(client, pid, docs, case):
    body = build_request(pid, docs, case)
    run_id = None
    async with client.stream("POST", "/api/verify/stream", json=body) as stream:
        stream.raise_for_status()
        async for line in stream.aiter_lines():
            if run_id is None and line.startswith("data: "):
                run_id = str(UUID(json.loads(line[6:])["run_id"]))
                print("run_id", run_id, flush=True)
    if not run_id:
        raise ValueError("No run_id returned. Check server logs before retrying.")
    run = (await client.get(f"/api/runs/{run_id}")).raise_for_status().json()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT / f"{case['id']}-{run_id}.json"
    path.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Saved", path)
    print("status", run["status"], "expected", case["expected"], "actual", run["overall_verdict"],
          "audit", run["audit_passed"], "tokens", run["total_tokens"])
    if run["status"] != "COMPLETED" or len(run["verdicts"]) != 1:
        raise ValueError("Check run status and decomposition manually. No automatic retry.")
    unit = run["verdicts"][0]
    if case["groups"]:
        groups = [[docs[k]["ev_id"] for k in g] for g in case["groups"]]
        print(score_unit(run, 1, groups))
    if unit.get("execution_error") or not run["audit_passed"] or run["overall_verdict"] != case["expected"]:
        raise ValueError("Review the saved result. No automatic retry.")


async def main():
    docs, cases = load_pack()
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--prepare", action="store_true", help="Create/resume synthetic project on localhost")
    action.add_argument("--case", choices=cases, help="Show case, or submit exactly this case with --live")
    parser.add_argument("--live", action="store_true", help="Submit one verification run; may incur API charges")
    args = parser.parse_args()
    if args.live and not args.case:
        parser.error("--live requires --case")
    if not args.prepare and not args.live:
        print(f"Offline OK: {len(docs)} documents, {len(cases)} cases")
        if args.case:
            print(json.dumps(cases[args.case], ensure_ascii=False, indent=2))
        return
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", trust_env=False, timeout=240) as client:
        pid = await resolve_docs(client, docs, args.prepare)
        print("project_id", pid, "READY", len(docs))
        if args.live:
            await run_one(client, pid, docs, cases[args.case])


if __name__ == "__main__":
    asyncio.run(main())
