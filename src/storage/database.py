"""Synchronous SQLAlchemy 2.0 + psycopg 3 engine and session helpers.

Uses sync pooling deliberately so Windows default ProactorEventLoop never
collides with psycopg async mode.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Optional

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from src.config import get_settings
from src.storage.models import Base

_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker[Session]] = None


def create_db_engine(database_url: Optional[str] = None) -> Engine:
    """Create a SQLAlchemy engine for PostgreSQL (or SQLite in unit tests)."""
    url = database_url or get_settings().database_url
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_size"] = 8
        kwargs["max_overflow"] = 8
        if "connect_timeout=" not in url:
            kwargs["connect_args"] = {"connect_timeout": 5}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _enable_sqlite_fk(dbapi_conn, _record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(), autoflush=False, expire_on_commit=False
        )
    return _session_factory


def configure_database(database_url: str) -> Engine:
    """Reconfigure the global engine/session factory (useful for tests)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = create_db_engine(database_url)
    _session_factory = sessionmaker(
        bind=_engine, autoflush=False, expire_on_commit=False
    )
    return _engine


_ADDITIVE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("verification_runs", "billed_cost_cny", "DOUBLE PRECISION NOT NULL DEFAULT 0"),
    ("execution_traces", "reasoning_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("execution_traces", "retry_count", "INTEGER NOT NULL DEFAULT 0"),
    ("llm_cache", "reasoning_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("llm_cache", "cached_tokens", "INTEGER NOT NULL DEFAULT 0"),
)


def _ensure_additive_columns(target: Engine) -> None:
    """Idempotently add new nullable/defaulted columns without losing live data."""
    with target.begin() as conn:
        dialect = target.dialect.name
        if dialect == "postgresql":
            for tbl, col, ddl in _ADDITIVE_COLUMNS:
                conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col} {ddl}"))
        elif dialect == "sqlite":
            for tbl, col, ddl in _ADDITIVE_COLUMNS:
                existing = {
                    row[1] for row in conn.execute(text(f"PRAGMA table_info({tbl})")).all()
                }
                if col not in existing:
                    sq_ddl = ddl.replace("DOUBLE PRECISION", "REAL")
                    conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN {col} {sq_ddl}"))


def init_db(engine: Optional[Engine] = None) -> None:
    """Create all 9 core tables and apply additive columns idempotently."""
    target = engine or get_engine()
    Base.metadata.create_all(bind=target)
    _ensure_additive_columns(target)


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Transactional context manager for sync repository operations."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a sync SQLAlchemy session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
