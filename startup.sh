#!/usr/bin/env bash
# Start Bloggy: install deps, build the web shell if needed, set up on first run, serve.
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
  echo "Bloggy needs uv: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi

echo "→ Installing Python dependencies"
uv sync --extra dev --quiet

needs_build=0
if [ ! -f web/dist/index.html ]; then
  needs_build=1
elif find web/src web/index.html web/package.json web/vite.config.ts \
    -newer web/dist/index.html -print -quit 2>/dev/null | grep -q .; then
  needs_build=1
fi

if [ "$needs_build" -eq 1 ]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "Bloggy needs Node.js/npm to build the web UI." >&2
    exit 1
  fi
  if [ ! -d web/node_modules ]; then
    echo "→ Installing web dependencies"
    (cd web && npm install --silent)
  fi
  echo "→ Building the web shell"
  (cd web && npm run build --silent)
fi

home="${BLOGGY_HOME:-$HOME/.bloggy}"
if [ ! -f "$home/config.json" ]; then
  echo "→ First run: setting up Bloggy"
  uv run bloggy init --no-start
fi

echo "→ Starting the daemon (Ctrl+C to stop)"
exec uv run bloggy serve
