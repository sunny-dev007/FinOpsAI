"""
Base adapter protocol for the MCP Gateway.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from agentic.mcp.models import ToolDefinition


class BaseAdapter(ABC):
    """Every MCP adapter exposes tools through a uniform interface."""

    @property
    @abstractmethod
    def adapter_name(self) -> str:
        ...

    @abstractmethod
    def list_tools(self) -> list[ToolDefinition]:
        ...

    @abstractmethod
    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        """Invoke ``tool_name`` (short name, without adapter prefix)."""

    def is_configured(self) -> bool:
        return True
