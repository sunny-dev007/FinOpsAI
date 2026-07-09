# Client Migration — Dev (Ascendion Nitor)

> **URL:** https://finops0.azurewebsites.net  
> **Region:** southindia · **RG:** `AZET-RG-Hanover` · **dev only**

## Resources (short names)

| Resource | Name |
|----------|------|
| Web App | `finops0` |
| App Service Plan | `finops-plan` |
| Storage | `finops0st` / `scan-reports` |
| AI Search (Free) | `finops-search` *(optional — creation may fail; keyword search disabled)* |
| SQL Server | `hive-inteldb` *(existing)* |
| SQL DB + schema | `hive_docIntel_DB` / `azscan` |
| SQL login | `finops_app` *(dedicated app login)* |

## SQL auth note

Linux App Service + `aioodbc` **cannot** use Azure SQL managed identity (ODBC FA001).  
Use the dedicated SQL login `finops_app` instead:

```bash
# One-time (AAD admin required):
python infra/setup-sql-login.py
# Save FINOPS_SQL_USER / FINOPS_SQL_PASSWORD into deploy/config.client.env

# Bootstrap schema + tables (idempotent):
./infra/bootstrap-sql-schema.sh
```

## Deploy

```bash
chmod +x infra/*.sh

# One-time: remove old long-name resources if they exist
./infra/cleanup-previous-deploy.sh

# Infra (Bicep — plan, web app, storage; skips new SQL server)
SQL_BREAK_GLASS_IP=<your-ip> ./infra/deploy-client.sh

# Full app deploy + settings + smoke tests
cp deploy/config.client.env.example deploy/config.client.env
# edit secrets (quote SQL_PASSWORD if it contains $)
./infra/finish-migration.sh
```

Or step-by-step:

```bash
./infra/configure-sql-firewall.sh
./infra/configure-appsettings.sh
./infra/bootstrap-sql-schema.sh
```

## CI/CD

GitHub repo: `sunny-dev007/FinOpsAI` · environment: `client-dev`  
See [CICD_SETUP.md](./CICD_SETUP.md).

## Smoke tests

```bash
BASE=https://finops0.azurewebsites.net
curl -s "$BASE/api/health/live"
curl -s "$BASE/api/health/db"
curl -s "$BASE/api/data/summary"
curl -s "$BASE/api/agentic/health"
curl -s -o /dev/null -w "%{http_code}\n" "$BASE/static/finops-chat/finops-chat.js"
```

Expected before first scan: summary counts are all `0`.  
After login + scan: dashboard, metrics, and FinOps Chat populate from SQL + Qdrant.
