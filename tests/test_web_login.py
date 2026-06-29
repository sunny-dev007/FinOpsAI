"""Tests for web login result processing."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from web.app import _process_login_result
from web.browser_session import BrowserSession


class TestProcessLoginResult:
    def test_parses_subscriptions_and_sets_auth(self):
        bs = BrowserSession(session_id="test-session-123")
        subs_raw = [
            {
                "id": "sub-1",
                "name": "Production",
                "tenantId": "tenant-abc",
                "state": "Enabled",
                "user": {"name": "user@example.com"},
            }
        ]

        result = _process_login_result(subs_raw, bs)

        assert result["success"] is True
        assert bs.auth["logged_in"] is True
        assert bs.auth["user"] == "user@example.com"
        assert bs.auth["tenant_id"] == "tenant-abc"
        assert bs.auth["selected_subs"] == ["sub-1"]

    def test_raises_when_no_scannable_subscriptions(self):
        bs = BrowserSession(session_id="test-session-456")

        with pytest.raises(HTTPException) as exc:
            _process_login_result(
                [{"id": "sub-x", "name": "Disabled", "state": "Disabled"}],
                bs,
            )

        assert exc.value.status_code == 400
