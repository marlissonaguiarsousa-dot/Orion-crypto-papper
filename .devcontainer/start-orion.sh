#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"
mkdir -p /tmp

stop_project_process() {
  local pid_file="$1"
  local match="$2"
  if [[ -f "$pid_file" ]]; then
    local old_pid
    old_pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [[ "$old_pid" =~ ^[0-9]+$ ]] && ps -p "$old_pid" -o args= 2>/dev/null | grep -Fq "$match"; then
      kill "$old_pid" 2>/dev/null || true
      for _ in {1..10}; do
        kill -0 "$old_pid" 2>/dev/null || break
        sleep 1
      done
      kill -9 "$old_pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file"
}

# Restart both services on every Codespace post-start, avoiding stale PID files.
stop_project_process /tmp/orion-worker.pid "worker.py"
stop_project_process /tmp/orion-streamlit.pid "streamlit run"

nohup python -u "$REPO_DIR/worker.py" >/tmp/orion-worker.log 2>&1 </dev/null &
echo $! >/tmp/orion-worker.pid

nohup python -m streamlit run "$REPO_DIR/app.py" \
  --server.address 0.0.0.0 \
  --server.port 8501 \
  --server.headless true \
  --browser.gatherUsageStats false \
  >/tmp/orion-streamlit.log 2>&1 </dev/null &
echo $! >/tmp/orion-streamlit.pid

# Give Streamlit time to bind the port; preserve logs if startup fails.
for _ in {1..30}; do
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=2).read()" >/dev/null 2>&1; then
    echo "ORION PAPER pronto: Streamlit saudável na porta 8501."
    exit 0
  fi
  sleep 1
done

echo "ERRO: Streamlit não respondeu na porta 8501. Consulte /tmp/orion-streamlit.log."
tail -n 40 /tmp/orion-streamlit.log || true
exit 1
