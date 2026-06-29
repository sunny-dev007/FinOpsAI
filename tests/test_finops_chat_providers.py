"""Tests for FinOps chat provider selection helpers."""

from __future__ import annotations

import pytest

from web.routes import chat as finops_chat


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    from config.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_list_finops_providers_azure_and_anthropic(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "azure-key")
    monkeypatch.setenv(
        "AZURE_OPENAI_ENDPOINT",
        "https://example.cognitiveservices.azure.com/openai/deployments/gpt-4o-mini/chat/completions?api-version=2024-08-01-preview",
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-key")

    providers = finops_chat.list_finops_providers()
    ids = {p["id"] for p in providers}

    assert "azure_openai" in ids
    assert "anthropic" in ids
    assert finops_chat.pick_default_provider(providers) == "azure_openai"

    azure = next(p for p in providers if p["id"] == "azure_openai")
    assert azure["model"] == "gpt-4o-mini"

    models = finops_chat._catalog_models()
    model_ids = {m["id"] for m in models}
    assert "azure_openai:chat-main" in model_ids
    assert finops_chat.pick_default_model_id(models) == "azure_openai:chat-main"


def test_normalize_provider_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-key")

    assert finops_chat.normalize_provider(None) == "anthropic"
    assert finops_chat.normalize_provider("") == "anthropic"


def test_assert_provider_configured_rejects_missing(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        finops_chat.assert_provider_configured("anthropic")
    assert "ANTHROPIC_API_KEY" in str(exc.value.detail)
