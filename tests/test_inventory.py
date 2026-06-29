"""
Unit tests for the inventory scanner.

Uses pytest-mock to stub Azure SDK calls — no real Azure connection needed.
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch

from scanners.inventory import _parse_resource_row, _list_subscriptions


# ── fixtures ───────────────────────────────────────────────────────────────────

@pytest.fixture
def sample_resource_row():
    return {
        "id": "/subscriptions/sub-123/resourceGroups/rg-prod/providers/Microsoft.Web/sites/my-app",
        "name": "my-app",
        "type": "Microsoft.Web/sites",
        "kind": "app",
        "location": "eastus",
        "resourceGroup": "rg-prod",
        "subscriptionId": "sub-123",
        "tenantId": "tenant-abc",
        "sku": {"name": "F1", "tier": "Free", "size": "F1", "family": "F", "capacity": 0},
        "properties": {"provisioningState": "Succeeded"},
        "tags": {"env": "dev", "owner": "team-a"},
        "managedBy": None,
    }


@pytest.fixture
def sub_map():
    return {"sub-123": "My Subscription"}


# ── _parse_resource_row ────────────────────────────────────────────────────────

class TestParseResourceRow:
    def test_basic_fields(self, sample_resource_row, sub_map):
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert result["name"] == "my-app"
        assert result["resource_type"] == "Microsoft.Web/sites"
        assert result["location"] == "eastus"
        assert result["resource_group"] == "rg-prod"
        assert result["subscription_id"] == "sub-123"
        assert result["subscription_name"] == "My Subscription"

    def test_sku_extraction(self, sample_resource_row, sub_map):
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert result["sku_name"] == "F1"
        assert result["sku_tier"] == "Free"
        assert result["sku_size"] == "F1"
        assert result["sku_family"] == "F"
        assert result["sku_capacity"] == 0

    def test_tags_preserved(self, sample_resource_row, sub_map):
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert result["tags"] == {"env": "dev", "owner": "team-a"}

    def test_provisioning_state(self, sample_resource_row, sub_map):
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert result["provisioning_state"] == "Succeeded"

    def test_missing_sku(self, sample_resource_row, sub_map):
        sample_resource_row["sku"] = None
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert result["sku_name"] is None
        assert result["sku_tier"] is None

    def test_unknown_subscription(self, sample_resource_row):
        result = _parse_resource_row(sample_resource_row, {})
        assert result["subscription_name"] == ""

    def test_resource_id_set(self, sample_resource_row, sub_map):
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert "subscriptions/sub-123" in result["resource_id"]

    def test_raw_properties_stored(self, sample_resource_row, sub_map):
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert result["raw_properties"]["provisioningState"] == "Succeeded"

    def test_power_state_none_for_webapp(self, sample_resource_row, sub_map):
        # Web apps don't have instanceView.statuses
        result = _parse_resource_row(sample_resource_row, sub_map)
        assert result["power_state"] is None

    def test_power_state_vm(self, sub_map):
        vm_row = {
            "id": "/subscriptions/sub-123/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/vm1",
            "name": "vm1",
            "type": "Microsoft.Compute/virtualMachines",
            "kind": None,
            "location": "eastus",
            "resourceGroup": "rg",
            "subscriptionId": "sub-123",
            "sku": None,
            "properties": {
                "provisioningState": "Succeeded",
                "instanceView": {
                    "statuses": [
                        {"code": "ProvisioningState/succeeded"},
                        {"code": "PowerState/running"},
                    ]
                },
            },
            "tags": {},
        }
        result = _parse_resource_row(vm_row, sub_map)
        assert result["power_state"] == "running"


# ── _list_subscriptions ────────────────────────────────────────────────────────

class TestListSubscriptions:
    def test_filters_disabled_subscriptions(self):
        mock_sub_enabled = MagicMock()
        mock_sub_enabled.subscription_id = "sub-enabled"
        mock_sub_enabled.display_name = "Enabled Sub"
        mock_sub_enabled.tenant_id = "tenant-1"
        mock_sub_enabled.state = "Enabled"

        mock_sub_disabled = MagicMock()
        mock_sub_disabled.subscription_id = "sub-disabled"
        mock_sub_disabled.display_name = "Disabled Sub"
        mock_sub_disabled.tenant_id = "tenant-1"
        mock_sub_disabled.state = "Disabled"

        mock_settings = MagicMock()
        mock_settings.azure_tenant_id = "tenant-1"

        with (
            patch("scanners.inventory.SubscriptionClient") as mock_client_cls,
            patch("scanners.inventory.get_credential"),
            patch("scanners.inventory.get_settings", return_value=mock_settings),
        ):
            mock_client = MagicMock()
            mock_client.subscriptions.list.return_value = [mock_sub_enabled, mock_sub_disabled]
            mock_client_cls.return_value = mock_client

            # No filter_sub_id → all enabled subs returned
            result = _list_subscriptions(filter_sub_id=None)

        assert len(result) == 1
        assert result[0]["subscription_id"] == "sub-enabled"

    def test_returns_all_when_no_filter(self):
        subs = []
        for i in range(3):
            m = MagicMock()
            m.subscription_id = f"sub-{i}"
            m.display_name = f"Sub {i}"
            m.tenant_id = "tenant-1"
            m.state = "Enabled"
            subs.append(m)

        mock_settings = MagicMock()
        mock_settings.azure_tenant_id = "tenant-1"

        with (
            patch("scanners.inventory.SubscriptionClient") as mock_client_cls,
            patch("scanners.inventory.get_credential"),
            patch("scanners.inventory.get_settings", return_value=mock_settings),
        ):
            mock_client = MagicMock()
            mock_client.subscriptions.list.return_value = subs
            mock_client_cls.return_value = mock_client

            result = _list_subscriptions(filter_sub_id=None)

        assert len(result) == 3
