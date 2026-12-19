#!/usr/bin/env bash
# Compile A.E.R.O.S. GCS Backend into a standalone closed binary (no Python source exposed)
set -euo pipefail
cd "$(dirname "$0")/.."
pip install -q pyinstaller
pyinstaller --onefile --name aeros_gcs_server   --add-data "frontend:frontend"   --add-data "config.yaml:."   gcs_server/main.py
echo "Compiled binary ready at: dist/aeros_gcs_server"
