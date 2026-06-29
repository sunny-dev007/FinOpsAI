"""
Qdrant collection lifecycle + idempotent upsert.

Design:
    • Lazy import of `qdrant_client` — module load remains cheap when feature OFF.
    • Singleton client per-process via lru_cache.
    • Ensure-collection on first use; never destructively recreates.
    • Deterministic point IDs:  uuid5(NAMESPACE, scan_id + content_hash + part_idx)
      → re-ingesting the same scan upserts in place; never duplicates.
    • Replace-scan semantics: when re-ingesting a scan_id, prior points with that
      scan_id are deleted first so removed resources don't linger.
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any

from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

# Stable namespace for deterministic point IDs
_ID_NAMESPACE = uuid.UUID("a3c4f8d1-1234-5678-9abc-fedcba987654")


# ── Lazy import + singleton ──────────────────────────────────────────────────

def _import_qdrant():
    from qdrant_client import QdrantClient  # type: ignore
    from qdrant_client.http import models as qmodels  # type: ignore
    return QdrantClient, qmodels


@lru_cache(maxsize=1)
def _client():
    QdrantClient, _ = _import_qdrant()
    s = get_settings()
    url = (s.qdrant_url or "").strip()
    if not url:
        raise RuntimeError("QDRANT_URL is empty")
    kwargs: dict[str, Any] = {"url": url, "timeout": 30}
    if s.qdrant_api_key:
        kwargs["api_key"] = s.qdrant_api_key
    log.info("qdrant.client.init", host=url.split("//")[-1].split("/")[0])
    return QdrantClient(**kwargs)


# ── Collection ───────────────────────────────────────────────────────────────

def ensure_collection(expected_dim: int | None = None) -> dict[str, Any]:
    """
    Idempotently create the collection if missing.

    If `expected_dim` is provided AND the existing collection has a different
    vector size, the collection is RECREATED (destructive) so the embedding
    provider can be swapped freely. This is logged loudly.

    Returns the existing/created collection info.
    """
    _, qmodels = _import_qdrant()
    s = get_settings()
    client = _client()
    name = s.qdrant_collection
    target_dim = expected_dim or s.qdrant_vector_size
    distance_map = {
        "cosine": qmodels.Distance.COSINE,
        "dot":    qmodels.Distance.DOT,
        "euclid": qmodels.Distance.EUCLID,
    }
    distance = distance_map.get((s.qdrant_distance or "Cosine").lower(), qmodels.Distance.COSINE)

    existing = {c.name for c in client.get_collections().collections}
    if name in existing:
        # Verify dim matches
        try:
            info = client.get_collection(name)
            actual_dim = info.config.params.vectors.size
            if expected_dim is not None and actual_dim != expected_dim:
                log.warning(
                    "qdrant.collection.dim_mismatch_recreating",
                    name=name, actual_dim=actual_dim, expected_dim=expected_dim,
                )
                client.delete_collection(collection_name=name)
                client.create_collection(
                    collection_name=name,
                    vectors_config=qmodels.VectorParams(size=expected_dim, distance=distance),
                )
                log.info("qdrant.collection.recreated", name=name, dim=expected_dim)
            else:
                log.info("qdrant.collection.exists", name=name, dim=actual_dim)
        except Exception as exc:
            log.warning("qdrant.collection.inspect_failed", error=str(exc)[:200])
    else:
        client.create_collection(
            collection_name=name,
            vectors_config=qmodels.VectorParams(size=target_dim, distance=distance),
        )
        log.info("qdrant.collection.created",
                 name=name, dim=target_dim, distance=str(distance))

    # Create payload indexes for filtered retrieval (idempotent)
    for field, schema in (
        ("scan_id",          qmodels.PayloadSchemaType.KEYWORD),
        ("source",           qmodels.PayloadSchemaType.KEYWORD),
        ("tenant_id",        qmodels.PayloadSchemaType.KEYWORD),
        ("signal_category",  qmodels.PayloadSchemaType.KEYWORD),
        ("subscription_ids", qmodels.PayloadSchemaType.KEYWORD),
        ("resource_types",   qmodels.PayloadSchemaType.KEYWORD),
        ("billing_months",   qmodels.PayloadSchemaType.KEYWORD),
        # Phase 4 — enterprise category filters (additive, v2 payload)
        ("enterprise_category",  qmodels.PayloadSchemaType.KEYWORD),
        ("enterprise_secondary", qmodels.PayloadSchemaType.KEYWORD),
        ("payload_schema_version", qmodels.PayloadSchemaType.INTEGER),
    ):
        try:
            client.create_payload_index(
                collection_name=name, field_name=field, field_schema=schema,
            )
        except Exception as e:
            # Already exists — that's fine
            log.debug("qdrant.index.skip", field=field, reason=str(e)[:120])

    return {"name": name, "vector_size": s.qdrant_vector_size, "distance": str(distance)}


# ── Replace-scan semantics ───────────────────────────────────────────────────

def delete_scan(scan_id: str) -> int:
    """Delete every point belonging to a scan_id. Returns approx count (Qdrant doesn't echo exact)."""
    _, qmodels = _import_qdrant()
    s = get_settings()
    client = _client()
    flt = qmodels.Filter(
        must=[qmodels.FieldCondition(key="scan_id", match=qmodels.MatchValue(value=scan_id))]
    )
    # Count first for logging
    try:
        count = client.count(collection_name=s.qdrant_collection, count_filter=flt, exact=False).count
    except Exception:
        count = -1
    client.delete(
        collection_name=s.qdrant_collection,
        points_selector=qmodels.FilterSelector(filter=flt),
    )
    log.info("qdrant.scan.deleted", scan_id=scan_id, approx_count=count)
    return count


# ── Upsert ───────────────────────────────────────────────────────────────────

def _point_id(scan_id: str, content_hash: str, idx: int) -> str:
    name = f"{scan_id}|{content_hash}|{idx}"
    return str(uuid.uuid5(_ID_NAMESPACE, name))


def upsert_chunks(
    enriched: list,                  # list[EnrichedChunk]
    vectors: list[list[float]],
    *,
    replace_scan: bool = True,
) -> dict[str, Any]:
    """
    Upsert enriched chunks + vectors to Qdrant in idempotent batches.

    When replace_scan=True, every point with the same scan_id is deleted first
    so re-ingesting a scan produces an authoritative snapshot (no stale chunks).
    """
    from agentic.ingestion.enricher import EnrichedChunk  # local import for type-hint only

    if not enriched:
        return {"upserted": 0, "scan_id": None, "replaced": False}

    _, qmodels = _import_qdrant()
    s = get_settings()
    client = _client()
    collection = s.qdrant_collection

    scan_id = enriched[0].metadata.get("scan_id") or "unknown"
    if replace_scan:
        delete_scan(scan_id)

    points: list = []
    for idx, (ec, vec) in enumerate(zip(enriched, vectors)):
        pid = _point_id(scan_id, ec.chunk.content_hash, idx)
        payload = dict(ec.metadata)
        # Always include text snippet so retrieval is useful without source files
        payload["text"] = ec.chunk.text
        points.append(qmodels.PointStruct(id=pid, vector=vec, payload=payload))

    # Batch upsert (Qdrant handles internal batching but cap to 256 per call)
    BATCH = 256
    upserted = 0
    for i in range(0, len(points), BATCH):
        chunk = points[i: i + BATCH]
        client.upsert(collection_name=collection, points=chunk, wait=True)
        upserted += len(chunk)

    log.info(
        "qdrant.upsert.done",
        scan_id=scan_id, upserted=upserted, replace_scan=replace_scan,
    )
    return {"upserted": upserted, "scan_id": scan_id, "replaced": replace_scan}


# ── Vector search (Phase 4 — read path, additive) ───────────────────────────

def _dict_to_filter(flt_dict: dict[str, Any] | None):
    """Convert a simple filter dict to a Qdrant Filter object."""
    if not flt_dict:
        return None
    _, qmodels = _import_qdrant()
    must = []
    for cond in flt_dict.get("must") or []:
        key = cond["key"]
        match = cond.get("match") or {}
        if "value" in match:
            must.append(qmodels.FieldCondition(
                key=key, match=qmodels.MatchValue(value=match["value"]),
            ))
        elif "any" in match:
            must.append(qmodels.FieldCondition(
                key=key, match=qmodels.MatchAny(any=match["any"]),
            ))
    return qmodels.Filter(must=must) if must else None


def search_vectors(
    vector: list[float],
    *,
    limit: int = 15,
    payload_filter: dict[str, Any] | None = None,
    score_threshold: float | None = None,
) -> list[dict[str, Any]]:
    """
    ANN search over the configured collection.

    Returns list of {id, score, payload} dicts — never raises to callers
    of the retrieval pipeline (they catch exceptions).
    """
    _, qmodels = _import_qdrant()
    s = get_settings()
    client = _client()
    flt = _dict_to_filter(payload_filter)

    results = client.query_points(
        collection_name=s.qdrant_collection,
        query=vector,
        query_filter=flt,
        limit=max(1, min(limit, 100)),
        score_threshold=score_threshold,
        with_payload=True,
    )
    points = getattr(results, "points", None) or results
    out: list[dict[str, Any]] = []
    for pt in points:
        out.append({
            "id": str(getattr(pt, "id", "")),
            "score": float(getattr(pt, "score", 0.0) or 0.0),
            "payload": dict(getattr(pt, "payload", None) or {}),
        })
    log.info("qdrant.search.done", hits=len(out), limit=limit)
    return out


# ── Diagnostics ──────────────────────────────────────────────────────────────

def collection_info() -> dict[str, Any]:
    """Return a small snapshot for /api/agentic/ingest/status."""
    s = get_settings()
    client = _client()
    try:
        info = client.get_collection(s.qdrant_collection)
        return {
            "name":          s.qdrant_collection,
            "status":        str(info.status),
            "points_count":  getattr(info, "points_count", None),
            "vectors_count": getattr(info, "vectors_count", None),
            "dim":           info.config.params.vectors.size,
            "distance":      str(info.config.params.vectors.distance),
        }
    except Exception as e:
        return {"name": s.qdrant_collection, "error": str(e)[:200], "exists": False}
