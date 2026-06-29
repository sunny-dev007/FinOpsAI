"""
Embedding provider with auto-selection.

Selection order (matches `agentic/config.py:embeddings_status`):
    1. Azure OpenAI Embeddings  — if AZURE_OPENAI_EMBEDDING_ENDPOINT is set
    2. OpenAI Public Embeddings — if OPENAI_API_KEY is set
    3. (Future) Local fastembed — if EMBEDDINGS_PROVIDER=fastembed

Lazy import contract: the `openai` package is only imported when this module's
`embed_batch` is called — never at import time. Phase 1 backward-compat preserved.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Optional

from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    RetryError,
)

from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)


@dataclass
class EmbeddingResult:
    """Per-batch embedding output."""
    vectors: list[list[float]]
    provider: str
    model: str
    dim: int


# ── Provider resolution ──────────────────────────────────────────────────────

def _azure_embedding_endpoint() -> str:
    """Dedicated embedding URL, or fall back to the main Azure OpenAI / Foundry base URL."""
    s = get_settings()
    dedicated = (getattr(s, "azure_openai_embedding_endpoint", None) or "").strip()
    if dedicated:
        return dedicated
    return (getattr(s, "azure_openai_endpoint", None) or "").strip().rstrip("/")


def _resolve_provider() -> str:
    s = get_settings()
    provider = (s.embeddings_provider or "auto").strip().lower()
    if provider == "azure_openai" or (provider == "auto" and _azure_embedding_endpoint()):
        return "azure_openai"
    if provider == "openai" or (provider == "auto" and s.openai_api_key):
        return "openai"
    if provider == "fastembed":
        return "fastembed"
    raise RuntimeError(
        "No embedding provider configured. Set AZURE_OPENAI_ENDPOINT, "
        "AZURE_OPENAI_EMBEDDING_ENDPOINT, or OPENAI_API_KEY."
    )


def model_for_vector_dim(dim: int) -> str:
    """Pick an embedding deployment that matches the Qdrant collection dimension."""
    if dim >= 3072:
        return "text-embedding-3-large"
    if dim <= 384:
        return "BAAI/bge-small-en-v1.5"
    return "text-embedding-3-small"


def _parse_azure_endpoint(endpoint: str) -> tuple[str, str, str]:
    """
    Parse a full Azure OpenAI embedding URL into (base_url, deployment, api_version).
    Accepted shapes:
      https://<resource>.openai.azure.com/openai/deployments/<dep>/embeddings?api-version=2024-02-15-preview
      https://<resource>.cognitiveservices.azure.com/openai/deployments/<dep>/embeddings?api-version=2024-02-15-preview
      https://<resource>.openai.azure.com   (deployment + api_version fall back to settings)
    """
    s = get_settings()
    m_base = re.match(r"(https://[^/]+)", endpoint)
    base_url = m_base.group(1) if m_base else endpoint.strip()
    m_dep = re.search(r"/deployments/([^/?]+)", endpoint)
    deployment = m_dep.group(1) if m_dep else s.embeddings_model
    m_ver = re.search(r"api-version=([^&]+)", endpoint)
    api_version = m_ver.group(1) if m_ver else (s.azure_openai_api_version or "2024-02-15-preview")
    return base_url, deployment, api_version


# ── Client factories (cached per-process) ────────────────────────────────────

_client_cache: dict[str, object] = {}

def _azure_client():
    if "azure" not in _client_cache:
        from openai import AzureOpenAI  # lazy
        s = get_settings()
        endpoint = _azure_embedding_endpoint()
        base_url, _dep, api_ver = _parse_azure_endpoint(endpoint)
        _client_cache["azure"] = AzureOpenAI(
            azure_endpoint=base_url,
            api_key=s.openai_api_key or "",
            api_version=api_ver,
        )
        log.info("embedder.azure_openai.ready", base_url=base_url, api_version=api_ver)
    return _client_cache["azure"]


def _openai_client():
    if "openai" not in _client_cache:
        from openai import OpenAI  # lazy
        s = get_settings()
        _client_cache["openai"] = OpenAI(api_key=s.openai_api_key)
        log.info("embedder.openai.ready", model=s.embeddings_model)
    return _client_cache["openai"]


# ── Public API ───────────────────────────────────────────────────────────────

async def embed_query(text: str, *, model: str | None = None, **kwargs: Any) -> EmbeddingResult:
    """Embed a single query string (convenience wrapper over embed_batch)."""
    if model:
        kwargs["model"] = model
    return await embed_batch([text], **kwargs)


async def embed_batch(
    texts: list[str],
    *,
    batch_size: int = 64,
    max_retries: int = 4,
    model: str | None = None,
) -> EmbeddingResult:
    """
    Embed `texts` in mini-batches with retry on transient errors.
    Returns a single EmbeddingResult containing all vectors in input order.
    """
    if not texts:
        return EmbeddingResult(vectors=[], provider="none", model="", dim=0)

    provider = _resolve_provider()
    s = get_settings()

    if provider == "azure_openai":
        endpoint = _azure_embedding_endpoint()
        _, deployment, _ = _parse_azure_endpoint(endpoint)
        client = _azure_client()
        model_id = model or deployment
        call = lambda batch: client.embeddings.create(model=model_id, input=batch)
    elif provider == "openai":
        client = _openai_client()
        model_id = model or s.embeddings_model
        call = lambda batch: client.embeddings.create(model=model_id, input=batch)
    elif provider == "fastembed":
        # Local CPU embeddings — no API needed. Model is downloaded on first use
        # and cached to ~/.cache/fastembed (~80-200MB).
        return await _fastembed_embed(texts, model_id=s.embeddings_model)
    else:
        raise RuntimeError(f"Embedding provider '{provider}' not yet implemented")

    log.info(
        "embedder.embed_batch.start",
        provider=provider, model=model_id, items=len(texts), batch_size=batch_size,
    )

    all_vectors: list[list[float]] = []
    loop = asyncio.get_running_loop()

    for start in range(0, len(texts), batch_size):
        batch = texts[start: start + batch_size]
        vectors = await _embed_one_batch(loop, call, batch, max_retries=max_retries)
        all_vectors.extend(vectors)

    dim = len(all_vectors[0]) if all_vectors else 0
    log.info(
        "embedder.embed_batch.done",
        provider=provider, items=len(all_vectors), dim=dim,
    )
    return EmbeddingResult(vectors=all_vectors, provider=provider, model=model_id, dim=dim)


_FASTEMBED_MODEL = None

async def _fastembed_embed(texts: list[str], model_id: str) -> EmbeddingResult:
    """Local CPU embedding fallback using fastembed (no API quota needed)."""
    global _FASTEMBED_MODEL
    if _FASTEMBED_MODEL is None:
        try:
            from fastembed import TextEmbedding  # type: ignore
        except ImportError as e:
            raise RuntimeError(
                "fastembed not installed. Run:  pip install fastembed==0.4.1"
            ) from e
        # Map common model aliases to fastembed model names
        ALIAS = {
            "text-embedding-3-small": "BAAI/bge-small-en-v1.5",  # 384-dim
            "text-embedding-3-large": "mixedbread-ai/mxbai-embed-large-v1",  # 1024-dim
            "fastembed-small": "BAAI/bge-small-en-v1.5",
            "fastembed-base": "BAAI/bge-base-en-v1.5",
            "fastembed-large": "mixedbread-ai/mxbai-embed-large-v1",
        }
        actual = ALIAS.get(model_id, model_id)
        log.info("embedder.fastembed.loading", model=actual)
        _FASTEMBED_MODEL = (TextEmbedding(model_name=actual), actual)

    model, actual = _FASTEMBED_MODEL
    loop = asyncio.get_running_loop()
    # fastembed is sync — run in executor
    vectors = await loop.run_in_executor(
        None, lambda: [list(v) for v in model.embed(texts)]
    )
    dim = len(vectors[0]) if vectors else 0
    return EmbeddingResult(vectors=vectors, provider="fastembed", model=actual, dim=dim)


async def _embed_one_batch(loop, call, batch: list[str], max_retries: int) -> list[list[float]]:
    """Retry one batch with exponential backoff."""
    try:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(max_retries),
            wait=wait_exponential(multiplier=2, min=1, max=15),
            retry=retry_if_exception_type(Exception),
            reraise=True,
        ):
            with attempt:
                resp = await loop.run_in_executor(None, lambda b=batch: call(b))
                return [d.embedding for d in resp.data]
    except RetryError as e:
        raise e.last_attempt.exception() from e
    return []
