#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"
mkdir -p /tmp

# Restart the paper worker so code updates are loaded.
if [[ -f /tmp/orion-worker.pid ]]; then
  old_pid="$(cat /tmp/orion-worker.pid 2>/dev/null || true)"
  if [[ "$old_pid" =~ ^[0-9]+$ ]] && ps -p "$old_pid" -o args= 2>/dev/null | grep -q "worker.py"; then
    kill "$old_pid" || true
  fi
fi
rm -f /tmp/orion-worker.pid
nohup python -u "$REPO_DIR/worker.py" >/tmp/orion-worker.log 2>&1 </dev/null &
echo $! >/tmp/orion-worker.pid

if [[ ! -f /tmp/orion-streamlit.pid ]] || ! ps -p "$(cat /tmp/orion-streamlit.pid 2>/dev/null || echo 0)" -o args= 2>/dev/null | grep -q "streamlit run"; then
  nohup python -m streamlit run "$REPO_DIR/app.py" \
    --server.address 0.0.0.0 \
    --server.port 8501 \
    --server.headless true \
    >/tmp/orion-streamlit.log 2>&1 </dev/null &
  echo $! >/tmp/orion-streamlit.pid
fi

echo "ORION PAPER iniciado. Dashboard na porta 8501."
