"""Unit tests for the cost scanner row parser."""

from __future__ import annotations

import pytest
from scanners.costs import _parse_cost_row, INR_TO_USD


COLUMNS = ["Cost", "BillingMonth", "ResourceGroupName", "ServiceName",
           "Meter", "ResourceId", "Currency"]


def _make_row(**kwargs) -> list:
    defaults = {
        "Cost": 100.0,
        "BillingMonth": "2026-06",
        "ResourceGroupName": "rg-prod",
        "ServiceName": "SQL Database",
        "Meter": "B DTU",
        "ResourceId": "/subscriptions/sub-1/resourceGroups/rg-prod/providers/Microsoft.Sql/servers/srv/databases/db1",
        "Currency": "INR",
    }
    defaults.update(kwargs)
    return [defaults[c] for c in COLUMNS]


class TestParseCostRow:
    def test_basic_inr(self):
        row = _make_row(Cost=400.0)
        result = _parse_cost_row(row, COLUMNS, "sub-1", "INR")
        assert result is not None
        assert result["cost_inr"] == pytest.approx(400.0)
        assert result["cost_usd"] == pytest.approx(400.0 * INR_TO_USD)
        assert result["currency"] == "INR"

    def test_billing_month_truncated(self):
        row = _make_row(BillingMonth="2026-06-01T00:00:00Z")
        result = _parse_cost_row(row, COLUMNS, "sub-1", "INR")
        assert result["billing_month"] == "2026-06"

    def test_resource_name_extracted(self):
        row = _make_row()
        result = _parse_cost_row(row, COLUMNS, "sub-1", "INR")
        assert result["resource_name"] == "db1"

    def test_zero_cost_returns_row(self):
        row = _make_row(Cost=0.0)
        result = _parse_cost_row(row, COLUMNS, "sub-1", "INR")
        # Zero-cost rows should still be parsed (they're valid billing rows)
        assert result is not None

    def test_missing_resource_id_returns_none(self):
        row = _make_row(ResourceId="")
        result = _parse_cost_row(row, COLUMNS, "sub-1", "INR")
        assert result is None

    def test_service_name_preserved(self):
        row = _make_row(ServiceName="Azure App Service")
        result = _parse_cost_row(row, COLUMNS, "sub-1", "INR")
        assert result["service_name"] == "Azure App Service"

    def test_meter_name_preserved(self):
        row = _make_row(Meter="B1 App")
        result = _parse_cost_row(row, COLUMNS, "sub-1", "INR")
        assert result["meter_name"] == "B1 App"

    def test_subscription_id_passed_through(self):
        row = _make_row()
        result = _parse_cost_row(row, COLUMNS, "my-sub-id", "INR")
        assert result["subscription_id"] == "my-sub-id"

    def test_usd_currency(self):
        row = _make_row(Cost=5.0, Currency="USD")
        result = _parse_cost_row(row, COLUMNS, "sub-1", "USD")
        assert result["cost_usd"] == pytest.approx(5.0)
        assert result["cost_inr"] is None
