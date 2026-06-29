#!/usr/bin/env bash
# Push ANTHROPIC_API_KEY to App Service (FinOps chat provider toggle).
#
# Usage:
#   ANTHROPIC_API_KEY=sk-ant-... ./deploy/10-configure-anthropic.sh
#   # or set in deploy/config.env and run without args
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
set_subscription

if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
  if [[ -f "$PROJECT_ROOT/.env" ]]; then
    # shellcheck disable=SC1091
    ANTHROPIC_API_KEY="$(grep -E '^ANTHROPIC_API_KEY=' "$PROJECT_ROOT/.env" | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'")"
  fi
fi

if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
  die "ANTHROPIC_API_KEY not set. Add to deploy/config.env or project .env"
fi

log "=== Configuring Anthropic API key on $WEBAPP_NAME ==="

az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings "ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY" \
  --output none

log "Anthropic provider enabled for FinOps chat."
