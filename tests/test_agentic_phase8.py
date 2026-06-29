"""
Phase 8 (Continuous Intelligence Engine) tests — no network required.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agentic.intelligence.domains import classify_domain
from agentic.intelligence.executive import generate_executive_change_summary
from agentic.intelligence.models import (
    DomainDelta,
    ResourceChange,
    ScanComparison,
    ScanSnapshot,
    DomainMetrics,
)
from agentic.intelligence.trends import _compute_direction, _generate_insights
from agentic.intelligence.models import TrendPoint


class TestDomains:
    def test_cost_maps_finops(self):
        assert classify_domain(category="cost_optimization") == "FinOps"

    def test_security_high_impact(self):
        assert classify_domain(security_impact="high") == "Security"


class TestExecutiveSummary:
    def test_headline_includes_deltas(self):
        comparison = ScanComparison(
            baseline_scan_id="scan-a",
            current_scan_id="scan-b",
            resource_changes=[
                ResourceChange(
                    resource_id="/r1", resource_name="vm1", resource_type="vm",
                    change_type="regression", domain="Security",
                    summary="Security score dropped",
                ),
            ],
            domain_deltas=[
                DomainDelta(domain="FinOps", additions=2, savings_delta_inr=5000),
            ],
            summary={
                "additions": 2,
                "removals": 0,
                "regressions": 1,
                "improvements": 0,
                "resource_count_delta": 2,
                "savings_delta_inr": 5000,
            },
        )
        summary = generate_executive_change_summary(
            comparison, lifecycle_summary={"new": 3, "resolved": 1},
        )
        assert "scan-b" in summary.headline
        assert summary.net_resource_change == 2
        assert summary.lifecycle_summary["new"] == 3
        assert summary.regressions


class TestTrends:
    def test_direction_up_cost(self):
        points = [
            TrendPoint("s1", "2025-01-01", 10, 5, 1000, 5000, {}),
            TrendPoint("s2", "2025-02-01", 12, 6, 1200, 6000, {}),
        ]
        direction = _compute_direction(points)
        assert direction["resources"] == "up"
        assert direction["cost"] == "up"

    def test_insights_on_insufficient_data(self):
        insights = _generate_insights([], {})
        assert "Insufficient" in insights[0]


class TestSnapshotModel:
    def test_to_dict_roundtrip(self):
        snap = ScanSnapshot(
            scan_id="test-scan",
            captured_at="2025-06-01T00:00:00Z",
            resource_count=100,
            recommendation_count=10,
            total_monthly_savings_inr=50000,
            domains=[DomainMetrics(domain="FinOps", resource_count=80)],
        )
        d = snap.to_dict()
        assert d["scan_id"] == "test-scan"
        assert d["domains"][0]["domain"] == "FinOps"


class TestDeltaLogic:
    def test_classify_security_regression(self):
        from agentic.intelligence.delta import _classify_change
        diff = {"biz.security_score": {"from": 90, "to": 70}}
        ctype, summary = _classify_change(diff, {}, {})
        assert ctype == "regression"
        assert "dropped" in summary


class TestPipelineMocked:
    @pytest.mark.asyncio
    async def test_capture_snapshot_mocked(self):
        from agentic.intelligence.pipeline import run_snapshot_capture

        mock_snap = ScanSnapshot(
            scan_id="s1", captured_at="now", resource_count=5,
        )
        with patch("agentic.intelligence.pipeline.get_session") as mock_sess:
            ctx = MagicMock()
            ctx.__aenter__ = AsyncMock(return_value=MagicMock())
            ctx.__aexit__ = AsyncMock(return_value=None)
            mock_sess.return_value = ctx
            with patch(
                "agentic.intelligence.pipeline.capture_scan_snapshot",
                AsyncMock(return_value=mock_snap),
            ):
                result = await run_snapshot_capture("s1")
        assert result["scan_id"] == "s1"
        assert result["resource_count"] == 5

    @pytest.mark.asyncio
    async def test_compare_mocked(self):
        from agentic.intelligence.pipeline import run_scan_comparison

        comparison = ScanComparison(
            baseline_scan_id="a", current_scan_id="b",
            summary={"additions": 1},
        )
        with patch("agentic.intelligence.pipeline.get_session") as mock_sess:
            ctx = MagicMock()
            ctx.__aenter__ = AsyncMock(return_value=MagicMock())
            ctx.__aexit__ = AsyncMock(return_value=None)
            mock_sess.return_value = ctx
            with patch(
                "agentic.intelligence.pipeline.compare_scans",
                AsyncMock(return_value=comparison),
            ), patch(
                "agentic.intelligence.pipeline.detect_lifecycle_changes",
                AsyncMock(return_value=[]),
            ), patch(
                "agentic.intelligence.pipeline.lifecycle_summary",
                AsyncMock(return_value={}),
            ):
                result = await run_scan_comparison("a", "b")
        assert result["comparison"]["baseline_scan_id"] == "a"
        assert "executive_summary" in result


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from web.app import app
    return TestClient(app)


class TestIntelligenceEndpoints:
    def test_compare_503_when_disabled(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "false")
        r = client.post("/api/agentic/intelligence/compare", json={
            "baseline_scan_id": "a", "current_scan_id": "b",
        })
        assert r.status_code == 503
        get_settings.cache_clear()

    def test_health_always_200(self, client):
        r = client.get("/api/agentic/intelligence/health")
        assert r.status_code == 200
        assert "intelligence" in r.json()

    def test_trends_503_when_disabled(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("INTELLIGENCE_ENABLED", "false")
        r = client.get("/api/agentic/intelligence/trends")
        assert r.status_code == 503
        get_settings.cache_clear()
