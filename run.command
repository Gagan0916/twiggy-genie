#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  if command -v python3.12 >/dev/null; then
    python3.12 -m venv .venv
  else
    python3 -m venv .venv
  fi
fi
.venv/bin/python -m pip install --require-hashes -r requirements.txt
echo "Open http://127.0.0.1:8000/ in your browser. Press Control+C to stop."
exec .venv/bin/python -m uvicorn twiggy.main:app --host 127.0.0.1 --port 8000
