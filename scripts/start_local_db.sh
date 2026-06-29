#!/usr/bin/env bash
# Start local SQL Server (Docker) for development.
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required for local SQL Server. Install Docker Desktop or point .env at Azure SQL."
  exit 1
fi

# Load SQL_PASSWORD from .env when present
if [[ -f .env ]]; then
  # shellcheck disable=SC1091
  set -a && source .env && set +a
fi

export SQL_PASSWORD="${SQL_PASSWORD:-Scanner_local1}"
export SQL_PORT="${SQL_PORT:-1433}"

echo "[db] Starting local SQL Server (Azure SQL Edge) on port ${SQL_PORT}..."
docker compose up -d sqlserver

echo "[db] Waiting for SQL Server to become ready..."
for _ in $(seq 1 60); do
  if PYTHONPATH="$DIR" "$DIR/.venv/bin/python" - <<'PY' >/dev/null 2>&1
import os, pyodbc
host = os.getenv("SQL_SERVER", "127.0.0.1")
port = os.getenv("SQL_PORT", "1433")
pwd = os.getenv("SQL_PASSWORD", "Scanner_local1")
conn_str = (
    f"DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={host},{port};"
    f"UID=sa;PWD={pwd};Encrypt=no;TrustServerCertificate=yes;"
    f"Connection Timeout=5;DATABASE=master"
)
pyodbc.connect(conn_str, timeout=5).close()
PY
  then
    echo "[db] SQL Server is ready."
    exit 0
  fi
  sleep 2
done

echo "[db] ERROR: SQL Server did not become ready in time."
exit 1
