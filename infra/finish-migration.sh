#!/usr/bin/env bash
# Full client deploy: frontend build → zip deploy → app settings → smoke test.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

SUBSCRIPTION_ID="${SUBSCRIPTION_ID:-aef8d17c-557e-41f2-ad90-e8f4015ddb63}"
RESOURCE_GROUP="${RESOURCE_GROUP:-AZET-RG-Hanover}"
WEBAPP_NAME="${WEBAPP_NAME:-finops0}"
CONFIG_FILE="${CONFIG_FILE:-$PROJECT_ROOT/deploy/config.client.env}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

command -v az >/dev/null || die "az CLI required"
[[ -f "$CONFIG_FILE" ]] || die "Missing $CONFIG_FILE"

az account set --subscription "$SUBSCRIPTION_ID"

log "Building FinOps Chat frontend..."
cd "$PROJECT_ROOT/frontend"
npm ci --silent
npm run build --silent

log "Enabling managed identity on $WEBAPP_NAME (blob/Key Vault future use)..."
az webapp identity assign \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --output none 2>/dev/null || true

log "Ensuring SQL login user (Linux App Service uses SQL auth, not MI ODBC)..."
if ! grep -q '^SQL_PASSWORD=' "$CONFIG_FILE" 2>/dev/null; then
  "$PROJECT_ROOT/.venv/bin/python" "$SCRIPT_DIR/setup-sql-login.py" | tee /tmp/finops-sql-login.txt
  PW=$(grep '^FINOPS_SQL_PASSWORD=' /tmp/finops-sql-login.txt | cut -d= -f2-)
  grep -v '^SQL_' "$CONFIG_FILE" > "${CONFIG_FILE}.tmp" || true
  mv "${CONFIG_FILE}.tmp" "$CONFIG_FILE"
  {
    echo "SQL_USE_MANAGED_IDENTITY=false"
    echo "SQL_USER=finops_app"
    echo "SQL_PASSWORD='${PW}'"
  } >> "$CONFIG_FILE"
fi

log "Bootstrapping SQL schema/tables..."
CONFIG_FILE="$CONFIG_FILE" "$SCRIPT_DIR/bootstrap-sql-schema.sh"

log "Configuring SQL firewall..."
WEBAPP_NAME="$WEBAPP_NAME" RESOURCE_GROUP="$RESOURCE_GROUP" "$SCRIPT_DIR/configure-sql-firewall.sh"

log "Fetching blob connection string..."
BLOB_CS=$(az storage account show-connection-string \
  --resource-group "$RESOURCE_GROUP" \
  --name finops0st \
  --query connectionString -o tsv)
grep -v '^BLOB_STORAGE_CONNECTION_STRING=' "$CONFIG_FILE" > "${CONFIG_FILE}.tmp" || true
mv "${CONFIG_FILE}.tmp" "$CONFIG_FILE"
echo "BLOB_STORAGE_CONNECTION_STRING=$BLOB_CS" >> "$CONFIG_FILE"

log "Creating deployment zip..."
ZIP_FILE="$PROJECT_ROOT/deploy/app-deploy.zip"
rm -f "$ZIP_FILE"
cd "$PROJECT_ROOT"
zip -r "$ZIP_FILE" . \
  -x ".venv/*" -x ".git/*" -x "*__pycache__*" -x "*.pyc" \
  -x ".pytest_cache/*" -x "scan_exports/*" -x ".env" \
  -x "deploy/config.env" -x "deploy/config.client.env" \
  -x "deploy/app-deploy.zip" -x "frontend/node_modules/*" \
  -x "response-dir/*" -x ".data/*" -x "*.DS_Store" \
  > /dev/null

log "Deploying to $WEBAPP_NAME (Oryx pip install may take 5-15 min)..."
az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings \
    SCM_DO_BUILD_DURING_DEPLOYMENT=true \
    ENABLE_ORYX_BUILD=true \
    WEBSITES_CONTAINER_START_TIME_LIMIT=900 \
  --output none

az webapp config set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --startup-file "bash deploy/startup.sh" \
  --always-on true \
  --output none

az webapp deploy \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --src-path "$ZIP_FILE" \
  --type zip \
  --async false \
  --timeout 600000 \
  --output none

log "Applying App Settings..."
CONFIG_FILE="$CONFIG_FILE" WEBAPP_NAME="$WEBAPP_NAME" "$SCRIPT_DIR/configure-appsettings.sh"

WEBAPP_URL="https://${WEBAPP_NAME}.azurewebsites.net"
log "Smoke testing $WEBAPP_URL ..."
for i in $(seq 1 48); do
  LIVE=$(curl -s -o /dev/null -w "%{http_code}" "$WEBAPP_URL/api/health/live" || echo "000")
  if [[ "$LIVE" == "200" ]]; then
    curl -sf "$WEBAPP_URL/api/health/db" | head -c 200
    echo ""
    curl -sf "$WEBAPP_URL/api/data/summary" | head -c 200
    echo ""
    curl -sf "$WEBAPP_URL/api/agentic/health" | head -c 400
    echo ""
    curl -sf -o /dev/null -w "static bundle: %{http_code}\n" "$WEBAPP_URL/static/finops-chat/finops-chat.js"
    log "=== Deploy complete: $WEBAPP_URL ==="
    exit 0
  fi
  sleep 10
done
die "App did not become healthy — check: az webapp log tail -g $RESOURCE_GROUP -n $WEBAPP_NAME"
