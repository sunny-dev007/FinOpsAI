"""Configurable SQL schema for FinOps scan tables (isolates from dbo)."""

from __future__ import annotations

from config.settings import get_settings

SCAN_TABLES = (
    "resource_groups",
    "resource_inventory",
    "resource_metrics",
    "resource_costs",
    "resource_recommendations",
)


def get_schema() -> str | None:
    s = (get_settings().sql_schema or "").strip()
    return s or None


def qualify(table: str, schema: str | None = None) -> str:
    sch = schema if schema is not None else get_schema()
    if sch:
        return f"[{sch}].[{table}]"
    return f"[{table}]"


def apply_metadata_schema() -> None:
    from db.models import Base

    sch = get_schema()
    Base.metadata.schema = sch
    for table in Base.metadata.tables.values():
        table.schema = sch


def ensure_schema_ddl() -> str | None:
    sch = get_schema()
    if not sch:
        return None
    safe = sch.replace("'", "''")
    return (
        f"IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'{safe}') "
        f"EXEC(N'CREATE SCHEMA [{sch}]')"
    )
