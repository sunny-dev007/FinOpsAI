"""
Reciprocal Rank Fusion (RRF) — merge ranked lists from heterogeneous sources.

score(d) = sum_over_legs( 1 / (k + rank(d)) )
"""

from __future__ import annotations

from agentic.retrieval.models import RetrievalHit


def reciprocal_rank_fusion(
    ranked_lists: dict[str, list[RetrievalHit]],
    *,
    k: int = 60,
    top_n: int = 20,
) -> list[RetrievalHit]:
    """
    Fuse multiple ranked hit lists into one ordered list.

    Parameters
    ----------
    ranked_lists : dict[str, list[RetrievalHit]]
        Keys are leg names (vector, keyword, sql, graph).
    k : int
        RRF constant (default 60, standard from literature).
    top_n : int
        Maximum hits to return after fusion.
    """
    scores: dict[str, float] = {}
    best: dict[str, RetrievalHit] = {}

    for leg, hits in ranked_lists.items():
        for rank, hit in enumerate(hits, start=1):
            hid = hit.hit_id
            scores[hid] = scores.get(hid, 0.0) + 1.0 / (k + rank)
            hit.ranks[leg] = rank
            if hid not in best:
                best[hid] = hit
            else:
                # Merge metadata from duplicate legs
                existing = best[hid]
                existing.ranks.update(hit.ranks)
                if hit.score > existing.score:
                    existing.score = hit.score
                existing.metadata.setdefault("also_in", []).append(leg)

    fused: list[RetrievalHit] = []
    for hid, rrf_score in sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_n]:
        hit = best[hid]
        hit.rrf_score = round(rrf_score, 6)
        fused.append(hit)
    return fused
