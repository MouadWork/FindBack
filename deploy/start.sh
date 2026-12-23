#!/usr/bin/env bash
# Start the API, Streamlit and nginx in one container. If one stops, all stop, so that the
# host restarts a complete app instead of keeping half of one.
set -euo pipefail

export PORT="${PORT:-10000}"
# Render sets RENDER_EXTERNAL_URL (https://<name>.onrender.com). Elsewhere, or with a custom
# domain, set FINDBACK_PUBLIC_URL.
public="${FINDBACK_PUBLIC_URL:-${RENDER_EXTERNAL_URL:-}}"
unset FINDBACK_PUBLIC_URL  # for this script only: the API refuses settings it does not know
if [ -z "$public" ]; then
    echo "FindBack cannot start: set FINDBACK_PUBLIC_URL to the public https address." >&2
    exit 1
fi
public="${public%/}"
export FINDBACK_FRONTEND_ORIGIN="$public" FINDBACK_BACKEND_PUBLIC_URL="$public"

if [ ! -r "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]; then
    echo "FindBack cannot start: GOOGLE_APPLICATION_CREDENTIALS must name a readable Firebase" \
        "service-account file (a secret file of the host, never part of the image)." >&2
    exit 1
fi
# Unsafe or missing settings stop the start here; the message names them, never their values.
python -c "from findback_backend.settings import load_settings; load_settings()"

envsubst '${PORT}' < deploy/nginx.conf.template > /tmp/nginx.conf

pids=()
stop() { kill "${pids[@]}" 2>/dev/null || true; }
trap stop EXIT TERM INT

# One worker: rate limits and the daily AI allowance are counted in the process.
python -m uvicorn findback_backend.main:create_app --factory --host 127.0.0.1 --port 8000 \
    --no-proxy-headers --workers 1 --log-config deploy/uvicorn-logging.json &
pids+=($!)

# Streamlit gets only what it needs: no key, no credential.
host="${public#https://}"
env -i PATH="$PATH" HOME=/tmp PYTHONPATH="$PYTHONPATH" PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=2 \
    FINDBACK_ENV="$FINDBACK_ENV" FINDBACK_API_URL="$public" \
    FINDBACK_API_INTERNAL_URL=http://127.0.0.1:8000 \
    python -m streamlit run src/findback_frontend/streamlit_app.py \
    --server.fileWatcherType=none --browser.serverAddress="${host%%:*}" --browser.serverPort=443 &
pids+=($!)

nginx -c /tmp/nginx.conf &
pids+=($!)

wait -n "${pids[@]}"
exit 1
