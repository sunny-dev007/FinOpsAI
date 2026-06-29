"""
Evidence validation — ensure retrieved content is non-empty and grounded.
"""

from __future__ import annotations

import re

from agentic.retrieval.models import EvidenceReport, RetrievalHit

_RESOURCE_RE = re.compile(r"\bmicrosoft\.[a-z]+/[a-z]+", re.IGNORECASE)
_MONEY_RE = re.compile(r"[₹$]\s?\d|INR\s?\d|USD\s?\d|\d+\s?(?:INR|USD)", re.IGNORECASE)


def validate_evidence(
    query: str,
    hits: list[RetrievalHit],
    *,
    min_hits: int = 1,
) -> EvidenceReport:
    """Check that we have usable evidence for the query."""
    gaps: list[str] = []
    warnings: list[str] = []

    if len(hits) < min_hits:
        gaps.append(f"Only {len(hits)} evidence hits (minimum {min_hits})")

    validated = 0
    for hit in hits:
        text = hit.text or ""
        if len(text.strip()) < 20:
            warnings.append(f"Short excerpt: {hit.hit_id}")
            continue
        validated += 1

    # Query-specific checks
    q_lower = query.lower()
    if any(k in q_lower for k in ("cost", "spend", "billing")):
        if not any(_MONEY_RE.search(h.text) for h in hits):
            gaps.append("Query asks about cost but no monetary values in evidence")
    if "resource" in q_lower or "vm" in q_lower:
        if not any(_RESOURCE_RE.search(h.text) for h in hits):
            if not any(h.metadata.get("resource_id") for h in hits):
                gaps.append("Query mentions resources but no resource identifiers in evidence")

    valid = validated >= min_hits and len(gaps) == 0
    return EvidenceReport(
        valid=valid,
        total_hits=len(hits),
        validated_hits=validated,
        gaps=gaps,
        warnings=warnings[:10],
    )
