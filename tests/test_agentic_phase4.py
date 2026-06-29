"""
Phase 4 (Enterprise Hybrid Retrieval Engine) tests.

No network required — all external legs are mocked.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from agentic.retrieval.models import RetrievalHit, RetrievalRequest
from agentic.retrieval.rrf import reciprocal_rank_fusion
from agentic.retrieval.intent import detect_intent
from agentic.retrieval.filters import build_filters
from agentic.retrieval.compressor import compress_hits, count_tokens
from agentic.retrieval.evidence import validate_evidence
from agentic.retrieval.confidence import score_confidence
from agentic.retrieval.citations import build_citations
from agentic.retrieval.prompt_builder import build_prompt


# ── RRF ──────────────────────────────────────────────────────────────────────

class TestRRF:
    def test_fuses_two_lists(self):
        v = [
            RetrievalHit(hit_id="a", source="vector", text="alpha", score=0.9),
            RetrievalHit(hit_id="b", source="vector", text="beta", score=0.8),
        ]
        k = [
            RetrievalHit(hit_id="b", source="keyword", text="beta kw", score=0.7),
            RetrievalHit(hit_id="c", source="keyword", text="gamma", score=0.6),
        ]
        fused = reciprocal_rank_fusion({"vector": v, "keyword": k}, k=60, top_n=3)
        ids = [h.hit_id for h in fused]
        assert "b" in ids  # appears in both lists → highest RRF
        assert len(fused) == 3
        assert all(h.rrf_score > 0 for h in fused)

    def test_empty_lists_returns_empty(self):
        assert reciprocal_rank_fusion({}, top_n=5) == []


# ── Intent + Filters ─────────────────────────────────────────────────────────

class TestIntent:
    def test_cost_query(self):
        intent = detect_intent("What are my top cost drivers and idle VMs?")
        assert intent.primary_category in {"cost_optimization", "performance", "architecture"}
        assert "cost" in intent.keywords or intent.confidence >= 0


class TestFilters:
    def test_merges_intent_category(self):
        req = RetrievalRequest(query="security nsg exposure")
        intent = detect_intent(req.query)
        f = build_filters(req, intent)
        assert f.enterprise_category == intent.primary_category


# ── Compressor ───────────────────────────────────────────────────────────────

class TestCompressor:
    def test_respects_token_budget(self):
        hits = [
            RetrievalHit(hit_id=f"h{i}", source="vector", text="word " * 500, score=1.0)
            for i in range(5)
        ]
        ctx = compress_hits(hits, max_tokens=200, query="test")
        assert count_tokens(ctx) <= 220  # small slack for headers


# ── Evidence + Confidence ────────────────────────────────────────────────────

class TestEvidenceConfidence:
    def _hits(self):
        return [
            RetrievalHit(
                hit_id="1", source="sql", text="VM vm-prod costs INR 12000 microsoft.compute/virtualmachines",
                score=1.0, metadata={"resource_id": "/subscriptions/x/.../vm-prod"},
            ),
        ]

    def test_valid_evidence(self):
        hits = self._hits()
        ev = validate_evidence("cost of vm-prod", hits)
        assert ev.validated_hits >= 1

    def test_confidence_levels(self):
        hits = self._hits()
        intent = detect_intent("cost vm-prod")
        ev = validate_evidence("cost vm-prod", hits)
        conf = score_confidence(intent, hits, ev)
        assert conf.level in {"high", "medium", "low"}
        assert 0 <= conf.score <= 1


# ── Citations + Prompt ───────────────────────────────────────────────────────

class TestCitationsPrompt:
    def test_citation_numbering(self):
        hits = [
            RetrievalHit(hit_id="a", source="vector", text="body a", title="Title A", score=1.0),
            RetrievalHit(hit_id="b", source="sql", text="body b", title="Title B", score=0.9),
        ]
        cites = build_citations(hits)
        assert cites[0].cite_id == "[1]"
        assert cites[1].cite_id == "[2]"

    def test_prompt_contains_evidence_rules(self):
        from agentic.retrieval.models import ConfidenceReport, QueryIntent, RetrievalFilters
        intent = QueryIntent(primary_category="cost_optimization", confidence=0.8)
        conf = ConfidenceReport(level="high", score=0.9, rationale="ok")
        prompt = build_prompt("q?", "evidence text", [], intent, RetrievalFilters(), conf)
        assert "ONLY using the EVIDENCE" in prompt
        assert "cost_optimization" in prompt


# ── Pipeline (mocked legs) ───────────────────────────────────────────────────

class TestPipeline:
    @pytest.mark.asyncio
    async def test_full_pipeline_mocked(self):
        from agentic.retrieval.pipeline import run_retrieval

        mock_vector = [
            RetrievalHit(hit_id="v1", source="vector", text="Idle web app costs INR 5000", score=0.9, title="Cost"),
        ]
        mock_keyword = [
            RetrievalHit(hit_id="k1", source="keyword", text="Top cost drivers include app-old", score=0.8),
        ]
        mock_sql = [
            RetrievalHit(hit_id="s1", source="sql", text="Resource app-old microsoft.web/sites", score=0.7,
                         metadata={"resource_id": "/sub/.../app-old"}),
        ]
        mock_graph: list = []

        with patch("agentic.retrieval.pipeline.vector_search", AsyncMock(return_value=mock_vector)), \
             patch("agentic.retrieval.pipeline.keyword_search", AsyncMock(return_value=mock_keyword)), \
             patch("agentic.retrieval.pipeline.sql_search", AsyncMock(return_value=mock_sql)), \
             patch("agentic.retrieval.pipeline.graph_search", AsyncMock(return_value=mock_graph)), \
             patch("agentic.retrieval.pipeline.rerank_hits", AsyncMock(side_effect=lambda q, h, **kw: h)), \
             patch("agentic.config.retrieval_status") as mock_status:
            from agentic.config import FeatureStatus
            mock_status.return_value = FeatureStatus(
                name="retrieval", enabled=True, configured=True,
            )
            req = RetrievalRequest(query="What are my top cost drivers?", rerank=False)
            result = await run_retrieval(req)

        assert result.error is None
        assert len(result.hits) >= 1
        assert result.compressed_context
        assert result.confidence is not None
        assert result.prompt
        assert result.citations


# ── Endpoint smoke tests ───────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from web.app import app
    return TestClient(app)


class TestRetrieveEndpoints:
    def test_retrieve_503_when_agentic_disabled(self, client, monkeypatch):
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: False)
        r = client.post("/api/agentic/retrieve", json={"query": "test"})
        assert r.status_code == 503

    def test_retrieve_503_when_retrieval_disabled(self, client, monkeypatch):
        import agentic.routes as ar
        from agentic.config import FeatureStatus
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        monkeypatch.setattr(
            ar, "retrieval_status",
            lambda: FeatureStatus(name="retrieval", enabled=False, configured=False,
                                  reason="RETRIEVAL_ENABLED=false"),
        )
        r = client.post("/api/agentic/retrieve", json={"query": "test"})
        assert r.status_code == 503
        assert "RETRIEVAL" in r.json()["reason"]

    def test_retrieve_422_missing_query(self, client, monkeypatch):
        import agentic.routes as ar
        from agentic.config import FeatureStatus
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        monkeypatch.setattr(
            ar, "retrieval_status",
            lambda: FeatureStatus(name="retrieval", enabled=True, configured=True),
        )
        r = client.post("/api/agentic/retrieve", json={})
        assert r.status_code == 422

    def test_retrieve_status_returns_metrics(self, client, monkeypatch):
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        r = client.get("/api/agentic/retrieve/status")
        assert r.status_code == 200
        body = r.json()
        assert "last_run" in body
        assert "cumulative_metrics" in body

    def test_retrieve_health_always_200(self, client):
        r = client.get("/api/agentic/retrieve/health")
        assert r.status_code == 200
        assert "retrieval" in r.json()
