#!/bin/bash

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"

if [ -x "$REPO_DIR/venv/bin/python" ]; then
    "$REPO_DIR/venv/bin/python" "$REPO_DIR/scripts/desktop-update.py" stop || exit 1
fi

echo "Stopping Flask (graceful)..."
pkill -TERM -f "run_fernando.py"
sleep 2
pkill -0 -f "run_fernando.py" 2>/dev/null && pkill -9 -f "run_fernando.py"

echo "Stopping nginx..."
nginx -c "$REPO_DIR/nginx.conf" -s quit 2>/dev/null || pkill nginx

echo "Stopping desktop container..."
bash "$REPO_DIR/scripts/desktop-compose.sh" down

echo "Stopping kiro-cli acp processes..."
pkill -TERM -f "kiro-cli-chat acp" 2>/dev/null

echo "Stopping Jupyter..."
pkill -TERM -f "jupyter-notebook" 2>/dev/null
sleep 2
pkill -9 -f "kiro-cli-chat acp" 2>/dev/null
pkill -TERM -f "kiro-cli acp" 2>/dev/null
sleep 1
pkill -9 -f "kiro-cli acp" 2>/dev/null

echo "Reaping any remaining zombies owned by us..."
pkill -TERM -f "tmux attach-session" 2>/dev/null
sleep 1
pkill -9 -f "tmux attach-session" 2>/dev/null

echo "All services stopped."
