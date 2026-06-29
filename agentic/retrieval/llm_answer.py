"""
Optional LLM answer generation — Claude / GPT using the enterprise prompt.

Only invoked when ``generate_answer=true`` on the retrieval request.
"""

from __future__ import annotations

import asyncio

from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)


async def generate_answer(prompt: str, *, provider: str | None = None) -> str | None:
    """
    Call configured LLM with the enterprise prompt. Returns answer text or None.
    """
    s = get_settings()
    if not s.retrieval_generate_answer_enabled:
        return None

    resolved = (provider or s.retrieval_llm_provider or "azure_openai").strip().lower()
    try:
        if resolved == "anthropic" and s.anthropic_api_key:
            return await _anthropic_answer(prompt)
        if resolved in {"azure_openai", "openai"}:
            return await _openai_answer(prompt, azure=(resolved == "azure_openai"))
    except Exception as exc:
        log.warning("retrieval.llm.failed", provider=resolved, error=str(exc)[:200])
        return None
    log.warning("retrieval.llm.no_provider", provider=resolved)
    return None


async def _anthropic_answer(prompt: str) -> str:
    import anthropic  # lazy

    s = get_settings()
    client = anthropic.Anthropic(api_key=s.anthropic_api_key)
    loop = asyncio.get_running_loop()

    async for attempt in AsyncRetrying(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    ):
        with attempt:
            resp = await loop.run_in_executor(
                None,
                lambda: client.messages.create(
                    model="claude-3-5-haiku-20241022",
                    max_tokens=2048,
                    messages=[{"role": "user", "content": prompt}],
                ),
            )
            return resp.content[0].text
    return ""


async def _openai_answer(prompt: str, *, azure: bool) -> str:
    loop = asyncio.get_running_loop()
    s = get_settings()

    async for attempt in AsyncRetrying(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    ):
        with attempt:
            if azure and s.azure_openai_endpoint:
                from openai import AzureOpenAI
                client = AzureOpenAI(
                    azure_endpoint=s.azure_openai_endpoint.rsplit("/openai", 1)[0],
                    api_key=s.openai_api_key or "",
                    api_version="2024-02-15-preview",
                )
                model = s.openai_api_model
            elif s.openai_api_key:
                from openai import OpenAI
                client = OpenAI(api_key=s.openai_api_key)
                model = s.openai_api_model
            else:
                raise RuntimeError("No OpenAI provider configured")

            resp = await loop.run_in_executor(
                None,
                lambda: client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.2,
                    max_tokens=2048,
                ),
            )
            return resp.choices[0].message.content or ""
    return ""
