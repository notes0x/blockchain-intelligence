#!/usr/bin/env bash
# Start the Blockchain Intelligence Dashboard at http://localhost:5000
# Run from the dashboard/ directory OR from the project root.

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Check frontend is built
if [ ! -f "frontend/dist/index.html" ]; then
  echo "[dashboard] Building frontend…"
  cd frontend
  npm install --silent
  npm run build --silent
  cd ..
  echo "[dashboard] Frontend built."
fi

echo "[dashboard] Starting Flask on ${DASHBOARD_HOST:-127.0.0.1}:5000"
python app.py
