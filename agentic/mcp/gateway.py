"""
MCP Gateway — single invoke surface for Planner, routes, and future agents.

Retrieval tools (``retrieval.*``) are always routable so the Planner works when
``MCP_GATEWAY_ENABLED=false``. External adapters honour the feature flag and
``MCP_ENABLED_ADAPTERS`` allowlist.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from agentic.mcp.metrics import record_invoke
from agentic.mcp.models import ToolDefinition, ToolInvokeResult
from agentic.mcp.registry import ToolRegistry, get_registry
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

_RETRIEVAL_PREFIX = "retrieval."
_TRANSIENT = (asyncio.TimeoutError, ConnectionError, OSError)


class MCPGateway:
    """Generic gateway that delegates to the ToolRegistry with retries and metrics."""

    def __init__(self, registry: ToolRegistry | None = None) -> None:
        self._registry = registry or get_registry()

    def enabled_adapters(self) -> set[str]:
        s = get_settings()
        if not s.mcp_gateway_enabled:
            return set()
        csv = (s.mcp_enabled_adapters or "").strip()
        return {a.strip() for a in csv.split(",") if a.strip()}

    def list_tools(self) -> list[ToolDefinition]:
        tools = self._registry.list_tools(enabled_adapters=self.enabled_adapters())
        # Retrieval legs are internal — always listed for discovery
        if not any(t.name.startswith(_RETRIEVAL_PREFIX) for t in tools):
            from agentic.mcp.retrieval_tools import list_retrieval_tools
            tools = list_retrieval_tools() + tools
        return tools

    def get_tool(self, tool_name: str) -> ToolDefinition | None:
        return self._registry.get_tool(tool_name)

    async def invoke(self, tool_name: str, arguments: dict[str, Any] | None = None) -> ToolInvokeResult:
        """Invoke a tool with retries, timeout, and structured logging."""
        arguments = arguments or {}
        started = time.monotonic()
        adapter = tool_name.split(".", 1)[0] if "." in tool_name else "unknown"
        retries = 0
        max_retries = max(0, int(get_settings().mcp_max_retries))
        timeout = float(get_settings().mcp_invoke_timeout_seconds)
        last_err: str | None = None

        if not tool_name.startswith(_RETRIEVAL_PREFIX):
            if not get_settings().mcp_gateway_enabled:
                return self._result(
                    tool_name, adapter, False, started,
                    error="MCP_GATEWAY_ENABLED=false",
                )
            if adapter not in self.enabled_adapters():
                return self._result(
                    tool_name, adapter, False, started,
                    error=f"Adapter '{adapter}' not in MCP_ENABLED_ADAPTERS",
                )

        for attempt in range(max_retries + 1):
            try:
                output = await asyncio.wait_for(
                    self._registry.invoke(tool_name, arguments),
                    timeout=timeout,
                )
                elapsed = (time.monotonic() - started) * 1000
                record_invoke(
                    tool=tool_name, adapter=adapter, success=True,
                    elapsed_ms=elapsed, retries=retries,
                )
                log.info("mcp.gateway.invoke.ok", tool=tool_name, adapter=adapter, ms=round(elapsed, 1))
                return self._result(tool_name, adapter, True, started, output=output, retries=retries)
            except _TRANSIENT as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                retries += 1
                if attempt >= max_retries:
                    break
                await asyncio.sleep(min(2 ** attempt, 8))
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                log.warning("mcp.gateway.invoke.fail", tool=tool_name, error=last_err)
                break

        elapsed = (time.monotonic() - started) * 1000
        record_invoke(
            tool=tool_name, adapter=adapter, success=False,
            elapsed_ms=elapsed, retries=retries, error=last_err,
        )
        return self._result(tool_name, adapter, False, started, error=last_err, retries=retries)

    def _result(
        self,
        tool: str,
        adapter: str,
        success: bool,
        started: float,
        *,
        output: Any = None,
        error: str | None = None,
        retries: int = 0,
    ) -> ToolInvokeResult:
        return ToolInvokeResult(
            tool=tool,
            adapter=adapter,
            success=success,
            output=output,
            error=error,
            elapsed_ms=round((time.monotonic() - started) * 1000, 2),
        )


_GATEWAY: MCPGateway | None = None


def get_gateway() -> MCPGateway:
    global _GATEWAY
    if _GATEWAY is None:
        _GATEWAY = MCPGateway()
    return _GATEWAY


def reset_gateway() -> None:
    """Test helper."""
    global _GATEWAY
    _GATEWAY = None
