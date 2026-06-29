"""Tests for blob storage report archive helpers."""

from __future__ import annotations

import pytest

from exporters.blob_storage import build_blob_prefix, build_manifest


def test_build_blob_prefix(monkeypatch):
    monkeypatch.setenv("BLOB_STORAGE_PREFIX", "azurescannerreport")
    from config.settings import get_settings
    get_settings.cache_clear()
    assert build_blob_prefix("2026-06-25T12-00-00") == "azurescannerreport/2026-06-25T12-00-00"
    get_settings.cache_clear()


def test_build_manifest_includes_llm_hints():
    manifest = build_manifest(
        scan_id="scan-1",
        subscription_ids=["sub-a"],
        generated_at="2026-06-25 12:00:00 UTC",
        artifact_paths={"azure_context.md": "reports/scan-1/azure_context.md"},
        signals_summary={"idle_web_apps": 2},
        scan_meta={"elapsed_seconds": 42},
    )
    assert manifest["schema_version"] == "1.0"
    assert manifest["llm_usage"]["recommended_entry"] == "azure_context.md"
    assert manifest["signals_summary"]["idle_web_apps"] == 2
    assert "cost_optimization" in manifest["analysis_domains"]


@pytest.mark.asyncio
async def test_upload_skipped_when_not_configured(monkeypatch):
    monkeypatch.setenv("BLOB_STORAGE_ENABLED", "false")
    from config.settings import get_settings
    get_settings.cache_clear()

    from exporters.blob_storage import upload_scan_artifacts

    result = await upload_scan_artifacts(
        scan_id="x",
        artifacts={"azure_context.md": "# test"},
        subscription_ids=["sub"],
        signals_summary={},
    )
    assert result["uploaded"] is False
    get_settings.cache_clear()
