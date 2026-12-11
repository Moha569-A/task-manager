#!/usr/bin/env bash
# TaskFlow — one-command launcher (uses a project-local venv so it never
# pollutes whatever python3/pip happens to be active on the host, I4)
set -euo pipefail
cd "$(dirname "$0")"

VENV=".venv"
if [ ! -x "$VENV/bin/python" ]; then
  echo "Creating virtualenv in $VENV …"
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install -q -r backend/requirements.txt

echo "Starting TaskFlow on http://localhost:8000  (demo: demo@taskflow.app / demo1234)"
exec "$VENV/bin/uvicorn" backend.app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
