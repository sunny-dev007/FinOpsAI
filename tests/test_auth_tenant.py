"""Tests for tenant-aware credential helpers."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from utils.auth import (
    MSA_CONSUMER_TENANT_ID,
    TenantScopedCredential,
    group_subscriptions_by_tenant,
    resolve_credential_for_tenant,
)
from utils.subscriptions import (
    _needs_tenant_resolution,
    resolve_subscription_tenant_map,
)


class TestGroupSubscriptionsByTenant:
    def test_groups_by_tenant(self):
        subs = ["sub-a", "sub-b", "sub-c"]
        tenant_map = {
            "sub-a": "tenant-1",
            "sub-b": "tenant-1",
            "sub-c": "tenant-2",
        }
        groups = group_subscriptions_by_tenant(subs, tenant_map)
        assert groups["tenant-1"] == ["sub-a", "sub-b"]
        assert groups["tenant-2"] == ["sub-c"]

    def test_unknown_tenant_uses_default_bucket(self):
        groups = group_subscriptions_by_tenant(["sub-x"], {})
        assert groups[""] == ["sub-x"]

    def test_empty_map_uses_default_bucket(self):
        groups = group_subscriptions_by_tenant(["sub-1", "sub-2"], None)
        assert groups[""] == ["sub-1", "sub-2"]


class TestTenantScopedCredential:
    def test_injects_tenant_id_on_get_token(self):
        inner = MagicMock()
        inner.get_token.return_value = MagicMock(token="abc")
        wrapped = TenantScopedCredential(inner, "home-tenant-1")

        wrapped.get_token("https://management.azure.com/.default")

        inner.get_token.assert_called_once_with(
            "https://management.azure.com/.default",
            tenant_id="home-tenant-1",
        )

    def test_preserves_explicit_tenant_id(self):
        inner = MagicMock()
        wrapped = TenantScopedCredential(inner, "home-tenant-1")

        wrapped.get_token("scope", tenant_id="override-tenant")

        inner.get_token.assert_called_once_with(
            "scope",
            tenant_id="override-tenant",
        )


class TestResolveCredentialForTenant:
    def test_no_tenant_returns_base_credential(self):
        mock_cred = MagicMock()
        with patch("utils.auth.get_credential", return_value=mock_cred):
            result = resolve_credential_for_tenant(None)
        assert result is mock_cred
        mock_cred.get_token.assert_not_called()

    def test_tenant_probe_success_returns_wrapper(self):
        mock_cred = MagicMock()
        with patch("utils.auth.get_credential", return_value=mock_cred):
            result = resolve_credential_for_tenant("tenant-abc")
        assert isinstance(result, TenantScopedCredential)
        assert result._tenant_id == "tenant-abc"

    def test_msa_consumer_tenant_not_wrapped(self):
        mock_cred = MagicMock()
        with patch("utils.auth.get_credential", return_value=mock_cred):
            result = resolve_credential_for_tenant(MSA_CONSUMER_TENANT_ID)
        assert result is mock_cred
        mock_cred.get_token.assert_not_called()

    def test_tenant_probe_failure_falls_back_to_cli(self):
        mock_cred = MagicMock()
        mock_cred.get_token.side_effect = RuntimeError("wrong tenant")
        mock_cli = MagicMock()

        with (
            patch("utils.auth.get_credential", return_value=mock_cred),
            patch("utils.auth._cli_available", return_value=True),
            patch("utils.auth.AzureCliCredential", return_value=mock_cli) as mock_cli_cls,
        ):
            result = resolve_credential_for_tenant("tenant-xyz")

        mock_cli_cls.assert_called_once_with(tenant_id="tenant-xyz")
        assert result is mock_cli

    def test_tenant_probe_failure_uses_wrapper_when_no_cli(self):
        mock_cred = MagicMock()
        mock_cred.get_token.side_effect = RuntimeError("wrong tenant")

        with (
            patch("utils.auth.get_credential", return_value=mock_cred),
            patch("utils.auth._cli_available", return_value=False),
        ):
            result = resolve_credential_for_tenant("tenant-xyz")

        assert isinstance(result, TenantScopedCredential)
        assert result._tenant_id == "tenant-xyz"


class TestResolveSubscriptionTenantMap:
    def test_needs_resolution_for_msa_tenant(self):
        assert _needs_tenant_resolution("") is True
        assert _needs_tenant_resolution(MSA_CONSUMER_TENANT_ID) is True
        assert _needs_tenant_resolution("real-tenant-id") is False

    def test_uses_cached_non_msa_tenant(self):
        mock_cred = MagicMock()
        existing = {"sub-1": "real-tenant-id"}
        result = resolve_subscription_tenant_map(mock_cred, ["sub-1"], existing)
        assert result == {"sub-1": "real-tenant-id"}
        mock_cred.get_token.assert_not_called()

    def test_fetches_home_tenant_when_msa_cached(self):
        mock_cred = MagicMock()
        token = MagicMock(token="jwt-token")
        mock_cred.get_token.return_value = token

        with patch(
            "utils.subscriptions._get_subscription_tenant_rest",
            return_value="home-tenant-99",
        ) as mock_fetch:
            result = resolve_subscription_tenant_map(
                mock_cred,
                ["sub-1"],
                {"sub-1": MSA_CONSUMER_TENANT_ID},
            )

        mock_fetch.assert_called_once_with("jwt-token", "sub-1")
        assert result == {"sub-1": "home-tenant-99"}
