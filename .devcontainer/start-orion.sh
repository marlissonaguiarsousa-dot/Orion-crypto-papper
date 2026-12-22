#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"
mkdir -p /tmp

service_running() {
  local pid_file="$1"
  local match="$2"
  if [[ -f "$pid_file" ]]; then
    local pid
    pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && ps -p "$pid" -o args= 2>/dev/null | grep -q "$match"; then
      return 0
    fi
  fi
  return 1
}

if ! service_running /tmp/orion-worker.pid "worker.py"; then
  nohup python -u "$REPO_DIR/worker.py" >/tmp/orion-worker.log 2>&1 </dev/null &
  echo $! >/tmp/orion-worker.pid
fi

if ! service_running /tmp/orion-streamlit.pid "streamlit run app.py"; then
  nohup python -m streamlit run "$REPO_DIR/app.py" \
    --server.address 0.0.0.0 \
    --server.port 8501 \
    --server.headless true \
    >/tmp/orion-streamlit.log 2>&1 </dev/null &
  echo $! >/tmp/orion-streamlit.pid
fi

echo "ORION PAPER iniciado. Dashboard na porta 8501."
