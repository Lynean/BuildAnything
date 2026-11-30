#!/usr/bin/env bash
# Starts BuildAnything headless HTTP API (http://127.0.0.1:8787, OpenAPI at /docs).
# Pass --mcp to start the streamable-HTTP MCP server on http://127.0.0.1:8788 instead.
set -euo pipefail
cd "$(dirname "$0")"

command -v uv >/dev/null || { echo "uv isn't installed. Get it from https://docs.astral.sh/uv/"; exit 1; }

PY=backend/.venv/bin/python
[ -x backend/.venv/Scripts/python.exe ] && PY=backend/.venv/Scripts/python.exe
if [ ! -x "$PY" ]; then
  echo "Setting up the backend, first run only..."
  (cd backend && uv sync)
  PY=backend/.venv/bin/python
  [ -x backend/.venv/Scripts/python.exe ] && PY=backend/.venv/Scripts/python.exe
fi

if [ "${1:-}" = "--mcp" ]; then
  echo "Starting BuildAnything MCP server (streamable-http) on http://127.0.0.1:8788 ..."
  cd backend && exec "../$PY" -m buildanything.cli mcp --http --host 127.0.0.1 --port 8788
fi

echo "Starting BuildAnything headless API on http://127.0.0.1:8787 (OpenAPI docs at http://127.0.0.1:8787/docs) ..."
cd backend && exec "../$PY" -m buildanything.cli serve --host 127.0.0.1 --port 8787
