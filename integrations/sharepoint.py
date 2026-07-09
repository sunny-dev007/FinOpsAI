"""
SharePoint upload via Microsoft Graph (delegated user token).

Uses Sites.ReadWrite.All + Files.ReadWrite.All to upload FinOps PDF/PPTX
reports to a configured site folder.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

import httpx

from config.settings import get_settings
from utils.logger import get_logger

log = get_logger(__name__)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"

_SITE_PATH_RE = re.compile(r"^/sites/[^/]+", re.IGNORECASE)
_LIBRARY_FOLDER_NAMES = frozenset({"shared documents", "documents"})


class SharePointError(Exception):
    """User-facing SharePoint / Graph error."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def normalize_sharepoint_site_url(raw_url: str) -> str:
    """
    Reduce a browser/library URL to the site base for Graph ``sites`` API.

    Examples
    --------
    ``https://ascendionhub.sharepoint.com/sites/NitorPeoplesForum`` → unchanged
    ``.../sites/NitorPeoplesForum/Shared Documents/Forms/AllItems.aspx?id=...`` → site base only
    """
    raw = (raw_url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if not parsed.netloc:
        return raw.rstrip("/")

    path = unquote(parsed.path or "")
    match = _SITE_PATH_RE.match(path)
    if match:
        base_path = match.group(0).rstrip("/")
        return f"{parsed.scheme}://{parsed.netloc}{base_path}"

    return f"{parsed.scheme}://{parsed.netloc}{path}".rstrip("/")


def folder_from_sharepoint_url(raw_url: str) -> str | None:
    """Extract library-relative folder from a SharePoint view URL (``id`` query or path)."""
    raw = (raw_url or "").strip()
    if not raw:
        return None

    parsed = urlparse(raw)
    candidates: list[str] = []

    qs = parse_qs(parsed.query)
    if "id" in qs:
        candidates.append(unquote(qs["id"][0]).strip("/"))

    path = unquote(parsed.path or "").strip("/")
    if path:
        candidates.append(path)

    for candidate in candidates:
        parts = [p for p in candidate.split("/") if p]
        for i, part in enumerate(parts):
            if part.lower() in _LIBRARY_FOLDER_NAMES and i + 1 < len(parts):
                return "/".join(parts[i + 1 :])
    return None


def strip_shared_documents_prefix(folder_path: str) -> str:
    """Graph drive paths are relative to the default library — drop ``Shared Documents/``."""
    folder = (folder_path or "").strip().replace("\\", "/").strip("/")
    lower = folder.lower()
    for prefix in ("shared documents/", "documents/"):
        if lower.startswith(prefix):
            return folder[len(prefix) :].lstrip("/")
    return folder


def resolve_sharepoint_target(
    site_url: str | None = None,
    folder_path: str | None = None,
) -> tuple[str, str]:
    """
    Resolve configured (or overridden) site + folder for uploads.

    Accepts a full SharePoint library URL in ``site_url`` and infers the folder
    when ``folder_path`` is blank or still the generic default.
    """
    cfg = get_settings()
    raw_site = (site_url or cfg.sharepoint_site_url).strip()
    site = normalize_sharepoint_site_url(raw_site)

    configured = (
        folder_path if folder_path is not None else cfg.sharepoint_folder_path
    ).strip()
    inferred = folder_from_sharepoint_url(raw_site)

    if inferred and (not configured or configured == "FinOps Reports"):
        folder = inferred
    else:
        folder = strip_shared_documents_prefix(configured)

    return site, folder


def parse_sharepoint_site_url(site_url: str) -> tuple[str, str]:
    """
    Parse a SharePoint site URL into Graph ``sites`` API parts.

    Returns (hostname, server_relative_path) e.g.
    ``contoso.sharepoint.com``, ``/sites/FinOps``.
    """
    site = normalize_sharepoint_site_url(site_url)
    if not site:
        raise SharePointError("SharePoint site URL is not configured")
    raw = site.rstrip("/")
    parsed = urlparse(raw)
    if not parsed.netloc:
        raise SharePointError(f"Invalid SharePoint site URL: {site_url}")
    path = unquote(parsed.path or "/")
    if not path.startswith("/"):
        path = f"/{path}"
    return parsed.netloc.lower(), path


def _auth_headers(access_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }


async def fetch_graph_user(access_token: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(f"{GRAPH_BASE}/me", headers=_auth_headers(access_token))
    if resp.status_code == 401:
        raise SharePointError("Microsoft 365 session expired — sign in again", status_code=401)
    if resp.status_code >= 400:
        raise SharePointError(
            _graph_error_message(resp, "Could not read your Microsoft 365 profile"),
            status_code=resp.status_code,
        )
    return resp.json()


async def check_group_membership(
    access_token: str,
    group_object_id: str,
    *,
    strict: bool,
) -> tuple[bool, str | None]:
    """
    Verify the signed-in user belongs to the configured Azure AD group.

    Returns (allowed, warning_message).
    """
    if not group_object_id:
        return True, None

    url = f"{GRAPH_BASE}/me/checkMemberGroups"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            url,
            headers={**_auth_headers(access_token), "Content-Type": "application/json"},
            json={"groupIds": [group_object_id]},
        )

    if resp.status_code == 403:
        msg = (
            "Could not verify group membership (add GroupMember.Read.All delegated "
            "permission and admin consent, or set SHAREPOINT_GROUP_CHECK_STRICT=false)"
        )
        if strict:
            raise SharePointError(msg, status_code=403)
        return True, msg

    if resp.status_code >= 400:
        detail = _graph_error_message(resp, "Group membership check failed")
        if strict:
            raise SharePointError(detail, status_code=resp.status_code)
        return True, detail

    member = group_object_id in (resp.json().get("value") or [])
    if not member:
        raise SharePointError(
            "Your account is not in the authorised group for SharePoint uploads",
            status_code=403,
        )
    return True, None


async def resolve_site_id(access_token: str, site_url: str) -> str:
    hostname, site_path = parse_sharepoint_site_url(site_url)
    # Graph expects: /sites/{hostname}:/{path}
    resource = f"{hostname}:{site_path}"
    encoded = quote(resource, safe=":/")
    url = f"{GRAPH_BASE}/sites/{encoded}"
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.get(url, headers=_auth_headers(access_token))
    if resp.status_code == 404:
        raise SharePointError(
            f"SharePoint site not found or you lack access: {site_url}",
            status_code=404,
        )
    if resp.status_code >= 400:
        raise SharePointError(
            _graph_error_message(resp, "Could not resolve SharePoint site"),
            status_code=resp.status_code,
        )
    site_id = resp.json().get("id")
    if not site_id:
        raise SharePointError("SharePoint site ID missing from Graph response")
    return site_id


async def ensure_folder_path(
    access_token: str,
    site_id: str,
    folder_path: str,
) -> str:
    """
    Ensure ``folder_path`` exists under the site's default document library.

    Returns the Graph drive-relative path (no leading slash).
    """
    parts = [p.strip() for p in (folder_path or "").replace("\\", "/").split("/") if p.strip()]
    if not parts:
        return ""

    current_path = ""
    for part in parts:
        current_path = f"{current_path}/{part}" if current_path else part
        encoded = quote(current_path, safe="/")
        check_url = f"{GRAPH_BASE}/sites/{site_id}/drive/root:/{encoded}"

        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.get(check_url, headers=_auth_headers(access_token))

        if resp.status_code == 200:
            continue

        if resp.status_code != 404:
            raise SharePointError(
                _graph_error_message(resp, f"Could not access folder '{current_path}'"),
                status_code=resp.status_code,
            )

        parent_path = "/".join(current_path.split("/")[:-1])
        if parent_path:
            parent_encoded = quote(parent_path, safe="/")
            parent_url = f"{GRAPH_BASE}/sites/{site_id}/drive/root:/{parent_encoded}:/children"
        else:
            parent_url = f"{GRAPH_BASE}/sites/{site_id}/drive/root/children"

        async with httpx.AsyncClient(timeout=45.0) as client:
            create_resp = await client.post(
                parent_url,
                headers={**_auth_headers(access_token), "Content-Type": "application/json"},
                json={
                    "name": part,
                    "folder": {},
                    "@microsoft.graph.conflictBehavior": "fail",
                },
            )

        if create_resp.status_code in (200, 201, 409):
            continue

        raise SharePointError(
            _graph_error_message(create_resp, f"Could not create folder '{part}'"),
            status_code=create_resp.status_code,
        )

    return current_path


async def upload_file_to_sharepoint(
    access_token: str,
    file_path: Path,
    *,
    site_url: str | None = None,
    folder_path: str | None = None,
) -> dict[str, Any]:
    """
    Upload a local file to the configured SharePoint folder.

    Returns Graph driveItem metadata including ``webUrl``.
    """
    cfg = get_settings()
    site, folder = resolve_sharepoint_target(site_url, folder_path)

    if not site:
        raise SharePointError("SharePoint site URL is not configured")

    if not file_path.is_file():
        raise SharePointError(f"Report file not found: {file_path.name}")

    site_id = await resolve_site_id(access_token, site)
    drive_folder = await ensure_folder_path(access_token, site_id, folder)

    filename = file_path.name
    if drive_folder:
        item_path = f"{drive_folder}/{filename}"
    else:
        item_path = filename

    encoded_path = quote(item_path, safe="/")
    upload_url = (
        f"{GRAPH_BASE}/sites/{site_id}/drive/root:/{encoded_path}:/content"
    )

    content_type = (
        "application/pdf"
        if file_path.suffix.lower() == ".pdf"
        else "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )

    data = file_path.read_bytes()
    headers = {
        **_auth_headers(access_token),
        "Content-Type": content_type,
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.put(upload_url, headers=headers, content=data)

    if resp.status_code >= 400:
        raise SharePointError(
            _graph_error_message(resp, "SharePoint upload failed"),
            status_code=resp.status_code,
        )

    item = resp.json()
    log.info(
        "sharepoint.uploaded",
        filename=filename,
        site=site,
        folder=drive_folder or "(root)",
        web_url=item.get("webUrl"),
    )
    return {
        "filename": filename,
        "web_url": item.get("webUrl"),
        "sharepoint_path": item_path,
        "site_url": site,
        "folder_path": drive_folder,
        "size_bytes": len(data),
    }


def _graph_error_message(resp: httpx.Response, fallback: str) -> str:
    try:
        payload = resp.json()
        err = payload.get("error") or {}
        message = err.get("message") or payload.get("message")
        if message:
            return f"{fallback}: {message}"
    except Exception:
        pass
    text = (resp.text or "").strip()
    if text and len(text) < 300:
        return f"{fallback}: {text}"
    return fallback
