"""Tests for session persistence across process restarts."""

from __future__ import annotations

import json
import time
from unittest.mock import patch

import pytest

from web.browser_session import BrowserSession, SessionStore, empty_auth, empty_cli_login
from web.session_persistence import (
    delete_session,
    load_session,
    save_session,
    sessions_dir,
)


@pytest.fixture
def persist_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FINOPS_SESSION_DIR", str(tmp_path))
    return tmp_path


class TestSessionPersistence:
    def test_save_and_load_logged_in_session(self, persist_dir):
        session = BrowserSession(session_id="test-session-abc")
        session.auth.update({
            "logged_in": True,
            "user": "alice@contoso.com",
            "tenant_id": "tenant-1",
            "subscriptions": [{"id": "sub-1", "name": "Prod"}],
            "selected_subs": ["sub-1"],
            "auth_method": "cli",
        })
        session.cli_login["status"] = "done"

        save_session(session)
        loaded = load_session("test-session-abc")

        assert loaded is not None
        assert loaded.session_id == "test-session-abc"
        assert loaded.auth["logged_in"] is True
        assert loaded.auth["user"] == "alice@contoso.com"
        assert loaded.auth["selected_subs"] == ["sub-1"]

    def test_load_drops_orphan_in_progress_cli_login(self, persist_dir):
        session = BrowserSession(session_id="in-flight")
        session.cli_login.update({
            "status": "waiting_auth",
            "device_url": "https://microsoft.com/devicelogin",
            "device_code": "ABCD1234",
        })
        save_session(session)

        loaded = load_session("in-flight")
        assert loaded is not None
        assert loaded.cli_login == empty_cli_login()

    def test_load_expired_session_returns_none(self, persist_dir, monkeypatch):
        from web.browser_session import SESSION_IDLE_TTL

        session = BrowserSession(session_id="expired-one")
        session.last_seen = time.time() - SESSION_IDLE_TTL - 60
        save_session(session)

        assert load_session("expired-one") is None
        assert not (persist_dir / "expired-one.json").exists()

    def test_sp_auth_not_restored_after_restart(self, persist_dir):
        session = BrowserSession(session_id="sp-session")
        session.auth.update({
            "logged_in": True,
            "user": "sp-user",
            "auth_method": "service_principal",
            "subscriptions": [],
            "selected_subs": [],
        })
        save_session(session)

        loaded = load_session("sp-session")
        assert loaded is not None
        assert loaded.auth == empty_auth()

    def test_delete_session_removes_file(self, persist_dir):
        session = BrowserSession(session_id="to-delete")
        save_session(session)
        assert (persist_dir / "to-delete.json").exists()

        delete_session("to-delete")
        assert not (persist_dir / "to-delete.json").exists()


class TestSessionStoreRestore:
    def test_unknown_cookie_restores_from_disk(self, persist_dir):
        payload = {
            "version": 1,
            "session_id": "restored-id",
            "created_at": time.time(),
            "last_seen": time.time(),
            "auth": {
                "logged_in": True,
                "user": "bob@example.com",
                "tenant_id": "t1",
                "subscriptions": [],
                "selected_subs": [],
                "auth_method": "cli",
            },
            "cli_login": empty_cli_login(),
        }
        path = persist_dir / "restored-id.json"
        path.write_text(json.dumps(payload), encoding="utf-8")

        store = SessionStore()
        with patch("web.session_persistence.restore_session_credentials", return_value=True):
            session, created, stale = store.get_or_create("restored-id")

        assert created is False
        assert stale is False
        assert session.session_id == "restored-id"
        assert session.auth["user"] == "bob@example.com"

    def test_unknown_cookie_without_disk_is_stale(self, persist_dir):
        store = SessionStore()
        session, created, stale = store.get_or_create("missing-id")

        assert created is True
        assert stale is True
        assert session.session_id != "missing-id"
        assert session.auth["logged_in"] is False
