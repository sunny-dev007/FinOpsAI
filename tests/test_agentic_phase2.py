"""
Phase 2 (Ingestion Pipeline) tests.

These tests cover the parser → chunker → enricher pipeline in isolation
(no network) plus an *opt-in* end-to-end smoke test that hits Qdrant + OpenAI
only when run with `--run-live` to keep CI free.
"""

from __future__ import annotations

import json

import pytest

from agentic.ingestion.chunker import chunk_sections
from agentic.ingestion.enricher import enrich
from agentic.ingestion.parser import parse_json, parse_markdown


# ── Parser tests ─────────────────────────────────────────────────────────────

class TestMarkdownParser:
    def test_empty_input_returns_empty(self):
        assert parse_markdown("") == []
        assert parse_markdown("   \n\n  ") == []

    def test_document_without_headings(self):
        sections = parse_markdown("Just some prose.\n\nMore prose.")
        assert len(sections) == 1
        assert sections[0].title == "Document"
        assert "Just some prose" in sections[0].text

    def test_simple_two_section_doc(self):
        md = "# Title\n\nIntro.\n\n## A\n\nAlpha body.\n\n## B\n\nBeta body."
        sections = parse_markdown(md)
        titles = [s.title for s in sections]
        assert "Title" in titles
        assert "A" in titles
        assert "B" in titles
        # 'A' section text should contain 'Alpha body' but not 'Beta body'
        a = next(s for s in sections if s.title == "A")
        assert "Alpha body" in a.text
        assert "Beta body" not in a.text

    def test_breadcrumb_hierarchy(self):
        md = "# Root\n\n## Child\n\n### Grandchild\n\nleaf"
        sections = parse_markdown(md)
        gc = next(s for s in sections if s.title == "Grandchild")
        assert gc.breadcrumbs == ["Root", "Child", "Grandchild"]
        assert gc.heading_level == 3

    def test_preamble_preserved(self):
        md = "Front matter line.\n\n# Heading\n\nbody"
        sections = parse_markdown(md)
        assert sections[0].title == "Preamble"
        assert "Front matter" in sections[0].text


class TestJsonParser:
    def test_dict_with_known_top_keys(self):
        data = {
            "meta": {"a": 1},
            "signals": {"underutilised_compute": [{"r": "vm1"}]},
            "summary": {"total": 5},
        }
        sections = parse_json(data)
        titles = {s.title for s in sections}
        assert "meta" in titles
        assert "signals" in titles
        assert "summary" in titles

    def test_dict_with_unknown_keys_groups_into_other(self):
        sections = parse_json({"weird_field": 1, "another": "x"})
        assert any(s.title == "other" for s in sections)

    def test_list_at_top_level(self):
        sections = parse_json([{"a": 1}, {"b": 2}])
        assert len(sections) == 2
        assert sections[0].title == "item_0"

    def test_large_list_splits_per_item(self):
        big = {"signals": [{"i": i} for i in range(20)]}
        sections = parse_json(big)
        # 20 items > threshold (12) → 20 sections
        list_items = [s for s in sections if s.tags.get("section_type") == "json_list_item"]
        assert len(list_items) == 20

    def test_accepts_json_string(self):
        sections = parse_json('{"meta": {"x": 1}}')
        assert any(s.title == "meta" for s in sections)


# ── Chunker tests ────────────────────────────────────────────────────────────

class TestChunker:
    def test_small_section_passes_through(self):
        sections = parse_markdown("# Tiny\n\nShort body.")
        chunks = chunk_sections(sections, target_tokens=512, max_tokens=800)
        # All sections fit in target → one chunk per section (preamble may add one)
        assert len(chunks) >= 1
        assert all(c.token_count > 0 for c in chunks)
        assert all(c.content_hash for c in chunks)

    def test_large_section_splits(self):
        # Build an artificial 4000-token paragraph by repeating sentences
        body = ("This is a sentence. " * 500).strip()
        md = f"# Big\n\n{body}"
        sections = parse_markdown(md)
        chunks = chunk_sections(sections, target_tokens=300, max_tokens=600)
        big_chunks = [c for c in chunks if c.title == "Big"]
        assert len(big_chunks) > 1, "Expected the oversize section to split"
        for c in big_chunks:
            assert c.token_count <= 700

    def test_content_hash_stable(self):
        sections = parse_markdown("# H\n\nbody")
        c1 = chunk_sections(sections)[0]
        c2 = chunk_sections(sections)[0]
        assert c1.content_hash == c2.content_hash


# ── Enricher tests ──────────────────────────────────────────────────────────

class TestEnricher:
    def test_subscription_id_extraction(self):
        sub = "a06001b5-a47c-44ac-b403-8be695f05440"
        sections = parse_markdown(f"# Header\n\nWe scanned subscription {sub} last night.")
        chunks = chunk_sections(sections)
        enriched = enrich(chunks, scan_id="s1", source="markdown", tenant_id="t1")
        m = enriched[-1].metadata
        assert sub in m["subscription_ids"]
        assert m["scan_id"] == "s1"
        assert m["source"] == "markdown"

    def test_resource_type_extraction(self):
        text = "Found microsoft.web/sites and Microsoft.Compute/virtualMachines"
        sections = parse_markdown(f"# H\n\n{text}")
        chunks = chunk_sections(sections)
        enriched = enrich(chunks, scan_id="s1", source="markdown")
        m = enriched[-1].metadata
        assert "microsoft.web/sites" in m["resource_types"]
        assert "microsoft.compute/virtualmachines" in m["resource_types"]

    def test_billing_month_extraction(self):
        text = "Coverage: 2025-05 → 2025-06\n\nDetails for 2025-06."
        sections = parse_markdown(f"# H\n\n{text}")
        chunks = chunk_sections(sections)
        enriched = enrich(chunks, scan_id="s1", source="markdown")
        m = enriched[-1].metadata
        assert "2025-05" in m["billing_months"]
        assert "2025-06" in m["billing_months"]

    def test_category_inference_from_breadcrumb(self):
        sections = parse_markdown("# Top Cost Drivers\n\nDetails")
        chunks = chunk_sections(sections)
        enriched = enrich(chunks, scan_id="s1", source="markdown")
        m = enriched[-1].metadata
        assert m["signal_category"] == "cost"

    def test_token_count_and_hash_propagate(self):
        sections = parse_markdown("# H\n\nbody")
        chunks = chunk_sections(sections)
        enriched = enrich(chunks, scan_id="s1", source="markdown")
        for ec in enriched:
            assert ec.metadata["token_count"] == ec.chunk.token_count
            assert ec.metadata["content_hash"] == ec.chunk.content_hash


# ── Endpoint backward-compat checks ──────────────────────────────────────────

@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from web.app import app
    return TestClient(app)


class TestPhase2Endpoints:
    def test_ingest_status_returns_qdrant_meta(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "true")
        # Force qdrant to look unconfigured so we don't hit the cloud here
        monkeypatch.setenv("QDRANT_ENABLED", "true")
        monkeypatch.delenv("QDRANT_URL", raising=False)
        r = client.get("/api/agentic/ingest/status")
        assert r.status_code == 200
        body = r.json()
        assert "last_run" in body
        assert "qdrant" in body
        assert "embeddings" in body
        get_settings.cache_clear()

    def test_ingest_returns_503_when_qdrant_unconfigured(self, client, monkeypatch):
        """
        Mock the agentic.config status helpers directly (not env) — pydantic-settings
        reads from .env so monkeypatching os.environ won't override a populated .env.
        """
        from agentic import config as ac
        from agentic.config import FeatureStatus

        monkeypatch.setattr(ac, "is_agentic_enabled", lambda: True)
        monkeypatch.setattr(
            ac, "qdrant_status",
            lambda: FeatureStatus(name="qdrant", enabled=True, configured=False,
                                  reason="forced-for-test", extras={}),
        )
        # Also override the symbols imported at module-load by agentic.routes
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        monkeypatch.setattr(
            ar, "qdrant_status",
            lambda: FeatureStatus(name="qdrant", enabled=True, configured=False,
                                  reason="forced-for-test", extras={}),
        )

        r = client.post("/api/agentic/ingest", json={})
        assert r.status_code == 503, r.text
        body = r.json()
        assert body["enabled"] is False
        assert "forced-for-test" in body["reason"]
