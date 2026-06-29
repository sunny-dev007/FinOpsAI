"""
Azure AI Search integration — Free tier (F0) keyword search over blob reports.

Uses the Search REST API only (no extra SDK). Vector search is intentionally
omitted on Free tier to stay at $0/month.
"""

from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

API_VERSION = "2024-07-01"
_SCAN_ID_RE = re.compile(r"reports/([^/]+)/", re.IGNORECASE)


def extract_scan_id(storage_path: str) -> Optional[str]:
    """Parse scan_id from blob path like reports/{scan_id}/azure_context.md."""
    if not storage_path:
        return None
    match = _SCAN_ID_RE.search(storage_path.replace("\\", "/"))
    return match.group(1) if match else None


def _headers(api_key: str) -> dict[str, str]:
    return {"Content-Type": "application/json", "api-key": api_key}


def _base_url(endpoint: str) -> str:
    return endpoint.rstrip("/")


async def search_reports(
    query: str,
    *,
    top: int = 8,
    scan_id: Optional[str] = None,
) -> dict[str, Any]:
    """
    Full-text search over indexed azure_context.md reports.
    Returns normalized hits or a disabled/error payload — never raises to callers.
    """
    cfg = get_settings()
    if not cfg.ai_search_configured:
        return {
            "enabled": False,
            "reason": "AI Search not configured (set AI_SEARCH_* app settings)",
            "results": [],
        }

    query = (query or "").strip()
    if not query:
        return {"enabled": True, "results": [], "count": 0}

    top = max(1, min(top, 25))
    filters = ["metadata_storage_name eq 'azure_context.md'"]
    if scan_id:
        safe = scan_id.replace("'", "''")
        filters.append(f"search.ismatch('reports/{safe}/', 'metadata_storage_path')")

    body: dict[str, Any] = {
        "search": query,
        "top": top,
        "select": "content,metadata_storage_path,metadata_storage_name,metadata_storage_last_modified",
        "queryType": "simple",
        "searchMode": "any",
    }
    if filters:
        body["filter"] = " and ".join(filters)

    url = (
        f"{_base_url(cfg.ai_search_endpoint)}/indexes/"
        f"{cfg.ai_search_index}/docs/search?api-version={API_VERSION}"
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=_headers(cfg.ai_search_api_key), json=body)
            resp.raise_for_status()
            payload = resp.json()
    except httpx.HTTPStatusError as exc:
        log.warning("ai_search.query_http_error", status=exc.response.status_code)
        return {
            "enabled": True,
            "error": f"Search request failed ({exc.response.status_code})",
            "results": [],
        }
    except Exception as exc:
        log.warning("ai_search.query_failed", error=str(exc))
        return {"enabled": True, "error": str(exc), "results": []}

    results: list[dict[str, Any]] = []
    for hit in payload.get("value") or []:
        path = hit.get("metadata_storage_path") or ""
        content = hit.get("content") or ""
        snippet = content[:400].replace("\n", " ").strip()
        if len(content) > 400:
            snippet += "…"
        results.append(
            {
                "scan_id": extract_scan_id(path),
                "path": path,
                "file_name": hit.get("metadata_storage_name"),
                "last_modified": hit.get("metadata_storage_last_modified"),
                "score": hit.get("@search.score"),
                "snippet": snippet,
            }
        )

    return {
        "enabled": True,
        "query": query,
        "count": len(results),
        "results": results,
    }


async def run_indexer() -> dict[str, Any]:
    """Trigger the blob indexer (pull new reports from storage)."""
    cfg = get_settings()
    if not cfg.ai_search_configured:
        return {"success": False, "reason": "AI Search not configured"}

    name = cfg.ai_search_indexer
    url = (
        f"{_base_url(cfg.ai_search_endpoint)}/indexers/{name}/run"
        f"?api-version={API_VERSION}"
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=_headers(cfg.ai_search_api_key))
            if resp.status_code == 204:
                log.info("ai_search.indexer_triggered", indexer=name)
                return {"success": True, "indexer": name}
            resp.raise_for_status()
            return {"success": True, "indexer": name}
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:200] if exc.response.text else str(exc)
        log.warning("ai_search.indexer_http_error", status=exc.response.status_code, detail=detail)
        return {"success": False, "error": detail, "status": exc.response.status_code}
    except Exception as exc:
        log.warning("ai_search.indexer_failed", error=str(exc))
        return {"success": False, "error": str(exc)}


async def get_indexer_status() -> dict[str, Any]:
    """Return indexer last run status (for dashboard)."""
    cfg = get_settings()
    if not cfg.ai_search_configured:
        return {"configured": False}

    name = cfg.ai_search_indexer
    url = (
        f"{_base_url(cfg.ai_search_endpoint)}/indexers/{name}"
        f"?api-version={API_VERSION}"
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, headers=_headers(cfg.ai_search_api_key))
            resp.raise_for_status()
            data = resp.json()
        status = data.get("lastResult") or {}
        return {
            "configured": True,
            "indexer": name,
            "index": cfg.ai_search_index,
            "endpoint": cfg.ai_search_endpoint,
            "tier_hint": "free",
            "last_status": status.get("status"),
            "last_run": status.get("endTime") or status.get("startTime"),
            "documents_processed": status.get("itemsProcessed"),
            "errors": status.get("errors"),
        }
    except Exception as exc:
        log.warning("ai_search.status_failed", error=str(exc))
        return {"configured": True, "indexer": name, "error": str(exc)}
