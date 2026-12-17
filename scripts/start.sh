#!/bin/bash

unset WERKZEUG_RUN_MAIN WERKZEUG_SERVER_FD

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"

NGINX_BIN=$(PATH="$PATH:/usr/sbin" command -v nginx) || { printf '%s\n' 'nginx was not found in PATH' >&2; exit 1; }

if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

source venv/bin/activate

echo "Checking dependencies..."
pip install -q -r requirements.txt

NGINX_HOST=127.0.0.1
NGINX_PORT=8080
FLASK_PORT=5000
ALLOWED_ORIGINS="http://localhost:8080"
if [ -f config ]; then
    while IFS='=' read -r key value; do
        [[ "$key" =~ ^#.*$ || -z "$key" ]] && continue
        case "$key" in
            NGINX_HOST) NGINX_HOST="$value" ;;
            NGINX_PORT) NGINX_PORT="$value" ;;
            FLASK_PORT) FLASK_PORT="$value" ;;
            ALLOWED_ORIGINS) ALLOWED_ORIGINS="$value" ;;
        esac
    done < config
fi

NGINX_HOST=${NGINX_HOST:-127.0.0.1}
NGINX_PORT=${NGINX_PORT:-8080}
FLASK_PORT=${FLASK_PORT:-5000}
ALLOWED_ORIGINS=${ALLOWED_ORIGINS:-http://localhost:8080}

DETACHED=true
if [[ "$1" == "-f" || "$1" == "--foreground" ]]; then
    DETACHED=false
fi

echo "Generating API key..."
API_KEY=$(openssl rand -hex 32)
echo "$API_KEY" > /tmp/fernando-api-key
chmod 600 /tmp/fernando-api-key

echo "Generating VNC password..."
VNC_PASSWORD=$(openssl rand -base64 16)
echo "$VNC_PASSWORD" > /tmp/fernando-vnc-password
chmod 600 /tmp/fernando-vnc-password
export VNC_PW="$VNC_PASSWORD"

python "$REPO_DIR/scripts/desktop-update.py" prepare --nginx-port "$NGINX_PORT" --flask-port "$FLASK_PORT" || exit 1
echo "Generating nginx configuration..."
VNC_AUTH=$(echo -n "kasm_user:$VNC_PASSWORD" | base64)

sed -e "s|{{NGINX_HOST}}|$NGINX_HOST|g" \
    -e "s|{{NGINX_PORT}}|$NGINX_PORT|g" \
    -e "s|{{FLASK_PORT}}|$FLASK_PORT|g" \
    -e "s|{{JUPYTER_PORT}}|9999|g" \
    -e "s|{{ALLOWED_ORIGINS}}|$ALLOWED_ORIGINS|g" \
    -e "s|{{VNC_AUTH}}|$VNC_AUTH|g" \
    -e "s|{{API_KEY}}|$(cat /tmp/fernando-api-key 2>/dev/null)|g" \
    "${FERNANDO_NGINX_TEMPLATE:-nginx.conf.template}" > nginx.conf
chmod 600 nginx.conf

mkdir -p "$REPO_DIR/data/desktop"

mkdir -p "$REPO_DIR/data/notebooks"

mkdir -p "$REPO_DIR/data/jupyter"

if [ "$(uname)" != "Darwin" ] && ! pgrep -u "$USER" crond > /dev/null 2>&1; then
    crond 2>/dev/null || /usr/sbin/crond 2>/dev/null
fi

echo "Stopping any existing Fernando processes..."
pkill -TERM -f "run_fernando.py" 2>/dev/null
sleep 1
pkill -0 -f "run_fernando.py" 2>/dev/null && pkill -9 -f "run_fernando.py" 2>/dev/null
pkill -TERM -f "tmux attach-session" 2>/dev/null
sleep 1
pkill -9 -f "tmux attach-session" 2>/dev/null
tmux set-option -s default-shell /bin/bash 2>/dev/null || true
"$NGINX_BIN" -c "$REPO_DIR/nginx.conf" -s quit 2>/dev/null
pkill nginx 2>/dev/null
sleep 1
"$NGINX_BIN" -c "$REPO_DIR/nginx.conf" || exit 1

FERNANDO_NGINX_BIN="$NGINX_BIN" python "$REPO_DIR/scripts/desktop-update.py" start || exit 1

if [[ "${1:-}" == "--infrastructure" ]]; then
    : > /tmp/fernando-flask.log
    chmod 600 /tmp/fernando-flask.log
    exit 0
fi

echo "Starting Flask application on port $FLASK_PORT..."
if [ "$DETACHED" = true ]; then
    python run_fernando.py > /tmp/fernando-flask.log 2>&1 &
    FLASK_PID=$!
    echo "Flask started in background (PID: $FLASK_PID)"
    echo "Access at http://localhost:$NGINX_PORT"
    echo "Logs: tail -f /tmp/fernando-flask.log"
else
    trap 'python "$REPO_DIR/scripts/desktop-update.py" cancel' EXIT
    echo "Access at http://localhost:$NGINX_PORT"
    echo "Logs: tail -f /tmp/fernando-flask.log"
    python -u run_fernando.py 2>&1 | tee /tmp/fernando-flask.log | python -u scripts/color_logs.py
fi
