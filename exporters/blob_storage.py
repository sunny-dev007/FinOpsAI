"""Upload AI-ready scan reports to Azure Blob Storage."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from azure.core.exceptions import AzureError
from azure.identity.aio import DefaultAzureCredential
from azure.storage.blob.aio import BlobServiceClient

from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

MANIFEST_VERSION = "1.0"


def build_blob_prefix(scan_id: str) -> str:
    cfg = get_settings()
    base = (cfg.blob_storage_prefix or "reports").strip("/")
    return f"{base}/{scan_id}"


def build_manifest(
    scan_id: str,
    subscription_ids: list[str],
    generated_at: str,
    artifact_paths: dict[str, str],
    signals_summary: dict[str, Any],
    scan_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Machine-readable index for LLM pipelines and downstream automation."""
    meta = scan_meta or {}
    return {
        "schema_version": MANIFEST_VERSION,
        "scan_id": scan_id,
        "generated_at": generated_at,
        "subscription_ids": subscription_ids,
        "elapsed_seconds": meta.get("elapsed_seconds"),
        "steps": meta.get("steps"),
        "signals_summary": signals_summary,
        "artifacts": artifact_paths,
        "llm_usage": {
            "recommended_entry": "azure_context.md",
            "narrative_markdown": "azure_context.md",
            "structured_data": "azure_data.json",
            "precomputed_signals": "azure_signals.json",
            "description": (
                "Pass azure_context.md to an LLM for FinOps/security review. "
                "Use azure_signals.json for quick dashboards; azure_data.json for deep dives."
            ),
        },
        "analysis_domains": [
            "cost_optimization",
            "utilization",
            "idle_resources",
            "advisor_recommendations",
            "operational_health",
        ],
    }


@asynccontextmanager
async def _blob_client() -> AsyncIterator[BlobServiceClient]:
    cfg = get_settings()
    if cfg.blob_storage_connection_string:
        async with BlobServiceClient.from_connection_string(
            cfg.blob_storage_connection_string
        ) as client:
            yield client
        return
    async with DefaultAzureCredential() as cred:
        async with BlobServiceClient(
            account_url=cfg.blob_storage_account_url,
            credential=cred,
        ) as client:
            yield client


async def _upload_with_client(
    client: BlobServiceClient,
    container: str,
    prefix: str,
    artifacts: dict[str, str],
) -> dict[str, str]:
    artifact_paths: dict[str, str] = {}
    container_client = client.get_container_client(container)
    try:
        await container_client.create_container()
    except AzureError:
        pass

    for filename, content in artifacts.items():
        blob_path = f"{prefix}/{filename}"
        content_type = (
            "application/json" if filename.endswith(".json") else "text/markdown"
        )
        await container_client.get_blob_client(blob_path).upload_blob(
            content.encode("utf-8"),
            overwrite=True,
            content_type=content_type,
        )
        artifact_paths[filename] = blob_path
        log.info("blob.uploaded", path=blob_path, bytes=len(content))
    return artifact_paths


async def upload_scan_artifacts(
    scan_id: str,
    artifacts: dict[str, str],
    subscription_ids: list[str],
    signals_summary: dict[str, Any],
    scan_meta: dict[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """
    Upload report files to blob storage. Non-fatal on failure — returns error dict.

    Returns dict with blob_prefix, artifact_paths, manifest_path, container.
    """
    cfg = get_settings()
    if not cfg.blob_storage_configured:
        return {"uploaded": False, "reason": "blob storage not configured"}

    prefix = build_blob_prefix(scan_id)
    container = cfg.blob_storage_container

    try:
        async with _blob_client() as client:
            artifact_paths = await _upload_with_client(
                client, container, prefix, artifacts
            )
            manifest = build_manifest(
                scan_id=scan_id,
                subscription_ids=subscription_ids,
                generated_at=generated_at or scan_id,
                artifact_paths=artifact_paths,
                signals_summary=signals_summary,
                scan_meta=scan_meta,
            )
            manifest_path = f"{prefix}/manifest.json"
            manifest_body = json.dumps(manifest, indent=2, default=str)
            await client.get_blob_client(container, manifest_path).upload_blob(
                manifest_body.encode("utf-8"),
                overwrite=True,
                content_type="application/json",
            )
            artifact_paths["manifest.json"] = manifest_path

        return {
            "uploaded": True,
            "container": container,
            "blob_prefix": prefix,
            "manifest_path": manifest_path,
            "artifact_paths": artifact_paths,
        }
    except Exception as exc:
        log.warning("blob.upload_failed", error=str(exc), scan_id=scan_id)
        return {"uploaded": False, "error": str(exc)}


async def download_blob_text(container: str, blob_path: str) -> str:
    """Download a blob as UTF-8 text (used when local scan_exports were lost on restart)."""
    async with _blob_client() as client:
        downloader = await client.get_blob_client(container, blob_path).download_blob()
        data = await downloader.readall()
    return data.decode("utf-8")


async def download_blob_json(container: str, blob_path: str) -> dict[str, Any]:
    """Download and parse a JSON blob."""
    return json.loads(await download_blob_text(container, blob_path))
