"""
Phase 7 (Enterprise Recommendation Engine) tests — no network required.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from agentic.knowledge.recommendations import EnterpriseRecommendation
from agentic.recommendations.categories import normalise_category
from agentic.recommendations.enricher import from_enterprise_rec, from_retrieval_hit
from agentic.recommendations.executive import generate_executive_summary
from agentic.recommendations.models import BusinessRecommendation
from agentic.recommendations.roi import compute_savings, estimate_payback_months
from agentic.recommendations.scoring import rank_recommendations, score_recommendation
from agentic.recommendations.code_examples import generate_code_examples
from agentic.retrieval.models import RetrievalHit


class TestCategories:
    def test_finops_mapping(self):
        assert normalise_category("cost_optimization") == "FinOps"
        assert normalise_category(None, domain_hint="finops") == "FinOps"

    def test_security_mapping(self):
        assert normalise_category("security") == "Security"


class TestROI:
    def test_compute_savings_from_inr(self):
        mi, mu, ai, au = compute_savings(1000.0, None)
        assert mi == 1000.0
        assert ai == 12000.0
        assert mu is not None

    def test_payback_low_complexity(self):
        months = estimate_payback_months(120_000, "Low")
        assert months is not None
        assert months < 12


class TestEnricher:
    def test_from_enterprise_rec_full_fields(self):
        er = EnterpriseRecommendation(
            rec_id="abc123",
            source="advisor",
            title="Right-size VM",
            problem="CPU under 10%",
            resource_name="vm-prod",
            resource_type="microsoft.compute/virtualmachines",
            resource_id="/subscriptions/x/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/vm-prod",
            category="cost_optimization",
            estimated_monthly_savings_inr=5000,
            priority="P1",
            confidence=0.9,
            implementation_steps=["Stop VM", "Resize"],
            rollback_steps=["Restore SKU"],
        )
        br = from_enterprise_rec(er, domain_hint="finops")
        assert br.recommendation_id == "abc123"
        assert br.category == "FinOps"
        assert br.technical_finding == "CPU under 10%"
        assert br.estimated_annual_savings_inr == 60000
        assert br.implementation_steps
        assert br.rollback_plan
        assert br.validation_steps
        assert br.prerequisites
        assert br.references

    def test_code_examples_for_vm(self):
        br = BusinessRecommendation(
            recommendation_id="x",
            category="FinOps",
            title="t",
            technical_finding="f",
            resource_name="vm1",
            resource_type="microsoft.compute/virtualmachines",
            resource_id="/subscriptions/s/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/vm1",
        )
        ex = generate_code_examples(br)
        assert ex.azure_cli and "az vm" in ex.azure_cli
        assert ex.powershell and "Stop-AzVM" in ex.powershell

    def test_from_retrieval_hit_sql(self):
        hit = RetrievalHit(
            hit_id="h1",
            source="sql",
            text="Idle web app costs INR 3000",
            title="Delete idle app",
            metadata={
                "table": "enterprise_recommendations",
                "rec_id": "rec1",
                "category": "cost_optimization",
                "priority": "P1",
                "estimated_monthly_savings_inr": 3000,
                "confidence": 0.85,
            },
        )
        br = from_retrieval_hit(hit, domain_hint="finops")
        assert br is not None
        assert br.category == "FinOps"
        assert br.estimated_monthly_savings_inr == 3000


class TestScoring:
    def test_high_priority_scores_higher(self):
        low = BusinessRecommendation(
            recommendation_id="a", category="Governance", title="t",
            technical_finding="f", priority="P3", confidence=0.5,
        )
        high = BusinessRecommendation(
            recommendation_id="b", category="FinOps", title="t",
            technical_finding="f", priority="P0", confidence=0.9,
            estimated_monthly_savings_inr=10000,
        )
        assert score_recommendation(high) > score_recommendation(low)

    def test_rank_orders_descending(self):
        recs = [
            BusinessRecommendation(
                recommendation_id="a", category="FinOps", title="a",
                technical_finding="f", priority="P3",
            ),
            BusinessRecommendation(
                recommendation_id="b", category="FinOps", title="b",
                technical_finding="f", priority="P0",
                estimated_monthly_savings_inr=5000,
            ),
        ]
        ranked = rank_recommendations(recs)
        assert ranked[0].recommendation_id == "b"


class TestExecutiveSummary:
    def test_generates_headline(self):
        recs = [
            BusinessRecommendation(
                recommendation_id="1", category="FinOps", title="Save on VMs",
                technical_finding="idle", priority="P1",
                estimated_monthly_savings_inr=10000,
            ),
        ]
        ranked = rank_recommendations(recs)
        summary = generate_executive_summary(ranked, query="cost review")
        assert summary.total_recommendations == 1
        assert summary.total_monthly_savings_inr == 10000
        assert "FinOps" in str(summary.by_category)


class TestPipeline:
    @pytest.mark.asyncio
    async def test_run_engine_mocked_sql(self):
        from agentic.recommendations.models import RecommendationRequest
        from agentic.recommendations.pipeline import run_recommendation_engine

        mock_rec = from_enterprise_rec(EnterpriseRecommendation(
            rec_id="m1", source="signal", title="T", problem="P",
            category="security", priority="P1", confidence=0.8,
        ))
        with patch(
            "agentic.recommendations.pipeline.load_from_sql",
            AsyncMock(return_value=[mock_rec]),
        ):
            result = await run_recommendation_engine(
                RecommendationRequest(scan_id="scan1", include_executive_summary=True),
            )
        assert len(result.recommendations) == 1
        assert result.executive_summary is not None


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from web.app import app
    return TestClient(app)


class TestRecommendationEndpoints:
    def test_generate_503_when_disabled(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "false")
        r = client.post("/api/agentic/recommendations/generate", json={})
        assert r.status_code == 503
        get_settings.cache_clear()

    def test_health_always_200(self, client):
        r = client.get("/api/agentic/recommendations/health")
        assert r.status_code == 200
        assert "recommendations" in r.json()

    def test_categories_when_agentic_on(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "true")
        monkeypatch.setenv("RECOMMENDATIONS_ENABLED", "true")
        r = client.get("/api/agentic/recommendations/categories")
        assert r.status_code == 200
        assert "FinOps" in r.json()["categories"]
        get_settings.cache_clear()


class TestPlannerIntegration:
    @pytest.mark.asyncio
    async def test_attach_when_flagged(self, monkeypatch):
        from agentic.planner.models import PlannerRequest
        from agentic.planner.pipeline import run_planner
        from agentic.recommendations.models import RecommendationResult, BusinessRecommendation

        class _Stub:
            recommendations_enabled = True
            recommendations_auto_attach_planner = True
            recommendations_auto_attach_retrieval = False
            recommendations_max_per_run = 50
            recommendations_min_confidence = 0.0
            planner_max_parallel_tasks = 8
            retrieval_rrf_k = 60
            retrieval_rerank_enabled = False
            retrieval_generate_answer_enabled = False

        monkeypatch.setattr("agentic.planner.pipeline.get_settings", lambda: _Stub())

        mock_rec = BusinessRecommendation(
            recommendation_id="r1", category="FinOps", title="T",
            technical_finding="finding",
        )
        mock_result = RecommendationResult(recommendations=[mock_rec])

        with patch("agentic.planner.pipeline.execute_plan", AsyncMock()) as mock_exec, \
             patch("agentic.planner.pipeline._build_handlers", return_value={}), \
             patch(
                 "agentic.recommendations.pipeline.enrich_hits_to_recommendations",
                 AsyncMock(return_value=mock_result),
             ):

            async def fake_execute(graph, handlers, **kw):
                from agentic.planner import pipeline as pip
                pip._RUN_CTX["final_hits"] = []
                for t in graph.tasks.values():
                    if t.status == "pending":
                        t.status = "complete"

            mock_exec.side_effect = fake_execute

            req = PlannerRequest(
                query="cost savings", rerank=False, compress=False,
                include_recommendations=True,
            )
            result = await run_planner(req)

        assert len(result.recommendations) == 1
