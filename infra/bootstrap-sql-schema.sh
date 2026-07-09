#!/usr/bin/env bash
# Create azscan schema + tables on the shared SQL database (idempotent).
# Requires SQL_USER/SQL_PASSWORD in deploy/config.client.env (finops_app login).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
CONFIG_FILE="${CONFIG_FILE:-$PROJECT_ROOT/deploy/config.client.env}"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

[[ -f "$CONFIG_FILE" ]] || die "Missing $CONFIG_FILE"
# shellcheck disable=SC1090
source "$CONFIG_FILE"

: "${SQL_SERVER:?SQL_SERVER required}"
: "${SQL_DATABASE:?SQL_DATABASE required}"
: "${SQL_SCHEMA:?SQL_SCHEMA required}"
: "${SQL_USER:?SQL_USER required}"
: "${SQL_PASSWORD:?SQL_PASSWORD required}"

export PYTHONPATH="$PROJECT_ROOT"
export SKIP_DB_CREATE=true
export SQL_USE_MANAGED_IDENTITY=false
export SQL_HOST="${SQL_HOST:-$SQL_SERVER}"
export SQL_ENCRYPT="${SQL_ENCRYPT:-true}"

log "Bootstrapping schema '$SQL_SCHEMA' on $SQL_DATABASE ..."
"$PROJECT_ROOT/.venv/bin/python" - <<'PY'
import asyncio
from db.connection import init_db, close_db

async def main():
    await init_db()
    await close_db()

asyncio.run(main())
print("schema bootstrap ok")
PY

log "SQL schema ready."
