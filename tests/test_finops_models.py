"""Tests for FinOps chat model catalog."""

from __future__ import annotations

import pytest

from web import finops_models as models


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    from config.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_parse_azure_base_config_from_full_url():
    cfg = models.parse_azure_base_config(
        "https://example.cognitiveservices.azure.com/openai/deployments/chat-main/chat/completions?api-version=2024-10-01",
        "gpt-4o-mini",
    )
    assert cfg["base_url"] == "https://example.cognitiveservices.azure.com"
    assert cfg["default_deployment"] == "chat-main"
    assert cfg["api_version"] == "2024-10-01"


def test_list_finops_models_includes_azure_deployments(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "azure-key")
    monkeypatch.setenv(
        "AZURE_OPENAI_ENDPOINT",
        "https://example.cognitiveservices.azure.com/openai/deployments/gpt-4o-mini/chat/completions?api-version=2024-08-01-preview",
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-key")

    catalog = models.list_finops_models(
        azure_configured=True,
        anthropic_configured=True,
        openai_configured=False,
    )
    ids = {m["id"] for m in catalog}
    assert "azure_openai:gpt-4.1" in ids
    assert "azure_openai:gpt-4.1-mini" in ids
    assert "azure_openai:gpt-4o" in ids
    assert "anthropic:claude-sonnet-4-6" in ids


def test_resolve_model_selection_by_model_id():
    catalog = [
        {"id": "azure_openai:chat-main", "provider": "azure_openai", "model": "chat-main"},
        {"id": "azure_openai:chat-executive", "provider": "azure_openai", "model": "chat-executive"},
        {"id": "anthropic:claude-sonnet-4-6", "provider": "anthropic", "model": "claude-sonnet-4-6"},
    ]
    prov, model = models.resolve_model_selection(
        model_id="azure_openai:chat-executive",
        provider=None,
        model=None,
        models=catalog,
    )
    assert prov == "azure_openai"
    assert model == "chat-executive"


def test_chat_output_max_tokens_executive_models():
    assert models.chat_output_max_tokens("azure_openai", "chat-executive", 4096, analytical=True) == 3500
    assert models.chat_output_max_tokens("azure_openai", "chat-executive", 4096, analytical=False) == 1100
    assert models.chat_output_max_tokens("anthropic", "claude-sonnet-4-6", 4096, analytical=True) == 3800
    assert models.chat_output_max_tokens("azure_openai", "gpt-4o-mini", 4096, analytical=True) == 2800


def test_dedupe_deployments_by_label_prefers_foundry_names():
    raw = [
        ("gpt-4.1-mini", "GPT-4.1 Mini"),
        ("chat-main", "GPT-4.1 Mini"),
        ("gpt-4.1", "GPT-4.1"),
        ("chat-executive", "GPT-4.1 Executive"),
    ]
    deduped = models._dedupe_deployments_by_label(raw)
    deps = [d for d, _ in deduped]
    assert "gpt-4.1-mini" in deps
    assert "chat-main" not in deps  # alias collapsed to gpt-4.1-mini
    assert "gpt-4.1" in deps
    assert "chat-executive" in deps


def test_list_finops_models_keeps_gpt_41_deployment(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "azure-key")
    monkeypatch.setenv(
        "AZURE_OPENAI_ENDPOINT",
        "https://example.cognitiveservices.azure.com",
    )
    monkeypatch.setenv(
        "AZURE_OPENAI_DEPLOYMENTS",
        "gpt-4.1:GPT-4.1,chat-executive:GPT-4.1 Executive",
    )
    catalog = models.list_finops_models(azure_configured=True, anthropic_configured=False, openai_configured=False)
    ids = {m["id"] for m in catalog}
    assert "azure_openai:gpt-4.1" in ids
    assert "azure_openai:chat-executive" in ids


def test_list_finops_models_dedupes_azure_labels(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "azure-key")
    monkeypatch.setenv(
        "AZURE_OPENAI_ENDPOINT",
        "https://example.cognitiveservices.azure.com/openai/deployments/chat-main/chat/completions?api-version=2024-08-01-preview",
    )
    monkeypatch.setenv(
        "AZURE_OPENAI_DEPLOYMENTS",
        "chat-main:GPT-4.1 Mini,gpt-4.1-mini:GPT-4.1 Mini,chat-executive:GPT-4.1 Executive,gpt-4.1:GPT-4.1",
    )
    catalog = models.list_finops_models(azure_configured=True, anthropic_configured=False, openai_configured=False)
    ids = [m["id"] for m in catalog]
    assert "azure_openai:gpt-4.1-mini" in ids
    assert "azure_openai:chat-main" not in ids
    assert "azure_openai:gpt-4.1" in ids
    assert "azure_openai:chat-executive" in ids


def test_chat_context_max_tokens_floor():
    assert models.chat_context_max_tokens(2800, analytical=True) == 3200
    assert models.chat_context_max_tokens(4500, analytical=True) == 4500
    assert models.chat_context_max_tokens(2800, analytical=False) == 2600
    assert models.chat_context_max_tokens(1500, analytical=False) == 1800
