#!/usr/bin/env bash
# Post-Bicep: create Azure AI Search index, blob datasource, indexer (Free tier).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

SUBSCRIPTION_ID="${SUBSCRIPTION_ID:-aef8d17c-557e-41f2-ad90-e8f4015ddb63}"
RESOURCE_GROUP="${RESOURCE_GROUP:-AZET-RG-Hanover}"
SEARCH_SERVICE="${SEARCH_SERVICE:-finops-search}"
STORAGE_ACCOUNT="${STORAGE_ACCOUNT:-finops0st}"
BLOB_CONTAINER="${BLOB_CONTAINER:-scan-reports}"
BLOB_PREFIX="${BLOB_PREFIX:-reports}"
AI_SEARCH_INDEX="${AI_SEARCH_INDEX:-scan-reports}"
AI_SEARCH_DATASOURCE="${AI_SEARCH_DATASOURCE:-scan-reports-blob}"
AI_SEARCH_INDEXER="${AI_SEARCH_INDEXER:-scan-reports-indexer}"
API_VERSION="2024-07-01"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

az account set --subscription "$SUBSCRIPTION_ID"

HOST=$(az search service show \
  --name "$SEARCH_SERVICE" \
  --resource-group "$RESOURCE_GROUP" \
  --query hostName -o tsv)
SEARCH_ENDPOINT="https://${HOST}"
ADMIN_KEY=$(az search admin-key show \
  --service-name "$SEARCH_SERVICE" \
  --resource-group "$RESOURCE_GROUP" \
  --query primaryKey -o tsv)

BLOB_CS=$(az storage account show-connection-string \
  --resource-group "$RESOURCE_GROUP" \
  --name "$STORAGE_ACCOUNT" \
  --query connectionString -o tsv)

search_api() {
  local method="$1" path="$2" body_file="${3:-}"
  local url="${SEARCH_ENDPOINT}${path}?api-version=${API_VERSION}"
  local resp http_code
  for attempt in 1 2 3; do
    if [[ -n "$body_file" ]]; then
      resp=$(curl -sS -w "\n%{http_code}" -X "$method" "$url" \
        -H "Content-Type: application/json" \
        -H "api-key: $ADMIN_KEY" \
        -d @"$body_file" 2>/dev/null || echo -e "\n000")
    else
      resp=$(curl -sS -w "\n%{http_code}" -X "$method" "$url" \
        -H "Content-Type: application/json" \
        -H "api-key: $ADMIN_KEY" 2>/dev/null || echo -e "\n000")
    fi
    http_code=$(echo "$resp" | tail -1)
    if [[ "$http_code" -ge 200 && "$http_code" -lt 300 ]]; then
      return 0
    fi
    if [[ "$http_code" == "000" && "$attempt" -lt 3 ]]; then
      log "Search API unreachable (attempt $attempt/3), retrying in 30s ..."
      sleep 30
      continue
    fi
    log "Search API $method $path failed (HTTP $http_code)"
    echo "$resp" | sed '$d' >&2
    return 1
  done
}

log "Creating search index $AI_SEARCH_INDEX ..."
search_api PUT "/indexes/${AI_SEARCH_INDEX}" "$PROJECT_ROOT/deploy/azure-search/index.json"

DS_JSON=$(mktemp)
export AI_SEARCH_DATASOURCE BLOB_CONTAINER BLOB_PREFIX
export BLOB_CS
python3 - <<'PY' > "$DS_JSON"
import json, os
print(json.dumps({
    "name": os.environ["AI_SEARCH_DATASOURCE"],
    "description": "FinOps scan report Markdown files",
    "type": "azureblob",
    "credentials": {"connectionString": os.environ["BLOB_CS"]},
    "container": {
        "name": os.environ["BLOB_CONTAINER"],
        "query": os.environ["BLOB_PREFIX"],
    },
}))
PY

log "Creating blob data source ..."
search_api PUT "/datasources/${AI_SEARCH_DATASOURCE}" "$DS_JSON"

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

log "Creating indexer ..."
search_api PUT "/indexers/${AI_SEARCH_INDEXER}" "$IDX_JSON"
search_api POST "/indexers/${AI_SEARCH_INDEXER}/run" || true

if [[ -n "${WEBAPP_NAME:-}" ]]; then
  log "Wiring AI Search key to App Service $WEBAPP_NAME ..."
  az webapp config appsettings set \
    --resource-group "$RESOURCE_GROUP" \
    --name "$WEBAPP_NAME" \
    --settings \
      AI_SEARCH_API_KEY="$ADMIN_KEY" \
      BLOB_STORAGE_CONNECTION_STRING="$BLOB_CS" \
    --output none
fi

log "AI Search configured: $SEARCH_ENDPOINT (index: $AI_SEARCH_INDEX)"
