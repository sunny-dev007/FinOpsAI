"""Unit tests for the Advisor scanner recommendation parser."""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone

from scanners.advisor import _parse_recommendation


def _make_rec(**overrides) -> MagicMock:
    """Build a mock Advisor recommendation object."""
    rm = MagicMock()
    rm.resource_id = (
        "/subscriptions/sub-1/resourceGroups/rg-prod"
        "/providers/Microsoft.Sql/servers/srv/databases/db1"
    )

    sd = MagicMock()
    sd.problem = "Database is underutilized"
    sd.solution = "Consider downgrading the SKU"

    rec = MagicMock()
    rec.id = "/subscriptions/sub-1/providers/Microsoft.Advisor/recommendations/rec-001"
    rec.name = "rec-001"
    rec.category = "Cost"
    rec.impact = "High"
    rec.short_description = sd
    rec.risk = None
    rec.recommendation_type_id = "e10b1381-5f0a-47ff-8c7b-37bd13d7c974"
    rec.resource_metadata = rm
    rec.extended_properties = {"annualSavingsAmount": "59.88", "savingsCurrency": "USD"}
    rec.last_updated = datetime(2026, 6, 1, tzinfo=timezone.utc)
    rec.generated_date = datetime(2026, 6, 10, tzinfo=timezone.utc)

    for k, v in overrides.items():
        setattr(rec, k, v)

    return rec


class TestParseRecommendation:
    def test_basic_fields(self):
        rec = _make_rec()
        result = _parse_recommendation(rec, "sub-1")
        assert result["subscription_id"] == "sub-1"
        assert result["name"] == "rec-001"
        assert result["category"] == "Cost"
        assert result["impact"] == "High"

    def test_resource_extraction(self):
        rec = _make_rec()
        result = _parse_recommendation(rec, "sub-1")
        assert result["resource_name"] == "db1"
        assert result["resource_group"] == "rg-prod"

    def test_problem_solution(self):
        rec = _make_rec()
        result = _parse_recommendation(rec, "sub-1")
        assert "underutilized" in result["problem"]
        assert "downgrading" in result["solution"]

    def test_savings_parsed(self):
        rec = _make_rec()
        result = _parse_recommendation(rec, "sub-1")
        assert result["savings_amount"] == pytest.approx(59.88)
        assert result["savings_currency"] == "USD"
        assert result["savings_frequency"] == "Annual"

    def test_no_savings(self):
        rec = _make_rec()
        rec.extended_properties = {}
        result = _parse_recommendation(rec, "sub-1")
        assert result["savings_amount"] is None

    def test_timestamps_parsed(self):
        rec = _make_rec()
        result = _parse_recommendation(rec, "sub-1")
        assert result["last_updated"].year == 2026
        assert result["generated_at"].day == 10

    def test_no_resource_metadata(self):
        rec = _make_rec()
        rec.resource_metadata = None
        result = _parse_recommendation(rec, "sub-1")
        assert result["resource_id"] is None
        assert result["resource_name"] is None

    def test_recommendation_id_set(self):
        rec = _make_rec()
        result = _parse_recommendation(rec, "sub-1")
        assert "rec-001" in result["recommendation_id"]
