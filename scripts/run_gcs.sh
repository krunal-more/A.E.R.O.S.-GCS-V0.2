#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
echo "Starting A.E.R.O.S. Unified GCS v0.2 at http://127.0.0.1:8765"
exec .venv/bin/uvicorn gcs_server.main:app --host 0.0.0.0 --port 8765
