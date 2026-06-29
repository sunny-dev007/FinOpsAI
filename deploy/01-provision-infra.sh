#!/usr/bin/env bash
# Provision Azure infrastructure: Resource Group, SQL Database, App Service Plan, Web App.
#
# Usage:  ./deploy/01-provision-infra.sh
# Requires: az login (personal account)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
ensure_unique_names
set_subscription

AZURE_TENANT_ID="${AZURE_TENANT_ID:-$(az account show --query tenantId -o tsv)}"

if [[ -z "${SQL_PASSWORD:-}" ]]; then
  SQL_PASSWORD=$(python3 -c "import secrets; print(secrets.token_urlsafe(18))")
fi

log "=== Azure FinOps Scanner — Infrastructure Provisioning ==="
log "Resource Group : $RESOURCE_GROUP"
log "Location       : $LOCATION"
log "Web App        : $WEBAPP_NAME"
log "SQL Server     : $SQL_SERVER"
log "SQL Database   : $SQL_DATABASE"
log "Tenant         : $AZURE_TENANT_ID"
echo ""

# ── Resource Group ─────────────────────────────────────────────────────────────
if az group show --name "$RESOURCE_GROUP" >/dev/null 2>&1; then
  log "Resource group already exists: $RESOURCE_GROUP"
else
  log "Creating resource group..."
  az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none
fi

# ── Azure SQL Server ───────────────────────────────────────────────────────────
if [[ "${USE_EXISTING_SQL:-false}" == "true" ]]; then
  log "Using existing SQL Server: ${EXISTING_SQL_SERVER} (${EXISTING_SQL_RESOURCE_GROUP})"
  SQL_HOST="${EXISTING_SQL_SERVER}.database.windows.net"
  SQL_ADMIN="${EXISTING_SQL_ADMIN}"
  SQL_USER="${EXISTING_SQL_ADMIN}"
  SQL_PASSWORD="${EXISTING_SQL_PASSWORD}"
  az account set --subscription "${EXISTING_SQL_SUBSCRIPTION_ID}"
  if ! az sql db show \
      --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
      --server "$EXISTING_SQL_SERVER" \
      --name "$SQL_DATABASE" >/dev/null 2>&1; then
    log "Creating database $SQL_DATABASE on existing server..."
    az sql db create \
      --resource-group "$EXISTING_SQL_RESOURCE_GROUP" \
      --server "$EXISTING_SQL_SERVER" \
      --name "$SQL_DATABASE" \
      --edition "$SQL_DB_EDITION" \
      --capacity "$SQL_DB_CAPACITY" \
      --output none
  fi
  az account set --subscription "$SUBSCRIPTION_ID"
else
  if az sql server show --resource-group "$RESOURCE_GROUP" --name "$SQL_SERVER" >/dev/null 2>&1; then
    log "SQL Server already exists: $SQL_SERVER"
    SQL_HOST="${SQL_SERVER}.database.windows.net"
  else
    log "Creating Azure SQL Server in $LOCATION..."
    az sql server create \
      --resource-group "$RESOURCE_GROUP" \
      --name "$SQL_SERVER" \
      --location "$LOCATION" \
      --admin-user "$SQL_ADMIN" \
      --admin-password "$SQL_PASSWORD" \
      --output none
    SQL_HOST="${SQL_SERVER}.database.windows.net"
    log "SQL Server ready: $SQL_HOST"
  fi

  log "Ensuring SQL Server firewall allows Azure services..."
  az sql server firewall-rule create \
    --resource-group "$RESOURCE_GROUP" \
    --server "$SQL_SERVER" \
    --name AllowAzureServices \
    --start-ip-address 0.0.0.0 \
    --end-ip-address 0.0.0.0 \
    --output none 2>/dev/null || true

  if ! az sql db show \
      --resource-group "$RESOURCE_GROUP" \
      --server "$SQL_SERVER" \
      --name "$SQL_DATABASE" >/dev/null 2>&1; then
    log "Creating database: $SQL_DATABASE ($SQL_DB_EDITION tier)..."
    az sql db create \
      --resource-group "$RESOURCE_GROUP" \
      --server "$SQL_SERVER" \
      --name "$SQL_DATABASE" \
      --edition "$SQL_DB_EDITION" \
      --capacity "$SQL_DB_CAPACITY" \
      --output none
  fi
fi

# ── App Service Plan ───────────────────────────────────────────────────────────
if az appservice plan show --resource-group "$RESOURCE_GROUP" --name "$APP_SERVICE_PLAN" >/dev/null 2>&1; then
  log "App Service Plan already exists: $APP_SERVICE_PLAN"
else
  log "Creating App Service Plan ($APP_SKU Linux)..."
  az appservice plan create \
    --resource-group "$RESOURCE_GROUP" \
    --name "$APP_SERVICE_PLAN" \
    --location "$LOCATION" \
    --sku "$APP_SKU" \
    --is-linux \
    --output none
fi

# ── Web App ────────────────────────────────────────────────────────────────────
if az webapp show --resource-group "$RESOURCE_GROUP" --name "$WEBAPP_NAME" >/dev/null 2>&1; then
  log "Web App already exists: $WEBAPP_NAME"
else
  log "Creating Web App (Python 3.12)..."
  az webapp create \
    --resource-group "$RESOURCE_GROUP" \
    --plan "$APP_SERVICE_PLAN" \
    --name "$WEBAPP_NAME" \
    --runtime "PYTHON:3.12" \
    --output none
fi

WEBAPP_URL="https://${WEBAPP_NAME}.azurewebsites.net"

log "Configuring Web App settings..."
az webapp config set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --startup-file "bash deploy/startup.sh" \
  --always-on true \
  --generic-configurations '{"clientAffinityEnabled": true}' \
  --output none

# Remove legacy PostgreSQL settings if present
az webapp config appsettings delete \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --setting-names \
    POSTGRES_HOST POSTGRES_PORT POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD \
    POSTGRES_SSL POSTGRES_POOL_SIZE POSTGRES_MAX_OVERFLOW \
  --output none 2>/dev/null || true

az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings \
    SCM_DO_BUILD_DURING_DEPLOYMENT=true \
    ENABLE_ORYX_BUILD=true \
    WEBSITES_CONTAINER_START_TIME_LIMIT=600 \
    AZURE_TENANT_ID="$AZURE_TENANT_ID" \
    AZURE_CLIENT_ID="" \
    AZURE_CLIENT_SECRET="" \
    SQL_SERVER="$SQL_HOST" \
    SQL_PORT=1433 \
    SQL_DATABASE="$SQL_DATABASE" \
    SQL_USER="$SQL_ADMIN" \
    SQL_PASSWORD="$SQL_PASSWORD" \
    SQL_ENCRYPT=true \
    SQL_TRUST_SERVER_CERTIFICATE=false \
    SQL_POOL_SIZE=5 \
    SQL_MAX_OVERFLOW=10 \
    METRICS_LOOKBACK_DAYS=30 \
    COST_LOOKBACK_DAYS=30 \
    MAX_CONCURRENT_SUBSCRIPTIONS=3 \
    MAX_CONCURRENT_RESOURCES=20 \
    LOG_LEVEL=INFO \
    AZURE_LOG_LEVEL=WARNING \
    AZURE_CONFIG_DIR="/home/.azure" \
  --output none

save_config

echo ""
log "=== Infrastructure provisioning complete ==="
log "Web App URL  : $WEBAPP_URL"
log "SQL Server   : $SQL_HOST"
log "SQL Database : $SQL_DATABASE"
log ""
log "Next step:  ./deploy/02-deploy-app.sh"
