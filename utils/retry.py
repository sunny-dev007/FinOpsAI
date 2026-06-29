"""
Retry decorator built on tenacity.

Handles Azure throttling (429), transient 500s, and network errors.
All scanners wrap their API calls with @azure_retry.
"""

from __future__ import annotations

import asyncio
import functools
from typing import Any, Callable, TypeVar

from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

from utils.logger import get_logger

log = get_logger(__name__)
F = TypeVar("F", bound=Callable[..., Any])

# Azure HTTP status codes worth retrying
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _is_retryable(exc: BaseException) -> bool:
    """Return True if the exception represents a transient Azure error."""
    # azure-core HttpResponseError
    status = getattr(exc, "status_code", None)
    if status in _RETRYABLE_STATUS:
        return True
    # aiohttp / network errors
    if isinstance(exc, (asyncio.TimeoutError, ConnectionError, OSError)):
        return True
    # Throttling message in exception text
    msg = str(exc).lower()
    return "too many requests" in msg or "throttl" in msg or "rate limit" in msg


def azure_retry(
    *,
    max_attempts: int = 3,
    wait_min: float = 1.0,
    wait_max: float = 30.0,
    multiplier: float = 2.0,
) -> Callable[[F], F]:
    """
    Async retry decorator for Azure API calls.

    Usage::

        @azure_retry(max_attempts=5)
        async def call_azure() -> dict:
            ...
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            async for attempt in AsyncRetrying(
                retry=retry_if_exception(_is_retryable),
                stop=stop_after_attempt(max_attempts),
                wait=wait_exponential(multiplier=multiplier, min=wait_min, max=wait_max),
                reraise=True,
            ):
                with attempt:
                    return await func(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


def azure_retry_sync(
    *,
    max_attempts: int = 3,
    wait_min: float = 1.0,
    wait_max: float = 30.0,
) -> Callable[[F], F]:
    """Synchronous version for non-async SDK calls."""
    from tenacity import Retrying, wait_exponential, stop_after_attempt

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            for attempt in Retrying(
                retry=retry_if_exception(_is_retryable),
                stop=stop_after_attempt(max_attempts),
                wait=wait_exponential(multiplier=2, min=wait_min, max=wait_max),
                reraise=True,
            ):
                with attempt:
                    return func(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator
