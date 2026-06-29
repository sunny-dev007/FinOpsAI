"""
Hit merge and deduplication across parallel retrieval tasks.
"""

from __future__ import annotations

from agentic.retrieval.models import RetrievalHit


def merge_hits(lists: list[list[RetrievalHit]]) -> list[RetrievalHit]:
    """
    Merge multiple hit lists, deduplicating by hit_id.

    When duplicates appear across sub-queries, keep the highest score and
    merge metadata.
    """
    best: dict[str, RetrievalHit] = {}
    for hits in lists:
        for hit in hits:
            existing = best.get(hit.hit_id)
            if existing is None:
                best[hit.hit_id] = hit
            else:
                if hit.score > existing.score:
                    existing.score = hit.score
                existing.metadata.setdefault("also_from", []).append(
                    hit.metadata.get("sub_query", "")
                )
    merged = list(best.values())
    merged.sort(key=lambda h: h.score, reverse=True)
    return merged
