#!/usr/bin/env bash
# Remove the previous long-name deployment (run once before redeploy).
set -euo pipefail

SUBSCRIPTION_ID="${SUBSCRIPTION_ID:-aef8d17c-557e-41f2-ad90-e8f4015ddb63}"
RESOURCE_GROUP="${RESOURCE_GROUP:-AZET-RG-Hanover}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }

az account set --subscription "$SUBSCRIPTION_ID"

OLD=(
  app-hanover-dev-finops-scanner
  asp-hanover-dev-finops
  srch-hanover-dev-finops
  kv-hanover-dev-finops
  id-hanover-dev-finops-app
  sthanoverdevfinops
)

for name in "${OLD[@]}"; do
  log "Deleting $name (if exists) ..."
  az resource delete --ids "/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${RESOURCE_GROUP}/providers/Microsoft.Web/sites/${name}" 2>/dev/null || true
  az resource delete --ids "/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${RESOURCE_GROUP}/providers/Microsoft.Web/serverFarms/${name}" 2>/dev/null || true
  az resource delete --ids "/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${RESOURCE_GROUP}/providers/Microsoft.Search/searchServices/${name}" 2>/dev/null || true
  az resource delete --ids "/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${RESOURCE_GROUP}/providers/Microsoft.KeyVault/vaults/${name}" 2>/dev/null || true
  az resource delete --ids "/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${RESOURCE_GROUP}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/${name}" 2>/dev/null || true
  az resource delete --ids "/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${RESOURCE_GROUP}/providers/Microsoft.Storage/storageAccounts/${name}" 2>/dev/null || true
done

log "Cleanup done. Run ./infra/deploy-client.sh next."
