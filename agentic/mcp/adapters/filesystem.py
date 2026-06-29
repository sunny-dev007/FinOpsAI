"""
Filesystem MCP adapter — sandboxed read access under MCP_FILESYSTEM_ROOT.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from agentic.mcp.adapters.base import BaseAdapter
from agentic.mcp.models import ToolDefinition
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


class FilesystemAdapter(BaseAdapter):
    adapter_name = "filesystem"

    def _root(self) -> Path:
        s = get_settings()
        rel = (s.mcp_filesystem_root or "scan_exports").strip()
        root = (_PROJECT_ROOT / rel).resolve()
        return root

    def _safe_path(self, relative: str) -> Path:
        root = self._root()
        target = (root / relative.lstrip("/")).resolve()
        if not str(target).startswith(str(root)):
            raise PermissionError("Path escapes sandbox")
        return target

    def list_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name="filesystem.list",
                adapter=self.adapter_name,
                description="List files in the sandbox root or subdirectory",
                input_schema={"path": "optional relative path", "glob": "optional glob"},
            ),
            ToolDefinition(
                name="filesystem.read",
                adapter=self.adapter_name,
                description="Read a text file from the sandbox",
                input_schema={"path": "required relative path", "max_bytes": "optional int"},
            ),
            ToolDefinition(
                name="filesystem.glob",
                adapter=self.adapter_name,
                description="Glob files under sandbox",
                input_schema={"pattern": "required glob pattern"},
            ),
        ]

    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if tool_name == "list":
            return await self._list(arguments)
        if tool_name == "read":
            return await self._read(arguments)
        if tool_name == "glob":
            return await self._glob(arguments)
        raise ValueError(f"Unknown filesystem tool: {tool_name}")

    async def _list(self, args: dict) -> list[dict]:
        sub = args.get("path") or "."
        pattern = args.get("glob") or "*"
        root = self._safe_path(sub)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self._list_sync(root, pattern))

    def _list_sync(self, root: Path, pattern: str) -> list[dict]:
        if not root.exists():
            return []
        out = []
        for p in sorted(root.glob(pattern))[:100]:
            out.append({
                "name": p.name,
                "path": str(p.relative_to(self._root())),
                "is_dir": p.is_dir(),
                "size": p.stat().st_size if p.is_file() else None,
            })
        return out

    async def _read(self, args: dict) -> dict:
        rel = args.get("path") or ""
        if not rel:
            raise ValueError("path is required")
        max_bytes = int(args.get("max_bytes") or 512_000)
        target = self._safe_path(rel)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self._read_sync(target, max_bytes))

    def _read_sync(self, target: Path, max_bytes: int) -> dict:
        if not target.is_file():
            raise FileNotFoundError(str(target))
        data = target.read_bytes()[:max_bytes]
        text = data.decode("utf-8", errors="replace")
        log.info("mcp.filesystem.read", path=str(target), bytes=len(data))
        return {"path": str(target.relative_to(self._root())), "content": text, "truncated": target.stat().st_size > max_bytes}

    async def _glob(self, args: dict) -> list[str]:
        pattern = args.get("pattern") or "*"
        root = self._root()
        loop = asyncio.get_running_loop()
        paths = await loop.run_in_executor(
            None, lambda: [str(p.relative_to(root)) for p in root.glob(pattern)][:50]
        )
        return paths
