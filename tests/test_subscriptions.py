"""Tests for Azure subscription discovery helpers."""

from __future__ import annotations

from utils.subscriptions import (
    is_scannable_subscription_state,
    normalize_subscription_state,
)


class TestNormalizeSubscriptionState:
    def test_none_defaults_enabled(self):
        assert normalize_subscription_state(None) == "Enabled"

    def test_enabled_string(self):
        assert normalize_subscription_state("Enabled") == "Enabled"

    def test_active_alias(self):
        assert is_scannable_subscription_state("Active") is True

    def test_warned_scannable(self):
        assert is_scannable_subscription_state("Warned") is True

    def test_disabled_not_scannable(self):
        assert is_scannable_subscription_state("Disabled") is False

    def test_enum_like_string(self):
        assert normalize_subscription_state("SubscriptionState.enabled") == "enabled"
        assert is_scannable_subscription_state("SubscriptionState.enabled") is True

    def test_enum_object(self):
        class FakeState:
            value = "Enabled"

        assert normalize_subscription_state(FakeState()) == "Enabled"
