"""
Azure AI Search keyword leg — thin adapter over integrations/azure_search.py.
"""

from __future__ import annotations

import hashlib

from integrations.azure_search import search_reports
from agentic.retrieval.models import RetrievalFilters, RetrievalHit
from utils.logger import get_logger

log = get_logger(__name__)


async def keyword_search(
    query: str,
    filters: RetrievalFilters,
    *,
    top_k: int = 8,
) -> list[RetrievalHit]:
    """Full-text search over blob-indexed scan reports."""
    result = await search_reports(
        query,
        top=top_k,
        scan_id=filters.scan_id,
    )
    if not result.get("enabled"):
        log.debug("retrieval.keyword.skipped", reason=result.get("reason", "disabled"))
        return []
    if result.get("error"):
        log.warning("retrieval.keyword.error", error=str(result["error"])[:200])
        return []

    hits: list[RetrievalHit] = []
    for rank, row in enumerate(result.get("results") or [], start=1):
        snippet = (row.get("snippet") or "").strip()
        if not snippet:
            continue
        path = row.get("path") or ""
        hid = hashlib.sha256(f"{path}:{snippet[:80]}".encode()).hexdigest()[:16]
        hits.append(
            RetrievalHit(
                hit_id=f"keyword:{hid}",
                source="keyword",
                text=snippet,
                score=float(row.get("score") or 0.0),
                title=row.get("file_name") or "azure_context.md",
                metadata={
                    "scan_id": row.get("scan_id"),
                    "path": path,
                    "last_modified": row.get("last_modified"),
                    "rank": rank,
                },
            )
        )
    log.info("retrieval.keyword.done", hits=len(hits))
    return hits
