#!/usr/bin/env bash
# Delete the legacy PostgreSQL Flexible Server to stop ongoing cost.
#
# Usage:  ./deploy/04-remove-postgres.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_az
load_config
set_subscription

LEGACY_PG_SERVER="${LEGACY_PG_SERVER:-azfinops-pg-south01}"

if az postgres flexible-server show \
    --resource-group "$RESOURCE_GROUP" \
    --name "$LEGACY_PG_SERVER" >/dev/null 2>&1; then
  log "Deleting PostgreSQL Flexible Server: $LEGACY_PG_SERVER ..."
  az postgres flexible-server delete \
    --resource-group "$RESOURCE_GROUP" \
    --name "$LEGACY_PG_SERVER" \
    --yes \
    --output none
  log "PostgreSQL server deleted."
else
  log "No PostgreSQL server named $LEGACY_PG_SERVER in $RESOURCE_GROUP — nothing to delete."
fi
