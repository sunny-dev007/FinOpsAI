#!/usr/bin/env bash
# Full deployment: provision infrastructure + deploy application.
#
# Usage:
#   ./deploy/deploy.sh              # provision (if needed) + deploy app
#   ./deploy/deploy.sh --app-only   # skip infra, redeploy code only
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_ONLY=false

for arg in "$@"; do
  case "$arg" in
    --app-only) APP_ONLY=true ;;
    -h|--help)
      echo "Usage: $0 [--app-only]"
      exit 0
      ;;
  esac
done

echo ""
echo "  Azure FinOps Scanner — Full Deployment"
echo "  ======================================"
echo ""

if [[ "$APP_ONLY" == "false" ]]; then
  bash "$SCRIPT_DIR/01-provision-infra.sh"
fi

bash "$SCRIPT_DIR/02-deploy-app.sh"
