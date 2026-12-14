#!/bin/bash

set -u

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$PROJECT_DIR/backend"
FRONTEND_DIR="$PROJECT_DIR/frontend"
BACKEND_PORT=8000
FRONTEND_PORT=5173
BACKEND_PID=""
FRONTEND_PID=""
LOG_DIR="$(mktemp -d "${TMPDIR:-/tmp}/webscraper.XXXXXX")"
KEEP_LOGS=0

cleanup_process_tree() {
  local parent_pid="$1"
  local child_pid

  if ! kill -0 "$parent_pid" 2>/dev/null; then
    return
  fi

  for child_pid in $(pgrep -P "$parent_pid" 2>/dev/null || true); do
    cleanup_process_tree "$child_pid"
  done

  kill -TERM "$parent_pid" 2>/dev/null || true
}

cleanup() {
  echo
  echo "Stopping WebScraper servers..."
  [ -n "$FRONTEND_PID" ] && cleanup_process_tree "$FRONTEND_PID"
  [ -n "$BACKEND_PID" ] && cleanup_process_tree "$BACKEND_PID"
  if [ "$KEEP_LOGS" -eq 1 ]; then
    echo "Startup logs retained at: $LOG_DIR"
  else
    rm -rf "$LOG_DIR"
  fi
  echo "WebScraper stopped."
}

trap cleanup EXIT INT TERM

port_in_use() {
  lsof -tiTCP:"$1" -sTCP:LISTEN -n -P >/dev/null 2>&1
}

show_port_owner() {
  local port="$1"
  lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null || true
}

wait_for_service() {
  local name="$1"
  local url="$2"
  local expected="$3"
  local pid="$4"
  local port="$5"
  local deadline=$((SECONDS + 30))
  local response=""

  echo "Waiting for $name at $url ..."
  while [ "$SECONDS" -lt "$deadline" ]; do
    if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then
      echo "Error: $name process exited before becoming ready."
      return 1
    fi
    response="$(curl -fsS --max-time 2 "$url" 2>/dev/null || true)"
    if printf '%s' "$response" | grep -Fq "$expected"; then
      echo "$name is ready."
      return 0
    fi
    sleep 1
  done

  echo "Error: $name did not respond successfully within 30 seconds."
  show_port_owner "$port"
  return 1
}

echo "WebScraper launcher"
echo "Project: $PROJECT_DIR"

if [ ! -x "$BACKEND_DIR/.venv/bin/python" ]; then
  echo "Error: backend virtual environment not found at $BACKEND_DIR/.venv"
  echo "Create it with: python3 -m venv backend/.venv"
  exit 1
fi

if [ ! -x "$FRONTEND_DIR/node_modules/.bin/vite" ]; then
  echo "Error: frontend dependencies are not installed."
  echo "Install them with: cd frontend && npm install"
  exit 1
fi

if port_in_use "$BACKEND_PORT"; then
  echo "Backend port $BACKEND_PORT is already in use; leaving the existing process untouched."
else
  echo "Starting backend on http://127.0.0.1:$BACKEND_PORT ..."
  (
    source "$BACKEND_DIR/.venv/bin/activate" || exit 1
    cd "$BACKEND_DIR" || exit 1
    exec python -m uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT"
  ) >"$LOG_DIR/backend.log" 2>&1 &
  BACKEND_PID=$!
fi

if port_in_use "$FRONTEND_PORT"; then
  echo "Frontend port $FRONTEND_PORT is already in use; leaving the existing process untouched."
else
  echo "Starting frontend on http://127.0.0.1:$FRONTEND_PORT ..."
  (
    cd "$FRONTEND_DIR" || exit 1
    exec npm run dev -- --host 127.0.0.1 --port "$FRONTEND_PORT" --strictPort
  ) >"$LOG_DIR/frontend.log" 2>&1 &
  FRONTEND_PID=$!
fi

if ! wait_for_service "backend" "http://127.0.0.1:$BACKEND_PORT/health" '"status":"ok"' "$BACKEND_PID" "$BACKEND_PORT"; then
  KEEP_LOGS=1
  echo "--- backend.log ---"
  sed -n '1,160p' "$LOG_DIR/backend.log" 2>/dev/null || true
  exit 1
fi

if ! wait_for_service "frontend" "http://127.0.0.1:$FRONTEND_PORT/" '<div id="root">' "$FRONTEND_PID" "$FRONTEND_PORT"; then
  KEEP_LOGS=1
  echo "--- frontend.log ---"
  sed -n '1,160p' "$LOG_DIR/frontend.log" 2>/dev/null || true
  exit 1
fi

echo ""
echo "WebScraper is available at http://127.0.0.1:$FRONTEND_PORT"
echo "Backend API: http://127.0.0.1:$BACKEND_PORT"
echo "Opening the dashboard in your default browser..."
if ! open "http://127.0.0.1:$FRONTEND_PORT"; then
  echo "Warning: could not open the browser automatically. Visit http://127.0.0.1:$FRONTEND_PORT manually."
fi
echo ""
echo "Leave this window open. Press Ctrl+C to stop servers started by this launcher."
while true; do
  sleep 2
done
