"""
Qdrant semantic vector search leg.

Embeds the query and searches the finops_scan_reports collection with
payload filters derived from RetrievalFilters.
"""

from __future__ import annotations

from typing import Any

from agentic.ingestion.embedder import embed_query, model_for_vector_dim
from agentic.ingestion.qdrant_store import collection_info, search_vectors
from agentic.retrieval.models import RetrievalFilters, RetrievalHit
from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)


async def vector_search(
    query: str,
    filters: RetrievalFilters,
    *,
    top_k: int | None = None,
) -> list[RetrievalHit]:
    """Run ANN search over Qdrant with metadata filters."""
    s = get_settings()
    limit = top_k or s.retrieval_vector_top_k

    col = collection_info()
    target_dim = int(col.get("dim") or s.qdrant_vector_size or 1536)
    embed_model = model_for_vector_dim(target_dim)

    try:
        emb = await embed_query(query, model=embed_model)
    except Exception as exc:
        log.warning(
            "retrieval.vector.embed_failed",
            error=str(exc)[:200],
            model=embed_model,
            collection_dim=target_dim,
        )
        return []

    if emb.dim and emb.dim != target_dim:
        log.warning(
            "retrieval.vector.dim_mismatch",
            query_dim=emb.dim,
            collection_dim=target_dim,
            model=embed_model,
        )
        return []

    vector = emb.vectors[0]
    for level, candidate in enumerate(_filter_relaxation_chain(filters)):
        payload_filter = _build_qdrant_filter(candidate) if candidate is not None else None
        try:
            raw = search_vectors(vector, limit=limit, payload_filter=payload_filter)
        except Exception as exc:
            log.warning(
                "retrieval.vector.search_failed",
                error=str(exc)[:200],
                filter_level=level,
            )
            continue

        hits = _hits_from_raw(raw)
        if hits:
            if level > 0:
                log.info(
                    "retrieval.vector.relaxed_filter",
                    filter_level=level,
                    raw=len(raw),
                    hits=len(hits),
                )
            log.info("retrieval.vector.done", query_len=len(query), hits=len(hits))
            return hits[:limit]

    log.info("retrieval.vector.done", query_len=len(query), hits=0)
    return []


def _filter_relaxation_chain(filters: RetrievalFilters) -> list[RetrievalFilters | None]:
    """
    Progressive filter relaxation.

    Intent-derived signal/enterprise categories can over-filter to stale points
    with empty payloads — relax before falling back to SQL.
    """
    chain: list[RetrievalFilters | None] = [filters]

    if filters.signal_category or filters.enterprise_category:
        chain.append(
            RetrievalFilters(
                scan_id=filters.scan_id,
                tenant_id=filters.tenant_id,
                subscription_ids=list(filters.subscription_ids),
                resource_types=list(filters.resource_types),
                billing_months=list(filters.billing_months),
            )
        )

    if filters.subscription_ids:
        chain.append(
            RetrievalFilters(
                scan_id=filters.scan_id,
                tenant_id=filters.tenant_id,
                resource_types=list(filters.resource_types),
                billing_months=list(filters.billing_months),
            )
        )

    if filters.scan_id or filters.tenant_id or filters.resource_types or filters.billing_months:
        chain.append(
            RetrievalFilters(
                scan_id=filters.scan_id,
                tenant_id=filters.tenant_id,
            )
        )

    chain.append(None)

    seen: set[str] = set()
    out: list[RetrievalFilters | None] = []
    for item in chain:
        key = "none" if item is None else repr(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _hits_from_raw(raw: list[dict[str, Any]]) -> list[RetrievalHit]:
    hits: list[RetrievalHit] = []
    for rank, pt in enumerate(raw, start=1):
        payload = pt.get("payload") or {}
        if not payload:
            continue
        text = (payload.get("text") or "").strip()
        title = str(payload.get("title") or "").strip()
        if not text:
            text = title
        if not text:
            continue
        hits.append(
            RetrievalHit(
                hit_id=f"vector:{pt.get('id')}",
                source="vector",
                text=text,
                score=float(pt.get("score") or 0.0),
                title=title,
                metadata={
                    "point_id": pt.get("id"),
                    "scan_id": payload.get("scan_id"),
                    "source_file": payload.get("source"),
                    "signal_category": payload.get("signal_category"),
                    "enterprise_category": payload.get("enterprise_category"),
                    "breadcrumbs": payload.get("breadcrumbs"),
                    "subscription_ids": payload.get("subscription_ids"),
                    "resource_types": payload.get("resource_types"),
                    "rank": rank,
                },
            )
        )
    return hits


def _build_qdrant_filter(filters: RetrievalFilters) -> dict[str, Any] | None:
    """Build a Qdrant filter dict for search_vectors."""
    must: list[dict[str, Any]] = []
    if filters.scan_id:
        must.append({"key": "scan_id", "match": {"value": filters.scan_id}})
    if filters.tenant_id:
        must.append({"key": "tenant_id", "match": {"value": filters.tenant_id}})
    if filters.signal_category:
        must.append({"key": "signal_category", "match": {"value": filters.signal_category}})
    if filters.enterprise_category:
        must.append({"key": "enterprise_category", "match": {"value": filters.enterprise_category}})
    if filters.subscription_ids:
        must.append(
            {"key": "subscription_ids", "match": {"any": list(filters.subscription_ids[:10])}}
        )
    if filters.resource_types:
        must.append(
            {"key": "resource_types", "match": {"any": [t.lower() for t in filters.resource_types[:10]]}}
        )
    if filters.billing_months:
        must.append(
            {"key": "billing_months", "match": {"any": list(filters.billing_months[:6])}}
        )
    if not must:
        return None
    return {"must": must}
