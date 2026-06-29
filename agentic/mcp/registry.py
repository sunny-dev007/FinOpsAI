"""
Tool Registry — central catalogue of all MCP Gateway tools.

New adapters (Terraform, Docker, Kubernetes, …) register here without
changing Planner or Gateway invoke logic.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from agentic.mcp.adapters.base import BaseAdapter
from agentic.mcp.models import ToolDefinition
from agentic.mcp.retrieval_tools import RETRIEVAL_TOOLS, invoke_retrieval_tool, list_retrieval_tools
from utils.logger import get_logger

log = get_logger(__name__)

Handler = Callable[[dict[str, Any]], Awaitable[Any]]


class ToolRegistry:
    """In-process tool registry with adapter delegation."""

    def __init__(self) -> None:
        self._adapters: dict[str, BaseAdapter] = {}
        self._retrieval_handlers: dict[str, Handler] = {}
        self._custom: dict[str, Handler] = {}

    def register_adapter(self, adapter: BaseAdapter) -> None:
        self._adapters[adapter.adapter_name] = adapter
        log.debug("mcp.registry.adapter", name=adapter.adapter_name)

    def register_retrieval(self, tool_name: str, handler: Handler) -> None:
        self._retrieval_handlers[tool_name] = handler

    def register_custom(self, tool_name: str, handler: Handler) -> None:
        """Register future tools (terraform, docker, …) without new adapter classes."""
        self._custom[tool_name] = handler

    def list_tools(self, *, enabled_adapters: set[str] | None = None) -> list[ToolDefinition]:
        tools: list[ToolDefinition] = list_retrieval_tools()
        for adapter in self._adapters.values():
            if enabled_adapters is not None and adapter.adapter_name not in enabled_adapters:
                continue
            if not adapter.is_configured():
                continue
            tools.extend(adapter.list_tools())
        for tool_name in sorted(self._custom):
            tools.append(ToolDefinition(
                name=tool_name,
                adapter=tool_name.split(".")[0],
                description=f"Custom registered tool {tool_name}",
            ))
        return tools

    def get_tool(self, tool_name: str) -> ToolDefinition | None:
        for t in self.list_tools(enabled_adapters=set(self._adapters.keys())):
            if t.name == tool_name:
                return t
        return None

    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if tool_name in self._retrieval_handlers:
            return await self._retrieval_handlers[tool_name](arguments)
        if tool_name in self._custom:
            return await self._custom[tool_name](arguments)

        if "." not in tool_name:
            raise ValueError(f"Invalid tool name: {tool_name}")

        adapter_name, short = tool_name.split(".", 1)
        adapter = self._adapters.get(adapter_name)
        if adapter is None:
            raise ValueError(f"No adapter registered for tool: {tool_name}")
        return await adapter.invoke(short, arguments)

    def adapter_names(self) -> list[str]:
        return sorted(self._adapters.keys())


_REGISTRY: ToolRegistry | None = None


def get_registry() -> ToolRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = _build_default_registry()
    return _REGISTRY


def reset_registry() -> None:
    """Test helper — rebuild registry."""
    global _REGISTRY
    _REGISTRY = None


def _build_default_registry() -> ToolRegistry:
    from agentic.mcp.adapters.azure_cli import AzureCliAdapter
    from agentic.mcp.adapters.azure_sql import AzureSqlAdapter
    from agentic.mcp.adapters.filesystem import FilesystemAdapter
    from agentic.mcp.adapters.github import GitHubAdapter

    reg = ToolRegistry()
    reg.register_adapter(FilesystemAdapter())
    reg.register_adapter(AzureSqlAdapter())
    reg.register_adapter(AzureCliAdapter())
    reg.register_adapter(GitHubAdapter())

    for tool_name, leg, _desc in RETRIEVAL_TOOLS:
        async def _handler(args: dict[str, Any], _leg: str = leg) -> Any:
            return await invoke_retrieval_tool(f"retrieval.{_leg}", args)
        reg.register_retrieval(tool_name, _handler)

    return reg
