"""
Per-browser session isolation for the web UI.

Each browser receives a unique HttpOnly cookie so auth, scan progress, and Azure
credentials are never shared across users, incognito windows, or machines.
"""

from __future__ import annotations

import secrets
import time
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any, Optional

from starlette.requests import Request
from starlette.responses import Response

from utils.logger import get_logger

log = get_logger(__name__)

COOKIE_NAME = "finops_sid"
COOKIE_MAX_AGE = 60 * 60 * 24 * 7  # 7 days
SESSION_IDLE_TTL = 60 * 60 * 24 * 2  # purge idle sessions after 48 h

_current_session_id: ContextVar[Optional[str]] = ContextVar(
    "browser_session_id", default=None
)


def empty_auth() -> dict:
    return {
        "logged_in":     False,
        "user":          None,
        "tenant_id":     None,
        "subscriptions": [],
        "selected_subs": [],
        "auth_method":   None,
    }


def empty_scan() -> dict:
    return {
        "status":           "idle",
        "current_step":     "",
        "steps_done":       [],
        "log_lines":        [],
        "results":          {},
        "started_at":       None,
        "finished_at":      None,
        "subscription_ids": [],
        "tenant_id":        None,
        "error":            None,
    }


def empty_cli_login() -> dict:
    return {
        "status":      "idle",
        "device_url":  None,
        "device_code": None,
        "message":     None,
        "error":       None,
    }


def empty_sharepoint_auth() -> dict:
    return {
        "connected":   False,
        "user":        None,
        "email":       None,
        "expires_at":  None,
        "in_group":    None,
        "warning":     None,
    }


@dataclass
class BrowserSession:
    session_id: str
    created_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    auth: dict = field(default_factory=empty_auth)
    scan: dict = field(default_factory=empty_scan)
    cli_login: dict = field(default_factory=empty_cli_login)
    sharepoint_auth: dict = field(default_factory=empty_sharepoint_auth)
    sync_cred: Any = None
    async_cred: Any = None

    def touch(self) -> None:
        self.last_seen = time.time()


class SessionStore:
    """In-memory store keyed by session id; auth state restored from disk after restart."""

    PURGE_INTERVAL = 3600  # seconds — avoid disk I/O on every HTTP request

    def __init__(self) -> None:
        self._sessions: dict[str, BrowserSession] = {}
        self._last_purge: float = 0.0

    def get_or_create(self, session_id: Optional[str]) -> tuple[BrowserSession, bool, bool]:
        """
        Return (session, is_new, cookie_stale).

        cookie_stale is True when the client sent a session id that is no longer
        known (missing from memory and disk) — caller should treat as a new visit.
        """
        if session_id and session_id in self._sessions:
            return self._sessions[session_id], False, False

        if session_id:
            restored = self._restore_from_disk(session_id)
            if restored is not None:
                return restored, False, False

        cookie_stale = bool(session_id)
        sid = secrets.token_urlsafe(32)
        session = BrowserSession(session_id=sid)
        self._sessions[sid] = session
        log.info(
            "browser_session.created",
            session_id=sid[:8],
            replaced_stale=cookie_stale,
        )
        return session, True, cookie_stale

    def _restore_from_disk(self, session_id: str) -> Optional[BrowserSession]:
        from web.session_persistence import load_session

        session = load_session(session_id)
        if session is None:
            return None
        self._sessions[session_id] = session
        # Credentials are restored lazily on first Azure API call — never block HTTP middleware.
        return session

    def persist(self, session: BrowserSession) -> None:
        from web.session_persistence import save_session

        save_session(session)

    def get(self, session_id: str) -> Optional[BrowserSession]:
        return self._sessions.get(session_id)

    def delete(self, session_id: str) -> None:
        if session_id in self._sessions:
            del self._sessions[session_id]
            log.info("browser_session.deleted", session_id=session_id[:8])
        from web.session_persistence import delete_session

        delete_session(session_id)

    def purge_stale_if_due(self) -> None:
        """Purge idle sessions at most once per hour (not on every request)."""
        now = time.time()
        if now - self._last_purge < self.PURGE_INTERVAL:
            return
        self._last_purge = now
        self.purge_stale()

    def purge_stale(self) -> None:
        now = time.time()
        stale = [
            sid for sid, sess in self._sessions.items()
            if now - sess.last_seen > SESSION_IDLE_TTL
        ]
        for sid in stale:
            del self._sessions[sid]
            from web.session_persistence import delete_session

            delete_session(sid)
        if stale:
            log.info("browser_session.purged", count=len(stale))

    def attach_cookie(self, response: Response, session_id: str, *, secure: bool) -> None:
        response.set_cookie(
            key=COOKIE_NAME,
            value=session_id,
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=secure,
            path="/",
        )

    def clear_cookie(self, response: Response) -> None:
        response.delete_cookie(key=COOKIE_NAME, path="/")


session_store = SessionStore()


def resolve_session_id(request: Request) -> Optional[str]:
    """Prefer HttpOnly cookie; fall back to explicit header from login flow."""
    cookie_id = request.cookies.get(COOKIE_NAME)
    header_id = request.headers.get("X-Finops-Session")
    if cookie_id and header_id and cookie_id != header_id:
        log.warning(
            "browser_session.id_mismatch",
            cookie=cookie_id[:8],
            header=header_id[:8],
        )
    return cookie_id or header_id


def get_browser_session(request: Request) -> BrowserSession:
    return request.state.browser_session


def activate_session_context(session_id: str) -> Token:
    return _current_session_id.set(session_id)


def reset_session_context(token: Token) -> None:
    _current_session_id.reset(token)


def get_active_session_id() -> Optional[str]:
    return _current_session_id.get()


class SessionContext:
    """Activate a browser session inside background tasks (scan, device-code login)."""

    def __init__(self, session_id: str):
        self._session_id = session_id
        self._token: Optional[Token] = None

    def __enter__(self) -> BrowserSession:
        from utils.auth import set_active_web_session

        self._token = activate_session_context(self._session_id)
        set_active_web_session(self._session_id)
        session = session_store.get(self._session_id)
        if session is None:
            raise RuntimeError(f"Browser session not found: {self._session_id[:8]}")
        return session

    def __exit__(self, *_) -> None:
        from utils.auth import set_active_web_session

        set_active_web_session(None)
        if self._token is not None:
            reset_session_context(self._token)
