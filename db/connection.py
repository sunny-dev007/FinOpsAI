"""
Async database engine, session factory, and schema bootstrap.

Usage
-----
    from db.connection import get_session, init_db

    await init_db()                          # creates tables if not exist

    async with get_session() as session:
        session.add(...)
        await session.commit()
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from sqlalchemy import text

from config.settings import get_settings
from db.models import Base
from db.schema import apply_metadata_schema, ensure_schema_ddl
from utils.logger import get_logger

log = get_logger(__name__)

_engine = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _get_engine():
    global _engine
    if _engine is None:
        cfg = get_settings()
        _engine = create_async_engine(
            cfg.database_url,
            pool_size=cfg.sql_pool_size,
            max_overflow=cfg.sql_max_overflow,
            pool_pre_ping=True,
            pool_recycle=3600,
            echo=False,
        )
        log.info(
            "db.engine.created",
            server=cfg.sql_server,
            port=cfg.sql_port,
            database=cfg.sql_database,
            schema=cfg.sql_schema or "(default)",
            pool_size=cfg.sql_pool_size,
        )
    return _engine


def _get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=_get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
            autocommit=False,
        )
    return _session_factory


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Provide a transactional async database session.

    Commits on clean exit, rolls back on any exception.
    """
    factory = _get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Create schema (if configured) and all tables — idempotent on every startup."""
    cfg = get_settings()
    apply_metadata_schema()
    engine = _get_engine()
    async with engine.begin() as conn:
        ddl = ensure_schema_ddl()
        if ddl:
            await conn.execute(text(ddl))
        await conn.run_sync(Base.metadata.create_all)
    log.info(
        "db.schema.ready",
        schema=cfg.sql_schema or "(default)",
        tables=list(Base.metadata.tables.keys()),
    )


async def close_db() -> None:
    """Dispose the connection pool (call on graceful shutdown)."""
    global _engine, _session_factory
    if _engine:
        await _engine.dispose()
        log.info("db.engine.disposed")
    _engine = None
    _session_factory = None
