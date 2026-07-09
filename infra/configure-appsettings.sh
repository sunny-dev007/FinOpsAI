#!/usr/bin/env bash
# Apply agentic + LLM App Settings to the client dev Web App.
# Reads secrets from deploy/config.client.env (never commit that file).
#
# Usage:
#   cp deploy/config.client.env.example deploy/config.client.env
#   # fill secrets, then:
#   ./infra/configure-appsettings.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
CONFIG_FILE="${CONFIG_FILE:-$PROJECT_ROOT/deploy/config.client.env}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

[[ -f "$CONFIG_FILE" ]] || die "Missing $CONFIG_FILE — copy from deploy/config.client.env.example"

# shellcheck disable=SC1090
source "$CONFIG_FILE"

: "${SUBSCRIPTION_ID:?SUBSCRIPTION_ID required}"
: "${RESOURCE_GROUP:?RESOURCE_GROUP required}"
: "${WEBAPP_NAME:?WEBAPP_NAME required}"
: "${QDRANT_URL:?QDRANT_URL required}"
: "${QDRANT_API_KEY:?QDRANT_API_KEY required}"
: "${OPENAI_API_KEY:?OPENAI_API_KEY required}"

# Linux App Service + aioodbc cannot use Azure SQL managed identity (FA001).
SQL_USE_MANAGED_IDENTITY="${SQL_USE_MANAGED_IDENTITY:-false}"
if [[ "${SQL_USE_MANAGED_IDENTITY}" != "true" ]]; then
  : "${SQL_PASSWORD:?SQL_PASSWORD required (or set SQL_USE_MANAGED_IDENTITY=true)}"
fi

SQL_SERVER="${SQL_SERVER:-hive-inteldb.database.windows.net}"
SQL_DATABASE="${SQL_DATABASE:-hive_docIntel_DB}"
SQL_SCHEMA="${SQL_SCHEMA:-azscan}"
SQL_USER="${SQL_USER:-finops_app}"
SQL_HOST="${SQL_HOST:-$SQL_SERVER}"

AZURE_OPENAI_BASE="${AZURE_OPENAI_ENDPOINT:-https://suchi-m5s861xi-eastus.cognitiveservices.azure.com}"
AZURE_OPENAI_BASE="${AZURE_OPENAI_BASE%/}"
AZURE_OPENAI_BASE="${AZURE_OPENAI_BASE%%/openai/*}"
AZURE_OPENAI_DEPLOYMENT="${AZURE_OPENAI_DEPLOYMENT:-gpt-4o-mini}"
OPENAI_API_MODEL="${OPENAI_API_MODEL:-$AZURE_OPENAI_DEPLOYMENT}"
AZURE_OPENAI_API_VERSION="${AZURE_OPENAI_API_VERSION:-2024-10-21}"
AZURE_OPENAI_DEPLOYMENTS="${AZURE_OPENAI_DEPLOYMENTS:-gpt-4.1:GPT-4.1,gpt-4.1-mini:GPT-4.1 Mini,gpt-4o:GPT-4o,gpt-4o-mini:GPT-4o Mini}"
FULL_CHAT_ENDPOINT="${AZURE_OPENAI_BASE}/openai/deployments/${AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version=${AZURE_OPENAI_API_VERSION}"

QDRANT_COLLECTION="${QDRANT_COLLECTION:-finops_scan_reports}"
QDRANT_VECTOR_SIZE="${QDRANT_VECTOR_SIZE:-3072}"
QDRANT_DISTANCE="${QDRANT_DISTANCE:-Cosine}"
EMBEDDINGS_PROVIDER="${EMBEDDINGS_PROVIDER:-auto}"
EMBEDDINGS_MODEL="${EMBEDDINGS_MODEL:-text-embedding-3-large}"

az account set --subscription "$SUBSCRIPTION_ID"

SETTINGS=(
  "SQL_SERVER=$SQL_HOST"
  "SQL_DATABASE=$SQL_DATABASE"
  "SQL_SCHEMA=$SQL_SCHEMA"
  "SQL_ENCRYPT=true"
  "SQL_TRUST_SERVER_CERTIFICATE=false"
  "SQL_USE_MANAGED_IDENTITY=$SQL_USE_MANAGED_IDENTITY"
)
if [[ "${SQL_USE_MANAGED_IDENTITY}" != "true" ]]; then
  SETTINGS+=("SQL_USER=$SQL_USER")
fi

SETTINGS+=(
  "AGENTIC_ENABLED=true"
  "AGENTIC_AUTO_INGEST_AFTER_SCAN=true"
  "KNOWLEDGE_AUTO_BUILD_AFTER_INGEST=true"
  "QDRANT_ENABLED=true"
  "QDRANT_URL=$QDRANT_URL"
  "QDRANT_API_KEY=$QDRANT_API_KEY"
  "QDRANT_COLLECTION=$QDRANT_COLLECTION"
  "QDRANT_VECTOR_SIZE=$QDRANT_VECTOR_SIZE"
  "QDRANT_DISTANCE=$QDRANT_DISTANCE"
  "EMBEDDINGS_PROVIDER=$EMBEDDINGS_PROVIDER"
  "EMBEDDINGS_MODEL=$EMBEDDINGS_MODEL"
  "MCP_GATEWAY_ENABLED=true"
  "MCP_ENABLED_ADAPTERS=filesystem,azure_sql,azure_cli"
  "MCP_FILESYSTEM_ROOT=scan_exports"
  "MCP_INVOKE_TIMEOUT_SECONDS=90"
  "PLANNER_ENABLED=true"
  "PLANNER_DEFAULT_PROVIDER=azure_openai"
  "RETRIEVAL_ENABLED=true"
  "RETRIEVAL_KEYWORD_ENABLED=true"
  "RETRIEVAL_SQL_ENABLED=true"
  "RETRIEVAL_GRAPH_ENABLED=true"
  "RETRIEVAL_RERANK_ENABLED=true"
  "RETRIEVAL_GENERATE_ANSWER_ENABLED=true"
  "RETRIEVAL_LLM_PROVIDER=azure_openai"
  "RECOMMENDATIONS_ENABLED=true"
  "INTELLIGENCE_ENABLED=true"
  "INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT=true"
  "AZURE_OPENAI_ENDPOINT=$FULL_CHAT_ENDPOINT"
  "OPENAI_API_KEY=$OPENAI_API_KEY"
  "OPENAI_API_MODEL=$OPENAI_API_MODEL"
  "AZURE_OPENAI_API_VERSION=$AZURE_OPENAI_API_VERSION"
  "AZURE_OPENAI_DEPLOYMENTS=$AZURE_OPENAI_DEPLOYMENTS"
  "WEBSITES_CONTAINER_START_TIME_LIMIT=900"
)

if [[ -n "${AI_SEARCH_ENDPOINT:-}" && -n "${AI_SEARCH_API_KEY:-}" ]]; then
  SETTINGS+=(
    "AI_SEARCH_ENABLED=true"
    "AI_SEARCH_ENDPOINT=$AI_SEARCH_ENDPOINT"
    "AI_SEARCH_API_KEY=$AI_SEARCH_API_KEY"
    "AI_SEARCH_INDEX=${AI_SEARCH_INDEX:-scan-reports}"
    "AI_SEARCH_INDEXER=${AI_SEARCH_INDEXER:-scan-reports-indexer}"
  )
else
  SETTINGS+=("AI_SEARCH_ENABLED=false")
fi

if [[ "${BLOB_STORAGE_ENABLED:-true}" == "true" && -n "${BLOB_STORAGE_CONNECTION_STRING:-}" ]]; then
  SETTINGS+=(
    "BLOB_STORAGE_ENABLED=true"
    "BLOB_STORAGE_ACCOUNT=${BLOB_STORAGE_ACCOUNT:-finops0st}"
    "BLOB_STORAGE_CONTAINER=${BLOB_STORAGE_CONTAINER:-scan-reports}"
    "BLOB_STORAGE_PREFIX=${BLOB_STORAGE_PREFIX:-reports}"
    "BLOB_STORAGE_CONNECTION_STRING=$BLOB_STORAGE_CONNECTION_STRING"
  )
fi

if [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
  SETTINGS+=("ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY")
fi

log "Applying ${#SETTINGS[@]} settings to $WEBAPP_NAME ..."
az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings "${SETTINGS[@]}" \
  --output none

if [[ "${SQL_USE_MANAGED_IDENTITY}" != "true" ]]; then
  log "Applying SQL_PASSWORD (avoids shell \$ expansion) ..."
  RESOURCE_GROUP="$RESOURCE_GROUP" WEBAPP_NAME="$WEBAPP_NAME" SQL_PASSWORD="$SQL_PASSWORD" \
    python3 - <<'PY'
import os, subprocess
subprocess.run(
    [
        "az", "webapp", "config", "appsettings", "set",
        "-g", os.environ["RESOURCE_GROUP"],
        "-n", os.environ["WEBAPP_NAME"],
        "--settings", f"SQL_PASSWORD={os.environ['SQL_PASSWORD']}",
        "--output", "none",
    ],
    check=True,
)
PY
fi

az webapp restart --resource-group "$RESOURCE_GROUP" --name "$WEBAPP_NAME" --output none

WEBAPP_URL="${WEBAPP_URL:-https://${WEBAPP_NAME}.azurewebsites.net}"
log "Settings applied. Verify health at: $WEBAPP_URL/api/agentic/health"
