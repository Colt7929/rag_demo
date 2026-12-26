"""Rebuild local Chroma HNSW index cleanly from PostgreSQL READY documents."""

from __future__ import annotations

import shutil
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def main() -> int:
    if _port_open("127.0.0.1", 8000):
        print("REFUSED: port 8000 is listening. Stop uvicorn before rebuilding Chroma.")
        return 1
    from src.config import get_settings
    from src.core.retrieval.store import TriStore, _resolve_chroma_path
    from sqlalchemy.orm import sessionmaker
    from src.storage.database import create_db_engine

    settings = get_settings()
    chroma_dir = settings.resolve_path(settings.chroma_dir)
    if chroma_dir.exists():
        shutil.rmtree(chroma_dir)
    chroma_dir.mkdir(parents=True, exist_ok=True)
    print(f"Resolved chroma path: {_resolve_chroma_path(chroma_dir)!r}")

    engine = create_db_engine(settings.database_url)
    sf = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    store = TriStore(sf, chroma_dir, settings.resolve_path(settings.bm25_path))
    count = store.rebuild_chroma_from_pg()
    if count > 0:
        sample = store._collection.get(limit=1, include=["embeddings"])
        emb = sample["embeddings"][0]
        qres = store._collection.query(query_embeddings=[emb], n_results=1)
        print(f"In-proc query check OK: {qres['ids']}")
    bins = [str(p.relative_to(chroma_dir)) for p in chroma_dir.rglob("*.bin")]
    print(f"Rebuilt Chroma chunks={count}, bin_files={bins}")
    if count > 0 and not bins:
        return 2
    if count > 0:
        import subprocess
        check = (
            "import chromadb; c=chromadb.PersistentClient(path=r'"
            + _resolve_chroma_path(chroma_dir)
            + "'); col=c.get_collection('evidence_vectors'); "
            "s=col.get(limit=1, include=['embeddings']); "
            "r=col.query(query_embeddings=[s['embeddings'][0]], n_results=1); "
            "print('FRESH_PROC_OK', col.count(), r['ids'])"
        )
        res = subprocess.run([sys.executable, "-c", check], check=False)
        return res.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
