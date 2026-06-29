"""
Azure credential factory — single place that knows how to authenticate.

Priority order:
  1. Service principal via env vars (production)
  2. AzureCliCredential  (active `az login` session — dev/local)
  3. DefaultAzureCredential fallback (managed identity / VS Code / etc.)

The factory probes the SP credential with a lightweight token request.
If it fails (e.g. expired secret) it automatically falls back to the
CLI credential so local development with `az login` always works.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Optional, Union

from azure.core.exceptions import ClientAuthenticationError
from azure.identity import (
    AzureCliCredential,
    ChainedTokenCredential,
    ClientSecretCredential,
    DefaultAzureCredential,
)
from azure.identity.aio import (
    AzureCliCredential as AsyncAzureCliCredential,
    ChainedTokenCredential as AsyncChainedTokenCredential,
    ClientSecretCredential as AsyncClientSecretCredential,
    DefaultAzureCredential as AsyncDefaultAzureCredential,
)

from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

# Microsoft consumer (MSA) directory — NOT a subscription home tenant.
MSA_CONSUMER_TENANT_ID = "9188040d-6c67-4c5e-b112-36a304b66dad"

CredType = Union[ChainedTokenCredential, AzureCliCredential, DefaultAzureCredential, ClientSecretCredential, "TenantScopedCredential"]
AsyncCredType = Union[
    AsyncChainedTokenCredential,
    AsyncAzureCliCredential,
    AsyncDefaultAzureCredential,
    AsyncClientSecretCredential,
]

# Web-login session credential (device-code or SP) — per browser session only.
_session_sync_cred: Optional[CredType] = None
_session_async_cred: Optional[AsyncCredType] = None

_active_session_id: ContextVar[Optional[str]] = ContextVar(
    "web_auth_session_id", default=None
)


def set_active_web_session(session_id: Optional[str]) -> None:
    """Bind credential lookup to a browser session (set by middleware / background tasks)."""
    _active_session_id.set(session_id)


def get_active_web_session() -> Optional[str]:
    return _active_session_id.get()


def _get_browser_session_cred() -> tuple[Optional[CredType], Optional[AsyncCredType]]:
    sid = get_active_web_session()
    if not sid:
        return None, None
    try:
        from web.browser_session import session_store

        session = session_store.get(sid)
        if session is None:
            return None, None
        sync_cred, async_cred = session.sync_cred, session.async_cred
        if (
            sync_cred is None
            and session.auth.get("logged_in")
            and session.auth.get("auth_method") == "cli"
        ):
            from web.session_persistence import restore_session_credentials

            restore_session_credentials(session)
            sync_cred, async_cred = session.sync_cred, session.async_cred
        return sync_cred, async_cred
    except Exception:
        return None, None


def set_session_credential(
    sync_cred: Optional[CredType] = None,
    async_cred: Optional[AsyncCredType] = None,
    session_id: Optional[str] = None,
) -> None:
    """Store Azure credentials for a browser session (web login)."""
    sid = session_id or get_active_web_session()
    if sid:
        from web.browser_session import session_store

        session = session_store.get(sid)
        if session is None:
            log.warning("auth.session.set_missing", session_id=sid[:8])
            return
        session.sync_cred = sync_cred
        session.async_cred = async_cred
        log.info("auth.session.set", session_id=sid[:8], has_sync=sync_cred is not None)
        return

    global _session_sync_cred, _session_async_cred
    _session_sync_cred = sync_cred
    _session_async_cred = async_cred
    log.info("auth.session.set", has_sync=sync_cred is not None, has_async=async_cred is not None)


def clear_session_credential(session_id: Optional[str] = None) -> None:
    """Remove web-login credentials for a browser session."""
    sid = session_id or get_active_web_session()
    if sid:
        from web.browser_session import session_store

        session = session_store.get(sid)
        if session is not None:
            session.sync_cred = None
            session.async_cred = None
        log.info("auth.session.cleared", session_id=sid[:8])
        return

    global _session_sync_cred, _session_async_cred
    _session_sync_cred = None
    _session_async_cred = None
    log.info("auth.session.cleared")


class TenantScopedCredential:
    """
    Wrap a TokenCredential so every get_token call includes subscription home tenant.

    Azure SDK clients (Resource Graph, Monitor, etc.) call get_token(scope) without
    tenant_id.  For personal Microsoft accounts the default token is an MSA passthrough
    token that ARM rejects — this wrapper injects the home tenant on every request.
    """

    def __init__(self, credential, tenant_id: str):
        self._credential = credential
        self._tenant_id = tenant_id

    def get_token(self, *scopes: str, **kwargs):
        if not kwargs.get("tenant_id"):
            kwargs["tenant_id"] = self._tenant_id
        return self._credential.get_token(*scopes, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._credential, name)


def group_subscriptions_by_tenant(
    subscription_ids: list[str],
    sub_tenant_map: Optional[dict[str, str]] = None,
) -> dict[str, list[str]]:
    """
    Group subscription IDs by home tenant.

    Subscriptions without a known tenant share the empty-string bucket and use
    the default credential path (unchanged behaviour for CLI / single-tenant SP).
    """
    groups: dict[str, list[str]] = {}
    for sub_id in subscription_ids:
        tenant = (sub_tenant_map or {}).get(sub_id) or ""
        groups.setdefault(tenant, []).append(sub_id)
    return groups


def _cli_available() -> bool:
    import shutil

    return shutil.which("az") is not None


def resolve_credential_for_tenant(tenant_id: Optional[str] = None) -> CredType:
    """
    Return a credential that can obtain ARM tokens for *tenant_id*.

    Personal Microsoft accounts often receive a passthrough token from the
    consumer tenant on the default auth path.  Resource Graph, Monitor, Cost
    Management, and Advisor reject that token unless it carries the
    subscription home-tenant context.
    """
    base = get_credential()
    if not tenant_id:
        return base

    if tenant_id.lower() == MSA_CONSUMER_TENANT_ID.lower():
        log.warning("auth.msa_consumer_tenant_rejected", tenant=tenant_id)
        return base

    try:
        base.get_token("https://management.azure.com/.default", tenant_id=tenant_id)
        log.debug("auth.tenant_credential_ok", tenant=tenant_id)
        return TenantScopedCredential(base, tenant_id)
    except Exception as probe_err:
        log.warning(
            "auth.tenant_credential_fallback",
            tenant=tenant_id,
            error=str(probe_err)[:120],
        )
        if _cli_available():
            try:
                cli_cred = AzureCliCredential(tenant_id=tenant_id)
                cli_cred.get_token("https://management.azure.com/.default")
                log.debug("auth.tenant_cli_credential_ok", tenant=tenant_id)
                return cli_cred
            except Exception:
                pass

        # App Service / SDK login — wrap base cred with tenant scope (no az CLI).
        log.debug("auth.tenant_scoped_wrapper", tenant=tenant_id)
        return TenantScopedCredential(base, tenant_id)


def _sp_valid(cfg) -> bool:
    """Return True only if all three SP fields are present and non-empty."""
    return bool(
        cfg.azure_client_id
        and cfg.azure_client_secret
        and cfg.azure_tenant_id
        # guard against placeholder values left in .env
        and cfg.azure_client_secret not in ("your-client-secret", "")
    )


def get_credential() -> CredType:
    """
    Synchronous credential with automatic SP → CLI fallback.

    Chain: browser session credential → ClientSecretCredential → AzureCliCredential

    Not cached — must reflect the active browser session (ContextVar) on every call.
    """
    web_sync, _ = _get_browser_session_cred()
    if web_sync is not None:
        log.info("auth.sync", method="web_session")
        return web_sync

    if _session_sync_cred is not None:
        log.info("auth.sync", method="web_session")
        return _session_sync_cred

    cfg = get_settings()
    if _sp_valid(cfg):
        log.info(
            "auth.sync",
            method="service_principal+cli_fallback",
            client_id=cfg.azure_client_id,
        )
        sp_cred = ClientSecretCredential(
            tenant_id=cfg.azure_tenant_id,
            client_id=cfg.azure_client_id,
            client_secret=cfg.azure_client_secret,
        )
        if _cli_available():
            return ChainedTokenCredential(sp_cred, AzureCliCredential())
        return sp_cred
    if _cli_available():
        log.info("auth.sync", method="azure_cli")
        return AzureCliCredential()
    log.info("auth.sync", method="default_credential")
    return DefaultAzureCredential(exclude_cli_credential=True)


def get_async_credential() -> AsyncCredType:
    """
    Async credential with automatic SP → CLI fallback.

    Not cached — must reflect the active browser session (ContextVar) on every call.
    """
    web_sync, web_async = _get_browser_session_cred()
    if web_async is not None:
        log.info("auth.async", method="web_session")
        return web_async
    if web_sync is not None:
        log.info("auth.async", method="web_session_sync_fallback")
        return web_sync  # type: ignore[return-value]

    if _session_async_cred is not None:
        log.info("auth.async", method="web_session")
        return _session_async_cred

    cfg = get_settings()
    if _sp_valid(cfg):
        log.info(
            "auth.async",
            method="service_principal+cli_fallback",
            client_id=cfg.azure_client_id,
        )
        sp_cred = AsyncClientSecretCredential(
            tenant_id=cfg.azure_tenant_id,
            client_id=cfg.azure_client_id,
            client_secret=cfg.azure_client_secret,
        )
        if _cli_available():
            return AsyncChainedTokenCredential(sp_cred, AsyncAzureCliCredential())
        return sp_cred
    if _cli_available():
        log.info("auth.async", method="azure_cli")
        return AsyncAzureCliCredential()
    log.info("auth.async", method="default_credential")
    return AsyncDefaultAzureCredential(exclude_cli_credential=True)
