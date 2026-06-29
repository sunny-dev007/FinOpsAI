#!/usr/bin/env python3
"""Create the application database (local only) and bootstrap schema + tables."""

from __future__ import annotations

import asyncio
import os
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from config.settings import get_settings
from db.connection import close_db, init_db


def _master_database_url(cfg) -> str:
    base = cfg.database_url
    db = cfg.sql_database
    if f"/{db}?" in base:
        return base.replace(f"/{db}?", "/master?", 1)
    return base.replace(f"/{db}", "/master", 1)


async def ensure_database_exists() -> None:
    if os.getenv("SKIP_DB_CREATE", "").lower() in ("true", "1", "yes"):
        return
    cfg = get_settings()
    db_name = cfg.sql_database.replace("]", "]]")
    engine = create_async_engine(
        _master_database_url(cfg),
        pool_pre_ping=True,
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with engine.connect() as conn:
            await conn.execute(
                text(
                    f"IF NOT EXISTS (SELECT name FROM sys.databases WHERE name = N'{db_name}') "
                    f"CREATE DATABASE [{db_name}]"
                )
            )
    finally:
        await engine.dispose()


async def main() -> int:
    try:
        await ensure_database_exists()
        await init_db()
        await close_db()
        cfg = get_settings()
        print(
            f"[db] Database '{cfg.sql_database}' is ready "
            f"(schema: {cfg.sql_schema or 'dbo'})."
        )
        return 0
    except Exception as exc:
        print(f"[db] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
