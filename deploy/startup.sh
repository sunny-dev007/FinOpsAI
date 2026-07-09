#!/usr/bin/env bash
# Azure App Service startup — resolves Oryx app path, installs Azure CLI, starts uvicorn.
set -euo pipefail

# Oryx may extract the app to /tmp/<id>/ (with antenv/) or /home/site/wwwroot
resolve_app_root() {
  if [[ -f "/home/site/wwwroot/web/app.py" ]]; then
    echo "/home/site/wwwroot"
    return
  fi
  if [[ -n "${APP_PATH:-}" && -f "${APP_PATH}/web/app.py" ]]; then
    echo "$APP_PATH"
    return
  fi
  local antenv_parent
  antenv_parent="$(find /tmp /home/site/wwwroot -maxdepth 3 -type d -name antenv 2>/dev/null | head -1 || true)"
  if [[ -n "$antenv_parent" && -f "$(dirname "$antenv_parent")/web/app.py" ]]; then
    dirname "$antenv_parent"
    return
  fi
  echo "/home/site/wwwroot"
}

APP_ROOT="$(resolve_app_root)"
cd "$APP_ROOT"
export PYTHONPATH="${APP_ROOT}:${PYTHONPATH:-}"

export AZURE_CONFIG_DIR="${AZURE_CONFIG_DIR:-/home/.azure}"
export HOME="${HOME:-/home}"
mkdir -p "$AZURE_CONFIG_DIR" /home/.IdentityService /home/site/data/finops-sessions 2>/dev/null || true

AZ_CLI_DIR="/home/.azure-cli"
if [[ ! -x "$AZ_CLI_DIR/bin/az" ]]; then
  (
    curl -sL https://aka.ms/InstallAzureCli \
      | bash -s -- -y -b "$AZ_CLI_DIR" </dev/null \
      && echo "[startup] Azure CLI installed" \
      || echo "[startup] WARNING: Azure CLI install failed"
  ) &
fi
export PATH="$AZ_CLI_DIR/bin:$PATH"

PORT="${PORT:-8000}"
PYTHON_BIN="python"
if [[ -x "$APP_ROOT/antenv/bin/python" ]]; then
  PYTHON_BIN="$APP_ROOT/antenv/bin/python"
elif [[ -x "/home/site/wwwroot/antenv/bin/python" ]]; then
  PYTHON_BIN="/home/site/wwwroot/antenv/bin/python"
fi

if ! "$PYTHON_BIN" -c "import uvicorn" 2>/dev/null; then
  echo "[startup] Installing Python dependencies (first boot, ~3-5 min)..."
  "$PYTHON_BIN" -m pip install --upgrade pip >/dev/null 2>&1 || true
  "$PYTHON_BIN" -m pip install -r "$APP_ROOT/requirements.txt"
fi

echo "[startup] App root: $APP_ROOT"
echo "[startup] Python: $PYTHON_BIN"
echo "[startup] Starting uvicorn on 0.0.0.0:$PORT ..."
exec "$PYTHON_BIN" -m uvicorn web.app:app \
  --host 0.0.0.0 \
  --port "$PORT" \
  --log-level info \
  --timeout-keep-alive 120
