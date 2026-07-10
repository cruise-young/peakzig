#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/.venv/bin/python}"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Missing Python environment. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

if [[ ! -f "$ROOT_DIR/static/index.html" ]]; then
  npm --prefix "$ROOT_DIR/web" ci
  npm --prefix "$ROOT_DIR/web" run build
fi

cd "$ROOT_DIR"
exec "$PYTHON_BIN" server.py --host "${PEAKZIG_HOST:-127.0.0.1}" --port "${PEAKZIG_PORT:-8001}"
