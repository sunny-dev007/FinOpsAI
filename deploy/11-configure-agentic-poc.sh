#!/usr/bin/env bash
# Enable the full Enterprise Agentic stack for POC / client demo on App Service.
#
# Safe for existing scanner: only updates App Settings (no code changes).
# Reads Qdrant + Anthropic from project .env when not in deploy/config.env.
#
# Usage:
#   ./deploy/11-configure-agentic-poc.sh
#   POC_SCALE_UP=true ./deploy/11-configure-agentic-poc.sh   # B1 → B2 for demo stability
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
set_subscription

: "${WEBAPP_NAME:?WEBAPP_NAME not set}"
: "${RESOURCE_GROUP:?RESOURCE_GROUP not set}"

_env_val() {
  local key="$1"
  local line
  if [[ -f "$PROJECT_ROOT/.env" ]]; then
    line="$(grep -E "^${key}=" "$PROJECT_ROOT/.env" | head -1 || true)"
    if [[ -n "$line" ]]; then
      echo "${line#*=}" | tr -d '"' | tr -d "'"
      return
    fi
  fi
  echo ""
}

# Qdrant (required for retrieval / ingestion)
: "${QDRANT_URL:=$(_env_val QDRANT_URL)}"
: "${QDRANT_API_KEY:=$(_env_val QDRANT_API_KEY)}"
QDRANT_COLLECTION="${QDRANT_COLLECTION:-finops_scan_reports}"
QDRANT_VECTOR_SIZE="${QDRANT_VECTOR_SIZE:-3072}"
QDRANT_DISTANCE="${QDRANT_DISTANCE:-Cosine}"
EMBEDDINGS_PROVIDER="${EMBEDDINGS_PROVIDER:-auto}"
EMBEDDINGS_MODEL="${EMBEDDINGS_MODEL:-text-embedding-3-large}"
AZURE_OPENAI_API_VERSION="${AZURE_OPENAI_API_VERSION:-2024-10-21}"
AZURE_OPENAI_DEPLOYMENTS="${AZURE_OPENAI_DEPLOYMENTS:-gpt-4.1:GPT-4.1,gpt-4.1-mini:GPT-4.1 Mini,gpt-4o:GPT-4o,gpt-4o-mini:GPT-4o Mini}"

if [[ -z "${QDRANT_URL}" || -z "${QDRANT_API_KEY}" ]]; then
  die "QDRANT_URL and QDRANT_API_KEY required. Set in deploy/config.env or project .env"
fi

# Anthropic (FinOps chat panel)
if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
  ANTHROPIC_API_KEY="$(_env_val ANTHROPIC_API_KEY)"
fi

# Azure OpenAI chat endpoint (reuse 09-configure pattern)
AZURE_OPENAI_BASE="${AZURE_OPENAI_ENDPOINT:-https://suchi-m5s861xi-eastus.openai.azure.com}"
AZURE_OPENAI_BASE="${AZURE_OPENAI_BASE%/}"
# Strip /openai/... suffix if someone stored the full chat URL
AZURE_OPENAI_BASE="${AZURE_OPENAI_BASE%%/openai/*}"
AZURE_OPENAI_DEPLOYMENT="${AZURE_OPENAI_DEPLOYMENT:-gpt-4o-mini}"
OPENAI_API_MODEL="${OPENAI_API_MODEL:-$AZURE_OPENAI_DEPLOYMENT}"
OPENAI_API_VERSION="${OPENAI_API_VERSION:-2024-10-21}"

if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  die "OPENAI_API_KEY not set in deploy/config.env (run ./deploy/09-configure-azure-openai.sh first)"
fi

FULL_CHAT_ENDPOINT="${AZURE_OPENAI_BASE}/openai/deployments/${AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version=${OPENAI_API_VERSION}"

log "=== Configure Enterprise Agentic POC on $WEBAPP_NAME ==="
log "Qdrant host : ${QDRANT_URL#*://}"
log "Collection  : $QDRANT_COLLECTION"
echo ""

# Optional: scale B1 → B2 for demo (fastembed rerank + concurrent scans need headroom)
if [[ "${POC_SCALE_UP:-false}" == "true" ]]; then
  log "Scaling App Service plan to B2 for demo stability..."
  az appservice plan update \
    --resource-group "$RESOURCE_GROUP" \
    --name "$APP_SERVICE_PLAN" \
    --sku B2 \
    --output none
fi

SETTINGS=(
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
  "MCP_MAX_RETRIES=2"
  "PLANNER_ENABLED=true"
  "PLANNER_MAX_PARALLEL_TASKS=4"
  "PLANNER_DEFAULT_PROVIDER=azure_openai"
  "PLANNER_SUBQUERY_ENABLED=true"
  "RETRIEVAL_ENABLED=true"
  "RETRIEVAL_KEYWORD_ENABLED=true"
  "RETRIEVAL_SQL_ENABLED=true"
  "RETRIEVAL_GRAPH_ENABLED=true"
  "RETRIEVAL_RERANK_ENABLED=true"
  "RETRIEVAL_GENERATE_ANSWER_ENABLED=true"
  "RETRIEVAL_LLM_PROVIDER=azure_openai"
  "RECOMMENDATIONS_ENABLED=true"
  "RECOMMENDATIONS_AUTO_ATTACH_PLANNER=true"
  "RECOMMENDATIONS_AUTO_ATTACH_RETRIEVAL=true"
  "RECOMMENDATIONS_MAX_PER_RUN=50"
  "INTELLIGENCE_ENABLED=true"
  "INTELLIGENCE_AUTO_CAPTURE_SNAPSHOT=true"
  "AZURE_OPENAI_ENDPOINT=$FULL_CHAT_ENDPOINT"
  "OPENAI_API_KEY=$OPENAI_API_KEY"
  "OPENAI_API_MODEL=$OPENAI_API_MODEL"
  "AZURE_OPENAI_API_VERSION=$AZURE_OPENAI_API_VERSION"
  "AZURE_OPENAI_DEPLOYMENTS=$AZURE_OPENAI_DEPLOYMENTS"
  "SQL_SCHEMA=${SQL_SCHEMA:-azscan}"
  "WEBSITES_CONTAINER_START_TIME_LIMIT=900"
)

# Wire AI Search + Blob when present in config.env (keyword retrieval leg)
if [[ -n "${AI_SEARCH_ENDPOINT:-}" && -n "${AI_SEARCH_API_KEY:-}" ]]; then
  SETTINGS+=(
    "AI_SEARCH_ENABLED=true"
    "AI_SEARCH_ENDPOINT=$AI_SEARCH_ENDPOINT"
    "AI_SEARCH_API_KEY=$AI_SEARCH_API_KEY"
    "AI_SEARCH_INDEX=${AI_SEARCH_INDEX:-scan-reports}"
  )
fi

if [[ "${BLOB_STORAGE_ENABLED:-false}" == "true" && -n "${BLOB_STORAGE_CONNECTION_STRING:-}" ]]; then
  SETTINGS+=(
    "BLOB_STORAGE_ENABLED=true"
    "BLOB_STORAGE_ACCOUNT=${BLOB_STORAGE_ACCOUNT:-docstorage7}"
    "BLOB_STORAGE_CONTAINER=${BLOB_STORAGE_CONTAINER:-azurescannerreport}"
    "BLOB_STORAGE_PREFIX=${BLOB_STORAGE_PREFIX:-reports}"
    "BLOB_STORAGE_CONNECTION_STRING=$BLOB_STORAGE_CONNECTION_STRING"
  )
fi

if [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
  SETTINGS+=("ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY")
fi

log "Applying ${#SETTINGS[@]} App Service settings..."
az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings "${SETTINGS[@]}" \
  --output none

log "Restarting Web App..."
az webapp restart \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --output none

WEBAPP_URL="${WEBAPP_URL:-https://${WEBAPP_NAME}.azurewebsites.net}"

log "Waiting for agentic health (up to 10 min after restart/scale)..."
for i in $(seq 1 60); do
  HEALTH=$(curl -s "${WEBAPP_URL}/api/agentic/health" 2>/dev/null || echo "")
  if echo "$HEALTH" | grep -qE '"agentic_enabled"[[:space:]]*:[[:space:]]*true'; then
    log "Agentic layer is ON"
    echo "$HEALTH" | python3 -m json.tool 2>/dev/null | head -40 || echo "$HEALTH"
    break
  fi
  if [[ "$i" -eq 60 ]]; then
    log "WARNING: agentic health not ready yet. Check:"
    log "  curl ${WEBAPP_URL}/api/agentic/health | jq"
    log "  az webapp log tail -g $RESOURCE_GROUP -n $WEBAPP_NAME"
    exit 1
  fi
  sleep 10
done

echo ""
log "=== Agentic POC configuration complete ==="
log "Live URL : $WEBAPP_URL"
log ""
log "Demo flow:"
log "  1. Login → select subscriptions → run full scan"
log "  2. Auto-ingest + knowledge build runs after scan (AGENTIC_AUTO_INGEST_AFTER_SCAN=true)"
log "  3. Dashboard → AI Insights + FinOps Chat"
log "  4. API smoke: curl ${WEBAPP_URL}/api/agentic/health"
log "  5. Planner:    POST ${WEBAPP_URL}/api/agentic/planner/run"
log ""
log "If retrieval OOMs on B1, redeploy with: POC_SCALE_UP=true ./deploy/11-configure-agentic-poc.sh"
