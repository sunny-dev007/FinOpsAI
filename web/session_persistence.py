"""
Persist browser session auth state across App Service restarts / redeploys.

Auth metadata (user, subscriptions, cli_login progress) is stored as JSON under
/home/site/data/finops-sessions/ on Azure. Azure tokens are stored separately by
MSAL via TokenCachePersistenceOptions (see web/azure_credentials.py).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional

from utils.logger import get_logger
from web.browser_session import (
    BrowserSession,
    SESSION_IDLE_TTL,
    empty_auth,
    empty_cli_login,
)

log = get_logger(__name__)

PERSIST_VERSION = 1
_CLI_IN_PROGRESS = frozenset({
    "waiting_code",
    "authenticating",
    "loading_subscriptions",
})


def sessions_dir() -> Path:
    """Writable directory that survives App Service restarts."""
    if custom := os.environ.get("FINOPS_SESSION_DIR"):
        path = Path(custom)
    elif os.environ.get("WEBSITE_SITE_NAME") or Path("/home/site").exists():
        path = Path("/home/site/data/finops-sessions")
    else:
        path = Path(__file__).resolve().parent.parent / ".data" / "finops-sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _session_path(session_id: str) -> Path:
    safe = session_id.replace("/", "_").replace("+", "-")
    return sessions_dir() / f"{safe}.json"


def _serialize_session(session: BrowserSession) -> dict[str, Any]:
    return {
        "version": PERSIST_VERSION,
        "session_id": session.session_id,
        "created_at": session.created_at,
        "last_seen": session.last_seen,
        "auth": dict(session.auth),
        "cli_login": dict(session.cli_login),
    }


def _normalize_cli_login(cli_login: dict) -> dict:
    """Background login tasks do not survive restarts — drop orphaned in-flight state."""
    status = cli_login.get("status") or "idle"
    if status in _CLI_IN_PROGRESS:
        return empty_cli_login()
    if status == "waiting_auth":
        # Device code may still be valid but no listener — force a fresh login attempt.
        return empty_cli_login()
    if status == "error":
        return empty_cli_login()
    return cli_login


def save_session(session: BrowserSession) -> None:
    """Write auth + cli_login snapshot for this browser session."""
    try:
        payload = _serialize_session(session)
        path = _session_path(session.session_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
        log.debug("session.persisted", session_id=session.session_id[:8])
    except Exception as exc:
        log.warning(
            "session.persist_failed",
            session_id=session.session_id[:8],
            error=str(exc)[:200],
        )


def delete_session(session_id: str) -> None:
    """Remove persisted session file and MSAL token cache files."""
    try:
        path = _session_path(session_id)
        if path.exists():
            path.unlink()
    except Exception as exc:
        log.warning(
            "session.persist_delete_failed",
            session_id=session_id[:8],
            error=str(exc)[:200],
        )
    _delete_token_cache(session_id)


def _delete_token_cache(session_id: str) -> None:
    from web.azure_credentials import token_cache_name

    cache_name = token_cache_name(session_id)
    identity_dir = Path.home() / ".IdentityService"
    for suffix in (".nocae", ".cae"):
        candidate = identity_dir / f"{cache_name}{suffix}"
        try:
            if candidate.exists():
                candidate.unlink()
        except Exception:
            pass


def load_session(session_id: str) -> Optional[BrowserSession]:
    """Restore a browser session from disk if present and not expired."""
    path = _session_path(session_id)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning(
            "session.load_failed",
            session_id=session_id[:8],
            error=str(exc)[:200],
        )
        return None

    if payload.get("version") != PERSIST_VERSION:
        log.info("session.load_version_mismatch", session_id=session_id[:8])
        return None

    last_seen = float(payload.get("last_seen") or 0)
    if time.time() - last_seen > SESSION_IDLE_TTL:
        log.info("session.load_expired", session_id=session_id[:8])
        delete_session(session_id)
        return None

    auth = payload.get("auth") or empty_auth()
    if auth.get("auth_method") == "service_principal":
        # SP secrets are not persisted — user must re-authenticate after restart.
        auth = empty_auth()

    cli_login = _normalize_cli_login(payload.get("cli_login") or empty_cli_login())

    session = BrowserSession(
        session_id=session_id,
        created_at=float(payload.get("created_at") or time.time()),
        last_seen=last_seen,
        auth=auth,
        cli_login=cli_login,
    )
    log.info(
        "session.restored",
        session_id=session_id[:8],
        logged_in=bool(auth.get("logged_in")),
    )
    return session


_restore_failed_sessions: set[str] = set()
CREDENTIAL_RESTORE_TIMEOUT = 12.0


def restore_session_credentials(session: BrowserSession) -> bool:
    """
    Rehydrate Azure credentials from the MSAL token cache after a process restart.

    Returns True when sync_cred was restored successfully.
    """
    if not session.auth.get("logged_in"):
        return False
    if session.auth.get("auth_method") != "cli":
        return False
    if session.sync_cred is not None:
        return True
    if session.session_id in _restore_failed_sessions:
        return False

    import concurrent.futures

    def _restore() -> bool:
        from web.azure_credentials import build_device_code_credential
        from utils.auth import set_session_credential

        cred = build_device_code_credential(session.session_id, persist_tokens=True)
        cred.get_token("https://management.azure.com/.default")
        set_session_credential(sync_cred=cred, session_id=session.session_id)
        return True

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(_restore)
            ok = future.result(timeout=CREDENTIAL_RESTORE_TIMEOUT)
        if ok:
            log.info("session.credentials_restored", session_id=session.session_id[:8])
        return ok
    except concurrent.futures.TimeoutError:
        log.warning(
            "session.credentials_restore_timeout",
            session_id=session.session_id[:8],
            timeout=CREDENTIAL_RESTORE_TIMEOUT,
        )
        _restore_failed_sessions.add(session.session_id)
        return False
    except Exception as exc:
        log.warning(
            "session.credentials_restore_failed",
            session_id=session.session_id[:8],
            error=str(exc)[:200],
        )
        session.auth.update(empty_auth())
        delete_session(session.session_id)
        _restore_failed_sessions.add(session.session_id)
        return False
