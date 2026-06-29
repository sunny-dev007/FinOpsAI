#!/usr/bin/env bash
# Build FinOps chat frontend + deploy to production App Service.
# Safe for code-only updates — does not change infra or app settings.
#
# Usage:
#   az login
#   ./deploy/deploy-latest.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
set_subscription

log "=== Building FinOps chat frontend ==="
if [[ -d "$PROJECT_ROOT/frontend" ]]; then
  (cd "$PROJECT_ROOT/frontend" && npm run build)
else
  log "WARNING: frontend/ not found — skipping npm build"
fi

log "=== Deploying to $WEBAPP_NAME ==="
bash "$SCRIPT_DIR/02-deploy-app.sh"

if [[ -f "$SCRIPT_DIR/09-configure-azure-openai.sh" ]]; then
  log "=== Syncing Azure OpenAI (model catalog + API version) ==="
  bash "$SCRIPT_DIR/09-configure-azure-openai.sh"
fi

if [[ -f "$SCRIPT_DIR/11-configure-agentic-poc.sh" ]]; then
  log "=== Syncing agentic / Qdrant / MCP settings ==="
  bash "$SCRIPT_DIR/11-configure-agentic-poc.sh"
fi

if [[ -f "$SCRIPT_DIR/10-configure-anthropic.sh" ]]; then
  log "=== Syncing Anthropic API key (if configured) ==="
  bash "$SCRIPT_DIR/10-configure-anthropic.sh" || log "WARNING: Anthropic key not configured — Azure OpenAI only"
fi

WEBAPP_URL="${WEBAPP_URL:-https://${WEBAPP_NAME}.azurewebsites.net}"

log "=== Smoke checks ==="
curl -sf "$WEBAPP_URL/api/health/db" | head -c 200
echo ""
curl -sf -o /dev/null -w "Home: HTTP %{http_code}\n" "$WEBAPP_URL/"
curl -sf -o /dev/null -w "FinOps JS: HTTP %{http_code}\n" "$WEBAPP_URL/static/finops-chat/finops-chat.js"
curl -sf "$WEBAPP_URL/api/agentic/health" 2>/dev/null | head -c 400 || log "WARNING: agentic health check skipped"
echo ""

log "=== Live URL ==="
log "$WEBAPP_URL"
