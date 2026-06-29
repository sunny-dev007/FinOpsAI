#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Azure FinOps Scanner — Web UI startup script
# Usage:  ./start_web.sh [port]   (default port: 8080)
# ─────────────────────────────────────────────────────────────────────────────
set -e
PORT=${1:-8080}
DIR="$(cd "$(dirname "$0")" && pwd)"

echo ""
echo "  ╔══════════════════════════════════════════════════════╗"
echo "  ║        Azure FinOps Scanner — Web UI                ║"
echo "  ║        Multi-Client Edition                          ║"
echo "  ╚══════════════════════════════════════════════════════╝"
echo ""

# ── Check venv ────────────────────────────────────────────────────────────────
if [ ! -f "$DIR/.venv/bin/python" ]; then
  echo "  ✗  Virtual environment not found at .venv/"
  echo "     Run:  python -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

# Load .env for SQL settings
if [ -f "$DIR/.env" ]; then
  # shellcheck disable=SC1091
  set -a && source "$DIR/.env" && set +a
fi

SQL_SERVER="${SQL_SERVER:-localhost}"

# ── Local SQL Server (Docker) ───────────────────────────────────────────────
if [[ "$SQL_SERVER" == "localhost" || "$SQL_SERVER" == "127.0.0.1" ]]; then
  if ! "$DIR/.venv/bin/python" -c "import pyodbc" 2>/dev/null; then
    echo "  ✗  pyodbc not installed — run: .venv/bin/pip install -r requirements.txt"
    exit 1
  fi

  if command -v docker >/dev/null 2>&1; then
    echo "  → Starting local SQL Server (Docker)..."
    bash "$DIR/scripts/start_local_db.sh"
    echo "  → Ensuring database schema..."
    if ! "$DIR/.venv/bin/python" "$DIR/scripts/ensure_local_db.py"; then
      echo "  ✗  Could not connect to local SQL Server."
      echo "     Check SQL_* settings in .env or install ODBC Driver 18:"
      echo "     brew tap microsoft/mssql-release https://aka.ms/mssql-release"
      echo "     brew install msodbcsql18 mssql-tools18"
      exit 1
    fi
    echo "  ✓  Local SQL Database ready"
  else
    echo "  ⚠  Docker not found — assuming SQL Server is already running on localhost:1433"
    if ! "$DIR/.venv/bin/python" "$DIR/scripts/ensure_local_db.py"; then
      echo "  ✗  Could not connect to SQL Server on localhost."
      echo "     Start Docker Desktop and re-run, or point SQL_SERVER at Azure SQL in .env"
      exit 1
    fi
    echo "  ✓  SQL Database ready"
  fi
fi

# ── Check az CLI ──────────────────────────────────────────────────────────────
if ! command -v az &>/dev/null; then
  echo "  ⚠  Azure CLI (az) not found — CLI login won't work."
  echo "     Install: https://docs.microsoft.com/cli/azure/install-azure-cli"
fi

# ── Kill any existing server on this port ────────────────────────────────────
EXISTING=$(lsof -ti tcp:$PORT 2>/dev/null || true)
if [ -n "$EXISTING" ]; then
  echo "  ⚠  Port $PORT in use — stopping existing process..."
  kill $EXISTING 2>/dev/null || true
  sleep 1
fi

echo ""
echo "  Starting server on http://localhost:$PORT"
echo "  Press Ctrl+C to stop."
echo ""

cd "$DIR"
exec .venv/bin/python -m uvicorn web.app:app \
  --host 0.0.0.0 \
  --port "$PORT" \
  --log-level warning \
  --reload
