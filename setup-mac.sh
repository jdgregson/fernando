#!/bin/bash
# Mac setup for Fernando.
# Requires: Docker Desktop (with Enhanced Container Isolation enabled), Homebrew, Python 3.11+
set -e

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_DIR"

command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh"; exit 1; }
command -v docker >/dev/null || { echo "Install Docker Desktop first"; exit 1; }

echo "Installing dependencies via Homebrew..."
brew install nginx tmux openssl

echo "Creating Python venv..."
[ -d venv ] || python3 -m venv venv
source venv/bin/activate
pip install -q -r requirements.txt

echo "Configuring agent providers..."
python3 scripts/configure-providers.py

echo "Pulling SilverBullet image..."
docker pull zefhemel/silverbullet@sha256:6c36ff15f2230dbe3bca7e5d0c85a59c7dc831ce694517850ed5797775824d71

echo "Building Kasm desktop container (linux/amd64, uses Rosetta emulation)..."
python3 scripts/desktop-shares.py create
FERNANDO_COMPOSE_FILE=docker-compose.mac.yml bash scripts/desktop-compose.sh build

echo "Seeding config..."
[ -f config ] || cp config.example config

echo "Installing Fernando steering files..."
python3 scripts/migrate-steering.py

echo "Installing Jupyter custom theme..."
jupyter_custom_dst="$HOME/.jupyter/custom"
if [ -L "$jupyter_custom_dst" ]; then
    echo "  Symlink already exists, skipping."
elif [ -d "$jupyter_custom_dst" ]; then
    echo "  WARNING: $jupyter_custom_dst is a regular directory. Remove it and re-run setup to use the repo copy."
else
    mkdir -p "$HOME/.jupyter"
    ln -s "$REPO_DIR/jupyter/custom" "$jupyter_custom_dst"
    echo "  Symlinked $jupyter_custom_dst -> $REPO_DIR/jupyter/custom"
fi
instructions_dst="$HOME/.config/fernando/steering/FERNANDO.md"
legacy_link="$HOME/.config/fernando/steering/instructions.md"
if [ -L "$legacy_link" ] && [ "$(readlink "$legacy_link")" = "$REPO_DIR/instructions.md" ]; then
    unlink "$legacy_link"
fi
if [ -L "$instructions_dst" ]; then
    echo "  Symlink already exists, skipping."
elif [ -f "$instructions_dst" ]; then
    echo "  WARNING: $instructions_dst is a regular file, not a symlink. Remove it and re-run setup to use the repo copy."
else
    ln -s "$REPO_DIR/FERNANDO.md" "$instructions_dst"
    echo "  Symlinked $instructions_dst -> $REPO_DIR/FERNANDO.md"
fi

echo "Registering the shared MCP bridge..."
"$REPO_DIR/venv/bin/python" -c 'from src.services.context_templates import sync_harness_settings; sync_harness_settings()'

echo ""
echo "Done. Next steps:"
echo "  1. Enable cron + at daemons (one-time, requires sudo):"
echo "     ./scripts/mac-enable-schedulers.sh"
echo "  2. Start Fernando:"
echo "     FERNANDO_COMPOSE_FILE=docker-compose.mac.yml \\"
echo "     FERNANDO_NGINX_TEMPLATE=nginx.conf.mac.template \\"
echo "     ./scripts/start.sh -f"
