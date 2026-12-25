"""Atomically reset local PostgreSQL (9 tables), Chroma, and BM25 stores.

Must be run while the FastAPI/uvicorn server is stopped so Chroma SQLite
and PostgreSQL connections hold no conflicting locks.
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import sys
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.engine import make_url

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings
from src.storage.database import create_db_engine
from src.storage.models import Base

EXPECTED_TABLES = {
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


def _is_port_listening(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def _clear_directory(target: Path) -> int:
    removed = 0
    target.mkdir(parents=True, exist_ok=True)
    for entry in list(target.iterdir()):
        if entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()
        removed += 1
    return removed


def reset_local_stores(
    *,
    database_url: str | None = None,
    port: int = 8000,
    force: bool = False,
) -> dict[str, object]:
    if not force and _is_port_listening("127.0.0.1", port):
        raise RuntimeError(
            f"Refusing to reset while a server appears to listen on 127.0.0.1:{port}. "
            "Stop uvicorn first or pass --force."
        )
    settings = get_settings()
    target_url = database_url or settings.database_url
    parsed_url = make_url(target_url)
    engine = create_db_engine(target_url)
    try:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    if tables != EXPECTED_TABLES:
        raise RuntimeError(
            f"Unexpected table set after reset: got {sorted(tables)}, expected {sorted(EXPECTED_TABLES)}"
        )

    chroma_dir = settings.resolve_path(settings.chroma_dir)
    chroma_removed = _clear_directory(chroma_dir)

    bm25_paths = [
        settings.resolve_path(settings.bm25_path),
        PROJECT_ROOT / "data" / "bm25_index.json",
    ]
    bm25_removed: list[str] = []
    for path in dict.fromkeys(bm25_paths):
        if path.exists():
            path.unlink()
            bm25_removed.append(str(path))

    return {
        "database": parsed_url.database,
        "tables": sorted(tables),
        "table_count": len(tables),
        "chroma_dir": str(chroma_dir),
        "chroma_entries_removed": chroma_removed,
        "bm25_files_removed": bm25_removed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset local PG, Chroma, and BM25 stores.")
    parser.add_argument("--database-url", default=None, help="Override target DATABASE_URL.")
    parser.add_argument("--port", type=int, default=8000, help="Server port to guard.")
    parser.add_argument("--force", action="store_true", help="Skip active port check.")
    args = parser.parse_args()
    summary = reset_local_stores(
        database_url=args.database_url, port=args.port, force=args.force
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
