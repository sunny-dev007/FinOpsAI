"""
Metadata enrichment for chunks.

Adds FinOps-domain metadata that we'll later use for **filtered retrieval**:
    scan_id          — UUID of the parent scan (so re-scans replace old data)
    source           — 'markdown' | 'json' | 'ai_analysis'
    subscription_ids — list of GUIDs found in the chunk
    resource_types   — list of microsoft.* type strings found in the chunk
    signal_category  — derived from breadcrumbs ('cost', 'utilization', …)
    advisor_category — 'Cost' | 'Security' | … if mentioned
    billing_months   — list of YYYY-MM strings found in the chunk
    generated_at     — ISO timestamp of the parent scan
    tenant_id        — owning Azure AD tenant
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from agentic.ingestion.chunker import Chunk


# ── Regexes ──────────────────────────────────────────────────────────────────

_SUBSCRIPTION_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_RESOURCE_TYPE_RE = re.compile(r"\bmicrosoft\.[a-z]+(?:/[a-z]+){1,3}\b", re.IGNORECASE)
_BILLING_MONTH_RE = re.compile(r"\b20\d{2}-(0[1-9]|1[0-2])\b")

# Map breadcrumb keywords → category (matches `exporters/ai_insights.py` CATEGORIES)
_CATEGORY_HINTS = (
    ("underutilised_compute", "utilization"),
    ("idle_web_apps", "utilization"),
    ("high_memory_pressure", "utilization"),
    ("zero_transaction_storage", "cost"),
    ("top_cost_drivers", "cost"),
    ("degraded_state", "compliance_security"),
    ("no_metrics", "compliance_security"),
    ("Top Cost Drivers", "cost"),
    ("Optimisation Signals", "cost"),
    ("Resource Inventory", "inventory"),
    ("Resource Groups", "inventory"),
    ("Performance Metrics", "utilization"),
    ("Executive Summary", "executive"),
)


@dataclass
class EnrichedChunk:
    """Chunk + structured metadata for Qdrant payload."""
    chunk: Chunk
    metadata: dict[str, Any] = field(default_factory=dict)


# ── Public API ───────────────────────────────────────────────────────────────

def enrich(
    chunks: list[Chunk],
    *,
    scan_id: str,
    source: str,
    tenant_id: str | None = None,
    generated_at: str | None = None,
    extra: dict[str, Any] | None = None,
) -> list[EnrichedChunk]:
    """
    Attach metadata to every chunk.
    Returns a parallel list of EnrichedChunk wrappers (originals untouched).
    """
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    extras = dict(extra or {})
    out: list[EnrichedChunk] = []

    for chunk in chunks:
        text = chunk.text
        subs = sorted(set(_SUBSCRIPTION_RE.findall(text)))
        rtypes = sorted({m.lower() for m in _RESOURCE_TYPE_RE.findall(text)})
        months = sorted(set(m.group(0) for m in _BILLING_MONTH_RE.finditer(text)))
        category = _infer_category(chunk.breadcrumbs, text)

        metadata = {
            "scan_id":          scan_id,
            "source":           source,
            "tenant_id":        tenant_id,
            "generated_at":     generated_at,
            "title":            chunk.title,
            "breadcrumbs":      chunk.breadcrumbs,
            "subscription_ids": subs,
            "resource_types":   rtypes,
            "billing_months":   months,
            "signal_category":  category,
            "section_type":     chunk.tags.get("section_type"),
            "token_count":      chunk.token_count,
            "content_hash":     chunk.content_hash,
        }

        # ── Phase 3 enrichments (payload schema v2 — backward-compatible) ────
        # Adds an enterprise category + classification confidence to every chunk
        # without removing or renaming any v1 field. Older consumers ignore these.
        try:
            from agentic.knowledge import PAYLOAD_SCHEMA_VERSION
            from agentic.knowledge.classifier import DocumentClassifier
            _classifier = DocumentClassifier()
            cls = _classifier.classify(
                text=chunk.text,
                title=chunk.title,
                breadcrumbs=chunk.breadcrumbs,
                signal_category=category,
            )
            metadata["payload_schema_version"]    = PAYLOAD_SCHEMA_VERSION
            metadata["enterprise_category"]       = cls.primary
            metadata["enterprise_secondary"]      = cls.secondary
            metadata["enterprise_confidence"]     = cls.confidence
        except Exception:
            # If knowledge layer fails to load (e.g. during partial install),
            # the chunk still ships with v1 metadata — never block ingestion.
            metadata.setdefault("payload_schema_version", 1)

        # Allow callers to override / extend
        metadata.update(extras)

        out.append(EnrichedChunk(chunk=chunk, metadata=metadata))
    return out


def _infer_category(breadcrumbs: list[str], text: str) -> str:
    """Pick the strongest FinOps category signal from breadcrumbs first, then content."""
    bc_join = " ".join(breadcrumbs).lower()
    for needle, cat in _CATEGORY_HINTS:
        if needle.lower() in bc_join:
            return cat
    # Fall back to content scan
    low = text.lower()
    for needle, cat in _CATEGORY_HINTS:
        if needle.lower() in low:
            return cat
    return "general"
