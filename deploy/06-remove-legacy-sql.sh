#!/usr/bin/env bash
# Delete the dedicated FinOps SQL Server after migrating to shared feappserver.
#
# Usage:  ./deploy/06-remove-legacy-sql.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
set_subscription

LEGACY_SQL_SERVER="${LEGACY_SQL_SERVER:-azfinops-sql-south01}"

if az sql server show \
    --resource-group "$RESOURCE_GROUP" \
    --name "$LEGACY_SQL_SERVER" >/dev/null 2>&1; then
  log "Deleting legacy SQL Server: $LEGACY_SQL_SERVER (and all its databases)..."
  az sql server delete \
    --resource-group "$RESOURCE_GROUP" \
    --name "$LEGACY_SQL_SERVER" \
    --yes \
    --output none
  log "Legacy SQL Server deleted — ongoing SQL server cost removed."
else
  log "No legacy SQL server named $LEGACY_SQL_SERVER in $RESOURCE_GROUP."
fi
