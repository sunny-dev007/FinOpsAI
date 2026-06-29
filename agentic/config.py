"""
Agentic-layer configuration helpers.

Single read-side abstraction over `config/settings.py`. Route handlers, future
ingestion / retrieval / MCP / planner modules all call into here so we keep
feature-flag semantics consistent across the package.

Every helper is side-effect-free and returns simple data. No network calls are
made at import time, so this module is safe to import unconditionally.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config.settings import get_settings


# ── status dataclasses (serialisable to JSON) ─────────────────────────────────

@dataclass
class FeatureStatus:
    """One subsystem's feature-flag readiness."""
    name: str
    enabled: bool
    configured: bool
    reason: str = ""
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "configured": self.configured,
            "ready": self.enabled and self.configured,
            "reason": self.reason,
            **({"extras": self.extras} if self.extras else {}),
        }


# ── master switch ────────────────────────────────────────────────────────────

def is_agentic_enabled() -> bool:
    """Master kill-switch. When False, every /api/agentic/* endpoint short-circuits."""
    return bool(getattr(get_settings(), "agentic_enabled", False))


# ── Qdrant ────────────────────────────────────────────────────────────────────

def qdrant_status() -> FeatureStatus:
    s = get_settings()
    enabled = bool(getattr(s, "qdrant_enabled", False))
    url = (getattr(s, "qdrant_url", "") or "").strip()
    api_key = getattr(s, "qdrant_api_key", None)
    collection = (getattr(s, "qdrant_collection", "") or "").strip()
    configured = bool(url and collection)
    reason = ""
    if not enabled:
        reason = "QDRANT_ENABLED=false"
    elif not url:
        reason = "QDRANT_URL missing"
    elif not collection:
        reason = "QDRANT_COLLECTION missing"
    elif not api_key:
        reason = "QDRANT_API_KEY missing (allowed for self-hosted only)"
    return FeatureStatus(
        name="qdrant",
        enabled=enabled,
        configured=configured,
        reason=reason,
        extras={
            "collection": collection or None,
            "url_host": url.split("//")[-1].split("/")[0] if url else None,
        },
    )


# ── Embeddings ────────────────────────────────────────────────────────────────

def embeddings_status() -> FeatureStatus:
    """
    Returns the embeddings provider readiness.

    Priority:
      1. Azure OpenAI embeddings  (if AZURE_OPENAI_EMBEDDING_ENDPOINT set)
      2. OpenAI embeddings        (if OPENAI_API_KEY set)
      3. Local fastembed          (if EMBEDDINGS_PROVIDER=fastembed)
    """
    s = get_settings()
    provider = (getattr(s, "embeddings_provider", "") or "").strip().lower() or "auto"
    azure_endpoint = (
        (getattr(s, "azure_openai_embedding_endpoint", "") or "").strip()
        or (getattr(s, "azure_openai_endpoint", "") or "").strip()
    )
    openai_key = getattr(s, "openai_api_key", None)
    model = (getattr(s, "embeddings_model", "") or "").strip() or "text-embedding-3-small"

    configured = False
    reason = ""
    resolved = "none"
    if provider in {"azure_openai", "auto"} and azure_endpoint:
        configured = True
        resolved = "azure_openai"
    elif provider in {"openai", "auto"} and openai_key:
        configured = True
        resolved = "openai"
    elif provider == "fastembed":
        configured = True
        resolved = "fastembed"
    else:
        reason = "No embeddings provider configured (set AZURE_OPENAI_EMBEDDING_ENDPOINT or OPENAI_API_KEY)"

    return FeatureStatus(
        name="embeddings",
        enabled=True,  # embeddings have no master flag; their use is conditional on Qdrant
        configured=configured,
        reason=reason,
        extras={"provider": resolved, "model": model},
    )


# ── MCP Gateway ───────────────────────────────────────────────────────────────

def mcp_status() -> FeatureStatus:
    s = get_settings()
    enabled = bool(getattr(s, "mcp_gateway_enabled", False))
    adapters_csv = (getattr(s, "mcp_enabled_adapters", "") or "").strip()
    adapters = [a.strip() for a in adapters_csv.split(",") if a.strip()]
    tool_count = 0
    retrieval_tools = 4
    try:
        from agentic.mcp.gateway import get_gateway
        tool_count = len(get_gateway().list_tools())
    except Exception:
        tool_count = retrieval_tools if adapters else 0
    configured = bool(adapters) or retrieval_tools > 0
    reason = ""
    if not enabled:
        reason = "MCP_GATEWAY_ENABLED=false (external adapters off; retrieval.* still available)"
    elif not adapters:
        reason = "MCP_ENABLED_ADAPTERS empty (retrieval legs still routable)"
    return FeatureStatus(
        name="mcp_gateway",
        enabled=enabled,
        configured=configured,
        reason=reason,
        extras={
            "adapters": adapters,
            "tool_count": tool_count,
            "retrieval_tools": retrieval_tools,
            "invoke_timeout_seconds": getattr(s, "mcp_invoke_timeout_seconds", 60),
            "max_retries": getattr(s, "mcp_max_retries", 2),
        },
    )


# ── Planner ───────────────────────────────────────────────────────────────────

def planner_status() -> FeatureStatus:
    """
    Planner readiness — requires PLANNER_ENABLED + retrieval subsystem ready.
    LLM is optional unless generate_answer is requested at runtime.
    """
    s = get_settings()
    enabled = bool(getattr(s, "planner_enabled", False))
    r = retrieval_status()
    has_llm = bool(
        getattr(s, "azure_openai_endpoint", None)
        or getattr(s, "openai_api_key", None)
        or getattr(s, "anthropic_api_key", None)
    )
    configured = r.enabled and r.configured
    reason = ""
    if not enabled:
        reason = "PLANNER_ENABLED=false"
    elif not r.enabled:
        reason = "RETRIEVAL_ENABLED=false (planner requires retrieval)"
    elif not r.configured:
        reason = r.reason or "Retrieval not configured"

    return FeatureStatus(
        name="planner",
        enabled=enabled,
        configured=configured,
        reason=reason,
        extras={
            "max_steps": getattr(s, "planner_max_steps", 6),
            "max_parallel_tasks": getattr(s, "planner_max_parallel_tasks", 8),
            "subquery_enabled": getattr(s, "planner_subquery_enabled", True),
            "llm_available": has_llm,
        },
    )


# ── Auto-ingest after scan ────────────────────────────────────────────────────

def auto_ingest_enabled() -> bool:
    """Should Phase-2 ingestion hook fire after every scan?"""
    return bool(getattr(get_settings(), "agentic_auto_ingest_after_scan", False))


# ── Hybrid Retrieval (Phase 4) ────────────────────────────────────────────────

def retrieval_status() -> FeatureStatus:
    """
    Retrieval readiness — requires master switch + retrieval flag + Qdrant + embeddings.
    Keyword / SQL / graph legs degrade gracefully when their backends are unavailable.
    """
    s = get_settings()
    enabled = bool(getattr(s, "retrieval_enabled", False))
    q = qdrant_status()
    e = embeddings_status()

    configured = q.configured and e.configured
    reason = ""
    if not enabled:
        reason = "RETRIEVAL_ENABLED=false"
    elif not q.enabled:
        reason = "QDRANT_ENABLED=false (required for vector leg)"
    elif not q.configured:
        reason = q.reason or "Qdrant not configured"
    elif not e.configured:
        reason = e.reason or "Embeddings not configured"

    return FeatureStatus(
        name="retrieval",
        enabled=enabled,
        configured=configured,
        reason=reason,
        extras={
            "keyword_leg": bool(getattr(s, "retrieval_keyword_enabled", True)),
            "sql_leg": bool(getattr(s, "retrieval_sql_enabled", True)),
            "graph_leg": bool(getattr(s, "retrieval_graph_enabled", True)),
            "rerank": bool(getattr(s, "retrieval_rerank_enabled", True)),
            "generate_answer": bool(getattr(s, "retrieval_generate_answer_enabled", False)),
            "rrf_k": getattr(s, "retrieval_rrf_k", 60),
        },
    )


# ── Enterprise Recommendation Engine (Phase 7) ────────────────────────────────

def recommendations_status() -> FeatureStatus:
    """Recommendation engine readiness — independent of retrieval when SQL data exists."""
    s = get_settings()
    enabled = bool(getattr(s, "recommendations_enabled", False))
    reason = "" if enabled else "RECOMMENDATIONS_ENABLED=false"
    return FeatureStatus(
        name="recommendations",
        enabled=enabled,
        configured=True,
        reason=reason,
        extras={
            "max_per_run": getattr(s, "recommendations_max_per_run", 50),
            "min_confidence": getattr(s, "recommendations_min_confidence", 0.3),
            "auto_attach_planner": getattr(s, "recommendations_auto_attach_planner", False),
            "auto_attach_retrieval": getattr(s, "recommendations_auto_attach_retrieval", False),
        },
    )


# ── Continuous Intelligence Engine (Phase 8) ───────────────────────────────────

def intelligence_status() -> FeatureStatus:
    s = get_settings()
    enabled = bool(getattr(s, "intelligence_enabled", False))
    reason = "" if enabled else "INTELLIGENCE_ENABLED=false"
    return FeatureStatus(
        name="intelligence",
        enabled=enabled,
        configured=True,
        reason=reason,
        extras={
            "trend_max_scans": getattr(s, "intelligence_trend_max_scans", 24),
            "auto_capture_snapshot": getattr(s, "intelligence_auto_capture_snapshot", False),
        },
    )


# ── Aggregate report ──────────────────────────────────────────────────────────

def full_status() -> dict[str, Any]:
    """Single payload describing every agentic subsystem — used by /api/agentic/health."""
    return {
        "version": "0.8.0",
        "agentic_enabled": is_agentic_enabled(),
        "auto_ingest_after_scan": auto_ingest_enabled(),
        "subsystems": {
            "qdrant":           qdrant_status().to_dict(),
            "embeddings":       embeddings_status().to_dict(),
            "retrieval":        retrieval_status().to_dict(),
            "mcp_gateway":      mcp_status().to_dict(),
            "planner":          planner_status().to_dict(),
            "recommendations":  recommendations_status().to_dict(),
            "intelligence":     intelligence_status().to_dict(),
        },
    }
