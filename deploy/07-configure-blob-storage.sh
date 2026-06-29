#!/usr/bin/env bash
# Configure App Service to archive scan reports to Azure Blob Storage.
#
# Usage:
#   1. Set BLOB_* values in deploy/config.env (see config.env.example)
#   2. ./deploy/07-configure-blob-storage.sh
#
# If BLOB_STORAGE_CONNECTION_STRING is empty, fetches keys from the storage account
# in BLOB_STORAGE_SUBSCRIPTION_ID / BLOB_STORAGE_RESOURCE_GROUP.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config

: "${WEBAPP_NAME:?WEBAPP_NAME not set}"
: "${RESOURCE_GROUP:?RESOURCE_GROUP not set}"
: "${SUBSCRIPTION_ID:?SUBSCRIPTION_ID not set}"

BLOB_STORAGE_ACCOUNT="${BLOB_STORAGE_ACCOUNT:-docstorage7}"
BLOB_STORAGE_CONTAINER="${BLOB_STORAGE_CONTAINER:-azurescannerreport}"
BLOB_STORAGE_PREFIX="${BLOB_STORAGE_PREFIX:-reports}"
BLOB_STORAGE_ENABLED="${BLOB_STORAGE_ENABLED:-true}"
BLOB_STORAGE_SUBSCRIPTION_ID="${BLOB_STORAGE_SUBSCRIPTION_ID:-a06001b5-a47c-44ac-b403-8be695f05440}"
BLOB_STORAGE_RESOURCE_GROUP="${BLOB_STORAGE_RESOURCE_GROUP:-workwithcopilot}"

APP_SUBSCRIPTION_ID="${SUBSCRIPTION_ID}"

log "=== Configure Blob Storage for scan reports ==="
log "Storage account : $BLOB_STORAGE_ACCOUNT"
log "Container       : $BLOB_STORAGE_CONTAINER"
log "App Service     : $WEBAPP_NAME ($RESOURCE_GROUP)"
echo ""

# ── Resolve connection string if not provided ───────────────────────────────────
if [[ -z "${BLOB_STORAGE_CONNECTION_STRING:-}" ]]; then
  log "Fetching connection string from $BLOB_STORAGE_ACCOUNT ..."
  az account set --subscription "$BLOB_STORAGE_SUBSCRIPTION_ID"
  BLOB_STORAGE_CONNECTION_STRING=$(az storage account show-connection-string \
    --resource-group "$BLOB_STORAGE_RESOURCE_GROUP" \
    --name "$BLOB_STORAGE_ACCOUNT" \
    --query connectionString -o tsv)
  az account set --subscription "$APP_SUBSCRIPTION_ID"
fi

# ── Ensure container exists ────────────────────────────────────────────────────
log "Ensuring container $BLOB_STORAGE_CONTAINER exists ..."
az account set --subscription "$BLOB_STORAGE_SUBSCRIPTION_ID"
az storage container create \
  --account-name "$BLOB_STORAGE_ACCOUNT" \
  --name "$BLOB_STORAGE_CONTAINER" \
  --auth-mode login \
  --output none 2>/dev/null || true

# ── Apply App Service settings ─────────────────────────────────────────────────
log "Applying blob settings to App Service ..."
az account set --subscription "$APP_SUBSCRIPTION_ID"
az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings \
    BLOB_STORAGE_ENABLED="$BLOB_STORAGE_ENABLED" \
    BLOB_STORAGE_ACCOUNT="$BLOB_STORAGE_ACCOUNT" \
    BLOB_STORAGE_CONTAINER="$BLOB_STORAGE_CONTAINER" \
    BLOB_STORAGE_PREFIX="$BLOB_STORAGE_PREFIX" \
    BLOB_STORAGE_CONNECTION_STRING="$BLOB_STORAGE_CONNECTION_STRING" \
  --output none

az webapp restart \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --output none

# Persist non-secret parts in config.env
grep -v '^BLOB_STORAGE_CONNECTION_STRING=' "$CONFIG_FILE" > "${CONFIG_FILE}.tmp" 2>/dev/null || true
mv "${CONFIG_FILE}.tmp" "$CONFIG_FILE" 2>/dev/null || true
cat >> "$CONFIG_FILE" <<EOF
BLOB_STORAGE_ENABLED="${BLOB_STORAGE_ENABLED}"
BLOB_STORAGE_ACCOUNT="${BLOB_STORAGE_ACCOUNT}"
BLOB_STORAGE_CONTAINER="${BLOB_STORAGE_CONTAINER}"
BLOB_STORAGE_PREFIX="${BLOB_STORAGE_PREFIX}"
BLOB_STORAGE_SUBSCRIPTION_ID="${BLOB_STORAGE_SUBSCRIPTION_ID}"
BLOB_STORAGE_RESOURCE_GROUP="${BLOB_STORAGE_RESOURCE_GROUP}"
BLOB_STORAGE_CONNECTION_STRING="${BLOB_STORAGE_CONNECTION_STRING}"
EOF
chmod 600 "$CONFIG_FILE"

log "=== Blob storage configured ==="
log "Run a new scan — reports will upload to:"
log "  $BLOB_STORAGE_CONTAINER / $BLOB_STORAGE_PREFIX / {scan_id} /"
log ""
log "Redeploy app code if needed: ./deploy/02-deploy-app.sh"
