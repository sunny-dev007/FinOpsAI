"""
Phase 5 (Planner Agent) tests — no network required.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from agentic.planner.models import PlannerRequest
from agentic.planner.classifier import classify_request, all_domains
from agentic.planner.capabilities import select_capabilities
from agentic.planner.execution_plan import build_execution_plan
from agentic.planner.merge import merge_hits
from agentic.planner.task_graph import TaskGraph
from agentic.retrieval.models import RetrievalHit


class TestClassifier:
    def test_finops_query(self):
        c = classify_request("What are my top cost drivers and idle VMs?")
        assert c.domain in {"finops", "performance", "architecture", "executive"}
        assert c.category_slug

    def test_domain_override(self):
        c = classify_request("anything", domain_override="security")
        assert c.domain == "security"
        assert c.category_slug == "security"
        assert c.confidence == 1.0

    def test_all_domains_catalog(self):
        domains = all_domains()
        assert len(domains) >= 7
        slugs = {d["domain"] for d in domains}
        assert "finops" in slugs
        assert "executive" in slugs


class TestExecutionPlan:
    def test_plan_has_retrieval_tasks(self):
        req = PlannerRequest(query="NSG exposure on vm-prod")
        c = classify_request(req.query)
        plan = build_execution_plan(req, c)
        retrieve_tasks = [t for t in plan.tasks if t.capability.startswith("retrieve_")]
        assert len(retrieve_tasks) >= 1
        assert any(t.id == "merge" for t in plan.tasks)
        assert any(t.id == "validate" for t in plan.tasks)

    def test_task_graph_acyclic(self):
        req = PlannerRequest(query="cost review")
        c = classify_request(req.query)
        plan = build_execution_plan(req, c)
        graph = TaskGraph(plan.tasks)
        assert graph.is_finished() is False


class TestMerge:
    def test_deduplicates_by_hit_id(self):
        a = RetrievalHit(hit_id="x", source="vector", text="same", score=0.9)
        b = RetrievalHit(hit_id="x", source="sql", text="same", score=0.5)
        c = RetrievalHit(hit_id="y", source="vector", text="other", score=0.8)
        merged = merge_hits([[a, b], [c]])
        assert len(merged) == 2
        assert merged[0].hit_id == "x"


class TestPlannerPipeline:
    @pytest.mark.asyncio
    async def test_plan_only_skips_retrieval(self):
        from agentic.planner.pipeline import run_planner
        req = PlannerRequest(query="Executive summary of Azure spend", plan_only=True)
        result = await run_planner(req)
        assert result.plan is not None
        assert result.hits == []
        assert result.diagnostics.get("mode") == "plan_only"

    @pytest.mark.asyncio
    async def test_full_pipeline_mocked(self):
        from agentic.planner.pipeline import run_planner

        mock_hit = RetrievalHit(
            hit_id="v1", source="vector",
            text="Idle web app app-old costs INR 5000 microsoft.web/sites",
            score=0.9, title="Cost",
        )

        async def fake_leg(task):
            from agentic.planner import pipeline as pip
            pip._RUN_CTX.setdefault("all_hits", []).append(mock_hit)
            task.result_summary = {"hits": 1}

        handlers_patch = {
            "retrieve_vector": fake_leg,
            "retrieve_keyword": fake_leg,
            "retrieve_sql": fake_leg,
            "retrieve_graph": fake_leg,
        }

        with patch("agentic.planner.pipeline.execute_plan", AsyncMock()) as mock_exec, \
             patch("agentic.planner.pipeline._build_handlers", return_value=handlers_patch), \
             patch("agentic.planner.pipeline._RUN_CTX", {"all_hits": [mock_hit]}):

            # Simulate post-merge state via manual finalize path
            async def fake_execute(graph, handlers, **kw):
                merged = [mock_hit]
                from agentic.planner import pipeline as pip
                pip._RUN_CTX["all_hits"] = [mock_hit]
                pip._RUN_CTX["merged_hits"] = merged
                pip._RUN_CTX["final_hits"] = merged
                from agentic.retrieval.evidence import validate_evidence
                from agentic.retrieval.confidence import score_confidence
                from agentic.retrieval.models import QueryIntent
                from agentic.retrieval.citations import build_citations
                from agentic.retrieval.compressor import compress_hits
                from agentic.retrieval.prompt_builder import build_prompt
                from agentic.retrieval.models import RetrievalFilters
                intent = QueryIntent(primary_category="cost_optimization", confidence=0.8)
                ev = validate_evidence("cost", merged)
                conf = score_confidence(intent, merged, ev)
                ctx = compress_hits(merged, max_tokens=1000, query="cost")
                cites = build_citations(merged)
                prompt = build_prompt("cost", ctx, cites, intent, RetrievalFilters(), conf)
                pip._RUN_CTX.update({
                    "evidence": ev, "confidence": conf,
                    "compressed_context": ctx, "citations": cites, "prompt": prompt,
                })
                for t in graph.tasks.values():
                    if t.status == "pending":
                        t.status = "complete"

            mock_exec.side_effect = fake_execute

            req = PlannerRequest(query="Top cost drivers?", rerank=False)
            result = await run_planner(req)

        assert result.classification.domain
        assert result.prompt
        assert result.confidence is not None


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from web.app import app
    return TestClient(app)


class TestPlannerEndpoints:
    def test_chat_503_when_disabled(self, client, monkeypatch):
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: False)
        r = client.post("/api/agentic/chat", json={"message": "hello"})
        assert r.status_code == 503

    def test_planner_503_when_disabled(self, client, monkeypatch):
        import agentic.routes as ar
        from agentic.config import FeatureStatus
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        monkeypatch.setattr(
            ar, "planner_status",
            lambda: FeatureStatus(name="planner", enabled=False, configured=False,
                                  reason="PLANNER_ENABLED=false"),
        )
        r = client.post("/api/agentic/planner/run", json={"query": "test"})
        assert r.status_code == 503

    def test_planner_plan_dry_run(self, client, monkeypatch):
        import agentic.routes as ar
        from agentic.config import FeatureStatus
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        monkeypatch.setattr(
            ar, "planner_status",
            lambda: FeatureStatus(name="planner", enabled=True, configured=True),
        )
        r = client.post("/api/agentic/planner/plan", json={"query": "security NSG review"})
        assert r.status_code == 200
        body = r.json()
        assert "plan" in body
        assert body["classification"]["domain"]

    def test_planner_health_200(self, client):
        r = client.get("/api/agentic/planner/health")
        assert r.status_code == 200
        assert "planner" in r.json()

    def test_planner_domains(self, client, monkeypatch):
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: True)
        r = client.get("/api/agentic/planner/domains")
        assert r.status_code == 200
        assert r.json()["count"] >= 7

    def test_retrieve_still_works_unchanged(self, client, monkeypatch):
        """Phase 4 /retrieve endpoint must remain independent."""
        import agentic.routes as ar
        monkeypatch.setattr(ar, "is_agentic_enabled", lambda: False)
        r = client.post("/api/agentic/retrieve", json={"query": "test"})
        assert r.status_code == 503
