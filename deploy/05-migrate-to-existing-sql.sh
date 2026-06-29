#!/usr/bin/env bash
# Point the FinOps Scanner App Service at an EXISTING Azure SQL Server (shared cost).
#
# Uses the shared FEAppDB database with a dedicated azscan schema — does NOT
# create a second database and does NOT touch dbo / existing app tables.
#
# Usage:
#   1. Set EXISTING_SQL_* values in deploy/config.env (see config.env.example)
#   2. ./deploy/05-migrate-to-existing-sql.sh
#
# Optional: ./deploy/06-remove-legacy-sql.sh  (delete azfinops-sql-south01 to save cost)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config

: "${EXISTING_SQL_SUBSCRIPTION_ID:?Set EXISTING_SQL_SUBSCRIPTION_ID in deploy/config.env}"
: "${EXISTING_SQL_RESOURCE_GROUP:?Set EXISTING_SQL_RESOURCE_GROUP in deploy/config.env}"
: "${EXISTING_SQL_SERVER:?Set EXISTING_SQL_SERVER in deploy/config.env}"
: "${EXISTING_SQL_ADMIN:?Set EXISTING_SQL_ADMIN in deploy/config.env}"
: "${EXISTING_SQL_PASSWORD:?Set EXISTING_SQL_PASSWORD (server admin password) in deploy/config.env}"

APP_SUBSCRIPTION_ID="${SUBSCRIPTION_ID}"
SQL_DATABASE="${SQL_DATABASE:-FEAppDB}"
SQL_SCHEMA="${SQL_SCHEMA:-azscan}"
OLD_SCANNER_DB="${OLD_SCANNER_DB:-azure_scanner}"

log "=== Migrate FinOps Scanner to existing SQL Server (shared DB + schema) ==="
log "Existing server : $EXISTING_SQL_SERVER ($EXISTING_SQL_RESOURCE_GROUP)"
log "Shared database : $SQL_DATABASE (dbo untouched)"
log "Scanner schema  : $SQL_SCHEMA"
log "App Service     : $WEBAPP_NAME ($RESOURCE_GROUP)"
echo ""

# ── 1. Verify shared database exists (never create a second DB) ────────────────
log "Switching to SQL subscription: $EXISTING_SQL_SUBSCRIPTION_ID"
az account set --subscription "$EXISTING_SQL_SUBSCRIPTION_ID"

if ! az sql db show \
    --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
    --server "$EXISTING_SQL_SERVER" \
    --name "$SQL_DATABASE" >/dev/null 2>&1; then
  die "Database $SQL_DATABASE not found on $EXISTING_SQL_SERVER — create it first or set SQL_DATABASE."
fi
log "Using existing database: $SQL_DATABASE"

# Azure services firewall (App Service outbound)
log "Ensuring Azure services firewall rule on $EXISTING_SQL_SERVER..."
az sql server firewall-rule create \
  --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
  --server "$EXISTING_SQL_SERVER" \
  --name AllowAzureServices \
  --start-ip-address 0.0.0.0 \
  --end-ip-address 0.0.0.0 \
  --output none 2>/dev/null || true

# App Service outbound IPs (southindia finops app)
log "Switching to App Service subscription: $APP_SUBSCRIPTION_ID"
az account set --subscription "$APP_SUBSCRIPTION_ID"

OUTBOUND_IPS=$(az webapp show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --query "outboundIpAddresses" -o tsv 2>/dev/null || echo "")

if [[ -n "$OUTBOUND_IPS" ]]; then
  az account set --subscription "$EXISTING_SQL_SUBSCRIPTION_ID"
  IFS=',' read -ra IPS <<< "$OUTBOUND_IPS"
  idx=1
  for ip in "${IPS[@]}"; do
    ip=$(echo "$ip" | xargs)
    [[ -z "$ip" ]] && continue
    rule_name="FinOpsScanner-${idx}"
    az sql server firewall-rule create \
      --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
      --server "$EXISTING_SQL_SERVER" \
      --name "$rule_name" \
      --start-ip-address "$ip" \
      --end-ip-address "$ip" \
      --output none 2>/dev/null || true
    idx=$((idx + 1))
  done
  az account set --subscription "$APP_SUBSCRIPTION_ID"
  log "Added firewall rules for App Service outbound IPs."
fi

SQL_HOST="${EXISTING_SQL_SERVER}.database.windows.net"

# ── 2. Bootstrap azscan schema + tables on FEAppDB ─────────────────────────────
log "Bootstrapping schema [$SQL_SCHEMA] on $SQL_HOST / $SQL_DATABASE ..."
cd "$PROJECT_ROOT"
export PYTHONPATH="${PROJECT_ROOT}:${PYTHONPATH:-}"
export SQL_SERVER="$SQL_HOST"
export SQL_DATABASE="$SQL_DATABASE"
export SQL_SCHEMA="$SQL_SCHEMA"
export SQL_USER="$EXISTING_SQL_ADMIN"
export SQL_PASSWORD="$EXISTING_SQL_PASSWORD"
export SQL_ENCRYPT=true
export SQL_TRUST_SERVER_CERTIFICATE=false
export SKIP_DB_CREATE=true

if ! "$PROJECT_ROOT/.venv/bin/python" "$PROJECT_ROOT/scripts/ensure_local_db.py"; then
  die "Schema bootstrap failed — check EXISTING_SQL_PASSWORD and firewall rules."
fi

# ── 3. Copy scan data from old azure_scanner database (dbo) if it exists ───────
if [[ "${SKIP_DATA_COPY:-false}" != "true" ]] && [[ "$SQL_DATABASE" != "$OLD_SCANNER_DB" ]]; then
  az account set --subscription "$EXISTING_SQL_SUBSCRIPTION_ID"
  if az sql db show \
      --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
      --server "$EXISTING_SQL_SERVER" \
      --name "$OLD_SCANNER_DB" >/dev/null 2>&1; then
    log "Copying scan data from $OLD_SCANNER_DB (dbo) -> $SQL_DATABASE ($SQL_SCHEMA) ..."
    PYTHONPATH="${PROJECT_ROOT}:${PYTHONPATH:-}" \
    SQL_SERVER="$SQL_HOST" \
    SQL_USER="$EXISTING_SQL_ADMIN" \
    SQL_PASSWORD="$EXISTING_SQL_PASSWORD" \
    SQL_DATABASE="$OLD_SCANNER_DB" \
    SRC_SQL_SCHEMA="" \
    SQL_ENCRYPT=true \
    SQL_TRUST_SERVER_CERTIFICATE=false \
    DEST_SQL_SERVER="$SQL_HOST" \
    DEST_SQL_USER="$EXISTING_SQL_ADMIN" \
    DEST_SQL_PASSWORD="$EXISTING_SQL_PASSWORD" \
    DEST_SQL_DATABASE="$SQL_DATABASE" \
    DEST_SQL_SCHEMA="$SQL_SCHEMA" \
    "$PROJECT_ROOT/.venv/bin/python" "$PROJECT_ROOT/scripts/copy_sql_scan_data.py" || \
      log "WARNING: Data copy from $OLD_SCANNER_DB failed (non-fatal) — run a fresh scan if needed."
  else
    log "No $OLD_SCANNER_DB database found — skipping intra-server data copy."
  fi
fi

# ── 3b. Optional: copy from legacy dedicated SQL server ───────────────────────
LEGACY_SQL_SERVER="${LEGACY_SQL_SERVER:-azfinops-sql-south01}"
LEGACY_SQL_PASSWORD="${LEGACY_SQL_PASSWORD:-${SQL_PASSWORD:-}}"

if [[ -n "${LEGACY_SQL_PASSWORD:-}" ]] && [[ "${SKIP_DATA_COPY:-false}" != "true" ]]; then
  az account set --subscription "$APP_SUBSCRIPTION_ID"
  if az sql db show \
      --resource-group "$RESOURCE_GROUP" \
      --server "$LEGACY_SQL_SERVER" \
      --name "$OLD_SCANNER_DB" \
      --subscription "$APP_SUBSCRIPTION_ID" >/dev/null 2>&1; then
    log "Copying scan data from legacy $LEGACY_SQL_SERVER ..."
    PYTHONPATH="${PROJECT_ROOT}:${PYTHONPATH:-}" \
    SQL_SERVER="${LEGACY_SQL_SERVER}.database.windows.net" \
    SQL_USER="${LEGACY_SQL_ADMIN:-scanneradmin}" \
    SQL_PASSWORD="$LEGACY_SQL_PASSWORD" \
    SQL_DATABASE="$OLD_SCANNER_DB" \
    SRC_SQL_SCHEMA="" \
    SQL_ENCRYPT=true \
    SQL_TRUST_SERVER_CERTIFICATE=false \
    DEST_SQL_SERVER="$SQL_HOST" \
    DEST_SQL_USER="$EXISTING_SQL_ADMIN" \
    DEST_SQL_PASSWORD="$EXISTING_SQL_PASSWORD" \
    DEST_SQL_DATABASE="$SQL_DATABASE" \
    DEST_SQL_SCHEMA="$SQL_SCHEMA" \
    "$PROJECT_ROOT/.venv/bin/python" "$PROJECT_ROOT/scripts/copy_sql_scan_data.py" || \
      log "WARNING: Legacy data copy failed (non-fatal) — run a fresh scan if needed."
  else
    log "Legacy database not found — skipping legacy data copy."
  fi
fi

# ── 4. Update App Service connection settings ────────────────────────────────
log "Updating App Service SQL settings..."
az account set --subscription "$APP_SUBSCRIPTION_ID"
az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings \
    SQL_SERVER="$SQL_HOST" \
    SQL_PORT=1433 \
    SQL_DATABASE="$SQL_DATABASE" \
    SQL_SCHEMA="$SQL_SCHEMA" \
    SQL_USER="$EXISTING_SQL_ADMIN" \
    SQL_PASSWORD="$EXISTING_SQL_PASSWORD" \
    SQL_ENCRYPT=true \
    SQL_TRUST_SERVER_CERTIFICATE=false \
  --output none

az webapp restart \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --output none

# ── 5. Optional: drop the old azure_scanner database (save ~$5/mo) ─────────────
if [[ "${DROP_OLD_SCANNER_DB:-false}" == "true" ]]; then
  az account set --subscription "$EXISTING_SQL_SUBSCRIPTION_ID"
  if az sql db show \
      --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
      --server "$EXISTING_SQL_SERVER" \
      --name "$OLD_SCANNER_DB" >/dev/null 2>&1; then
    log "Dropping unused database $OLD_SCANNER_DB ..."
    az sql db delete \
      --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
      --server "$EXISTING_SQL_SERVER" \
      --name "$OLD_SCANNER_DB" \
      --yes \
      --output none
    log "Dropped $OLD_SCANNER_DB."
  fi
fi

# ── 6. Persist config for future deploys ───────────────────────────────────────
SQL_SERVER="$EXISTING_SQL_SERVER"
SQL_HOST="$SQL_HOST"
SQL_ADMIN="$EXISTING_SQL_ADMIN"
SQL_USER="$EXISTING_SQL_ADMIN"
SQL_PASSWORD="$EXISTING_SQL_PASSWORD"
USE_EXISTING_SQL=true
save_config

log "Waiting for app health check..."
WEBAPP_URL="${WEBAPP_URL:-https://${WEBAPP_NAME}.azurewebsites.net}"
for i in $(seq 1 24); do
  BODY=$(curl -s "$WEBAPP_URL/api/health/db" || echo "")
  if echo "$BODY" | grep -q '"status":"ok"'; then
    log "Database health OK: $BODY"
    break
  fi
  if [[ "$i" -eq 24 ]]; then
    log "WARNING: Health check did not pass yet. Verify manually: $WEBAPP_URL/api/health/db"
  fi
  sleep 5
done

echo ""
log "=== Migration complete ==="
log "SQL Server   : $SQL_HOST"
log "Database     : $SQL_DATABASE (shared — dbo untouched)"
log "Schema       : $SQL_SCHEMA (scanner tables only)"
log "Web App      : $WEBAPP_URL"
log ""
log "To drop the old azure_scanner database and save cost:"
log "  DROP_OLD_SCANNER_DB=true ./deploy/05-migrate-to-existing-sql.sh"
log ""
log "To remove the old dedicated SQL server (save ~\$5/mo):"
log "  ./deploy/06-remove-legacy-sql.sh"
