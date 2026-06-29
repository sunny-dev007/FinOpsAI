"""Tests for Azure AI Search integration helpers."""

from __future__ import annotations

import pytest


def test_extract_scan_id_from_blob_path():
    from integrations.azure_search import extract_scan_id

    assert extract_scan_id("reports/2026-06-25T10-04-34/azure_context.md") == "2026-06-25T10-04-34"
    assert extract_scan_id("other/path/azure_context.md") is None
    assert extract_scan_id("") is None


def test_ai_search_not_configured_returns_disabled(monkeypatch):
    monkeypatch.setenv("AI_SEARCH_ENABLED", "false")
    from config.settings import get_settings

    get_settings.cache_clear()

    from integrations.azure_search import search_reports

    async def _run():
        return await search_reports("idle vm")

    import asyncio

    result = asyncio.run(_run())
    assert result["enabled"] is False
    assert result["results"] == []
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_search_reports_empty_query(monkeypatch):
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.setenv("AI_SEARCH_ENDPOINT", "https://example.search.windows.net")
    monkeypatch.setenv("AI_SEARCH_API_KEY", "test-key")
    monkeypatch.setenv("AI_SEARCH_INDEX", "scan-reports")
    from config.settings import get_settings

    get_settings.cache_clear()

    from integrations.azure_search import search_reports

    result = await search_reports("   ")
    assert result["enabled"] is True
    assert result["count"] == 0
    get_settings.cache_clear()
