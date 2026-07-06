#!/bin/sh
# Planchette installer (macOS/Linux):
#   curl -LsSf https://raw.githubusercontent.com/shahriarshm/planchette/main/install.sh | sh
set -eu

export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
    echo "planchette: uv not found, installing it first..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi

# --force makes re-running the installer act as an upgrade
uv tool install --force planchette
uv tool update-shell || true

planchette --help >/dev/null
echo "planchette installed. Open a new shell if 'planchette' isn't found yet."
