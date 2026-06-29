"""
MCP Gateway data models.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class ToolDefinition:
    """Registered tool metadata exposed via GET /api/agentic/mcp/tools."""
    name: str
    adapter: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ToolInvokeRequest:
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_body(cls, body: dict[str, Any] | None) -> ToolInvokeRequest:
        body = body or {}
        tool = (body.get("tool") or "").strip()
        if not tool:
            raise ValueError("tool is required")
        return cls(tool=tool, arguments=body.get("arguments") or body.get("params") or {})


@dataclass
class ToolInvokeResult:
    tool: str
    success: bool
    output: Any = None
    error: Optional[str] = None
    elapsed_ms: float = 0.0
    adapter: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
