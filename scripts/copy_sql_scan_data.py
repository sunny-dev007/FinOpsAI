#!/usr/bin/env python3
"""Copy FinOps scan tables from one Azure SQL database/schema to another."""

from __future__ import annotations

import asyncio
import os
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from db.schema import SCAN_TABLES, qualify

TABLES = SCAN_TABLES


def _url(host: str, db: str, user: str, password: str) -> str:
    from config.settings import Settings

    cfg = Settings(
        sql_server=host,
        sql_database=db,
        sql_user=user,
        sql_password=password,
        sql_encrypt=os.getenv("SQL_ENCRYPT", "true").lower() == "true",
        sql_trust_server_certificate=os.getenv("SQL_TRUST_SERVER_CERTIFICATE", "false").lower() == "true",
    )
    return cfg.database_url


async def _copy_table(src, dest, table: str, src_schema: str | None, dest_schema: str | None) -> int:
    def _table(name: str, schema: str | None) -> str:
        if schema:
            return f"[{schema}].[{name}]"
        return f"[{name}]"

    src_table = _table(table, src_schema)
    dest_table = _table(table, dest_schema)

    async with src.connect() as sconn:
        result = await sconn.execute(text(f"SELECT * FROM {src_table}"))
        rows = result.mappings().all()
    if not rows:
        return 0

    cols = list(rows[0].keys())
    col_list = ", ".join(f"[{c}]" for c in cols)
    placeholders = ", ".join(f":{c}" for c in cols)
    insert_sql = text(f"INSERT INTO {dest_table} ({col_list}) VALUES ({placeholders})")

    async with dest.begin() as dconn:
        await dconn.execute(text(f"DELETE FROM {dest_table}"))
        for row in rows:
            await dconn.execute(insert_sql, dict(row))
    return len(rows)


async def main() -> int:
    src_host = os.environ["SQL_SERVER"]
    src_user = os.environ["SQL_USER"]
    src_pass = os.environ["SQL_PASSWORD"]
    src_db = os.environ["SQL_DATABASE"]
    src_schema = os.getenv("SRC_SQL_SCHEMA") or None

    dest_host = os.environ["DEST_SQL_SERVER"]
    dest_user = os.environ["DEST_SQL_USER"]
    dest_pass = os.environ["DEST_SQL_PASSWORD"]
    dest_db = os.environ["DEST_SQL_DATABASE"]
    dest_schema = os.getenv("DEST_SQL_SCHEMA") or os.getenv("SQL_SCHEMA") or "azscan"

    src_engine = create_async_engine(_url(src_host, src_db, src_user, src_pass))
    dest_engine = create_async_engine(_url(dest_host, dest_db, dest_user, dest_pass))

    try:
        total = 0
        for table in TABLES:
            n = await _copy_table(src_engine, dest_engine, table, src_schema, dest_schema)
            print(f"[copy] {table}: {n} rows ({src_schema or 'dbo'} -> {dest_schema or 'dbo'})")
            total += n
        print(f"[copy] Done — {total} total rows copied.")
        return 0
    finally:
        await src_engine.dispose()
        await dest_engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
