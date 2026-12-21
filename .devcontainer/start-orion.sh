#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

mkdir -p /tmp

if ! pgrep -f '[p]ython -u worker.py' >/dev/null 2>&1; then
  nohup python -u worker.py >/tmp/orion-worker.log 2>&1 </dev/null &
fi

if ! pgrep -f '[s]treamlit run app.py' >/dev/null 2>&1; then
  nohup python -m streamlit run app.py \
    --server.address 0.0.0.0 \
    --server.port 8501 \
    --server.headless true \
    >/tmp/orion-streamlit.log 2>&1 </dev/null &
fi

echo "ORION paper services requested. Dashboard: port 8501"
