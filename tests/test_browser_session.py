"""Tests for per-browser session isolation."""

from __future__ import annotations

from unittest.mock import MagicMock

from web.browser_session import (
    COOKIE_NAME,
    SessionStore,
    empty_auth,
    session_store,
)


class TestSessionStore:
    def setup_method(self):
        self.store = SessionStore()

    def test_new_visitor_gets_unique_session(self):
        s1, created1, stale1 = self.store.get_or_create(None)
        s2, created2, stale2 = self.store.get_or_create(None)
        assert created1 is True
        assert created2 is True
        assert stale1 is False
        assert stale2 is False
        assert s1.session_id != s2.session_id
        assert s1.auth == empty_auth()

    def test_returning_cookie_reuses_session(self):
        s1, _, _ = self.store.get_or_create(None)
        s1.auth["logged_in"] = True
        s1.auth["user"] = "alice@example.com"

        s2, created, stale = self.store.get_or_create(s1.session_id)
        assert created is False
        assert stale is False
        assert s2.session_id == s1.session_id
        assert s2.auth["user"] == "alice@example.com"

    def test_unknown_cookie_creates_fresh_session(self):
        s, created, stale = self.store.get_or_create("invalid-session-id")
        assert created is True
        assert stale is True
        assert s.auth["logged_in"] is False

    def test_cookie_flags(self):
        response = MagicMock()
        self.store.attach_cookie(response, "abc123", secure=True)
        response.set_cookie.assert_called_once()
        kwargs = response.set_cookie.call_args.kwargs
        assert kwargs["key"] == COOKIE_NAME
        assert kwargs["httponly"] is True
        assert kwargs["samesite"] == "lax"
        assert kwargs["secure"] is True
