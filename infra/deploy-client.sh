#!/usr/bin/env bash
# Deploy client dev infrastructure via Bicep (idempotent).
#
# Usage:
#   ./infra/deploy-client.sh
#   SQL_BREAK_GLASS_IP=103.51.154.2 ./infra/deploy-client.sh
#
# Requires: az login with Owner on AZET-RG-Hanover
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

SUBSCRIPTION_ID="${SUBSCRIPTION_ID:-aef8d17c-557e-41f2-ad90-e8f4015ddb63}"
RESOURCE_GROUP="${RESOURCE_GROUP:-AZET-RG-Hanover}"
PARAM_FILE="${PARAM_FILE:-$SCRIPT_DIR/parameters/dev.bicepparam}"
SQL_BREAK_GLASS_IP="${SQL_BREAK_GLASS_IP:-}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

command -v az >/dev/null 2>&1 || die "Azure CLI not found"
az account show >/dev/null 2>&1 || die "Run: az login"

log "=== FinOps Scanner — client infra deploy (dev) ==="
log "Subscription : $SUBSCRIPTION_ID"
log "Resource group: $RESOURCE_GROUP"
log "Parameters   : $PARAM_FILE"
echo ""

az account set --subscription "$SUBSCRIPTION_ID"

if ! az group show --name "$RESOURCE_GROUP" >/dev/null 2>&1; then
  die "Resource group not found: $RESOURCE_GROUP"
fi

EXTRA_PARAMS=()
if [[ -n "$SQL_BREAK_GLASS_IP" ]]; then
  EXTRA_PARAMS+=(--parameters "sqlBreakGlassIp=${SQL_BREAK_GLASS_IP}")
fi

log "Running Bicep deployment (5–15 min for Free AI Search)..."
DEPLOYMENT_NAME="finops-dev-$(date +%Y%m%d-%H%M%S)"

az deployment group create \
  --resource-group "$RESOURCE_GROUP" \
  --name "$DEPLOYMENT_NAME" \
  --parameters "$PARAM_FILE" \
  "${EXTRA_PARAMS[@]}" \
  --output none

log "Deployment complete. Fetching outputs..."
OUTPUTS=$(az deployment group show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$DEPLOYMENT_NAME" \
  --query properties.outputs -o json)

WEBAPP_NAME=$(echo "$OUTPUTS" | python3 -c "import sys,json; print(json.load(sys.stdin)['webAppName']['value'])")
WEBAPP_URL=$(echo "$OUTPUTS" | python3 -c "import sys,json; print(json.load(sys.stdin)['webAppUrl']['value'])")
STORAGE=$(echo "$OUTPUTS" | python3 -c "import sys,json; print(json.load(sys.stdin)['storageAccountName']['value'])")
SEARCH=$(echo "$OUTPUTS" | python3 -c "import sys,json; print(json.load(sys.stdin)['searchServiceName']['value'])")
KV=$(echo "$OUTPUTS" | python3 -c "import sys,json; print(json.load(sys.stdin)['keyVaultName']['value'])")

log "Configuring SQL firewall for Web App outbound IPs..."
RESOURCE_GROUP="$RESOURCE_GROUP" WEBAPP_NAME="$WEBAPP_NAME" \
  "$SCRIPT_DIR/configure-sql-firewall.sh"

log "Configuring AI Search index + blob indexer..."
RESOURCE_GROUP="$RESOURCE_GROUP" \
WEBAPP_NAME="$WEBAPP_NAME" \
STORAGE_ACCOUNT="$STORAGE" \
SEARCH_SERVICE="$SEARCH" \
  "$SCRIPT_DIR/configure-search-index.sh"

echo ""
log "=== Infrastructure ready ==="
log "Web App URL : $WEBAPP_URL"
log "Key Vault   : $KV"
log ""
log "Next steps:"
log "  1. Copy deploy/config.client.env.example → deploy/config.client.env (secrets)"
log "  2. ./infra/configure-appsettings.sh"
log "  3. Push to GitHub → deploy-client-dev workflow (or ./deploy/02-deploy-app.sh once)"
log "  4. Smoke: curl $WEBAPP_URL/api/health/live"
