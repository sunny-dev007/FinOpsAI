"""
Azure CLI MCP adapter — allowlisted ``az`` subprocess commands.
"""

from __future__ import annotations

import asyncio
import shlex
from typing import Any

from agentic.mcp.adapters.base import BaseAdapter
from agentic.mcp.models import ToolDefinition
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)


class AzureCliAdapter(BaseAdapter):
    adapter_name = "azure_cli"

    def _allowlist(self) -> set[str]:
        csv = (get_settings().mcp_azure_cli_allowlist or "").strip()
        return {a.strip().lower() for a in csv.split(",") if a.strip()}

    def list_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name="azure_cli.execute",
                adapter=self.adapter_name,
                description="Run an allowlisted az command (read-only operations)",
                input_schema={
                    "command": "az subcommand args...",
                    "timeout_seconds": "optional int",
                },
            ),
        ]

    def is_configured(self) -> bool:
        return bool(self._allowlist())

    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if tool_name != "execute":
            raise ValueError(f"Unknown azure_cli tool: {tool_name}")
        cmd = (arguments.get("command") or "").strip()
        if not cmd:
            raise ValueError("command is required")
        if not cmd.startswith("az "):
            cmd = f"az {cmd}"
        parts = shlex.split(cmd)
        if len(parts) < 2 or parts[0] != "az":
            raise ValueError("Invalid az command")
        top = parts[1].lower()
        if top not in self._allowlist():
            raise PermissionError(f"Command '{top}' not in MCP_AZURE_CLI_ALLOWLIST")
        timeout = min(int(arguments.get("timeout_seconds") or get_settings().mcp_invoke_timeout_seconds), 120)
        proc = await asyncio.wait_for(_run_subprocess(parts), timeout=timeout)
        log.info("mcp.azure_cli.execute", top=top, returncode=proc["returncode"])
        return proc


async def _run_subprocess(parts: list[str]) -> dict:
    proc = await asyncio.create_subprocess_exec(
        *parts,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    return {
        "returncode": proc.returncode,
        "stdout": stdout.decode("utf-8", errors="replace")[:8000],
        "stderr": stderr.decode("utf-8", errors="replace")[:2000],
    }
