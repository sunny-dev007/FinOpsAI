#!/usr/bin/env bash
# Wire Azure OpenAI (Microsoft Foundry) to App Service for AI Insights.
#
# Usage:
#   Set in deploy/config.env:
#     AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com
#     AZURE_OPENAI_DEPLOYMENT=gpt-4o-mini
#     OPENAI_API_KEY=your-key
#   ./deploy/09-configure-azure-openai.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config

: "${WEBAPP_NAME:?WEBAPP_NAME not set}"
: "${RESOURCE_GROUP:?RESOURCE_GROUP not set}"

AZURE_OPENAI_BASE="${AZURE_OPENAI_ENDPOINT:-https://suchi-m5s861xi-eastus.openai.azure.com}"
AZURE_OPENAI_BASE="${AZURE_OPENAI_BASE%/}"
AZURE_OPENAI_DEPLOYMENT="${AZURE_OPENAI_DEPLOYMENT:-gpt-4o-mini}"
OPENAI_API_MODEL="${OPENAI_API_MODEL:-$AZURE_OPENAI_DEPLOYMENT}"
OPENAI_API_VERSION="${OPENAI_API_VERSION:-2024-08-01-preview}"

if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  die "OPENAI_API_KEY not set in deploy/config.env"
fi

FULL_ENDPOINT="${AZURE_OPENAI_BASE}/openai/deployments/${AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version=${OPENAI_API_VERSION}"

log "=== Configure Azure OpenAI for AI Insights ==="
log "Resource   : $AZURE_OPENAI_BASE"
log "Deployment : $AZURE_OPENAI_DEPLOYMENT"
log "App Service: $WEBAPP_NAME"
echo ""

az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings \
    AZURE_OPENAI_ENDPOINT="$FULL_ENDPOINT" \
    OPENAI_API_KEY="$OPENAI_API_KEY" \
    OPENAI_API_MODEL="$OPENAI_API_MODEL" \
    AZURE_OPENAI_DEPLOYMENTS="${AZURE_OPENAI_DEPLOYMENTS:-gpt-4.1:GPT-4.1,gpt-4.1-mini:GPT-4.1 Mini,gpt-4o:GPT-4o,gpt-4o-mini:GPT-4o Mini}" \
    AZURE_OPENAI_API_VERSION="${AZURE_OPENAI_API_VERSION:-2024-10-21}" \
  --output none

az webapp restart \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --output none

grep -v '^AZURE_OPENAI_\|^OPENAI_API_' "$CONFIG_FILE" > "${CONFIG_FILE}.tmp" 2>/dev/null || true
mv "${CONFIG_FILE}.tmp" "$CONFIG_FILE" 2>/dev/null || true
cat >> "$CONFIG_FILE" <<EOF
AZURE_OPENAI_ENDPOINT="${AZURE_OPENAI_BASE}"
AZURE_OPENAI_DEPLOYMENT="${AZURE_OPENAI_DEPLOYMENT}"
OPENAI_API_MODEL="${OPENAI_API_MODEL}"
OPENAI_API_KEY="${OPENAI_API_KEY}"
EOF
chmod 600 "$CONFIG_FILE"

log "=== Azure OpenAI configured ==="
log "Dashboard → AI Insights → pick a category → Run AI Analysis"
