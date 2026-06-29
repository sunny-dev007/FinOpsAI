"""Azure credential helpers for per-browser web sessions."""

from __future__ import annotations

from typing import Callable, Optional


def token_cache_name(session_id: str) -> str:
    """MSAL persistent cache name — isolated per browser session."""
    safe = session_id.replace("/", "_").replace("+", "-")[:40]
    return f"finops-{safe}"


def build_device_code_credential(
    session_id: str,
    prompt_callback: Optional[Callable[..., None]] = None,
    *,
    persist_tokens: bool = False,
):
    """
    DeviceCodeCredential for web login or session restore.

    persist_tokens=False (default) — fast device-code flow for sign-in.
    persist_tokens=True — MSAL file cache under /home for post-restart restore only.
    """
    from azure.identity import DeviceCodeCredential, TokenCachePersistenceOptions

    kwargs: dict = {
        "additionally_allowed_tenants": ["*"],
    }
    if prompt_callback is not None:
        kwargs["prompt_callback"] = prompt_callback

    if persist_tokens:
        opts = TokenCachePersistenceOptions(
            name=token_cache_name(session_id),
            allow_unencrypted_storage=True,
        )
        kwargs["token_cache_persistence_options"] = opts

    return DeviceCodeCredential(**kwargs)
