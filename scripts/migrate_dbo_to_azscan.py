#!/usr/bin/env python3
"""Copy scanner tables from dbo to azscan within the same database."""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from config.settings import get_settings
from db.schema import SCAN_TABLES


async def main() -> int:
    cfg = get_settings()
    src_schema = (sys.argv[1] if len(sys.argv) > 1 else "dbo").strip() or "dbo"
    dest_schema = (sys.argv[2] if len(sys.argv) > 2 else cfg.sql_schema).strip()

    if not dest_schema:
        print("[migrate] ERROR: destination schema is not configured", file=sys.stderr)
        return 1

    engine = create_async_engine(cfg.database_url, pool_pre_ping=True)
    total = 0
    try:
        async with engine.begin() as conn:
            for table in SCAN_TABLES:
                src = f"[{src_schema}].[{table}]"
                dest = f"[{dest_schema}].[{table}]"
                exists = await conn.execute(
                    text(
                        "SELECT 1 FROM sys.tables t "
                        "JOIN sys.schemas s ON t.schema_id = s.schema_id "
                        "WHERE s.name = :schema AND t.name = :table"
                    ),
                    {"schema": src_schema, "table": table},
                )
                if not exists.scalar():
                    print(f"[migrate] skip {src} (not found)")
                    continue

                result = await conn.execute(text(f"SELECT COUNT(*) FROM {src}"))
                count = result.scalar() or 0
                if count == 0:
                    print(f"[migrate] {src}: 0 rows (skip)")
                    continue

                await conn.execute(text(f"DELETE FROM {dest}"))
                await conn.execute(text(f"INSERT INTO {dest} SELECT * FROM {src}"))
                print(f"[migrate] {src} -> {dest}: {count} rows")
                total += count
        print(f"[migrate] Done — {total} total rows copied.")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
