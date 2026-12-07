#!/bin/zsh
# Double-click to work on the Craftwerk DSM (Mac):
# sets up Python the first time, gets the latest version from GitHub, opens VS Code.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Setting up the Python environment (first time only, takes a minute)..."
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt || exit 1
fi
git pull --ff-only || echo "!! Could not pull (local changes or no connection). Opening the local version."
open -a "Visual Studio Code" . DSM_mart_update.ipynb
