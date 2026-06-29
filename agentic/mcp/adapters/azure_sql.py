"""
Azure SQL MCP adapter — read-only SELECT queries against azscan schema.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text

from agentic.mcp.adapters.base import BaseAdapter
from agentic.mcp.models import ToolDefinition
from db.connection import get_session
from db.schema import qualify
from utils.logger import get_logger

log = get_logger(__name__)

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|EXEC|EXECUTE|CREATE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)


class AzureSqlAdapter(BaseAdapter):
    adapter_name = "azure_sql"

    def list_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name="azure_sql.query",
                adapter=self.adapter_name,
                description="Run a read-only SELECT against azscan tables",
                input_schema={"sql": "SELECT ...", "limit": "max rows (default 50)"},
            ),
            ToolDefinition(
                name="azure_sql.table_counts",
                adapter=self.adapter_name,
                description="Row counts for core azscan tables",
                input_schema={},
            ),
        ]

    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if tool_name == "query":
            return await self._query(arguments)
        if tool_name == "table_counts":
            return await self._table_counts()
        raise ValueError(f"Unknown azure_sql tool: {tool_name}")

    async def _query(self, args: dict) -> dict:
        sql = (args.get("sql") or "").strip()
        if not sql:
            raise ValueError("sql is required")
        if not sql.upper().startswith("SELECT"):
            raise ValueError("Only SELECT statements are allowed")
        if _FORBIDDEN.search(sql):
            raise ValueError("Forbidden SQL keyword detected")
        limit = min(int(args.get("limit") or 50), 200)
        async with get_session() as session:
            rows = await session.execute(text(sql))
            data = [dict(r) for r in rows.mappings().fetchmany(limit)]
        log.info("mcp.azure_sql.query", rows=len(data))
        return {"rows": data, "count": len(data)}

    async def _table_counts(self) -> dict:
        tables = (
            "resource_inventory", "resource_costs", "resource_recommendations",
            "resource_relationships", "enterprise_recommendations",
        )
        counts = {}
        async with get_session() as session:
            for t in tables:
                q = qualify(t)
                try:
                    r = await session.execute(text(f"SELECT COUNT(*) AS c FROM {q}"))
                    counts[t] = int(r.scalar() or 0)
                except Exception:
                    counts[t] = None
        return counts
