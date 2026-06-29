"""
Knowledge graph search leg — BFS expansion over resource_relationships.
"""

from __future__ import annotations

import hashlib
import re

from agentic.knowledge.store import KnowledgeStore
from agentic.retrieval.models import RetrievalFilters, RetrievalHit
from db.connection import get_session
from utils.logger import get_logger

log = get_logger(__name__)

_RESOURCE_ID_RE = re.compile(
    r"/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^\s/]+/providers/[^\s]+",
    re.IGNORECASE,
)


async def graph_search(
    query: str,
    resource_hints: list[str],
    filters: RetrievalFilters,
    *,
    hops: int = 1,
    top_k: int = 15,
) -> list[RetrievalHit]:
    """Expand from seed resources via relationship edges."""
    seeds = list(resource_hints) + _RESOURCE_ID_RE.findall(query or "")
    if not seeds:
        log.debug("retrieval.graph.no_seeds")
        return []

    hits: list[RetrievalHit] = []
    visited: set[str] = set()
    frontier = [s.lower() for s in seeds[:5]]

    try:
        async with get_session() as session:
            for hop in range(max(1, hops)):
                next_frontier: list[str] = []
                for seed in frontier:
                    if seed in visited:
                        continue
                    visited.add(seed)

                    for direction, id_key in (("out", "source_id"), ("in", "target_id")):
                        kwargs = {id_key: seed, "scan_id": filters.scan_id, "limit": 50}
                        edges = await KnowledgeStore.relationships_for(session, **kwargs)
                        for edge in edges:
                            other_id = edge["target_id"] if id_key == "source_id" else edge["source_id"]
                            other_lower = other_id.lower()
                            if other_lower not in visited:
                                next_frontier.append(other_lower)

                            text_blob = (
                                f"Graph edge: {edge['source_id']} "
                                f"--{edge['rel_type']}--> {edge['target_id']}"
                            )
                            hid = hashlib.sha256(
                                f"{edge['source_id']}:{edge['rel_type']}:{edge['target_id']}".encode()
                            ).hexdigest()[:16]
                            hits.append(
                                RetrievalHit(
                                    hit_id=f"graph:{hid}",
                                    source="graph",
                                    text=text_blob,
                                    score=1.0 / (hop + 1),
                                    title=edge["rel_type"],
                                    metadata={
                                        "source_id": edge["source_id"],
                                        "target_id": edge["target_id"],
                                        "rel_type": edge["rel_type"],
                                        "scan_id": edge.get("scan_id"),
                                        "hop": hop,
                                    },
                                )
                            )
                frontier = next_frontier[:20]
    except Exception as exc:
        log.warning("retrieval.graph.failed", error=str(exc)[:200])
        return []

    # Dedupe by hit_id, cap
    seen: set[str] = set()
    out: list[RetrievalHit] = []
    for h in hits:
        if h.hit_id in seen:
            continue
        seen.add(h.hit_id)
        out.append(h)
        if len(out) >= top_k:
            break

    log.info("retrieval.graph.done", hits=len(out), seeds=len(seeds))
    return out
