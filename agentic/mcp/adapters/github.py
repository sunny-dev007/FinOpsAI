"""
GitHub MCP adapter — repository search and file fetch via REST (optional PyGithub).
"""

from __future__ import annotations

import asyncio
from typing import Any

from agentic.mcp.adapters.base import BaseAdapter
from agentic.mcp.models import ToolDefinition
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)


class GitHubAdapter(BaseAdapter):
    adapter_name = "github"

    def list_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name="github.search_code",
                adapter=self.adapter_name,
                description="Search code in the configured default repo",
                input_schema={"query": "search string", "repo": "optional owner/repo"},
            ),
            ToolDefinition(
                name="github.get_file",
                adapter=self.adapter_name,
                description="Fetch a file from a GitHub repository",
                input_schema={"path": "file path", "repo": "optional owner/repo"},
            ),
        ]

    def is_configured(self) -> bool:
        s = get_settings()
        return bool(s.github_token and (s.github_default_repo or True))

    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if tool_name == "search_code":
            return await self._search_code(arguments)
        if tool_name == "get_file":
            return await self._get_file(arguments)
        raise ValueError(f"Unknown github tool: {tool_name}")

    def _repo(self, override: str | None) -> str:
        repo = (override or get_settings().github_default_repo or "").strip()
        if not repo or "/" not in repo:
            raise ValueError("github repo not configured (set GITHUB_DEFAULT_REPO)")
        return repo

    async def _search_code(self, args: dict) -> dict:
        query = (args.get("query") or "").strip()
        if not query:
            raise ValueError("query is required")
        repo = self._repo(args.get("repo"))
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self._search_sync(query, repo))

    def _search_sync(self, query: str, repo: str) -> dict:
        try:
            from github import Github  # type: ignore
        except ImportError as e:
            raise RuntimeError("PyGithub not installed") from e
        gh = Github(get_settings().github_token)
        full_q = f"{query} repo:{repo}"
        results = gh.search_code(full_q)
        items = []
        for i, hit in enumerate(results):
            if i >= 10:
                break
            items.append({
                "path": hit.path,
                "name": hit.name,
                "url": hit.html_url,
                "score": getattr(hit, "score", None),
            })
        log.info("mcp.github.search_code", repo=repo, hits=len(items))
        return {"repo": repo, "query": query, "items": items}

    async def _get_file(self, args: dict) -> dict:
        path = (args.get("path") or "").strip()
        if not path:
            raise ValueError("path is required")
        repo = self._repo(args.get("repo"))
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self._get_file_sync(repo, path))

    def _get_file_sync(self, repo: str, path: str) -> dict:
        try:
            from github import Github  # type: ignore
        except ImportError as e:
            raise RuntimeError("PyGithub not installed") from e
        gh = Github(get_settings().github_token)
        r = gh.get_repo(repo)
        content = r.get_contents(path)
        text = content.decoded_content.decode("utf-8", errors="replace")[:50000]
        return {"repo": repo, "path": path, "content": text, "size": content.size}
