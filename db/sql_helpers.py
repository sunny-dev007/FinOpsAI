"""Azure SQL–compatible raw SQL fragments and execution helpers."""

from __future__ import annotations

from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import TextClause

from db.schema import qualify

# SQL Server pagination (replaces PostgreSQL LIMIT/OFFSET)
PAGINATE = "OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY"


def update_rg_resource_counts_sql() -> str:
    """Back-fill resource_group.resource_count from inventory counts."""
    rg = qualify("resource_groups")
    inv = qualify("resource_inventory")
    return f"""
UPDATE rg
SET resource_count = sub.cnt
FROM {rg} AS rg
INNER JOIN (
    SELECT LOWER(resource_group) AS rg_name,
           subscription_id,
           COUNT(*) AS cnt
    FROM {inv}
    GROUP BY LOWER(resource_group), subscription_id
) AS sub
    ON LOWER(rg.name) = sub.rg_name
   AND rg.subscription_id = sub.subscription_id
"""


def subscription_in(column: str, param: str = "ids") -> str:
    """``column IN :param`` — bind *param* with ``expanding=True``."""
    return f"{column} IN :{param}"


def where_subscriptions(
    sub_ids: list[str],
    column: str = "subscription_id",
    param: str = "ids",
) -> tuple[str, dict[str, Any]]:
    if not sub_ids:
        return "", {}
    return f"WHERE {subscription_in(column, param)}", {param: sub_ids}


def bind_expanding(stmt: TextClause, *param_names: str) -> TextClause:
    for name in param_names:
        stmt = stmt.bindparams(bindparam(name, expanding=True))
    return stmt


async def execute_sql(
    session: AsyncSession,
    sql: str,
    params: dict[str, Any] | None = None,
    expanding: tuple[str, ...] = (),
) -> Any:
    params = params or {}
    stmt = text(sql)
    for name in expanding:
        if name in params:
            stmt = bind_expanding(stmt, name)
    return await session.execute(stmt, params)
