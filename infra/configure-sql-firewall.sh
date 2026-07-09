#!/usr/bin/env bash
# Allow App Service outbound IPs + Azure services on existing hive-inteldb SQL Server.
set -euo pipefail

SUBSCRIPTION_ID="${SUBSCRIPTION_ID:-aef8d17c-557e-41f2-ad90-e8f4015ddb63}"
RESOURCE_GROUP="${RESOURCE_GROUP:-AZET-RG-Hanover}"
SQL_SERVER="${SQL_SERVER:-hive-inteldb}"
SQL_RG="${SQL_RG:-AZET-RG-Hanover}"
WEBAPP_NAME="${WEBAPP_NAME:-finops0}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }

az account set --subscription "$SUBSCRIPTION_ID"

log "Ensuring AllowAzureServices on $SQL_SERVER ..."
az sql server firewall-rule create \
  --resource-group "$SQL_RG" \
  --server "$SQL_SERVER" \
  --name AllowAzureServices-FinOps \
  --start-ip-address 0.0.0.0 \
  --end-ip-address 0.0.0.0 \
  --output none 2>/dev/null || true

OUTBOUND=$(az webapp show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --query outboundIpAddresses -o tsv 2>/dev/null || echo "")

if [[ -n "$OUTBOUND" ]]; then
  IFS=',' read -ra IPS <<< "$OUTBOUND"
  idx=1
  for ip in "${IPS[@]}"; do
    ip=$(echo "$ip" | xargs)
    [[ -z "$ip" ]] && continue
    rule="FinOpsApp-${idx}"
    log "Firewall rule $rule -> $ip"
    az sql server firewall-rule create \
      --resource-group "$SQL_RG" \
      --server "$SQL_SERVER" \
      --name "$rule" \
      --start-ip-address "$ip" \
      --end-ip-address "$ip" \
      --output none 2>/dev/null || true
    idx=$((idx + 1))
  done
fi

log "SQL firewall updated for $WEBAPP_NAME"
