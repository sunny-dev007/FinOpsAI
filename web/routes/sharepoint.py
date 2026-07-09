"""
SharePoint MSAL connect + report upload API (dashboard PDF/PPTX).
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request

from config.settings import get_settings
from integrations.sharepoint import (
    SharePointError,
    check_group_membership,
    fetch_graph_user,
    resolve_sharepoint_target,
    upload_file_to_sharepoint,
)
from utils.logger import get_logger
from web.browser_session import empty_sharepoint_auth, get_browser_session, session_store

log = get_logger(__name__)

router = APIRouter(tags=["sharepoint"])


def _require_scanner_auth(request: Request):
    auth = get_browser_session(request).auth
    if not auth.get("logged_in"):
        raise HTTPException(status_code=401, detail="Not authenticated — sign in to Azure first")
    return auth


def _sharepoint_settings():
    cfg = get_settings()
    if not cfg.sharepoint_configured:
        raise HTTPException(
            status_code=503,
            detail=(
                "SharePoint upload is not configured. Set SHAREPOINT_ENABLED=true, "
                "SHAREPOINT_SITE_URL, AZURE_CLIENT_ID, and AZURE_TENANT_ID in .env"
            ),
        )
    return cfg


@router.get("/api/sharepoint/config")
async def sharepoint_config(request: Request):
    """Public MSAL + site metadata for the dashboard (no secrets)."""
    cfg = get_settings()
    status = cfg.sharepoint_config_status
    if not cfg.sharepoint_configured:
        return {
            "enabled": False,
            "state": status["state"],
            "message": status["message"],
        }

    base = str(request.base_url).rstrip("/")
    site, folder = resolve_sharepoint_target()
    redirect = (cfg.sharepoint_msal_redirect_uri or "").strip() or f"{base}/dashboard"
    return {
        "enabled": True,
        "state": "ready",
        "client_id": cfg.sharepoint_msal_client_id,
        "tenant_id": cfg.sharepoint_msal_tenant_id,
        "redirect_uri": redirect,
        "redirect_hint": (
            "Register this exact URI under Authentication → Single-page application "
            "in the Azure app registration (not Web platform)."
        ),
        "scopes": [f"https://graph.microsoft.com/{s}" for s in cfg.sharepoint_graph_scopes],
        "site_url": site,
        "folder_path": folder,
        "require_group": bool(cfg.sharepoint_group_object_id and cfg.sharepoint_require_group_membership),
    }


@router.get("/api/sharepoint/status")
async def sharepoint_status(request: Request):
    """Current Microsoft 365 connection state for this browser session."""
    _require_scanner_auth(request)
    cfg = get_settings()
    bs = get_browser_session(request)
    sp = bs.sharepoint_auth
    site, folder = resolve_sharepoint_target()
    return {
        "enabled": cfg.sharepoint_configured,
        "connected": bool(sp.get("connected")),
        "user": sp.get("user"),
        "email": sp.get("email"),
        "expires_at": sp.get("expires_at"),
        "in_group": sp.get("in_group"),
        "warning": sp.get("warning"),
        "site_url": site if cfg.sharepoint_configured else None,
        "folder_path": folder if cfg.sharepoint_configured else None,
    }


@router.post("/api/sharepoint/connect")
async def sharepoint_connect(request: Request):
    """
    Store a delegated Graph access token from MSAL (browser popup).

    Validates the token, optional group membership, then binds it to the session.
    """
    _require_scanner_auth(request)
    cfg = _sharepoint_settings()
    body = await request.json()

    access_token = (body.get("access_token") or "").strip()
    expires_on = body.get("expires_on")
    if not access_token:
        raise HTTPException(status_code=400, detail="access_token is required")

    try:
        profile = await fetch_graph_user(access_token)
    except SharePointError as exc:
        raise HTTPException(status_code=exc.status_code or 401, detail=str(exc)) from exc

    warning = None
    in_group = None
    if cfg.sharepoint_group_object_id and cfg.sharepoint_require_group_membership:
        try:
            _, warning = await check_group_membership(
                access_token,
                cfg.sharepoint_group_object_id,
                strict=cfg.sharepoint_group_check_strict,
            )
            in_group = True
        except SharePointError as exc:
            raise HTTPException(status_code=exc.status_code or 403, detail=str(exc)) from exc

    display = profile.get("displayName") or profile.get("userPrincipalName")
    email = profile.get("mail") or profile.get("userPrincipalName")

    bs = get_browser_session(request)
    bs.sharepoint_auth.update({
        "connected": True,
        "access_token": access_token,
        "user": display,
        "email": email,
        "expires_at": expires_on,
        "in_group": in_group,
        "warning": warning,
        "connected_at": time.time(),
    })

    log.info("sharepoint.connected", user=email, in_group=in_group)
    return {
        "success": True,
        "user": display,
        "email": email,
        "in_group": in_group,
        "warning": warning,
        "site_url": cfg.sharepoint_site_url,
        "folder_path": cfg.sharepoint_folder_path,
    }


@router.post("/api/sharepoint/disconnect")
async def sharepoint_disconnect(request: Request):
    """Clear Microsoft 365 tokens for this session."""
    _require_scanner_auth(request)
    bs = get_browser_session(request)
    bs.sharepoint_auth.update(empty_sharepoint_auth())
    return {"success": True}


@router.post("/api/sharepoint/upload")
async def sharepoint_upload_report(request: Request):
    """
    Upload a generated PDF/PPTX from response-dir to SharePoint.

    Body: ``{"filename": "finops-report-....pdf"}``
    """
    _require_scanner_auth(request)
    _sharepoint_settings()
    bs = get_browser_session(request)
    sp = bs.sharepoint_auth

    if not sp.get("connected") or not sp.get("access_token"):
        raise HTTPException(
            status_code=401,
            detail="Connect Microsoft 365 first (SharePoint sign-in on the dashboard)",
        )

    body = await request.json()
    filename = (body.get("filename") or "").strip()
    if not filename:
        raise HTTPException(status_code=400, detail="filename is required")

    from exporters.chat_response_export import resolve_export_path

    try:
        path = resolve_export_path(filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="Report file not found — export it first")

    try:
        result = await upload_file_to_sharepoint(sp["access_token"], path)
    except SharePointError as exc:
        if exc.status_code == 401:
            bs.sharepoint_auth.update(empty_sharepoint_auth())
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc

    return {"success": True, **result}
