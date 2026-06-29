#!/usr/bin/env bash
# Provision Azure AI Search Free tier ($0/month) + blob indexer for scan reports.
#
# Prerequisites:
#   - Blob storage configured (./deploy/07-configure-blob-storage.sh)
#   - One Free search service allowed per Azure subscription
#
# Usage:
#   ./deploy/08-provision-ai-search.sh
#
# Optional overrides in deploy/config.env:
#   AI_SEARCH_NAME=azfinops-scan-search
#   AI_SEARCH_RESOURCE_GROUP=rg-azure-finops-scanner
#   AI_SEARCH_LOCATION=southindia
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config

: "${WEBAPP_NAME:?WEBAPP_NAME not set}"
: "${RESOURCE_GROUP:?RESOURCE_GROUP not set}"
: "${SUBSCRIPTION_ID:?SUBSCRIPTION_ID not set}"

AI_SEARCH_NAME="${AI_SEARCH_NAME:-azfinops-scan-search}"
AI_SEARCH_RESOURCE_GROUP="${AI_SEARCH_RESOURCE_GROUP:-$RESOURCE_GROUP}"
AI_SEARCH_LOCATION="${AI_SEARCH_LOCATION:-$LOCATION}"
AI_SEARCH_INDEX="${AI_SEARCH_INDEX:-scan-reports}"
AI_SEARCH_DATASOURCE="${AI_SEARCH_DATASOURCE:-scan-reports-blob}"
AI_SEARCH_INDEXER="${AI_SEARCH_INDEXER:-scan-reports-indexer}"

BLOB_STORAGE_ACCOUNT="${BLOB_STORAGE_ACCOUNT:-docstorage7}"
BLOB_STORAGE_CONTAINER="${BLOB_STORAGE_CONTAINER:-azurescannerreport}"
BLOB_STORAGE_PREFIX="${BLOB_STORAGE_PREFIX:-reports}"
BLOB_STORAGE_SUBSCRIPTION_ID="${BLOB_STORAGE_SUBSCRIPTION_ID:-a06001b5-a47c-44ac-b403-8be695f05440}"
BLOB_STORAGE_RESOURCE_GROUP="${BLOB_STORAGE_RESOURCE_GROUP:-workwithcopilot}"

API_VERSION="2024-07-01"
APP_SUBSCRIPTION_ID="${SUBSCRIPTION_ID}"

log "=== Azure AI Search (Free tier — \$0/month) ==="
log "Search service : $AI_SEARCH_NAME"
log "Resource group : $AI_SEARCH_RESOURCE_GROUP"
log "Blob container : $BLOB_STORAGE_CONTAINER / $BLOB_STORAGE_PREFIX"
echo ""

# ── Resolve blob connection string ─────────────────────────────────────────────
if [[ -z "${BLOB_STORAGE_CONNECTION_STRING:-}" ]]; then
  log "Fetching blob connection string from $BLOB_STORAGE_ACCOUNT ..."
  az account set --subscription "$BLOB_STORAGE_SUBSCRIPTION_ID"
  BLOB_STORAGE_CONNECTION_STRING=$(az storage account show-connection-string \
    --resource-group "$BLOB_STORAGE_RESOURCE_GROUP" \
    --name "$BLOB_STORAGE_ACCOUNT" \
    --query connectionString -o tsv)
fi

# ── Create or reuse Free search service ───────────────────────────────────────
az account set --subscription "$APP_SUBSCRIPTION_ID"

if az search service show --name "$AI_SEARCH_NAME" --resource-group "$AI_SEARCH_RESOURCE_GROUP" &>/dev/null; then
  log "Search service already exists: $AI_SEARCH_NAME"
  SKU=$(az search service show --name "$AI_SEARCH_NAME" --resource-group "$AI_SEARCH_RESOURCE_GROUP" \
    --query sku.name -o tsv)
  if [[ "$SKU" != "free" ]]; then
    log "WARNING: Existing service is '$SKU' (not free). Monthly cost applies."
  fi
else
  log "Creating Free tier search service (this may take 2–5 min) ..."
  az search service create \
    --name "$AI_SEARCH_NAME" \
    --resource-group "$AI_SEARCH_RESOURCE_GROUP" \
    --location "$AI_SEARCH_LOCATION" \
    --sku free \
    --output none
fi

HOST=$(az search service show \
  --name "$AI_SEARCH_NAME" \
  --resource-group "$AI_SEARCH_RESOURCE_GROUP" \
  --query hostName -o tsv 2>/dev/null || true)
if [[ -z "$HOST" || "$HOST" == "None" ]]; then
  HOST="${AI_SEARCH_NAME}.search.windows.net"
fi
SEARCH_ENDPOINT="https://${HOST}"

ADMIN_KEY=$(az search admin-key show \
  --service-name "$AI_SEARCH_NAME" \
  --resource-group "$AI_SEARCH_RESOURCE_GROUP" \
  --query primaryKey -o tsv)

search_api() {
  local method="$1"
  local path="$2"
  local body_file="${3:-}"
  local url="${SEARCH_ENDPOINT}${path}?api-version=${API_VERSION}"
  local resp http_code
  if [[ -n "$body_file" ]]; then
    resp=$(curl -s -w "\n%{http_code}" -X "$method" "$url" \
      -H "Content-Type: application/json" \
      -H "api-key: $ADMIN_KEY" \
      -d @"$body_file")
  else
    resp=$(curl -s -w "\n%{http_code}" -X "$method" "$url" \
      -H "Content-Type: application/json" \
      -H "api-key: $ADMIN_KEY")
  fi
  http_code=$(echo "$resp" | tail -1)
  if [[ "$http_code" -ge 200 && "$http_code" -lt 300 ]]; then
    return 0
  fi
  log "Search API $method $path failed (HTTP $http_code)"
  echo "$resp" | sed '$d' >&2
  return 1
}

# ── Create index ──────────────────────────────────────────────────────────────
log "Creating/updating index $AI_SEARCH_INDEX ..."
search_api PUT "/indexes/${AI_SEARCH_INDEX}" "$SCRIPT_DIR/azure-search/index.json" >/dev/null || {
  die "Failed to create index. Check admin key and service status."
}

# ── Create blob data source ───────────────────────────────────────────────────
DS_JSON=$(mktemp)
export AI_SEARCH_DATASOURCE BLOB_STORAGE_CONTAINER BLOB_STORAGE_PREFIX
export BLOB_CS="$BLOB_STORAGE_CONNECTION_STRING"
python3 - <<'PY' > "$DS_JSON"
import json, os
print(json.dumps({
    "name": os.environ["AI_SEARCH_DATASOURCE"],
    "description": "FinOps scan report Markdown files",
    "type": "azureblob",
    "credentials": {"connectionString": os.environ["BLOB_CS"]},
    "container": {
        "name": os.environ["BLOB_STORAGE_CONTAINER"],
        "query": os.environ["BLOB_STORAGE_PREFIX"],
    },
}))
PY

log "Creating/updating data source $AI_SEARCH_DATASOURCE ..."
search_api PUT "/datasources/${AI_SEARCH_DATASOURCE}" "$DS_JSON" >/dev/null

# ── Create indexer (Markdown only — keyword search, no vector) ────────────────
IDX_JSON=$(mktemp)
trap 'rm -f "$DS_JSON" "$IDX_JSON"' EXIT
export AI_SEARCH_INDEXER AI_SEARCH_INDEX
python3 - <<'PY' > "$IDX_JSON"
import json, os
print(json.dumps({
    "name": os.environ["AI_SEARCH_INDEXER"],
    "description": "Index azure_context.md reports from blob",
    "dataSourceName": os.environ["AI_SEARCH_DATASOURCE"],
    "targetIndexName": os.environ["AI_SEARCH_INDEX"],
    "parameters": {
        "maxFailedItems": 10,
        "maxFailedItemsPerBatch": 5,
        "configuration": {
            "indexedFileNameExtensions": ".md",
            "dataToExtract": "contentAndMetadata",
            "failOnUnsupportedContentType": False,
            "failOnUnprocessableDocument": False,
        },
    },
    "fieldMappings": [
        {
            "sourceFieldName": "metadata_storage_path",
            "targetFieldName": "id",
            "mappingFunction": {"name": "base64Encode"},
        }
    ],
}))
PY

log "Creating/updating indexer $AI_SEARCH_INDEXER ..."
search_api PUT "/indexers/${AI_SEARCH_INDEXER}" "$IDX_JSON" >/dev/null

log "Running initial indexer (Free tier: up to 3 min) ..."
search_api POST "/indexers/${AI_SEARCH_INDEXER}/run" >/dev/null || true

# ── Wire App Service ─────────────────────────────────────────────────────────
log "Applying AI Search settings to App Service $WEBAPP_NAME ..."
az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings \
    AI_SEARCH_ENABLED=true \
    AI_SEARCH_ENDPOINT="$SEARCH_ENDPOINT" \
    AI_SEARCH_INDEX="$AI_SEARCH_INDEX" \
    AI_SEARCH_INDEXER="$AI_SEARCH_INDEXER" \
    AI_SEARCH_API_KEY="$ADMIN_KEY" \
    AI_SEARCH_AUTO_INDEX=true \
  --output none

az webapp restart \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --output none

grep -v '^AI_SEARCH_' "$CONFIG_FILE" > "${CONFIG_FILE}.tmp" 2>/dev/null || true
mv "${CONFIG_FILE}.tmp" "$CONFIG_FILE" 2>/dev/null || true
cat >> "$CONFIG_FILE" <<EOF
AI_SEARCH_NAME="${AI_SEARCH_NAME}"
AI_SEARCH_RESOURCE_GROUP="${AI_SEARCH_RESOURCE_GROUP}"
AI_SEARCH_LOCATION="${AI_SEARCH_LOCATION}"
AI_SEARCH_ENDPOINT="${SEARCH_ENDPOINT}"
AI_SEARCH_INDEX="${AI_SEARCH_INDEX}"
AI_SEARCH_INDEXER="${AI_SEARCH_INDEXER}"
AI_SEARCH_API_KEY="${ADMIN_KEY}"
EOF
chmod 600 "$CONFIG_FILE"

log "=== Azure AI Search ready (\$0/month Free tier) ==="
log "Endpoint : $SEARCH_ENDPOINT"
log "Index    : $AI_SEARCH_INDEX"
log ""
log "Wait 1–3 minutes for indexer, then open Dashboard → Scan Reports → Search."
log "Portal   : Azure AI Search → $AI_SEARCH_NAME → Search explorer"
log ""
log "Redeploy app if needed: ./deploy/02-deploy-app.sh"
