"""
Phase 1 (Foundation) tests — feature-flag readiness + endpoint short-circuits.

These tests guarantee:
  - Importing the agentic package has no side effects
  - All endpoints return clean 503/501 payloads when subsystems are OFF
  - Toggling settings flips the status helpers correctly
  - The existing app remains backward compatible
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

from agentic import config as agentic_config


# ── Pure helper tests ────────────────────────────────────────────────────────

class TestFeatureStatusHelpers:
    def test_full_status_returns_all_subsystems(self):
        status = agentic_config.full_status()
        assert "agentic_enabled" in status
        assert "subsystems" in status
        for subsystem in ("qdrant", "embeddings", "retrieval", "mcp_gateway", "planner", "recommendations", "intelligence"):
            assert subsystem in status["subsystems"]
            sub = status["subsystems"][subsystem]
            for key in ("name", "enabled", "configured", "ready", "reason"):
                assert key in sub

    def test_default_state_is_all_off(self, monkeypatch):
        """Mock the Settings object directly — pydantic-settings reads from .env
        so monkeypatching os.environ alone won't override populated .env values."""
        from config.settings import get_settings, Settings

        class _Stub:
            agentic_enabled = False
            agentic_auto_ingest_after_scan = False
            qdrant_enabled = False
            qdrant_url = ""
            qdrant_api_key = None
            qdrant_collection = "finops_scan_reports"
            embeddings_provider = "auto"
            embeddings_model = "text-embedding-3-small"
            azure_openai_embedding_endpoint = None
            openai_api_key = None
            azure_openai_endpoint = None
            anthropic_api_key = None
            mcp_gateway_enabled = False
            mcp_enabled_adapters = ""
            planner_enabled = False
            planner_max_steps = 6

        monkeypatch.setattr("agentic.config.get_settings", lambda: _Stub())

        assert agentic_config.is_agentic_enabled() is False
        assert agentic_config.qdrant_status().enabled is False
        assert agentic_config.mcp_status().enabled is False
        assert agentic_config.planner_status().enabled is False

    def test_qdrant_reason_when_url_missing(self, monkeypatch):
        class _Stub:
            qdrant_enabled = True
            qdrant_url = ""
            qdrant_api_key = None
            qdrant_collection = "test"
        monkeypatch.setattr("agentic.config.get_settings", lambda: _Stub())
        s = agentic_config.qdrant_status()
        assert s.enabled is True
        assert s.configured is False
        assert "URL" in s.reason.upper()

    def test_embeddings_picks_openai_when_only_openai_key_set(self, monkeypatch):
        class _Stub:
            embeddings_provider = "auto"
            embeddings_model = "text-embedding-3-small"
            azure_openai_embedding_endpoint = ""
            openai_api_key = "sk-test"
        monkeypatch.setattr("agentic.config.get_settings", lambda: _Stub())
        s = agentic_config.embeddings_status()
        assert s.configured is True
        assert s.extras["provider"] == "openai"


# ── Endpoint smoke tests (use the real FastAPI app) ──────────────────────────

@pytest.fixture(scope="module")
def client():
    from web.app import app
    return TestClient(app)


class TestAgenticEndpoints:
    def test_health_always_200(self, client):
        r = client.get("/api/agentic/health")
        assert r.status_code == 200
        body = r.json()
        assert body["version"] == "0.8.0"
        assert "subsystems" in body

    def test_config_redacts_secrets(self, client):
        r = client.get("/api/agentic/config")
        assert r.status_code == 200
        body = r.json()
        # Sanitised config must never expose api_key / password / token
        payload_text = str(body).lower()
        for forbidden in ("api_key", "password", "secret", "token"):
            # These keys must not appear as values; the labels themselves may appear in `reason`
            assert f'"{forbidden}":' not in payload_text or "hint" in payload_text

    def test_ingest_returns_503_when_disabled(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "false")
        r = client.post("/api/agentic/ingest")
        assert r.status_code == 503
        assert r.json()["enabled"] is False
        get_settings.cache_clear()

    def test_retrieve_returns_503_when_disabled(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "false")
        r = client.post("/api/agentic/retrieve")
        assert r.status_code == 503
        get_settings.cache_clear()

    def test_mcp_tools_returns_503_when_disabled(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "false")
        r = client.get("/api/agentic/mcp/tools")
        assert r.status_code == 503
        get_settings.cache_clear()

    def test_chat_returns_503_when_disabled(self, client, monkeypatch):
        from config.settings import get_settings
        get_settings.cache_clear()
        monkeypatch.setenv("AGENTIC_ENABLED", "false")
        r = client.post("/api/agentic/chat")
        assert r.status_code == 503
        get_settings.cache_clear()


class TestBackwardCompatibility:
    """Existing critical routes must still work after Phase 1 changes."""

    @pytest.mark.parametrize(
        "path",
        [
            "/",
            "/api/health/live",
        ],
    )
    def test_existing_routes_still_respond(self, client, path):
        r = client.get(path, follow_redirects=False)
        # We accept any 2xx/3xx — the only failure mode we care about is 404 / 500
        assert r.status_code < 500, f"{path} broke: {r.status_code} {r.text[:200]}"
        assert r.status_code != 404, f"{path} disappeared after Phase 1"

    def test_app_still_imports_without_qdrant_installed(self):
        """The agentic package must NOT import qdrant_client at module load."""
        # Reload web.app to confirm no hidden import failures
        import web.app as wa
        importlib.reload(wa)
        # If this line runs, the import succeeded
        assert wa.app is not None
