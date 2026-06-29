"""
Citation builder — structured provenance for each evidence hit.
"""

from __future__ import annotations

from agentic.retrieval.models import Citation, RetrievalHit


def build_citations(hits: list[RetrievalHit]) -> list[Citation]:
    """Convert hits into numbered citations for LLM prompts and UI."""
    citations: list[Citation] = []
    for i, hit in enumerate(hits, start=1):
        cite_id = f"[{i}]"
        meta = hit.metadata or {}
        label_parts = [hit.source.upper()]
        if hit.title:
            label_parts.append(hit.title)
        elif meta.get("rel_type"):
            label_parts.append(meta["rel_type"])

        excerpt = hit.text[:400].replace("\n", " ").strip()
        if len(hit.text) > 400:
            excerpt += "…"

        citations.append(
            Citation(
                cite_id=cite_id,
                source=hit.source,
                label=" · ".join(label_parts),
                excerpt=excerpt,
                scan_id=meta.get("scan_id"),
                resource_id=meta.get("resource_id") or meta.get("source_id"),
                url_hint=meta.get("path"),
            )
        )
    return citations
