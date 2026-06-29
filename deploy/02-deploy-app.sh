#!/usr/bin/env bash
# Build deployment package and deploy to Azure App Service.
#
# Usage:  ./deploy/02-deploy-app.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
set_subscription

if [[ -z "${WEBAPP_NAME:-}" ]]; then
  die "WEBAPP_NAME not set. Run ./deploy/01-provision-infra.sh first."
fi

WEBAPP_URL="${WEBAPP_URL:-https://${WEBAPP_NAME}.azurewebsites.net}"

log "=== Deploying application to $WEBAPP_NAME ==="

ZIP_FILE="$DEPLOY_DIR/app-deploy.zip"
rm -f "$ZIP_FILE"

log "Creating deployment package..."
cd "$PROJECT_ROOT"

# Exclude .venv, caches, secrets — never bundle local macOS venv into Linux App Service
zip -r "$ZIP_FILE" . \
  -x ".venv/*" \
  -x ".venv/**" \
  -x ".git/*" \
  -x ".git/**" \
  -x "*__pycache__*" \
  -x "*.pyc" \
  -x ".pytest_cache/*" \
  -x ".pytest_cache/**" \
  -x "scan_exports/*" \
  -x "scan_exports/**" \
  -x ".env" \
  -x "deploy/config.env" \
  -x "deploy/app-deploy.zip" \
  -x "frontend/node_modules/*" \
  -x "frontend/node_modules/**" \
  -x "response-dir/*" \
  -x "response-dir/**" \
  -x ".code-review-graph/*" \
  -x ".code-review-graph/**" \
  -x ".understand-anything/*" \
  -x ".understand-anything/**" \
  -x "assets/*" \
  -x "assets/**" \
  -x "*.DS_Store" \
  > /dev/null

log "Package size: $(du -h "$ZIP_FILE" | cut -f1)"

log "Deploying to Azure (build + restart, may take 3-5 min)..."
az webapp deploy \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --src-path "$ZIP_FILE" \
  --type zip \
  --async false \
  --timeout 600000 \
  --output none

log "Restarting Web App..."
az webapp restart \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --output none

log "Enabling ARR affinity (sticky sessions for device-code login)..."
az webapp update \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --client-affinity-enabled true \
  --output none

log "Waiting for app to become healthy (up to 8 min — first start installs Azure CLI)..."
for i in $(seq 1 48); do
  HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "$WEBAPP_URL/" || echo "000")
  if [[ "$HTTP_CODE" == "200" ]]; then
    log "App is live! HTTP $HTTP_CODE"
    break
  fi
  if [[ "$i" -eq 48 ]]; then
    log "WARNING: App not yet returning HTTP 200 (last: $HTTP_CODE). Check logs:"
    log "  az webapp log tail -g $RESOURCE_GROUP -n $WEBAPP_NAME"
    exit 1
  fi
  log "  Attempt $i/48 — HTTP $HTTP_CODE (waiting 10s...)"
  sleep 10
done

echo ""
log "=== Deployment complete ==="
log "Open: $WEBAPP_URL"
log ""
log "To redeploy after code changes:  ./deploy/02-deploy-app.sh"
log "To update app settings:         az webapp config appsettings set -g $RESOURCE_GROUP -n $WEBAPP_NAME --settings KEY=VALUE"
