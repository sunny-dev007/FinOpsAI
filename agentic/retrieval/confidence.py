"""
Confidence scoring for the retrieval bundle.
"""

from __future__ import annotations

from agentic.retrieval.models import ConfidenceReport, EvidenceReport, QueryIntent, RetrievalHit


def score_confidence(
    intent: QueryIntent,
    hits: list[RetrievalHit],
    evidence: EvidenceReport,
) -> ConfidenceReport:
    """
    Compute aggregate confidence from intent clarity, source diversity,
    rerank scores, and evidence validation.
    """
    factors: dict[str, float] = {}

    # Intent clarity
    factors["intent"] = min(1.0, intent.confidence)

    # Source diversity (0–1 based on unique legs)
    legs = {h.source for h in hits}
    factors["source_diversity"] = min(1.0, len(legs) / 4.0)

    # Hit volume
    factors["hit_volume"] = min(1.0, len(hits) / 10.0)

    # Rerank quality (average normalized rerank score if present)
    rerank_scores = [h.rerank_score for h in hits if h.rerank_score is not None]
    if rerank_scores:
        avg = sum(rerank_scores) / len(rerank_scores)
        factors["rerank"] = min(1.0, max(0.0, avg))
    else:
        factors["rerank"] = 0.5

    # Evidence validation
    factors["evidence"] = 1.0 if evidence.valid else max(0.2, evidence.validated_hits / max(1, evidence.total_hits))

    # Weighted score
    weights = {"intent": 0.15, "source_diversity": 0.25, "hit_volume": 0.20, "rerank": 0.20, "evidence": 0.20}
    score = sum(factors[k] * weights[k] for k in weights)

    if score >= 0.75:
        level = "high"
    elif score >= 0.45:
        level = "medium"
    else:
        level = "low"

    rationale = (
        f"{len(hits)} hits from {len(legs)} source(s); "
        f"intent={intent.primary_category} ({intent.confidence:.2f}); "
        f"evidence_valid={evidence.valid}"
    )

    return ConfidenceReport(
        level=level,
        score=round(score, 4),
        factors={k: round(v, 4) for k, v in factors.items()},
        rationale=rationale,
    )
