#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ] || [ ! -f "src/frontend-user/dist/index.html" ] || [ ! -f "src/frontend-admin/dist/index.html" ]; then
  python3 run.py --setup
fi

exec .venv/bin/python run.py "$@"
