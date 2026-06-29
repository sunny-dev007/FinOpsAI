"""
Enterprise prompt builder — evidence-bounded system + user prompts for LLM.
"""

from __future__ import annotations

from agentic.retrieval.models import Citation, ConfidenceReport, QueryIntent, RetrievalFilters


_SYSTEM = """\
You are an Enterprise Azure FinOps analyst assistant.

RULES (mandatory):
1. Answer ONLY using the EVIDENCE and CITATIONS provided below.
2. Never invent resource names, costs, or recommendations not present in the evidence.
3. Cite sources inline using [1], [2], etc. matching the CITATIONS section.
4. If evidence is insufficient, state exactly what is missing — do not guess.
5. Be direct and executive-ready. Lead with the highest-impact finding.
6. Quantify savings in INR when monetary values appear in evidence.
"""


def build_prompt(
    query: str,
    compressed_context: str,
    citations: list[Citation],
    intent: QueryIntent,
    filters: RetrievalFilters,
    confidence: ConfidenceReport,
) -> str:
    """Assemble the full prompt for Claude / GPT."""
    cite_block = "\n".join(
        f"{c.cite_id} [{c.source}] {c.label}: {c.excerpt}"
        for c in citations
    ) or "(no citations)"

    filter_lines = []
    if filters.scan_id:
        filter_lines.append(f"scan_id={filters.scan_id}")
    if filters.enterprise_category:
        filter_lines.append(f"category={filters.enterprise_category}")
    if filters.subscription_ids:
        filter_lines.append(f"subscriptions={', '.join(filters.subscription_ids[:5])}")
    filter_summary = ", ".join(filter_lines) or "none"

    user = f"""\
USER QUESTION:
{query}

DETECTED INTENT:
- primary: {intent.primary_category}
- confidence: {intent.confidence:.2f}
- keywords: {', '.join(intent.keywords) or 'none'}

ACTIVE FILTERS:
{filter_summary}

RETRIEVAL CONFIDENCE: {confidence.level} ({confidence.score:.2f})
{confidence.rationale}

EVIDENCE:
{compressed_context or '(empty — refuse to answer beyond stating evidence is missing)'}

CITATIONS:
{cite_block}

Respond in clear prose. Use inline citation markers [n] when referencing evidence."""

    return f"{_SYSTEM}\n\n{user}"
