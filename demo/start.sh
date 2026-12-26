#!/usr/bin/env bash
# Start FindBack with demo posts inside the demo container (see demo/Dockerfile).
#
#   demo/start.sh            run in the foreground (Docker)
#   demo/start.sh --detach   start in the background, wait, show the address (Codespaces)
#
# One address serves everything, as on a public site: nginx in front of the API and Streamlit.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
app="$PWD"

PORT=8600
LOG=/tmp/findback-demo.log
if [ -n "${CODESPACE_NAME:-}" ]; then
    public="https://$CODESPACE_NAME-$PORT.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
else
    public="http://localhost:$PORT"
fi

ready() { curl -fsS -o /dev/null "http://127.0.0.1:$PORT/api/v1/health" 2>/dev/null; }

show_address() {
    # A browser that blocks the new tab leaves the visitor with these lines only.
    printf '\n  FindBack is ready. To open it, hold Ctrl (Cmd on a Mac) and click this address:\n\n'
    printf '      %s\n\n' "$public"
    printf '  Then: Sign in > Use the quick demo sign-in > Sara (student). No email or password needed.\n'
    printf '  demo/README.md has a five-minute tour. Your changes disappear when the demo stops.\n\n'
}

if [ "${1:-}" = "--detach" ]; then
    if ! ready; then
        echo "Starting FindBack. This takes about a minute ..."
        nohup setsid --wait bash demo/start.sh > "$LOG" 2>&1 < /dev/null &
        for _ in $(seq 180); do
            if ready || ! kill -0 $! 2>/dev/null; then break; fi
            sleep 1
        done
    fi
    if ! ready; then
        echo "FindBack did not start. The last lines of $LOG:" >&2
        tail -n 30 "$LOG" >&2
        exit 1
    fi
    show_address
    exit 0
fi

if [ "${1:-}" != "--inside-emulators" ]; then
    cd "$(mktemp -d)"  # the emulators write their logs here
    exec node /opt/firebase-tools/lib/bin/firebase.js emulators:exec \
        --config "$app/firebase.json" --only firestore,auth --project demo-findback-dev \
        "bash $app/demo/start.sh --inside-emulators"
fi

# From here on, both emulators run and their addresses are in the environment.
export FINDBACK_ENV=dev FINDBACK_FIREBASE_PROJECT_ID=demo-findback-dev PYTHONPATH="$PWD/src"
export FINDBACK_FRONTEND_ORIGIN="$public" FINDBACK_BACKEND_PUBLIC_URL="$public"
export FINDBACK_DETECTOR_ENABLED=true FINDBACK_DETECTOR_INPUT_SIZE=640
export FINDBACK_DETECTOR_MODEL_PATH=/models/object_detection_yolox_2022nov.onnx
export FINDBACK_DETECTOR_MODEL_SHA256=c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063
# Optional: a visitor's own Gemini key, as a Codespaces secret or "docker run -e". An empty
# value means there is none.
if [ -z "${FINDBACK_GEMINI_API_KEY:-}" ]; then unset FINDBACK_GEMINI_API_KEY; fi

export PORT PUBLIC_ORIGIN="$public"
envsubst '${PORT}' < deploy/nginx.conf.template > /tmp/nginx.conf
# Codespaces' own proxy turns the browser's address into "localhost". Translate it back, so that
# FindBack's origin checks still compare with the address the visitor sees.
envsubst '${PUBLIC_ORIGIN}' < demo/origin.conf.template > /tmp/origin.conf
sed -i 's|^http {|http {\n    include /tmp/origin.conf;|; s|proxy_set_header Host $host;|&\n            proxy_set_header Origin $visitor_origin;|' /tmp/nginx.conf

pids=()
stop() { kill "${pids[@]}" 2>/dev/null || true; }
trap stop EXIT TERM INT

python -m uvicorn findback_backend.main:create_app --factory --host 127.0.0.1 --port 8000 \
    --no-proxy-headers --workers 1 --log-config deploy/uvicorn-logging.json &
pids+=($!)

host="${public#*://}"
env -u FINDBACK_GEMINI_API_KEY \
    FINDBACK_API_URL="$public" FINDBACK_API_INTERNAL_URL=http://127.0.0.1:8000 \
    python -m streamlit run src/findback_frontend/streamlit_app.py \
    --server.fileWatcherType=none --browser.serverAddress="${host%%:*}" &
pids+=($!)

for _ in $(seq 60); do
    curl -fsS -o /dev/null http://127.0.0.1:8000/api/v1/health 2>/dev/null && break
    sleep 1
done
python scripts/seed_demo_data.py --api http://127.0.0.1:8000 --origin "$public"

# Last, so that the address answers only when everything behind it does.
nginx -c /tmp/nginx.conf &
pids+=($!)
show_address

wait -n "${pids[@]}"
exit 1
