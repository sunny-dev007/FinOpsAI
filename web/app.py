"""
Azure Scanner — Web Application
================================
FastAPI app with Jinja2 templates, Server-Sent Events for real-time
scan progress, and a full results dashboard.

Usage:
    cd Azure-Scanner-Scripts
    .venv/bin/python -m uvicorn web.app:app --reload --port 8080
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

# ── ensure project root is on sys.path ────────────────────────────────────────
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import get_settings
from db.connection import close_db, get_session, init_db
from db.repository import delete_scan_data_for_subscriptions
from utils.logger import configure_logging, get_logger
from utils.subscriptions import (
    format_no_subscriptions_error,
    is_scannable_subscription_state,
    list_subscriptions_for_credential,
    normalize_subscription_state,
)
from web.browser_session import (
    COOKIE_NAME,
    SessionContext,
    empty_auth,
    empty_cli_login,
    empty_scan,
    empty_sharepoint_auth,
    get_browser_session,
    resolve_session_id,
    session_store,
)

configure_logging("INFO")
log = get_logger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR    = Path(__file__).parent / "static"

# ── strong reference set to keep background tasks alive ───────────────────────
_active_tasks: set[asyncio.Task] = set()
# Dedicated pool so login is not starved by scan/Azure work on the default executor
_login_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="finops-login")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Init DB tables on startup; clean up on shutdown."""
    try:
        await init_db()
        log.info("web.db.ready")
    except Exception as e:
        log.warning("web.db.init_failed", error=str(e))
    yield
    _login_executor.shutdown(wait=False, cancel_futures=True)
    await close_db()


app = FastAPI(
    title="Azure FinOps Scanner",
    description="Multi-client Azure infrastructure scanner",
    version="1.0.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

from web.routes.chat import router as finops_chat_router  # noqa: E402

app.include_router(finops_chat_router)

from web.routes.sharepoint import router as sharepoint_router  # noqa: E402

app.include_router(sharepoint_router)

# ── Enterprise Agentic AI Layer (Phase 1+, default-OFF via feature flags) ─────
# Importing the router has NO side effects beyond declaring routes; the heavy
# dependencies (qdrant-client, etc.) load lazily only when an endpoint is hit
# AND the relevant feature flag is on.
from agentic.routes import router as agentic_router  # noqa: E402

app.include_router(agentic_router)

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@app.middleware("http")
async def browser_session_middleware(request: Request, call_next):
    """
    Assign every browser its own isolated session via HttpOnly cookie.
    Prevents auth/scan state leaking across users, incognito tabs, or machines.
    """
    from utils.auth import set_active_web_session

    session_key = resolve_session_id(request)
    browser_session, is_new, cookie_stale = session_store.get_or_create(session_key)
    request.state.browser_session = browser_session
    request.state.session_cookie_stale = cookie_stale
    set_active_web_session(browser_session.session_id)
    browser_session.touch()
    session_store.purge_stale_if_due()

    response = await call_next(request)

    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    secure = request.url.scheme == "https" or forwarded == "https"
    session_store.attach_cookie(response, browser_session.session_id, secure=secure)
    return response


# ── helpers ────────────────────────────────────────────────────────────────────

def _bs(request: Request):
    return get_browser_session(request)


def _now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _push_log(scan: dict, msg: str, level: str = "info") -> None:
    scan["log_lines"].append({
        "ts":    _now_str(),
        "level": level,
        "msg":   msg,
    })


def _reset_scan(scan: dict) -> None:
    scan.update({
        "status":       "idle",
        "current_step": "",
        "steps_done":   [],
        "log_lines":    [],
        "results":      {},
        "started_at":   None,
        "finished_at":  None,
        "error":        None,
    })


# ── page routes ────────────────────────────────────────────────────────────────

def _tr(request, name, ctx=None):
    """
    Wrapper for Starlette 1.x TemplateResponse new API:
    (request, name, context) — request is first, not inside context dict.
    """
    return templates.TemplateResponse(request, name, ctx or {})


@app.get("/", response_class=HTMLResponse)
async def page_login(request: Request):
    return _tr(request, "login.html", {"auth": _bs(request).auth})


@app.get("/subscriptions", response_class=HTMLResponse)
async def page_subscriptions(request: Request):
    auth = _bs(request).auth
    if not auth["logged_in"]:
        return _tr(request, "login.html",
                   {"auth": auth, "error": "Please log in first."})
    return _tr(request, "subscriptions.html", {"auth": auth})


@app.get("/scan", response_class=HTMLResponse)
async def page_scan(request: Request):
    bs = _bs(request)
    auth = bs.auth
    if not auth["logged_in"]:
        return _tr(request, "login.html",
                   {"auth": auth, "error": "Please log in first."})
    if not auth["selected_subs"]:
        return _tr(request, "subscriptions.html",
                   {"auth": auth,
                    "error": "Select at least one subscription to scan."})
    return _tr(request, "scan.html", {"auth": auth, "scan": bs.scan})


@app.get("/metrics", response_class=HTMLResponse)
async def page_metrics(request: Request):
    auth = _bs(request).auth
    if not auth["logged_in"]:
        return _tr(request, "login.html", {"auth": auth, "error": "Please log in first."})
    return _tr(request, "metrics.html", {"auth": auth})


@app.get("/dashboard", response_class=HTMLResponse)
async def page_dashboard(request: Request):
    auth = _bs(request).auth
    if not auth["logged_in"]:
        return _tr(request, "login.html", {"auth": auth})
    summary = {}
    try:
        selected = auth.get("selected_subs") or None
        async with get_session() as session:
            from db.repository import get_scan_summary
            summary = await get_scan_summary(session, subscription_ids=selected)
    except Exception as e:
        summary = {"error": str(e)}
    return _tr(request, "dashboard.html",
               {
                   "auth": auth,
                   "scan": _bs(request).scan,
                   "summary": summary,
                   "sharepoint": get_settings().sharepoint_config_status,
               })


def _persist_session(bs) -> None:
    """Snapshot auth/cli_login so sessions survive App Service restarts."""
    session_store.persist(bs)


def schedule_persist_session(bs) -> None:
    """Persist session without blocking the HTTP response."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(asyncio.to_thread(session_store.persist, bs))
    except RuntimeError:
        session_store.persist(bs)


def _track_login_task(task: asyncio.Task) -> None:
    """Keep a strong reference so asyncio does not GC the login coroutine."""
    _active_tasks.add(task)
    task.add_done_callback(_active_tasks.discard)


# ── auth API routes ────────────────────────────────────────────────────────────

@app.post("/api/auth/login-cli/start")
async def api_login_cli_start(request: Request):
    """
    Phase 1 — Launch device-code login for this browser session only.
    """
    bs = _bs(request)
    bs.cli_login.update({
        "status":      "waiting_code",
        "device_url":  None,
        "device_code": None,
        "message":     None,
        "error":       None,
    })
    schedule_persist_session(bs)

    from web.session_persistence import _restore_failed_sessions
    _restore_failed_sessions.discard(bs.session_id)

    task = asyncio.create_task(_run_cli_login_background(bs.session_id))
    _track_login_task(task)
    return {"status": "started", "session_id": bs.session_id}


async def _run_cli_login_background(session_id: str):
    """
    Device-code login via azure-identity SDK (works on App Service without az CLI).
    Falls back to `az login --use-device-code` when Azure CLI is available locally.
    """
    with SessionContext(session_id) as bs:
        await _run_cli_login_for_session(bs)


async def _run_cli_login_for_session(bs):
    loop = asyncio.get_running_loop()
    cli_login = bs.cli_login
    auth = bs.auth

    def _device_code_prompt(verification_uri: str, user_code: str, _expires_on) -> None:
        cli_login["device_url"]  = verification_uri
        cli_login["device_code"] = user_code.upper()
        cli_login["status"]      = "waiting_auth"
        cli_login["message"]     = (
            f"Open {verification_uri} and enter code {user_code.upper()}"
        )
        _persist_session(bs)
        log.info(
            "auth.device_code.ready",
            url=verification_uri,
            code=user_code.upper(),
            session_id=bs.session_id[:8],
        )

    def _login_with_sdk():
        from utils.auth import set_session_credential
        from web.azure_credentials import build_device_code_credential

        cred = build_device_code_credential(
            bs.session_id,
            prompt_callback=_device_code_prompt,
            persist_tokens=False,
        )
        cli_login["status"] = "authenticating"
        _persist_session(bs)
        cred.get_token("https://management.azure.com/.default")
        cli_login["status"] = "loading_subscriptions"
        _persist_session(bs)
        subs_raw = list_subscriptions_for_credential(cred)
        set_session_credential(sync_cred=cred, session_id=bs.session_id)
        return subs_raw

    def _login_with_az_cli() -> list:
        result = subprocess.run(
            ["az", "login", "--use-device-code", "--output", "json", "--allow-no-subscriptions"],
            capture_output=True, text=True, timeout=300,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "az login failed")
        from azure.identity import AzureCliCredential
        from utils.auth import clear_session_credential, set_session_credential

        clear_session_credential(session_id=bs.session_id)
        cred = AzureCliCredential(additionally_allowed_tenants=["*"])
        subs_raw = list_subscriptions_for_credential(cred)
        set_session_credential(sync_cred=cred, session_id=bs.session_id)
        return subs_raw

    try:
        subs_raw = await asyncio.wait_for(
            loop.run_in_executor(_login_executor, _login_with_sdk),
            timeout=360,
        )
        log.info("auth.login.method", method="device_code_sdk", session_id=bs.session_id[:8])

    except asyncio.TimeoutError:
        cli_login.update({
            "status": "error",
            "error": "Device login timed out after 6 minutes. Please click Try again.",
        })
        auth["logged_in"] = False
        _persist_session(bs)
        return
    except Exception as sdk_err:
        log.warning("auth.login.sdk_failed", error=str(sdk_err)[:200])
        import shutil
        if not shutil.which("az"):
            cli_login.update({
                "status": "error",
                "error": f"Sign-in failed: {sdk_err}",
            })
            auth["logged_in"] = False
            _persist_session(bs)
            return
        try:
            subs_raw = await loop.run_in_executor(_login_executor, _login_with_az_cli)
            log.info("auth.login.method", method="az_cli_fallback", session_id=bs.session_id[:8])
        except FileNotFoundError:
            cli_login.update({
                "status": "error",
                "error": "'az' command not found. Install Azure CLI: https://aka.ms/install-azure-cli",
            })
            return
        except Exception as az_err:
            cli_login.update({"status": "error", "error": str(az_err)})
            auth["logged_in"] = False
            _persist_session(bs)
            return

    try:
        _process_login_result(subs_raw, bs)
        cli_login.update({"status": "done", "error": None})
        _persist_session(bs)
        log.info("auth.login.complete", user=auth.get("user"), session_id=bs.session_id[:8])
    except HTTPException as e:
        detail = e.detail if isinstance(e.detail, str) else str(e.detail)
        cli_login.update({"status": "error", "error": detail})
        _persist_session(bs)
    except Exception as e:
        import traceback
        cli_login.update({"status": "error", "error": str(e)})
        _persist_session(bs)
        log.error("auth.login.exception", error=str(e), tb=traceback.format_exc())


@app.get("/api/auth/login-cli/poll")
async def api_login_cli_poll(request: Request):
    """
    Phase 2 — Frontend polls this every 2 s for device-code login progress.
    """
    bs = _bs(request)
    auth = bs.auth
    cli_login = bs.cli_login
    stale = getattr(request.state, "session_cookie_stale", False)
    return {
        "status":      cli_login["status"],
        "device_url":  cli_login["device_url"],
        "device_code": cli_login["device_code"],
        "message":     cli_login["message"],
        "error":       cli_login["error"],
        "session_id":  bs.session_id,
        "session_stale": stale,
        "auth":        {
            "logged_in":     auth["logged_in"],
            "user":          auth["user"],
            "subscriptions": auth["subscriptions"],
        } if (cli_login["status"] == "done" or auth["logged_in"]) else None,
    }


@app.post("/api/auth/login-sp")
async def api_login_sp(request: Request):
    """
    Authenticate using Service Principal credentials submitted via form.
    Sets AZURE_* env vars so the credential chain picks them up.
    """
    body = await request.json()
    tenant_id     = body.get("tenant_id", "").strip()
    client_id     = body.get("client_id", "").strip()
    client_secret = body.get("client_secret", "").strip()

    if not all([tenant_id, client_id, client_secret]):
        raise HTTPException(status_code=400, detail="All three SP fields are required")

    # Set env vars so settings reflect the SP (used by exporters etc.)
    os.environ["AZURE_TENANT_ID"]     = tenant_id
    os.environ["AZURE_CLIENT_ID"]     = client_id
    os.environ["AZURE_CLIENT_SECRET"] = client_secret

    from config.settings import get_settings
    get_settings.cache_clear()

    loop = asyncio.get_running_loop()

    bs = _bs(request)
    session_id = bs.session_id

    def _sp_login():
        from azure.identity import ClientSecretCredential
        from utils.auth import set_session_credential

        cred = ClientSecretCredential(
            tenant_id=tenant_id,
            client_id=client_id,
            client_secret=client_secret,
        )
        subs_raw = list_subscriptions_for_credential(cred)
        set_session_credential(sync_cred=cred, session_id=session_id)
        return subs_raw

    try:
        subs_raw = await loop.run_in_executor(None, _sp_login)
    except Exception as e:
        raise HTTPException(status_code=401, detail=str(e) or "Service principal authentication failed")

    result_data = _process_login_result(subs_raw, bs)
    bs.auth["auth_method"] = "service_principal"
    return result_data


def _process_login_result(subs_raw: list, bs) -> dict:
    """
    Parse subscription list and update this browser session's auth state.
    """
    auth = bs.auth

    subs: list[dict] = []
    tenant_id: str | None = None

    for sub in (subs_raw if isinstance(subs_raw, list) else [subs_raw]):
        state = normalize_subscription_state(sub.get("state", "Enabled"))
        if not is_scannable_subscription_state(state):
            continue
        sub_id   = sub.get("id") or sub.get("subscriptionId", "")
        sub_name = sub.get("name") or sub.get("displayName", "Unknown")
        t_id     = sub.get("tenantId") or sub.get("homeTenantId", "")
        user_obj = sub.get("user", {}) or {}
        user     = user_obj.get("name", "Unknown") if isinstance(user_obj, dict) else "Unknown"

        if not tenant_id and t_id:
            tenant_id = t_id

        subs.append({
            "id":          sub_id,
            "name":        sub_name,
            "tenant_id":   t_id,
            "state":       state,
            "user":        user,
            "is_default":  sub.get("isDefault", False),
        })

    if not subs:
        raise HTTPException(
            status_code=400,
            detail=format_no_subscriptions_error(),
        )

    # Resolve real home tenants (MSA login often stores consumer tenant ID).
    try:
        from utils.auth import get_credential
        from utils.subscriptions import resolve_subscription_tenant_map

        sub_ids = [s["id"] for s in subs]
        credential = get_credential()
        tenant_map = resolve_subscription_tenant_map(
            credential,
            sub_ids,
            {s["id"]: s.get("tenant_id", "") for s in subs},
        )
        for sub in subs:
            if tenant_map.get(sub["id"]):
                sub["tenant_id"] = tenant_map[sub["id"]]
        if tenant_map:
            tenant_id = next(iter(tenant_map.values()))
    except Exception as exc:
        log.warning("auth.login.tenant_resolve_failed", error=str(exc)[:200])

    user_name = subs[0].get("user", "Unknown") if subs else "Unknown"
    auth.update({
        "logged_in":     True,
        "user":          user_name,
        "tenant_id":     tenant_id,
        "subscriptions": subs,
        "selected_subs": [s["id"] for s in subs],
        "auth_method":   "cli",
    })

    log.info(
        "auth.login.success",
        user=user_name,
        subscriptions=len(subs),
        session_id=bs.session_id[:8],
    )
    _persist_session(bs)
    return {
        "success":       True,
        "user":          user_name,
        "tenant_id":     tenant_id,
        "subscriptions": subs,
    }


@app.post("/api/auth/logout")
async def api_logout(request: Request):
    """
    Sign out this browser session only.

    Clears Azure credentials and scan data for this session's subscriptions.
    Other browsers / users are unaffected.
    """
    bs = _bs(request)
    auth = bs.auth
    selected = list(auth.get("selected_subs") or [])

    from utils.auth import clear_session_credential
    clear_session_credential(session_id=bs.session_id)

    try:
        import shutil
        if shutil.which("az"):
            subprocess.run(["az", "logout"], capture_output=True, timeout=15)
    except Exception:
        pass

    if selected:
        try:
            async with get_session() as session:
                await delete_scan_data_for_subscriptions(session, selected)
            log.info("logout.scan_data_cleared", subscriptions=len(selected))
        except Exception as e:
            log.warning("logout.scan_data_clear_failed", error=str(e))

    auth.update(empty_auth())
    bs.cli_login.update(empty_cli_login())
    bs.sharepoint_auth.update(empty_sharepoint_auth())
    _reset_scan(bs.scan)

    try:
        from config.settings import get_settings
        get_settings.cache_clear()
    except Exception:
        pass

    response = JSONResponse({"success": True})
    session_store.clear_cookie(response)
    session_store.delete(bs.session_id)
    return response


@app.get("/api/health/live")
async def api_health_live():
    """Fast liveness probe — no database round-trip."""
    return {"status": "ok"}


@app.get("/api/health/db")
async def api_health_db():
    """Verify PostgreSQL connectivity (used after deploy / password sync)."""
    try:
        from sqlalchemy import text
        async with get_session() as session:
            result = await session.execute(text("SELECT 1"))
            ok = result.scalar() == 1
        return {
            "status": "ok" if ok else "error",
            "database": get_settings().sql_database,
            "schema": get_settings().sql_schema or "dbo",
        }
    except Exception as e:
        log.warning("health.db.failed", error=str(e))
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/api/auth/status")
async def api_auth_status(request: Request):
    auth = _bs(request).auth
    return {
        "logged_in":     auth["logged_in"],
        "user":          auth["user"],
        "tenant_id":     auth["tenant_id"],
        "subscriptions": auth["subscriptions"],
        "selected_subs": auth["selected_subs"],
    }


# ── subscription selection ─────────────────────────────────────────────────────

@app.post("/api/subscriptions/select")
async def api_select_subscriptions(request: Request):
    body = await request.json()
    selected = body.get("subscription_ids", [])
    if not selected:
        raise HTTPException(status_code=400, detail="Select at least one subscription")

    auth = _bs(request).auth
    valid_ids = {s["id"] for s in auth["subscriptions"]}
    invalid   = [s for s in selected if s not in valid_ids]
    if invalid:
        raise HTTPException(status_code=400, detail=f"Invalid subscription IDs: {invalid}")

    auth["selected_subs"] = selected
    schedule_persist_session(_bs(request))
    log.info("subscriptions.selected", count=len(selected), ids=selected)
    return {"success": True, "selected": selected}


# ── scan API + SSE stream ──────────────────────────────────────────────────────

@app.get("/api/scan/permission-check")
async def api_permission_check(request: Request):
    """
    Check if the current credential has Resource Graph read access on all
    selected subscriptions.  Returns accessible / denied / errors lists.
    """
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")
    selected = auth.get("selected_subs", [])
    if not selected:
        raise HTTPException(status_code=400, detail="No subscriptions selected")

    sub_tenant_map = {s["id"]: s["tenant_id"] for s in auth.get("subscriptions", [])
                      if s.get("tenant_id")}

    try:
        from scanners.inventory import check_resource_graph_access
        from utils.auth import get_credential

        loop = asyncio.get_running_loop()
        credential = get_credential()
        result = await loop.run_in_executor(
            None,
            lambda cred=credential: check_resource_graph_access(
                selected, sub_tenant_map=sub_tenant_map, credential=cred
            ),
        )
        result["checked"] = selected
        return result
    except Exception as e:
        log.error("permission_check.failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/scan/start")
async def api_scan_start(request: Request):
    """Start a background scan for the selected subscriptions."""
    bs = _bs(request)
    auth = bs.auth
    scan = bs.scan

    if scan["status"] == "running":
        raise HTTPException(status_code=409, detail="Scan already running")
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if not auth["selected_subs"]:
        raise HTTPException(status_code=400, detail="No subscriptions selected")

    body = await request.json()
    steps = body.get("steps", ["inventory", "metrics", "costs"])

    _reset_scan(scan)
    scan["status"]           = "running"
    scan["started_at"]       = _now_str()
    scan["subscription_ids"] = auth["selected_subs"]
    scan["tenant_id"]        = auth["tenant_id"]

    sub_name_map   = {s["id"]: s["name"]      for s in auth.get("subscriptions", [])}
    sub_tenant_map = {s["id"]: s["tenant_id"] for s in auth.get("subscriptions", [])
                      if s.get("tenant_id")}

    # Return immediately — tenant resolution and Azure calls run in the background task.
    task = asyncio.create_task(
        _run_scan_background(
            bs.session_id,
            steps,
            auth["selected_subs"],
            sub_name_map,
            sub_tenant_map,
        )
    )
    _active_tasks.add(task)
    task.add_done_callback(_active_tasks.discard)

    return {
        "success":          True,
        "steps":            steps,
        "subscription_ids": auth["selected_subs"],
        "started_at":       scan["started_at"],
    }


async def _run_scan_background(
    session_id: str,
    steps: list[str],
    subscription_ids: list[str],
    sub_name_map: dict[str, str] | None = None,
    sub_tenant_map: dict[str, str] | None = None,
) -> None:
    """
    Execute all scan steps sequentially and stream progress via this session's scan state.
    """
    import time

    with SessionContext(session_id) as bs:
        scan = bs.scan
        t0 = time.monotonic()

        sub_names = [sub_name_map.get(s, s) for s in subscription_ids] if sub_name_map else subscription_ids
        _push_log(
            scan,
            f"▶ Scan started — {len(subscription_ids)} subscription(s): "
            + ", ".join(sub_names[:3])
            + ("…" if len(sub_names) > 3 else ""),
        )
        _push_log(scan, f"  Subscription IDs: {', '.join(subscription_ids)}")
        _push_log(scan, f"  Steps: {', '.join(steps)}")

        if sub_tenant_map is not None:
            loop = asyncio.get_running_loop()
            try:
                from utils.auth import get_credential
                from utils.subscriptions import resolve_subscription_tenant_map

                _push_log(scan, "  Resolving subscription home tenants…")
                credential = get_credential()
                sub_tenant_map = await loop.run_in_executor(
                    None,
                    lambda cred=credential: resolve_subscription_tenant_map(
                        cred,
                        subscription_ids,
                        sub_tenant_map,
                    ),
                )
            except Exception as exc:
                log.warning("scan.tenant_resolve_failed", error=str(exc)[:200])
                _push_log(scan, f"⚠ Tenant resolution skipped (non-fatal): {exc}", "warning")

        try:
            _push_log(scan, "  Clearing previous scan data for selected subscription(s)…")
            try:
                async with get_session() as session:
                    deleted = await delete_scan_data_for_subscriptions(session, subscription_ids)
                total_del = sum(deleted.values())
                if total_del:
                    _push_log(scan, f"  ↳ Removed {total_del} stale rows from previous scan")
            except Exception as del_exc:
                _push_log(scan, f"⚠ Could not clear previous data (non-fatal): {del_exc}", "warning")
                log.warning("scan.pre_delete_failed", error=str(del_exc))

            if "inventory" in steps:
                scan["current_step"] = "inventory"
                _push_log(scan, "▶ Step 1/4 — Inventory: enumerating resources via Resource Graph…")
                try:
                    from scanners.inventory import run_inventory_scan
                    result = await run_inventory_scan(
                        subscription_ids=subscription_ids,
                        sub_name_map=sub_name_map,
                        sub_tenant_map=sub_tenant_map,
                    )
                    scan["results"]["inventory"] = result
                    scan["steps_done"].append("inventory")

                    rg_count  = result.get("resource_groups", 0)
                    res_count = result.get("resources", 0)
                    denied    = result.get("permission_denied", [])
                    perm_errs = result.get("permission_errors", [])

                    _push_log(
                        scan,
                        f"✓ Inventory complete — {rg_count} resource group(s), "
                        f"{res_count} resource(s)",
                    )
                    if denied:
                        _push_log(
                            scan,
                            f"⚠ {len(denied)} subscription(s) skipped (permission denied): "
                            + ", ".join(denied),
                            "warning",
                        )
                    if perm_errs:
                        for err in perm_errs:
                            _push_log(scan, f"⚠ Access error: {err}", "warning")
                    if res_count == 0 and rg_count == 0:
                        _push_log(
                            scan,
                            "⚠ No resources found. Possible causes:\n"
                            "  • Account lacks Reader/Owner role on the subscription\n"
                            "  • No resources deployed in this subscription\n"
                            "  • Wrong Azure account is active in the CLI session",
                            "warning",
                        )
                except Exception as e:
                    _push_log(scan, f"✗ Inventory failed: {e}", "error")
                    log.exception("scan.inventory.failed")

            sub_ids: list[str] = (
                scan["results"].get("inventory", {}).get("subscription_ids")
                or subscription_ids
            )

            if "metrics" in steps:
                scan["current_step"] = "metrics"
                _push_log(scan, "▶ Step 2/4 — Metrics: querying Azure Monitor (7d / 30d / 60d windows)…")
                try:
                    from scanners.metrics import run_metrics_scan
                    result = await run_metrics_scan(sub_ids, sub_tenant_map=sub_tenant_map)
                    scan["results"]["metrics"] = result
                    scan["steps_done"].append("metrics")
                    _push_log(
                        scan,
                        f"✓ Metrics complete — {result.get('metrics_rows', 0)} metric rows "
                        f"across {result.get('resources_scanned', 0)} resource(s)",
                    )
                except Exception as e:
                    _push_log(scan, f"✗ Metrics failed: {e}", "error")
                    log.exception("scan.metrics.failed")

            if "costs" in steps:
                scan["current_step"] = "costs"
                _push_log(scan, "▶ Step 3/4 — Costs: fetching billing data from Cost Management…")
                try:
                    from scanners.costs import run_costs_scan
                    result = await run_costs_scan(sub_ids, sub_tenant_map=sub_tenant_map)
                    scan["results"]["costs"] = result
                    scan["steps_done"].append("costs")
                    _push_log(
                        scan,
                        f"✓ Costs complete — {result.get('cost_rows', 0)} billing rows "
                        f"| {result.get('date_range', '')}",
                    )
                except Exception as e:
                    _push_log(scan, f"✗ Costs failed: {e}", "error")
                    log.exception("scan.costs.failed")

            elapsed = round(time.monotonic() - t0, 1)

            scan["current_step"] = "ai_export"
            _push_log(scan, "▶ Generating AI context files (scan_exports/)…")
            try:
                from exporters.scan_report import generate_scan_report
                export = await generate_scan_report(
                    sub_ids,
                    scan_meta={
                        "elapsed_seconds": elapsed,
                        "steps": steps,
                        "subscriptions": sub_ids,
                        "sub_names": list(sub_name_map.values()) if sub_name_map else sub_ids,
                        "tenant_id": scan.get("tenant_id"),
                    },
                    defer_agentic_ingest=True,
                )
                scan["results"]["ai_export"] = export
                scan["steps_done"].append("ai_export")
                sig = export.get("signals_summary", {})
                blob = export.get("blob_storage", {})
                blob_msg = ""
                if blob.get("uploaded"):
                    blob_msg = f" | archived to blob:{blob.get('container')}/{blob.get('blob_prefix')}"
                ingest = export.get("agentic_ingestion") or {}
                ingest_msg = ""
                if ingest.get("status") == "scheduled":
                    ingest_msg = " | Qdrant ingest running in background"
                _push_log(
                    scan,
                    f"✓ AI export complete — {len(export.get('files_written', []))} files written  "
                    f"({sig.get('underutilised_compute', 0)} underutilised compute, "
                    f"{sig.get('idle_web_apps', 0)} idle apps, "
                    f"{sig.get('top_cost_drivers', 0)} top cost drivers){blob_msg}{ingest_msg}",
                )
            except Exception as e:
                _push_log(scan, f"⚠ AI export skipped (non-fatal): {e}", "warning")
                log.warning("scan.ai_export.failed", error=str(e))

            scan["status"]       = "complete"
            scan["finished_at"]  = _now_str()
            scan["current_step"] = ""
            _push_log(
                scan,
                f"🎉 Scan complete in {elapsed}s — Dashboard ready. "
                f"AI context files saved to scan_exports/",
            )
            log.info("scan.complete", elapsed=elapsed, steps_done=scan["steps_done"])

        except Exception as e:
            scan["status"]       = "error"
            scan["error"]        = str(e)
            scan["current_step"] = ""
            _push_log(scan, f"✗ Scan failed unexpectedly: {e}", "error")
            log.exception("scan.background.failed")


@app.get("/api/scan/stream")
async def api_scan_stream(request: Request):
    """
    Server-Sent Events stream for this browser session's scan progress.
    """
    scan = _bs(request).scan

    async def event_generator():
        last_log_idx = 0
        ticks_without_progress = 0

        while True:
            new_lines = scan["log_lines"][last_log_idx:]
            last_log_idx = len(scan["log_lines"])

            payload = json.dumps(
                {
                    "status":       scan["status"],
                    "current_step": scan["current_step"],
                    "steps_done":   scan["steps_done"],
                    "new_logs":     new_lines,
                    "results":      scan["results"],
                    "error":        scan["error"],
                },
                default=str,
            )
            yield f"data: {payload}\n\n"

            status = scan["status"]

            if status in ("complete", "error"):
                break

            if status == "idle":
                ticks_without_progress += 1
                if ticks_without_progress > 200:
                    break

            await asyncio.sleep(0.3)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control":     "no-cache",
            "X-Accel-Buffering": "no",
            "Connection":        "keep-alive",
        },
    )


@app.get("/api/scan/status")
async def api_scan_status(request: Request):
    """Full scan state snapshot — used by the scan page on initial load."""
    scan = _bs(request).scan
    return {
        "status":       scan["status"],
        "current_step": scan["current_step"],
        "steps_done":   scan["steps_done"],
        "started_at":   scan["started_at"],
        "finished_at":  scan["finished_at"],
        "error":        scan["error"],
        "results":      scan["results"],
        "log_lines":    scan["log_lines"],
    }


# ── dashboard data API ─────────────────────────────────────────────────────────

@app.get("/api/data/summary")
async def api_data_summary(request: Request):
    try:
        selected = _bs(request).auth.get("selected_subs") or None
        async with get_session() as session:
            from db.repository import get_scan_summary
            return await get_scan_summary(session, subscription_ids=selected)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/data/inventory")
async def api_data_inventory(
    request: Request,
    page: int = 1,
    per_page: int = 50,
    subscription_id: str = "",
    resource_type: str = "",
    location: str = "",
    search: str = "",
):
    """Paginated resource inventory — always scoped to the current account."""
    try:
        from db.schema import qualify
        from db.sql_helpers import PAGINATE, execute_sql, subscription_in
        inv = qualify("resource_inventory")
        async with get_session() as session:
            conditions = ["1=1"]
            params: dict = {"limit": per_page, "offset": (page - 1) * per_page}
            expanding: list[str] = []

            # Always restrict to the current account's subscriptions
            selected = _bs(request).auth.get("selected_subs") or []
            if selected:
                conditions.append(subscription_in("subscription_id", "selected_subs"))
                params["selected_subs"] = selected
                expanding.append("selected_subs")

            if subscription_id:
                conditions.append("subscription_id = :sub_id")
                params["sub_id"] = subscription_id
            if resource_type:
                conditions.append("LOWER(resource_type) LIKE :rtype")
                params["rtype"] = f"%{resource_type.lower()}%"
            if location:
                conditions.append("location = :loc")
                params["loc"] = location
            if search:
                conditions.append("(LOWER(name) LIKE :q OR LOWER(resource_group) LIKE :q)")
                params["q"] = f"%{search.lower()}%"

            where = " AND ".join(conditions)
            rows = await execute_sql(
                session,
                f"""
                    SELECT resource_id, name, resource_type, resource_group,
                           subscription_id, subscription_name, location,
                           sku_name, sku_tier, provisioning_state, tags,
                           last_scanned_at
                    FROM {inv}
                    WHERE {where}
                    ORDER BY subscription_id, resource_group, name
                    {PAGINATE}
                """,
                params,
                expanding=tuple(expanding),
            )
            count_params = {k: v for k, v in params.items() if k not in ("limit", "offset")}
            total_row = await execute_sql(
                session,
                f"SELECT COUNT(*) FROM {inv} WHERE {where}",
                count_params,
                expanding=tuple(expanding),
            )
            total = total_row.scalar()
            data  = [dict(r) for r in rows.mappings().all()]
            return {
                "data":     data,
                "total":    total,
                "page":     page,
                "per_page": per_page,
                "pages":    (total + per_page - 1) // per_page,
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/data/costs")
async def api_data_costs(request: Request):
    """Top costs for the current account's subscriptions."""
    try:
        from db.schema import qualify
        from db.sql_helpers import execute_sql, where_subscriptions
        costs = qualify("resource_costs")
        selected = _bs(request).auth.get("selected_subs") or []
        async with get_session() as session:
            where, params = where_subscriptions(selected)
            rows = await execute_sql(
                session,
                f"""
                    SELECT resource_name, resource_group, service_name,
                           billing_month,
                           ROUND(CAST(SUM(cost_inr) AS DECIMAL(18,4)), 4) AS total_inr,
                           ROUND(CAST(SUM(cost_usd) AS DECIMAL(18,6)), 6) AS total_usd,
                           currency
                    FROM {costs}
                    {where}
                    GROUP BY resource_name, resource_group, service_name,
                             billing_month, currency
                    ORDER BY CASE WHEN SUM(cost_inr) IS NULL THEN 1 ELSE 0 END,
                             SUM(cost_inr) DESC
                    OFFSET 0 ROWS FETCH NEXT 100 ROWS ONLY
                """,
                params,
                expanding=("ids",) if selected else (),
            )
            return {"data": [dict(r) for r in rows.mappings().all()]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/data/recommendations")
async def api_data_recommendations(request: Request):
    """Advisor recommendations for the current account's subscriptions."""
    try:
        from db.schema import qualify
        from db.sql_helpers import execute_sql, where_subscriptions
        recs = qualify("resource_recommendations")
        selected = _bs(request).auth.get("selected_subs") or []
        async with get_session() as session:
            where, params = where_subscriptions(selected)
            rows = await execute_sql(
                session,
                f"""
                    SELECT recommendation_id, resource_name, resource_type,
                           resource_group, category, impact,
                           short_description, solution,
                           savings_amount, savings_currency, savings_frequency,
                           last_updated
                    FROM {recs}
                    {where}
                    ORDER BY
                        CASE impact WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END,
                        category, resource_name
                """,
                params,
                expanding=("ids",) if selected else (),
            )
            return {"data": [dict(r) for r in rows.mappings().all()]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/data/metrics-tree")
async def api_data_metrics_tree(request: Request):
    """
    Return metrics organised as:
      resource_group → resources → metrics (7d / 30d / 60d windows).

    Used by the Metrics Explorer page to build the accordion hierarchy.
    """
    try:
        from db.schema import qualify
        from db.sql_helpers import execute_sql, where_subscriptions
        metrics = qualify("resource_metrics")
        inventory = qualify("resource_inventory")
        selected = _bs(request).auth.get("selected_subs") or []
        async with get_session() as session:
            where, params = where_subscriptions(selected, column="m.subscription_id")
            rows = await execute_sql(
                session,
                f"""
                    SELECT
                        m.resource_id,
                        m.resource_name,
                        m.resource_type,
                        m.resource_group,
                        m.subscription_id,
                        COALESCE(i.subscription_name, m.subscription_id) AS subscription_name,
                        COALESCE(i.location, '') AS location,
                        m.metric_name,
                        m.unit,
                        m.window_days,
                        m.avg_value,
                        m.min_value,
                        m.max_value,
                        m.p95_value,
                        m.total_value,
                        m.data_points
                    FROM {metrics} m
                    LEFT JOIN {inventory} i
                        ON i.resource_id = m.resource_id
                    {where}
                    ORDER BY m.resource_group, m.resource_name, m.metric_name, m.window_days
                """,
                params,
                expanding=("ids",) if selected else (),
            )
            flat = [dict(r) for r in rows.mappings().all()]

        # ── Build tree: RG → resource → metric → windows ──────────────────────
        rg_map: dict = {}
        for row in flat:
            rg   = row["resource_group"] or "ungrouped"
            rid  = row["resource_id"]
            mname = row["metric_name"]

            if rg not in rg_map:
                rg_map[rg] = {
                    "name":              rg,
                    "location":          row.get("location", ""),
                    "subscription_name": row.get("subscription_name", ""),
                    "subscription_id":   row.get("subscription_id", ""),
                    "resources":         {},
                }

            res_map = rg_map[rg]["resources"]
            if rid not in res_map:
                res_map[rid] = {
                    "resource_id":   rid,
                    "name":          row["resource_name"],
                    "resource_type": row["resource_type"],
                    "location":      row.get("location", ""),
                    "metrics":       {},
                }

            met_map = res_map[rid]["metrics"]
            if mname not in met_map:
                met_map[mname] = {
                    "metric_name": mname,
                    "unit":        row["unit"] or "",
                    "windows":     [],
                }

            if row["avg_value"] is not None or row["total_value"] is not None:
                met_map[mname]["windows"].append({
                    "days":        row["window_days"],
                    "avg":         float(row["avg_value"])   if row["avg_value"]   is not None else None,
                    "min":         float(row["min_value"])   if row["min_value"]   is not None else None,
                    "max":         float(row["max_value"])   if row["max_value"]   is not None else None,
                    "p95":         float(row["p95_value"])   if row["p95_value"]   is not None else None,
                    "total":       float(row["total_value"]) if row["total_value"] is not None else None,
                    "data_points": row["data_points"] or 0,
                })

        # Sort windows by days and serialise to list
        rg_list = []
        for rg_name, rg_data in sorted(rg_map.items()):
            resources = []
            for rid, res_data in sorted(rg_data["resources"].items(),
                                         key=lambda kv: kv[1]["name"]):
                metrics = []
                for mname, met in sorted(res_data["metrics"].items()):
                    met["windows"].sort(key=lambda w: w["days"])
                    metrics.append(met)
                resources.append({**res_data, "metrics": metrics,
                                   "metrics_count": len(metrics)})
            rg_list.append({**rg_data, "resources": resources,
                             "resources_count": len(resources),
                             "metrics_count":   sum(r["metrics_count"] for r in resources)})

        # Summary
        all_resources  = [r for rg in rg_list for r in rg["resources"]]
        all_metrics    = [m for r in all_resources for m in r["metrics"]]
        unique_windows = sum(len(m["windows"]) for m in all_metrics)

        return {
            "resource_groups": rg_list,
            "summary": {
                "rg_count":        len(rg_list),
                "resource_count":  len(all_resources),
                "metric_types":    len({m["metric_name"] for m in all_metrics}),
                "total_rows":      unique_windows,
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/reports/publish")
async def api_reports_publish(request: Request):
    """
    Export current scan data from SQL and upload to Blob Storage (no Azure rescan).
    """
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    selected = auth.get("selected_subs") or []
    if not selected:
        raise HTTPException(status_code=400, detail="No subscriptions selected")

    try:
        from exporters.scan_report import generate_scan_report

        export = await generate_scan_report(
            selected,
            scan_meta={
                "triggered": "publish",
                "sub_names": [
                    s["name"] for s in auth.get("subscriptions", []) if s["id"] in selected
                ],
            },
        )
        blob = export.get("blob_storage") or {}
        if not blob.get("uploaded"):
            return {
                "success": False,
                "error": blob.get("error") or blob.get("reason") or "Blob upload did not run",
                "export": export,
            }
        indexer = blob.get("ai_search_indexer")
        if not indexer and get_settings().ai_search_configured and get_settings().ai_search_auto_index:
            try:
                from integrations.azure_search import run_indexer

                indexer = await run_indexer()
            except Exception as exc:
                indexer = {"success": False, "error": str(exc)}
        return {"success": True, "export": export, "ai_search_indexer": indexer}
    except Exception as exc:
        log.error("reports.publish.failed", error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/search/query")
async def api_search_query(
    request: Request,
    q: str = "",
    scan_id: str = "",
    top: int = 8,
):
    """Keyword search over indexed scan reports (Azure AI Search Free tier)."""
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    from integrations.azure_search import search_reports

    return await search_reports(q, top=top, scan_id=scan_id or None)


@app.post("/api/search/reindex")
async def api_search_reindex(request: Request):
    """Manually trigger the blob indexer after publish or new uploads."""
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    cfg = get_settings()
    if not cfg.ai_search_configured:
        raise HTTPException(
            status_code=400,
            detail="AI Search not configured. Run ./deploy/08-provision-ai-search.sh",
        )

    from integrations.azure_search import run_indexer

    result = await run_indexer()
    if not result.get("success"):
        raise HTTPException(status_code=502, detail=result.get("error") or "Indexer failed")
    return result


@app.get("/api/insights/overview")
async def api_insights_overview(request: Request):
    """Category cards + scan readiness for AI Insights tab."""
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    from exporters.ai_insights import CATEGORIES, _load_signals_payload, ai_credentials_available

    payload = _load_signals_payload()
    has_scan = bool(payload.get("scan_id"))
    categories = []
    for key, meta in CATEGORIES.items():
        cached = None
        try:
            from exporters.ai_insights import get_cached_analysis

            cached = get_cached_analysis(key)
        except Exception:
            pass
        categories.append(
            {
                "id": key,
                "title": meta["title"],
                "subtitle": meta["subtitle"],
                "color": meta["color"],
                "has_cached_analysis": bool(cached and cached.get("available")),
                "last_analyzed": cached.get("generated_at") if cached else None,
            }
        )

    return {
        "has_scan": has_scan,
        "scan_id": payload.get("scan_id"),
        "generated_at": payload.get("generated_at"),
        "ai_configured": ai_credentials_available(),
        "search_configured": get_settings().ai_search_configured,
        "categories": categories,
    }


@app.get("/api/insights/{category}/findings")
async def api_insights_findings(request: Request, category: str):
    """Evidence-backed findings for one category (no LLM — always accurate)."""
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    selected = auth.get("selected_subs") or []
    try:
        from exporters.ai_insights import (
            CATEGORIES,
            _load_signals_payload,
            build_category_context,
            build_rule_findings,
            get_cached_analysis,
        )
        from db.repository import list_recommendations

        cat = category.strip().lower()
        if cat not in CATEGORIES:
            raise HTTPException(status_code=404, detail=f"Unknown category: {category}")

        payload = _load_signals_payload()
        if not payload.get("scan_id"):
            return {
                "available": False,
                "message": "Run a scan first to populate AI Insights.",
                "findings": [],
            }

        cfg = CATEGORIES[cat]
        async with get_session() as session:
            advisor_rows = await list_recommendations(
                session,
                subscription_ids=selected or None,
                categories=cfg["advisor_categories"],
                limit=30,
            )

        signals = payload.get("signals") or {}
        findings = build_rule_findings(cat, signals, advisor_rows)
        context = build_category_context(cat, payload, advisor_rows)
        cached = get_cached_analysis(cat)
        from exporters.ai_insights import build_connected_sources

        return {
            "available": True,
            "category": cat,
            "title": cfg["title"],
            "scan_id": payload.get("scan_id"),
            "generated_at": payload.get("generated_at"),
            "finding_count": len(findings),
            "findings": findings,
            "connected_sources": build_connected_sources(cat, context, len(findings)),
            "context_stats": {
                "signal_groups": len(context.get("signals") or {}),
                "advisor_count": len(advisor_rows),
            },
            "cached_analysis": cached if cached and cached.get("available") else None,
        }
    except HTTPException:
        raise
    except Exception as exc:
        log.error("insights.findings_failed", category=category, error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/insights/{category}/analyze")
async def api_insights_analyze(request: Request, category: str):
    """Run scoped LLM analysis for ONE category only."""
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    selected = auth.get("selected_subs") or []
    try:
        from exporters.ai_insights import (
            CATEGORIES,
            _load_signals_payload,
            build_category_context,
            run_category_analysis,
        )
        from db.repository import list_recommendations

        cat = category.strip().lower()
        if cat not in CATEGORIES:
            raise HTTPException(status_code=404, detail=f"Unknown category: {category}")

        payload = _load_signals_payload()
        if not payload.get("scan_id"):
            raise HTTPException(status_code=400, detail="No scan data — run a scan first.")

        cfg = CATEGORIES[cat]
        async with get_session() as session:
            advisor_rows = await list_recommendations(
                session,
                subscription_ids=selected or None,
                categories=cfg["advisor_categories"],
                limit=30,
            )

        context = build_category_context(cat, payload, advisor_rows)
        result = await run_category_analysis(cat, context)
        if not result.get("available"):
            raise HTTPException(status_code=503, detail=result.get("error", "AI unavailable"))
        return result
    except HTTPException:
        raise
    except Exception as exc:
        log.error("insights.analyze_failed", category=category, error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/insights/chat")
async def api_insights_chat(request: Request):
    """Category-scoped AI chat grounded in scan evidence."""
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    body = await request.json()
    category = (body.get("category") or "").strip().lower()
    message = (body.get("message") or "").strip()
    history = body.get("history") or []
    use_search = bool(body.get("use_search", True))

    selected = auth.get("selected_subs") or []
    try:
        from exporters.ai_insights import (
            CATEGORIES,
            _load_signals_payload,
            build_category_context,
            build_rule_findings,
            run_insights_chat,
        )
        from db.repository import list_recommendations
        from integrations.azure_search import search_reports

        if category not in CATEGORIES:
            raise HTTPException(status_code=404, detail=f"Unknown category: {category}")

        payload = _load_signals_payload()
        if not payload.get("scan_id"):
            raise HTTPException(status_code=400, detail="No scan data — run a scan first.")

        cfg = CATEGORIES[category]
        async with get_session() as session:
            advisor_rows = await list_recommendations(
                session,
                subscription_ids=selected or None,
                categories=cfg["advisor_categories"],
                limit=30,
            )

        context = build_category_context(category, payload, advisor_rows)
        finding_count = len(
            build_rule_findings(category, payload.get("signals") or {}, advisor_rows)
        )

        from exporters.ai_insights import build_connected_sources, build_search_query

        search_query = build_search_query(message, history)
        search_snippets: list[str] = []
        if use_search and get_settings().ai_search_configured:
            search_result = await search_reports(search_query, top=5)
            for hit in search_result.get("results") or []:
                if hit.get("snippet"):
                    search_snippets.append(
                        f"[scan:{hit.get('scan_id')}] {hit['snippet']}"
                    )

        result = await run_insights_chat(
            category,
            message,
            context,
            history=history,
            search_snippets=search_snippets,
        )
        if not result.get("available"):
            raise HTTPException(status_code=503, detail=result.get("error", "AI unavailable"))
        result["connected_sources"] = build_connected_sources(
            category, context, finding_count
        )
        result["search_query_used"] = search_query if use_search else None
        return result
    except HTTPException:
        raise
    except Exception as exc:
        log.error("insights.chat_failed", error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/ai/generate")
async def api_ai_generate(request: Request):
    """
    On-demand AI analysis:
      1. Export scan data from DB → scan_exports/ (so existing scan data is used)
      2. Call OpenAI for deep analysis
      3. Return the full AI analysis result

    This lets users see AI insights from a previous scan without re-scanning.
    """
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    selected = auth.get("selected_subs") or []
    if not selected:
        raise HTTPException(status_code=400, detail="No subscriptions selected")

    try:
        # Step 1 — export scan data from existing DB rows (no new Azure API calls)
        from exporters.scan_report import generate_scan_report
        export = await generate_scan_report(
            selected,
            scan_meta={
                "triggered": "on-demand",
                "sub_names": [s["name"] for s in auth.get("subscriptions", [])
                              if s["id"] in selected],
            },
        )
        log.info("api.ai_generate.export_done", files=len(export.get("files_written", [])))
    except Exception as exc:
        log.error("api.ai_generate.export_failed", error=str(exc))
        raise HTTPException(status_code=500, detail=f"Export failed: {exc}")

    try:
        # Step 2 — call OpenAI for deep analysis
        from exporters.ai_analyst import run_ai_analysis
        result = await run_ai_analysis()

        if not result.get("available"):
            raise HTTPException(
                status_code=500,
                detail=result.get("error", "AI analysis failed"),
            )
        return result

    except HTTPException:
        raise
    except Exception as exc:
        log.error("api.ai_generate.analysis_failed", error=str(exc))
        raise HTTPException(status_code=500, detail=f"AI analysis failed: {exc}")


@app.get("/api/ai/analysis")
async def api_ai_analysis():
    """Return the cached AI analysis result (written by /api/ai/generate)."""
    from exporters.ai_analyst import ANALYSIS_FILE
    if not ANALYSIS_FILE.exists():
        return {"available": False, "message": "No analysis yet — click Generate AI Analysis."}
    try:
        import json as _json
        return _json.loads(ANALYSIS_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/ai/status")
async def api_ai_status():
    """
    Return the latest AI export status — signals summary + file availability.
    Used by the dashboard AI Insights tab.
    """
    from exporters.scan_report import EXPORT_DIR
    signals_file = EXPORT_DIR / "azure_signals_latest.json"
    context_file = EXPORT_DIR / "azure_context_latest.md"
    data_file    = EXPORT_DIR / "azure_data_latest.json"

    if not signals_file.exists():
        return {
            "available":    False,
            "message":      "No export found — run a scan first.",
            "files":        {},
            "signals_summary": {},
            "signals":         {},
            "generated_at": None,
        }

    try:
        import json as _json
        payload = _json.loads(signals_file.read_text(encoding="utf-8"))
        return {
            "available":       True,
            "generated_at":    payload.get("generated_at"),
            "signals_summary": payload.get("signals_summary", {}),
            "signals":         payload.get("signals", {}),
            "files": {
                "markdown": "azure_context_latest.md" if context_file.exists() else None,
                "json":     "azure_data_latest.json"  if data_file.exists()    else None,
                "signals":  "azure_signals_latest.json",
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/ai/download/{filename}")
async def api_ai_download(filename: str):
    """Serve AI export files for download."""
    from fastapi.responses import FileResponse
    from exporters.scan_report import EXPORT_DIR

    # Whitelist — only allow the three expected filenames
    allowed = {
        "azure_context_latest.md",
        "azure_data_latest.json",
        "azure_signals_latest.json",
    }
    if filename not in allowed:
        raise HTTPException(status_code=404, detail="File not found")

    path = EXPORT_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Export not available — run a scan first")

    media = "text/markdown" if filename.endswith(".md") else "application/json"
    return FileResponse(path=str(path), media_type=media, filename=filename)


@app.get("/api/reports/overview")
async def api_reports_overview(request: Request):
    """
    Unified scan-report view for the dashboard: signals, latest export, blob archive,
    and Azure AI Search integration hints. No LLM calls.
    """
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")

    selected = auth.get("selected_subs") or []
    cfg = get_settings()

    from exporters.scan_report import EXPORT_DIR

    signals_file = EXPORT_DIR / "azure_signals_latest.json"
    context_file = EXPORT_DIR / "azure_context_latest.md"
    data_file = EXPORT_DIR / "azure_data_latest.json"

    latest: dict = {"available": False}
    if signals_file.exists():
        try:
            import json as _json
            payload = _json.loads(signals_file.read_text(encoding="utf-8"))
            latest = {
                "available": True,
                "scan_id": payload.get("scan_id"),
                "generated_at": payload.get("generated_at"),
                "signals_summary": payload.get("signals_summary", {}),
                "blob_storage": payload.get("blob_storage"),
                "files": {
                    "markdown": context_file.exists(),
                    "json": data_file.exists(),
                    "signals": signals_file.exists(),
                },
            }
        except Exception as exc:
            log.warning("reports.overview.signals_read_failed", error=str(exc))

    history: list[dict] = []
    try:
        from db.repository import list_scan_reports
        async with get_session() as session:
            rows = await list_scan_reports(session, subscription_ids=selected, limit=10)
        for row in rows:
            item = dict(row)
            for key in ("generated_at",):
                val = item.get(key)
                if hasattr(val, "isoformat"):
                    item[key] = val.isoformat()
            history.append(item)
    except Exception as exc:
        log.warning("reports.overview.history_failed", error=str(exc))

    blob_enabled = cfg.blob_storage_configured
    ai_status: dict = {"configured": False}
    if cfg.ai_search_configured:
        try:
            from integrations.azure_search import get_indexer_status

            ai_status = await get_indexer_status()
        except Exception as exc:
            ai_status = {"configured": True, "error": str(exc)}

    return {
        "latest": latest,
        "history": history,
        "blob_config": {
            "enabled": blob_enabled,
            "account": cfg.blob_storage_account or None,
            "container": cfg.blob_storage_container,
            "prefix": cfg.blob_storage_prefix,
        },
        "ai_search": {
            "configured": cfg.ai_search_configured,
            "enabled": cfg.ai_search_enabled,
            "endpoint": cfg.ai_search_endpoint or None,
            "index": cfg.ai_search_index,
            "indexer": cfg.ai_search_indexer,
            "tier": "free",
            "monthly_cost": "$0",
            "search_mode": "keyword",
            "title": "Azure AI Search (Free tier — $0/month)",
            "recommended_file": "azure_context.md",
            "manifest_file": "manifest.json",
            "poc_approach": (
                "Reports in blob storage are indexed by Azure AI Search Free tier (keyword search, "
                "no vector/embeddings). Search from this tab or use Search Explorer in the portal. "
                "Upgrade to Basic only when you need vector search or more than 50 MB of reports."
            ),
            "steps": [
                "Run ./deploy/08-provision-ai-search.sh to create Free tier search + blob indexer.",
                "Verify reports appear in blob under reports/{scan_id}/.",
                "Click Re-index after publish, or enable AI_SEARCH_AUTO_INDEX=true (default).",
                "Search idle VMs, costs, and advisor findings using the box above.",
                "For AI answers: copy a result snippet into Copilot — no OpenAI cost in this app.",
            ],
            "status": ai_status,
        },
    }


@app.get("/api/reports")
async def api_list_reports(request: Request, limit: int = 20):
    """List archived scan reports (metadata + blob paths) for selected subscriptions."""
    auth = _bs(request).auth
    if not auth["logged_in"]:
        raise HTTPException(status_code=401, detail="Not authenticated")
    selected = auth.get("selected_subs") or []
    try:
        from db.repository import list_scan_reports
        async with get_session() as session:
            reports = await list_scan_reports(session, subscription_ids=selected, limit=limit)
        return {"data": reports, "count": len(reports)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/data/filter-options")
async def api_data_filter_options(request: Request):
    """
    Return distinct resource types and locations for the inventory filter dropdowns.
    Scoped to the current account's selected subscriptions.
    Always queries the full dataset (no pagination) so dropdowns are complete.
    """
    try:
        from db.schema import qualify
        from db.sql_helpers import execute_sql, where_subscriptions
        inv = qualify("resource_inventory")
        selected = _bs(request).auth.get("selected_subs") or []
        async with get_session() as session:
            where, params = where_subscriptions(selected)
            rows = await execute_sql(
                session,
                f"""
                    SELECT DISTINCT resource_type, location
                    FROM {inv}
                    {where}
                    ORDER BY resource_type, location
                """,
                params,
                expanding=("ids",) if selected else (),
            )
            all_rows = [dict(r) for r in rows.mappings().all()]

        types     = sorted({r["resource_type"] for r in all_rows if r["resource_type"]})
        locations = sorted({r["location"]      for r in all_rows if r["location"]})
        return {"types": types, "locations": locations}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/data/resource-groups")
async def api_data_resource_groups(request: Request):
    """Resource groups for the current account's subscriptions."""
    try:
        from db.schema import qualify
        from db.sql_helpers import execute_sql, where_subscriptions
        rg = qualify("resource_groups")
        selected = _bs(request).auth.get("selected_subs") or []
        async with get_session() as session:
            where, params = where_subscriptions(selected)
            rows = await execute_sql(
                session,
                f"""
                    SELECT name, subscription_id, subscription_name, location,
                           resource_count, provisioning_state, tags, last_scanned_at
                    FROM {rg}
                    {where}
                    ORDER BY subscription_id, location, name
                """,
                params,
                expanding=("ids",) if selected else (),
            )
            return {"data": [dict(r) for r in rows.mappings().all()]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
