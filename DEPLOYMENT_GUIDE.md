# Azure FinOps Scanner — Deployment & Operations Guide

> **Audience:** Developers, DevOps engineers, and FinOps teams deploying this application locally or to Azure (or adapting it for other cloud environments).
>
> **Last updated:** June 2026 — reflects shared FEAppDB + `azscan` schema, blob report archive, Azure AI Search (Free), AI Insights tab, and floating category-scoped chatbot.

---

## Table of Contents

1. [Business Overview](#1-business-overview)
2. [What the Application Does](#2-what-the-application-does)
3. [Architecture](#3-architecture)
4. [Technology Stack](#4-technology-stack)
5. [Prerequisites](#5-prerequisites)
6. [Local Development Setup](#6-local-development-setup)
7. [Azure Deployment — End to End](#7-azure-deployment--end-to-end)
8. [Configuration Reference](#8-configuration-reference)
9. [Challenges Faced & Solutions](#9-challenges-faced--solutions)
10. [Database: PostgreSQL → Azure SQL Migration](#10-database-postgresql--azure-sql-migration)
11. [SQL Server Compatibility Notes](#11-sql-server-compatibility-notes)
12. [Operations & Maintenance](#12-operations--maintenance)
13. [Cost Considerations](#13-cost-considerations)
14. [Troubleshooting](#14-troubleshooting)
15. [Security Considerations](#15-security-considerations)
16. [Adapting to Other Cloud Environments](#16-adapting-to-other-cloud-environments)
17. [Data Architecture: SQL + Blob + Scan Reports](#17-data-architecture-sql--blob--scan-reports)
18. [Azure AI Search POC ($0 Free Tier)](#18-azure-ai-search-poc-0-free-tier)
19. [Cost Optimization Without Losing Value](#19-cost-optimization-without-losing-value)
20. [AI Insights & Floating Chatbot](#20-ai-insights--floating-chatbot)

---

## 1. Business Overview

### Purpose

The **Azure FinOps Scanner** is a personal/team-scale **Azure infrastructure visibility and cost optimization tool**. It answers questions that FinOps and platform teams routinely ask:

| Business Question | How the App Answers It |
|---|---|
| What resources do we have across subscriptions? | Inventory scan via Azure Resource Graph |
| Are VMs/App Services underutilized? | Metrics scan (CPU, memory, requests) over 7/30/60-day windows |
| What are we spending, and on what? | Cost Management API — per-resource billing breakdown |
| Where can we save money? | Azure Advisor recommendations + AI-generated optimization signals |
| Can we share findings with stakeholders? | Web dashboard + exportable Markdown/JSON context files |

### Value Proposition

- **Single pane of glass** across multiple Azure subscriptions
- **Authoritative snapshots** — each scan replaces prior data for selected subscriptions (no stale resources)
- **Low operational cost** — designed for personal/small-team POC budgets (Basic SQL tier, B1 App Service)
- **Developer-friendly** — CLI for automation, web UI for interactive exploration

### Typical Users

- Individual developers managing personal Azure subscriptions
- FinOps analysts doing periodic cost reviews
- Platform teams running ad-hoc infrastructure audits before migration or cleanup projects

---

## 2. What the Application Does

### Scan Pipeline (must run in order)

Each step depends on data written by the previous step:

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│  Inventory  │ →  │   Metrics   │ →  │    Costs    │ →  │   Advisor   │ →  │  AI Export  │
│ Resource    │    │ Azure       │    │ Cost Mgmt   │    │ (optional)  │    │ scan_exports│
│ Graph KQL   │    │ Monitor     │    │ API         │    │             │    │ /           │
└─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
       │                  │                  │
       ▼                  ▼                  ▼
 resource_groups    resource_metrics    resource_costs
 resource_inventory                      resource_recommendations
```

| Step | Azure API | DB Tables Written |
|---|---|---|
| **Inventory** | Resource Graph (KQL) | `resource_groups`, `resource_inventory` |
| **Metrics** | Azure Monitor | `resource_metrics` |
| **Costs** | Cost Management | `resource_costs` |
| **Advisor** | Azure Advisor | `resource_recommendations` |
| **AI Export** | (reads DB only) | Local files + optional Blob archive + SQL index |

### Delivery Channels

| Channel | Entry Point | Use Case |
|---|---|---|
| **Web UI** | `https://<webapp>.azurewebsites.net` or `http://localhost:8080` | Interactive login, subscription picker, live scan progress, dashboard, AI Insights chat |
| **CLI** | `python main.py scan` | CI/CD, scheduled jobs, scripting |
| **Exports** | Dashboard → Scan Reports tab | Download MD/JSON; archive to Blob for AI Search |

---

## 3. Architecture

### High-Level Diagram

```
┌──────────────────────────────────────────────────────────────────────────┐
│                         User / Browser                                   │
└───────────────────────────────┬──────────────────────────────────────────┘
                                │ HTTPS
                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  Azure App Service (Linux, Python 3.12, B1)                            │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │  FastAPI (web/app.py)                                              │  │
│  │  • Device-code login (Azure Identity SDK)                          │  │
│  │  • SSE scan progress stream                                        │  │
│  │  • Dashboard REST APIs                                             │  │
│  └──────────────────────────┬─────────────────────────────────────────┘  │
│                             │                                            │
│  ┌──────────────────────────▼─────────────────────────────────────────┐  │
│  │  Scanner Pipeline (scanners/*.py)                                  │  │
│  │  inventory → metrics → costs → advisor → export                    │  │
│  └──────────────────────────┬─────────────────────────────────────────┘  │
│                             │                                            │
│  ┌──────────────────────────▼─────────────────────────────────────────┐  │
│  │  SQLAlchemy async + aioodbc                                        │  │
│  └──────────────────────────┬─────────────────────────────────────────┘  │
└─────────────────────────────┼────────────────────────────────────────────┘
                              │ ODBC (encrypted)
                              ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  Azure SQL Database (Basic tier)                                         │
│  5 tables: resource_groups, resource_inventory, resource_metrics,      │
│            resource_costs, resource_recommendations                      │
└──────────────────────────────────────────────────────────────────────────┘
                              ▲
                              │ Azure SDKs (HTTPS)
┌─────────────────────────────┴────────────────────────────────────────────┐
│  Azure APIs: Resource Graph, Monitor, Cost Management, Advisor, ARM        │
└──────────────────────────────────────────────────────────────────────────┘
```

### Key Design Decisions

| Decision | Rationale |
|---|---|
| **Resource Graph over per-RG ARM calls** | Single KQL query across all subscriptions — orders of magnitude faster |
| **Pre-scan purge** | `delete_scan_data_for_subscriptions()` before each scan → authoritative snapshot, no ghost resources |
| **Logout wipes DB** | `delete_all_scan_data()` on logout — no data leakage between Azure accounts |
| **SQL Server MERGE upserts** | Idempotent re-scans; same resource scanned twice updates in place |
| **Device-code via SDK (not `az` CLI)** | App Service Linux images don't ship Azure CLI; SDK works everywhere |
| **Session credential storage** | Web login stores creds in memory (`utils/auth.py`) for scanner use until logout |
| **Single-user web state** | `scan_state` + `auth_state` are module-level dicts — add Redis for multi-user |
| **`close_db()` inside event loop** | Must be called inside `_orchestrate()`, not in `finally` after `asyncio.run()` |

---

## 4. Technology Stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| CLI | Typer + Rich |
| Web | FastAPI + Jinja2 + Server-Sent Events (SSE) |
| Database | **Azure SQL Database** via SQLAlchemy 2.x async + **aioodbc/pyodbc** |
| Azure SDKs | azure-identity, azure-mgmt-resourcegraph, azure-mgmt-monitor, azure-mgmt-costmanagement, azure-mgmt-advisor |
| Config | pydantic-settings (`.env` + App Service settings) |
| Retry | tenacity (429/5xx) |
| Logging | structlog |
| AI (optional) | OpenAI / Azure OpenAI |
| Hosting | Azure App Service (Linux, Python 3.12) |
| Local DB | Azure SQL Edge (Docker) |

> **Note:** The codebase originally used PostgreSQL + asyncpg. It was migrated to Azure SQL Database for cost and alignment with existing Azure SQL infrastructure. See [Section 10](#10-database-postgresql--azure-sql-migration).

---

## 5. Prerequisites

### For Local Development

| Requirement | Install |
|---|---|
| Python 3.12 | `pyenv` or system Python |
| Docker Desktop | For local SQL Server container |
| ODBC Driver 18 | macOS: `brew tap microsoft/mssql-release https://aka.ms/mssql-release && brew install msodbcsql18` |
| Azure CLI | `brew install azure-cli` (for `az login`) |
| Git | Clone the repository |

### For Azure Deployment

| Requirement | Notes |
|---|---|
| Azure subscription (Enabled) | Warned/read-only subscriptions cannot deploy resources |
| Azure CLI logged in | `az login` with account that has Contributor on target subscription |
| `Microsoft.Sql` provider registered | Script handles this; first run may take 2–3 minutes |
| Unique resource names | Deploy script appends random suffix on first run |

### Azure Permissions Required (for scanning)

The logged-in user or service principal needs at least:

- **Reader** on subscriptions to scan
- **Cost Management Reader** (or Billing Reader) for cost data
- **Monitoring Reader** for metrics
- Resource Graph queries work with Reader role

---

## 6. Local Development Setup

### Quick Start

```bash
# 1. Clone and create virtual environment
git clone <repo-url>
cd Azure-Scanner-Scripts
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Copy environment template
cp .env.example .env
# Edit .env if needed (defaults work for local Docker SQL)

# 3. Azure login (for scanning)
az login

# 4. Start web UI (auto-starts Docker SQL + creates schema)
./start_web.sh
# → http://localhost:8080
```

### Local Database (Docker)

`docker-compose.yml` runs **Azure SQL Edge** on port 1433:

| Setting | Default |
|---|---|
| Host | `localhost` |
| Port | `1433` |
| Database | `azure_scanner` |
| User | `sa` |
| Password | `Scanner_local1` (must match `.env`) |

Manual DB commands:

```bash
# Start SQL Server only
bash scripts/start_local_db.sh

# Create database + tables
.venv/bin/python scripts/ensure_local_db.py

# Stop SQL Server
docker compose down
```

### CLI Usage (Local)

```bash
# Full scan
.venv/bin/python main.py scan

# Single step
.venv/bin/python main.py scan --only inventory

# Verify Azure + SQL connectivity
.venv/bin/python main.py check

# DB summary report
.venv/bin/python main.py report

# Run tests
.venv/bin/pytest tests/
```

### Point Local Dev at Azure SQL (Optional)

Instead of Docker, connect directly to cloud SQL:

```env
SQL_SERVER=azfinops-sql-south01.database.windows.net
SQL_USER=scanneradmin
SQL_PASSWORD=<from deploy/config.env>
SQL_ENCRYPT=true
SQL_TRUST_SERVER_CERTIFICATE=false
```

Add your public IP to the SQL Server firewall in Azure Portal.

---

## 7. Azure Deployment — End to End

### Overview of Deploy Scripts

```
deploy/
├── common.sh              Shared helpers (config load/save, az checks)
├── 01-provision-infra.sh  Create RG, SQL Server, SQL DB, App Service
├── 02-deploy-app.sh       Zip deploy application code
├── 03-sync-db-password.sh Reset SQL admin password + sync to Web App
├── 04-remove-postgres.sh  Delete legacy PostgreSQL (if migrated)
├── startup.sh             App Service startup (Oryx path + uvicorn)
├── deploy.sh              Master script (infra + app)
└── config.env             Auto-generated secrets (gitignored, chmod 600)
```

### Step-by-Step: First-Time Azure Deployment

#### Step 0 — Prepare

```bash
az login
az account set --subscription "<your-subscription-id>"
az account show   # verify State = Enabled
```

Optionally create `deploy/config.env` overrides before first run:

```bash
# deploy/config.env (optional — script generates on first run)
SUBSCRIPTION_ID="<your-subscription-id>"
LOCATION="southindia"          # or centralindia, westeurope, etc.
RESOURCE_GROUP="rg-azure-finops-scanner"
WEBAPP_NAME="azfinops-scanner" # suffix appended automatically on first run
SQL_DB_EDITION="Basic"         # lowest cost tier
SQL_DB_CAPACITY="5"          # DTUs for Basic
APP_SKU="B1"                   # App Service plan SKU
```

#### Step 1 — Provision Infrastructure

```bash
chmod +x deploy/*.sh deploy/startup.sh scripts/*.sh
./deploy/01-provision-infra.sh
```

**What this creates:**

| Resource | Name Pattern | SKU/Tier |
|---|---|---|
| Resource Group | `rg-azure-finops-scanner` | — |
| Azure SQL Server | `azfinops-sql-south01` (+ suffix on first run) | — |
| Azure SQL Database | `azure_scanner` | Basic (5 DTU) |
| App Service Plan | `asp-azure-finops-scanner` | B1 Linux |
| Web App | `azfinops-scanner-app` (+ suffix) | Python 3.12 |

**What this configures on the Web App:**

- Startup command: `bash deploy/startup.sh`
- App settings: `SQL_*`, `AZURE_TENANT_ID`, scanner tuning knobs
- Removes legacy `POSTGRES_*` settings if present
- SQL firewall rule: Allow Azure services (`0.0.0.0`)

**Output:** `deploy/config.env` saved with all resource names and secrets.

#### Step 2 — Deploy Application Code

```bash
./deploy/02-deploy-app.sh
```

**What this does:**

1. Creates `deploy/app-deploy.zip` (~120 KB) excluding `.venv`, `.git`, `.env`, secrets
2. Runs `az webapp deploy` (Oryx builds dependencies from `requirements.txt`)
3. Restarts the Web App
4. Polls health until HTTP 200 (up to 8 minutes)

#### Step 3 — Verify Deployment

```bash
# Health check
curl https://<WEBAPP_NAME>.azurewebsites.net/api/health/db
# Expected: {"status":"ok","database":"azure_scanner"}

# Home page
curl -o /dev/null -w "%{http_code}" https://<WEBAPP_NAME>.azurewebsites.net/
# Expected: 200
```

#### Step 4 — Use the Application

1. Open `https://<WEBAPP_NAME>.azurewebsites.net`
2. Click **Login with Azure CLI (Device Code)**
3. Complete device-code auth in browser
4. Select subscription(s) to scan
5. Start scan → watch SSE progress → view Dashboard

### Redeploy After Code Changes

```bash
./deploy/02-deploy-app.sh
# or
./deploy/deploy.sh --app-only
```

### Full Deploy (Infra + App)

```bash
./deploy/deploy.sh           # provision + deploy
./deploy/deploy.sh --app-only  # skip infra, code only
```

### Production Deployment Flow (Diagram)

```
Developer Machine                          Azure Cloud
─────────────────                          ───────────

az login
     │
     ▼
./deploy/01-provision-infra.sh ──────────► Resource Group
     │                                     SQL Server + Database
     │                                     App Service Plan + Web App
     │                                     App Settings (SQL_*, AZURE_*)
     ▼
deploy/config.env (saved locally)
     │
     ▼
./deploy/02-deploy-app.sh ───────────────► zip deploy → Oryx pip install
     │                                     startup.sh → uvicorn
     ▼
curl /api/health/db ─────────────────────► SQL connection verified
     │
     ▼
Browser → Device Code Login ─────────────► Azure AD auth
     │                                     Scan → Azure APIs → SQL DB
     ▼
Dashboard / Metrics Explorer
```

---

## 8. Configuration Reference

### Environment Variables

#### Azure Authentication

| Variable | Required | Description |
|---|---|---|
| `AZURE_TENANT_ID` | For SP login | Azure AD tenant ID |
| `AZURE_CLIENT_ID` | For SP login | Service principal app ID |
| `AZURE_CLIENT_SECRET` | For SP login | Service principal secret |
| `AZURE_SUBSCRIPTION_ID` | No | Limit scan to one subscription; blank = all |

#### SQL Database

| Variable | Required | Local Default | Azure Default |
|---|---|---|---|
| `SQL_SERVER` | Yes | `localhost` | `*.database.windows.net` |
| `SQL_PORT` | No | `1433` | `1433` |
| `SQL_DATABASE` | Yes | `azure_scanner` | `FEAppDB` (shared) |
| `SQL_SCHEMA` | No | `azscan` | `azscan` (isolates scanner tables from `dbo`) |
| `SQL_USER` | Yes | `sa` | `scanneradmin` |
| `SQL_PASSWORD` | Yes | `Scanner_local1` | (generated) |
| `SQL_DRIVER` | No | auto-detect | auto-detect |
| `SQL_ENCRYPT` | No | `false` | `true` |
| `SQL_TRUST_SERVER_CERTIFICATE` | No | `true` | `false` |
| `SQL_POOL_SIZE` | No | `5` | `5` |
| `SQL_MAX_OVERFLOW` | No | `10` | `10` |

#### Scanner Tuning

| Variable | Default | Description |
|---|---|---|
| `METRICS_LOOKBACK_DAYS` | 30 | Metrics collection window |
| `COST_LOOKBACK_DAYS` | 30 | Cost query window |
| `MAX_CONCURRENT_SUBSCRIPTIONS` | 5 | Parallel subscription scans |
| `MAX_CONCURRENT_RESOURCES` | 50 | Parallel metric API calls |
| `PAGE_SIZE` | 1000 | API pagination size |
| `MAX_RETRIES` | 3 | Retry count for Azure API errors |
| `LOG_LEVEL` | INFO | Logging verbosity |

#### Blob Storage — Scan Report Archive (Optional)

| Variable | Default | Description |
|---|---|---|
| `BLOB_STORAGE_ENABLED` | `false` | Upload reports after each scan |
| `BLOB_STORAGE_ACCOUNT` | — | e.g. `docstorage7` |
| `BLOB_STORAGE_CONTAINER` | `azurescannerreport` | Container name |
| `BLOB_STORAGE_CONNECTION_STRING` | — | Preferred for POC; or use Managed Identity |
| `BLOB_STORAGE_PREFIX` | `reports` | Folder prefix inside container |

#### Azure AI Search — Free Tier ($0/month)

| Variable | Default | Description |
|---|---|---|
| `AI_SEARCH_ENABLED` | `false` | Enable dashboard search + auto-index |
| `AI_SEARCH_ENDPOINT` | — | e.g. `https://azfinops-scan-search.search.windows.net` |
| `AI_SEARCH_INDEX` | `scan-reports` | Index name |
| `AI_SEARCH_INDEXER` | `scan-reports-indexer` | Blob indexer to refresh after upload |
| `AI_SEARCH_API_KEY` | — | Admin key (POC); query key works for search only |
| `AI_SEARCH_AUTO_INDEX` | `true` | Trigger indexer after blob upload |

Provision with `./deploy/08-provision-ai-search.sh`.

#### AI Analysis & Chat (AI Insights tab)

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | — | Azure OpenAI or OpenAI API key |
| `OPENAI_API_MODEL` | `gpt-4o-mini` | Deployment / model name |
| `AZURE_OPENAI_ENDPOINT` | — | Full Azure OpenAI chat completions URL (preferred for Foundry) |

Configure with `./deploy/09-configure-azure-openai.sh`. Powers **Run AI Analysis** and the **floating chatbot** — not the scan pipeline itself (no per-scan LLM cost).

### Database Schema

#### Operational tables (`azscan` schema on shared `FEAppDB`)

| Table | Unique Key (Upsert) | Purpose |
|---|---|---|
| `resource_groups` | `resource_group_id` | Azure resource groups |
| `resource_inventory` | `resource_id` | All Azure resources |
| `resource_metrics` | `(resource_id, metric_name, window_days, window_start)` | Monitor metrics |
| `resource_costs` | `(resource_id, billing_month, meter_name)` | Billing data |
| `resource_recommendations` | `recommendation_id` | Advisor recommendations |

#### Report index (lightweight — pointers only)

| Table | Key | Purpose |
|---|---|---|
| `scan_report_index` | `scan_id` | Blob paths, signal summary, timestamps |

Full report payloads live in **Blob Storage**, not SQL. Existing `dbo` tables on `FEAppDB` are never modified.

---

## 9. Challenges Faced & Solutions

This section documents every significant issue encountered during POC deployment and how it was resolved. Use this as a runbook when deploying to a new environment.

### Infrastructure & Azure Platform

| # | Challenge | Symptom | Root Cause | Solution |
|---|---|---|---|---|
| 1 | **Read-only subscription** | Deploy/create commands fail | Default subscription was Pay-As-You-Go (Warned/disabled) | `az account set --subscription "<enabled-sub-id>"` before deploy |
| 2 | **PostgreSQL region quota** | `az postgres flexible-server create` fails in centralindia/eastus | Region capacity/quota limits on Burstable PostgreSQL | Added region fallback loop in provision script; used `southindia` |
| 3 | **PostgreSQL cost too high for POC** | ~$12+/month for Burstable B1ms | Personal infra budget constraint | Migrated to Azure SQL Basic (~$5/month); deleted PostgreSQL server |
| 4 | **`Microsoft.Sql` not registered** | `MissingSubscriptionRegistration` on SQL create | New subscription never used SQL before | `az provider register --namespace Microsoft.Sql --wait` |
| 5 | **SQL firewall blocks App Service** | DB health check fails on Azure | App Service outbound IPs not allowed | Firewall rule `AllowAzureServices` (0.0.0.0–0.0.0.0) |

### Application Deployment (App Service)

| # | Challenge | Symptom | Root Cause | Solution |
|---|---|---|---|---|
| 6 | **Zip included `.venv`** | 61 MB deploy, macOS binaries on Linux | `zip` didn't exclude venv | Explicit `-x ".venv/*"` in `02-deploy-app.sh` |
| 7 | **pydantic/fastapi conflict on Oryx** | Build fails during deploy | Version pin mismatch | Bumped `pydantic==2.10.6`, `pydantic-settings==2.7.1` |
| 8 | **`ModuleNotFoundError: No module named 'web'`** | App crashes on start | Oryx extracts app to `/tmp/<id>/`, wrong cwd | `deploy/startup.sh` resolves app root + sets `PYTHONPATH` |
| 9 | **Site failed to start (10 min timeout)** | Deploy reports failure but app works later | First start: Oryx build + ODBC + slow cold start | Increased wait loop; fixed blocking bugs; typical start is ~60s after fix |
| 10 | **Azure CLI not on App Service** | `az login` subprocess fails | Linux App Service has no preinstalled CLI | Replaced with `DeviceCodeCredential` from Azure Identity SDK |
| 11 | **Connection string typo** | `/api/health/db` → `name '_odbc_query' is not defined` | Missing `self.` in f-string | Fixed `config/settings.py` property reference |

### Authentication & Azure API

| # | Challenge | Symptom | Root Cause | Solution |
|---|---|---|---|---|
| 12 | **"No enabled subscriptions found"** | Login succeeds but subscription list empty | SDK model omits `tenantId`; only Enabled subs listed | ARM REST API listing; include Warned/PastDue states |
| 13 | **Long hang after device code** | UI stuck on "loading" | Login asyncio task garbage-collected | Keep task in `_active_tasks` dict |
| 14 | **Device-code pipe deadlock** | Login hangs (original approach) | `az login` stdout/stderr not read concurrently | Switched to SDK `DeviceCodeCredential` entirely |
| 15 | **Cross-tenant Monitor errors** | Metrics fail for guest subscriptions | Monitor requires token from subscription's home tenant | `AzureCliCredential(tenant_id=...)` per subscription |

### Database (PostgreSQL → Azure SQL)

| # | Challenge | Symptom | Root Cause | Solution |
|---|---|---|---|---|
| 16 | **PostgreSQL username format** | `password authentication failed for user "admin@server"` | asyncpg needs bare username, not `@server` form | `postgres_user_azure` property strips `@server` suffix |
| 17 | **Inventory scan SQL error** | `Incorrect syntax near 'rg'` | PostgreSQL `UPDATE ... FROM` alias syntax | Rewrote as SQL Server `UPDATE rg SET ... FROM resource_groups AS rg INNER JOIN ...` |
| 18 | **Metrics scan SQL error** | `Cannot find data type <uuid>` | PostgreSQL `ANY(:array)` not valid in SQL Server | Changed to `IN :ids` with SQLAlchemy `expanding=True` bind |
| 19 | **Dashboard queries fail** | Various SQL errors on costs/inventory APIs | PostgreSQL `LIMIT/OFFSET`, `::numeric`, `NULLS LAST` | Centralized fixes in `db/sql_helpers.py` |
| 20 | **Upsert incompatibility** | INSERT fails on re-scan | PostgreSQL `ON CONFLICT DO UPDATE` | SQL Server `MERGE` statements in `db/repository.py` |

### Local Development

| # | Challenge | Symptom | Root Cause | Solution |
|---|---|---|---|---|
| 21 | **Localhost still referenced PostgreSQL** | `start_web.sh` checks `pg_isready` | Old docker-compose was PostgreSQL | Replaced with Azure SQL Edge Docker + ODBC checks |
| 22 | **ODBC driver not found locally** | pyodbc connection error | Driver not installed on Mac | Auto-detect driver in settings; document `brew install msodbcsql18` |

---

## 10. Database: PostgreSQL → Azure SQL Migration

### Why We Migrated

| Factor | PostgreSQL Flexible Server | Azure SQL Database (Basic) |
|---|---|---|
| Monthly cost (POC) | ~$12+ (Burstable B1ms) | ~$5 (Basic 5 DTU) |
| Existing infra | None in subscription | User already had SQL Server culture |
| App Service fit | Required SSL + username quirks | Native ODBC on Azure Linux images |
| Migration effort | — | Models + repository + raw SQL (~1 day) |

### Code Changes Summary

| File | Change |
|---|---|
| `config/settings.py` | `POSTGRES_*` → `SQL_*`; `mssql+aioodbc` connection string; driver auto-detection |
| `db/connection.py` | Removed asyncpg connect_args; aioodbc engine |
| `db/models.py` | `JSONB` → `JSON`; `UUID` → `UNIQUEIDENTIFIER` |
| `db/repository.py` | PostgreSQL upsert → SQL Server `MERGE`; `ANY()` → `IN` |
| `db/sql_helpers.py` | **New** — shared SQL Server query fragments |
| `requirements.txt` | Removed asyncpg/psycopg2; added aioodbc/pyodbc |
| `docker-compose.yml` | PostgreSQL → Azure SQL Edge |
| `deploy/01-provision-infra.sh` | Provisions SQL Server instead of PostgreSQL |
| `deploy/04-remove-postgres.sh` | **New** — deletes legacy PostgreSQL server |

### Remove Legacy PostgreSQL

If you previously deployed PostgreSQL:

```bash
./deploy/04-remove-postgres.sh
# Deletes azfinops-pg-south01 (or LEGACY_PG_SERVER override)
```

---

## 11. SQL Server Compatibility Notes

When writing raw SQL in this project, **always use SQL Server syntax**. Key differences from PostgreSQL:

| PostgreSQL | SQL Server | Used In |
|---|---|---|
| `column = ANY(:ids)` | `column IN :ids` + `expanding=True` | All subscription filters |
| `LIMIT n OFFSET m` | `OFFSET m ROWS FETCH NEXT n ROWS ONLY` | Inventory pagination |
| `value::numeric` | `CAST(value AS DECIMAL(18,4))` | Cost aggregations |
| `ORDER BY x NULLS LAST` | `ORDER BY CASE WHEN x IS NULL THEN 1 ELSE 0 END, x DESC` | Cost sorting |
| `UPDATE t alias SET ... FROM sub` | `UPDATE alias SET ... FROM t AS alias INNER JOIN sub` | RG resource counts |
| `INSERT ... ON CONFLICT DO UPDATE` | `MERGE INTO ... WHEN MATCHED/WHEN NOT MATCHED` | All upserts |
| `TRUNCATE TABLE t` | `TRUNCATE TABLE [t]` | Logout data wipe |

Use helpers from `db/sql_helpers.py` for new queries.

---

## 12. Operations & Maintenance

### Routine Commands

```bash
# Redeploy code after changes
./deploy/02-deploy-app.sh

# Reset SQL password and sync to Web App
./deploy/03-sync-db-password.sh

# Tail live logs
az webapp log tail -g rg-azure-finops-scanner -n azfinops-scanner-app

# Check app settings
az webapp config appsettings list -g rg-azure-finops-scanner -n azfinops-scanner-app -o table

# Manual restart
az webapp restart -g rg-azure-finops-scanner -n azfinops-scanner-app
```

### Health Endpoints

| Endpoint | Expected Response |
|---|---|
| `GET /api/health/db` | `{"status":"ok","database":"FEAppDB","schema":"azscan"}` |
| `GET /api/reports/overview` | Latest report, archive history, AI Search guide |
| `GET /api/reports` | Paginated `scan_report_index` rows |
| `GET /` | HTTP 200 (login page) |

### Backup Considerations

- Azure SQL Basic tier: configure automated backups in Azure Portal (default 7-day retention)
- Scan data is re-generatable by re-running scans — backup priority is moderate
- `deploy/config.env` contains secrets — store securely, never commit

### Scaling Notes

| Bottleneck | Mitigation |
|---|---|
| Metrics scan slow | Increase `MAX_CONCURRENT_RESOURCES` (watch API rate limits) |
| Large subscriptions | Increase App Service SKU (B1 → B2) |
| Multi-user web | Replace in-memory `auth_state`/`scan_state` with Redis |
| DB size growth | Upgrade SQL tier; add retention policy for old metrics |

---

## 13. Cost Considerations

### Current POC Infrastructure (Approximate)

| Resource | SKU | Est. Monthly Cost (INR region) |
|---|---|---|
| App Service Plan | B1 Linux | ~$13 USD |
| Azure SQL Database | Basic (shared `FEAppDB`) | ~$0 incremental (same DB) |
| Blob Storage | Hot tier, small reports | ~$0.50–2 USD |
| **Total POC** | | **~$14–18 USD/month** (single App Service + one SQL DB) |

Previously with PostgreSQL Flexible Server B1ms: **~$30+ USD/month**.

### Cost Optimization Tips

1. **Stop App Service when not in use** — largest cost driver
2. **Use Basic SQL tier** for POC; scale up only when needed
3. **Scan selectively** — pick specific subscriptions, not all
4. **Delete unused resources** — run `04-remove-postgres.sh` if legacy PG exists
5. **Consider Azure Container Apps / Functions** for intermittent use (future)

---

## 14. Troubleshooting

### DB Connection Fails on Azure

```bash
# 1. Verify app settings
az webapp config appsettings list -g rg-azure-finops-scanner -n azfinops-scanner-app \
  --query "[?contains(name,'SQL')]" -o table

# 2. Test health endpoint
curl https://<webapp>.azurewebsites.net/api/health/db

# 3. Check SQL firewall
az sql server firewall-rule list -g rg-azure-finops-scanner -s azfinops-sql-south01 -o table

# 4. Reset password if needed
./deploy/03-sync-db-password.sh
```

### Scan Fails at Inventory Step

- Check SQL syntax errors in logs — likely PostgreSQL syntax slipped in
- Verify `db/sql_helpers.py` patterns are used for new queries
- Test locally with `./start_web.sh` first

### Scan Fails at Metrics Step

- Verify Monitor Reader role on subscription
- Cross-tenant subscriptions need home tenant ID in credential
- Check for `IN :sub_ids` with expanding bind (not `ANY`)

### Login / No Subscriptions

- Ensure account has access to subscriptions (including Warned state)
- Device code must be completed within timeout window
- Check browser doesn't block popup/redirect after auth

### App Service Won't Start

```bash
# View deployment logs
az webapp log deployment show -g rg-azure-finops-scanner -n azfinops-scanner-app

# Stream application logs
az webapp log tail -g rg-azure-finops-scanner -n azfinops-scanner-app

# Common fixes:
# - Verify startup.sh is set: az webapp config show ... --query siteConfig.appCommandLine
# - Redeploy: ./deploy/02-deploy-app.sh
# - Check requirements.txt for version conflicts
```

### Local Docker SQL Won't Start

```bash
# Ensure Docker Desktop is running
docker info

# Check container logs
docker compose logs sqlserver

# Password must meet SQL Server complexity (uppercase + number + symbol)
# Default: Scanner_local1
```

---

## 15. Security Considerations

| Area | Current State | Recommendation for Production |
|---|---|---|
| Secrets in `.env` / `config.env` | Gitignored | Use Azure Key Vault references in App Settings |
| SQL credentials | In App Service settings | Managed Identity + Azure AD auth for SQL (future) |
| Web auth | Device code (user delegated) | Add App Service Authentication (Easy Auth) |
| Data isolation | Logout wipes all tables | Per-tenant DB or row-level security for multi-user |
| HTTPS | Enforced by App Service | Add custom domain + certificate |
| Scan data | Contains resource metadata, costs | Classify per org policy; restrict dashboard access |
| OpenAI keys | In `.env` | Key Vault; never commit |

**Never commit:** `.env`, `deploy/config.env`, API keys, SQL passwords.

---

## 16. Adapting to Other Cloud Environments

This app is **Azure-native** (SDKs target Azure APIs exclusively). To run elsewhere:

| Target | Approach |
|---|---|
| **Another Azure subscription/tenant** | Run deploy scripts with new `SUBSCRIPTION_ID`; unique names auto-generated |
| **Azure Container Apps** | Replace App Service; keep SQL + same container entrypoint |
| **On-premises Windows/Linux** | Run uvicorn directly; point `SQL_*` at any SQL Server 2019+ instance |
| **AWS/GCP** | Would require rewriting all scanners — not supported out of box |

### Minimum Viable Self-Hosted (Non-Azure Hosting)

If you only need the **web UI shell** without Azure scanning:

1. Provision any SQL Server 2019+ (or Azure SQL Edge Docker)
2. Set `SQL_*` environment variables
3. Run `uvicorn web.app:app --host 0.0.0.0 --port 8080`
4. Azure login still required for actual scanning functionality

---

## Quick Reference Card

```bash
# ── Local ──
./start_web.sh                              # Web UI @ :8080
python main.py scan                         # CLI full scan
python main.py check                        # Test Azure + SQL

# ── Azure (first time) ──
az login && az account set -s <sub-id>
./deploy/01-provision-infra.sh            # Create infra
./deploy/02-deploy-app.sh                 # Deploy code

# ── Azure (updates) ──
./deploy/02-deploy-app.sh                 # Redeploy code only

# ── Azure (AI stack) ──
./deploy/07-configure-blob-storage.sh       # Blob archive (prerequisite)
./deploy/08-provision-ai-search.sh           # Free AI Search + indexer
./deploy/09-configure-azure-openai.sh        # Azure OpenAI for AI Insights chat

# ── Verify ──
curl https://<app>.azurewebsites.net/api/health/db

# ── Cleanup legacy PG ──
./deploy/04-remove-postgres.sh
```

5. **Use shared SQL + `azscan` schema** — do not create a second database on `feappserver`
6. **Archive reports to Blob** — keep SQL small; use Azure AI Search + AI Insights for Q&A

---

## 17. Data Architecture: SQL + Blob + Scan Reports

### Design Principle (Hybrid Two-Tier)

| Tier | Store | Holds | Purpose |
|---|---|---|---|
| **Hot / Operational** | SQL `FEAppDB.azscan.*` | Current inventory, metrics, costs, recommendations | Fast dashboard, filters, Metrics Explorer |
| **Cold / AI Archive** | Blob `azurescannerreport/reports/{scan_id}/` | MD + JSON + manifest | LLM input, Azure AI Search indexing, audit trail |
| **Index** | SQL `azscan.scan_report_index` | scan_id, blob paths, signal counts | Report catalog in dashboard — no full payloads |

### Why Not Put Everything in SQL?

- Large metric/cost history inflates Basic SQL cost and slows the dashboard.
- LLMs need narrative Markdown + structured JSON files, not relational joins.
- Blob + indexer is cheaper for archival than scaling SQL.

### Why Not Blob-Only?

- Dashboard pagination, filtering, and live scan state need indexed SQL queries.
- Removing SQL would require rebuilding the entire web UI on blob reads.

### Report Files (per scan)

| File | Audience |
|---|---|
| `azure_context.md` | **Primary LLM input** — narrative FinOps/security context |
| `azure_data.json` | Structured deep-dive (inventory sample, costs, metrics) |
| `azure_signals.json` | Pre-computed rule-based signals (no LLM cost) |
| `manifest.json` | Machine index — tells indexers which file to use |

### Dashboard: Scan Reports Tab

After a scan completes:

1. KPI card **Optimisation Signals** shows rule-based signal count (not LLM).
2. **Scan Reports** tab shows:
   - Latest report hero (download MD/JSON, blob status)
   - Signal summary chips
   - Azure AI Search integration guide (collapsible)
   - Report archive table (`scan_report_index`)
   - Detailed signal breakdown

No in-app OpenAI calls during scan — leadership demos use **AI Insights** (on-demand) plus exported reports + Azure AI Search.

### Enable Blob Archive

```bash
az webapp config appsettings set \
  -g rg-azure-finops-scanner \
  -n azfinops-scanner-app \
  --settings \
    BLOB_STORAGE_ENABLED=true \
    BLOB_STORAGE_ACCOUNT=docstorage7 \
    BLOB_STORAGE_CONTAINER=azurescannerreport \
    BLOB_STORAGE_CONNECTION_STRING="<connection-string>"

./deploy/02-deploy-app.sh
```

Migrate to shared DB (if not done):

```bash
./deploy/05-migrate-to-existing-sql.sh
```

### Key Code Paths

| Component | File |
|---|---|
| Report generator | `exporters/scan_report.py` |
| Blob upload | `exporters/blob_storage.py` |
| Report index DB | `db/models.py` → `ScanReportIndex` |
| Dashboard API | `GET /api/reports/overview` |
| Schema isolation | `db/schema.py` → `SQL_SCHEMA=azscan` |

---

## 18. Azure AI Search POC ($0 Free Tier)

### Integrated stack

```
Scan → SQL (dashboard) + Blob (reports) → Azure AI Search Free indexer
                                      ↘ AI Insights + chat (Azure OpenAI, on-demand)
```

| Service | SKU | Cost | Role |
|---|---|---|---|
| This app + shared SQL + Blob | Existing | ~$15/mo | Scan, dashboard, export |
| **Azure AI Search** | **Free (F0)** | **$0/mo** | Keyword search over `azure_context.md` |
| **Azure OpenAI** | Pay-per-token | Variable | AI Insights analysis + floating chat |
| External Copilot / ChatGPT | Optional | $0 if licensed / paste workflow | Alternative without in-app chat |

### One-command setup

```bash
# 1. Blob must already be configured
./deploy/07-configure-blob-storage.sh

# 2. Create Free search service + indexer + wire App Service
./deploy/08-provision-ai-search.sh

# 3. Configure Azure OpenAI for AI Insights chat
./deploy/09-configure-azure-openai.sh

# 4. Redeploy app code (if not already latest)
./deploy/02-deploy-app.sh
```

Wait 1–3 minutes after the search script runs, then open **Dashboard → Scan Reports → Search** or **AI Insights → category → floating assistant**.

### What the app does

| Component | Location |
|---|---|
| Search client | `integrations/azure_search.py` |
| Query API | `GET /api/search/query?q=...` |
| Re-index API | `POST /api/search/reindex` |
| Auto-index after scan | `AI_SEARCH_AUTO_INDEX=true` (default) |
| Dashboard UI | Search box + Re-index button on Scan Reports tab |

### Free tier limits (enough for 2–3 internal users)

| Limit | Value | Impact |
|---|---|---|
| Storage | 50 MB | Hundreds of scan reports |
| Indexes | 3 | We use 1 |
| Vector search | Not supported | Use keyword search (included) |
| Indexer runtime | ~3 min per run | Manual re-index after publish is fine |
| Services per subscription | 1 Free | Do not create a second Free service |

### App settings (set by `08-provision-ai-search.sh`)

```
AI_SEARCH_ENABLED=true
AI_SEARCH_ENDPOINT=https://{name}.search.windows.net
AI_SEARCH_INDEX=scan-reports
AI_SEARCH_INDEXER=scan-reports-indexer
AI_SEARCH_API_KEY={admin key}
AI_SEARCH_AUTO_INDEX=true
```

### Demo queries (Search box or Portal Search Explorer)

- `idle virtual machine`
- `high cost storage`
- `advisor recommendation`
- `underutilized app service`

### Upgrade path (only when needed)

| Need | Action | Cost |
|---|---|---|
| Vector / semantic search | New **Basic** search service + embeddings | ~$75/mo |
| AI chat in portal | Copilot Studio → search index | Variable |
| Zero Azure Search cost | Download MD → paste into Copilot | $0 |

### What we deliberately avoid in POC

- LLM calls during scan pipeline (per-scan API cost).
- Basic-tier Search when Free keyword search suffices.
- Storing full report JSON in SQL (DB bloat).

---

## 19. Cost Optimization Without Losing Value

These changes reduce Azure spend for a **2–3 user internal POC** without removing FinOps outcomes (inventory, costs, metrics, advisor, reports, search).

### Already implemented (keep as-is)

| Decision | Saves | Business impact |
|---|---|---|
| Shared `FEAppDB` + `azscan` schema | ~$5/mo vs new SQL DB | Same dashboard data |
| Blob for reports, SQL for hot data | SQL storage + DTU | Full AI-ready exports preserved |
| Rule-based signals (no LLM in scan) | OpenAI per scan | Actionable idle/cost/advisor chips |
| Azure AI Search **Free** tier | ~$75/mo vs Basic | Keyword search across reports |
| No in-app `/api/ai/generate` in UI | Token costs | Users search + Copilot for Q&A |
| On-demand AI Insights chat only | No scan-time LLM | Category-scoped Q&A when user asks |

### Recommended operational tweaks

| Action | Est. savings | Outcome preserved |
|---|---|---|
| Scan **selected subscriptions** only | Lower API + SQL write volume | Full visibility on chosen subs |
| Lower `METRICS_LOOKBACK_DAYS` / `COST_LOOKBACK_DAYS` to 14–30 | Faster scans, less SQL | Recent FinOps window still covered |
| Run scans on a **schedule** (weekly) not daily | Fewer App Service CPU hours | Trend data still useful for POC |
| Delete legacy `azfinops-sql-south01` if migrated | ~$5/mo | Data already on `feappserver` |
| Blob reports on **Cool** tier (if policy allows) | Pennies on storage | Same report archive |
| Stop App Service overnight (manual) | Partial B1 savings | Accept cold start on first login |

### Do not cut (high impact on demos)

- Inventory + costs + advisor pipeline (core FinOps story).
- Blob report export (`azure_context.md`).
- SQL dashboard filters and Metrics Explorer.
- Azure AI Search indexer after each publish.

### $0 AI answer workflow (without Azure OpenAI)

1. Search in dashboard → find relevant scan snippet.
2. Download `azure_context.md` from Scan Reports.
3. Paste into **Microsoft Copilot** (if licensed) or ChatGPT.
4. Ask: *“Summarize top 5 savings actions from this Azure scan.”*

With Azure OpenAI configured (`09-configure-azure-openai.sh`), use **AI Insights → floating assistant** instead — same evidence, in-app, category-scoped.

### Budget guardrails

```bash
# Azure Portal → Cost Management → Budget
# Alert at $1 on rg-azure-finops-scanner — catches accidental Basic Search creation
```

| Mistake to avoid | Cost hit |
|---|---|
| Creating Search **Basic** instead of **Free** | +~$75/mo |
| Leaving unused legacy SQL server running | +~$5/mo |
| Enabling in-app OpenAI on every scan | Variable tokens |
| Heavy chat usage without token budget | Variable tokens |
| Scanning all subscriptions when demo needs one | API time + DB size |

---

## 20. AI Insights & Floating Chatbot

### Overview

The **AI Insights** tab provides category-scoped FinOps analysis grounded in scan evidence — not a single combined LLM dump. A **floating chatbot** (bottom-right) behaves like ChatGPT/Copilot: minimize, copy, edit messages, and separate conversation history per category.

```
Dashboard → AI Insights → pick category → findings + Run AI Analysis
                                      ↘ floating assistant (FAB) → follow-up chat
```

| Category ID | Title | Evidence scope |
|---|---|---|
| `cost` | Cost Optimizer | Top spend, idle web apps, zero-transaction storage, Advisor cost recs |
| `compliance_security` | Compliance & Security | Degraded resources, missing metrics, Advisor security/ops recs |
| `utilization` | Utilization Analysis | Under-utilised compute, memory pressure, idle apps |

Each category receives **only its relevant SQL signals + Advisor rows + search snippets** — reducing hallucination.

### Floating chatbot UX

| Feature | Behavior |
|---|---|
| **Open** | Purple FAB (bottom-right) after selecting a category; or **Open Assistant** in category detail |
| **Minimize** | Header `_` button → compact bar at bottom-right; click bar to restore |
| **Close** | `X` hides panel; FAB returns when a category is active |
| **Copy** | Every user and AI message has **Copy** (clipboard) |
| **Edit** | User messages have **Edit** — truncates history from that turn and loads text into input (ChatGPT-style re-send) |
| **Readable replies** | Backend `format_chat_reply()` converts accidental JSON to prose; frontend renders paragraphs and numbered lists |
| **Connected documents** | Collapsible list of SQL signals, blob files, AI Search, Azure OpenAI — updates per category |
| **Per-category history** | Switching Cost → Utilization loads a separate conversation; context does not leak across categories |

### Context model (how follow-ups work)

1. **Category evidence** — structured JSON from rule-based findings + scoped SQL (never full estate).
2. **Azure AI Search** — query expanded with recent chat turns (`build_search_query()`) so “How do I optimize this?” resolves prior resource names.
3. **Conversation history** — last turns sent in the chat API system prompt.
4. **Connected sources** — shown in UI for transparency; not sent verbatim to the model.

### API routes

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/insights/overview` | Categories, AI configured flag, scan presence |
| `GET` | `/api/insights/{category}/findings` | Rule findings + connected sources + cached analysis |
| `POST` | `/api/insights/{category}/analyze` | One-shot leadership summary (JSON schema) |
| `POST` | `/api/insights/chat` | Floating chat with `{ category, message, history }` |

### Setup (Azure OpenAI)

```bash
# deploy/config.env — set OPENAI_API_KEY + optional endpoint overrides
./deploy/09-configure-azure-openai.sh
./deploy/02-deploy-app.sh   # after UI/backend changes
```

Example Foundry resource: `suchi-m5s861xi-eastus`, deployment `gpt-4o-mini`.

Dashboard shows **AI Ready** when `OPENAI_API_KEY` + endpoint are configured.

### Key code paths

| Component | File |
|---|---|
| Category analysis + chat + JSON→prose | `exporters/ai_insights.py` |
| Search query expansion | `build_search_query()` in `exporters/ai_insights.py` |
| Connected sources list | `build_connected_sources()` in `exporters/ai_insights.py` |
| FastAPI routes | `web/app.py` → `/api/insights/*` |
| AI Insights tab + floating chat UI | `web/templates/dashboard.html` |
| Azure OpenAI app settings | `deploy/09-configure-azure-openai.sh` |

### Tests

```bash
pytest tests/test_ai_insights.py -q
```

Covers rule findings, scoped context, search query history merge, and `format_chat_reply()` JSON conversion.

---

## Appendix: File Map

```
Azure-Scanner-Scripts/
├── main.py                    CLI entry (scan, report, check)
├── config/settings.py         All env config (SQL_*, AZURE_*)
├── db/
│   ├── models.py              6 ORM tables (+ scan_report_index)
│   ├── connection.py          Async SQLAlchemy engine (aioodbc)
│   ├── repository.py          MERGE upserts, delete, summary queries
│   ├── schema.py              SQL schema helper (azscan qualification)
│   └── sql_helpers.py         SQL Server query fragments
├── scanners/
│   ├── inventory.py           Resource Graph → DB
│   ├── metrics.py             Azure Monitor → DB
│   ├── costs.py               Cost Management → DB
│   └── advisor.py             Advisor → DB
├── web/
│   ├── app.py                 FastAPI (auth, scan, dashboard, insights, search APIs)
│   └── templates/             Jinja2 HTML (dashboard: Scan Reports + AI Insights + chat)
├── exporters/
│   ├── scan_report.py         AI-ready report generator
│   ├── ai_insights.py         Category-scoped analysis + chat + format_chat_reply
│   └── blob_storage.py        Blob archive upload + manifest
├── integrations/
│   └── azure_search.py        Azure AI Search client (Free tier keyword search)
├── scripts/
│   ├── ensure_local_db.py     Bootstrap DB + azscan schema
│   └── migrate_dbo_to_azscan.py  One-time schema data copy helper
├── utils/auth.py              Credential chain + session storage
├── deploy/                      Azure deployment scripts
│   ├── 05-migrate-to-existing-sql.sh   FEAppDB + azscan migration
│   ├── 06-remove-legacy-sql.sh         Remove dedicated SQL server
│   ├── 07-configure-blob-storage.sh    Blob archive app settings
│   ├── 08-provision-ai-search.sh       Free AI Search + blob indexer
│   └── 09-configure-azure-openai.sh    Azure OpenAI for AI Insights
├── docker-compose.yml           Azure SQL Edge for local dev
├── start_web.sh                 Local startup orchestrator
├── requirements.txt
├── .env.example
└── DEPLOYMENT_GUIDE.md          This document
```

---

*For questions or improvements to this guide, update this file alongside any deployment script changes.*
