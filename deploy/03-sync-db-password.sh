#!/usr/bin/env bash
# Reset Azure SQL admin password and sync to Web App settings.
#
# Usage:  ./deploy/03-sync-db-password.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
set_subscription

NEW_PASS="${1:-$(python3 -c "import secrets; print(secrets.token_urlsafe(18))")}"

log "Resetting SQL Server password on $SQL_SERVER ..."
az sql server update \
  --resource-group "$RESOURCE_GROUP" \
  --name "$SQL_SERVER" \
  --admin-password "$NEW_PASS" \
  --output none

log "Updating Web App settings..."
az webapp config appsettings set \
  --resource-group "$RESOURCE_GROUP" \
  --name "$WEBAPP_NAME" \
  --settings \
    SQL_USER="$SQL_ADMIN" \
    SQL_PASSWORD="$NEW_PASS" \
  --output none

SQL_PASSWORD="$NEW_PASS"
SQL_USER="$SQL_ADMIN"
save_config

log "Password synced to Web App and deploy/config.env"
