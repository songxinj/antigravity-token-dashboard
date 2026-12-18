#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PY_CMD=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
      PY_CMD="$cand"
      break
    fi
  fi
done

if [ -z "$PY_CMD" ]; then
  echo "[ERROR] Python 3.9+ was not found in PATH (tried 'python3' and 'python')." >&2
  exit 1
fi

PORT="${PORT:-8765}"
BASE_URL="http://127.0.0.1:${PORT}"

open_url() {
  local url="$1"
  if [ "$(uname -s)" = "Darwin" ] && command -v open >/dev/null 2>&1; then
    open "$url" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 || true
  else
    echo "[INFO] Open in browser: $url"
  fi
}

set +e
"$PY_CMD" - "$PORT" <<'PY' >/dev/null 2>&1
import http.client as h
import json
import socket
import sys

raw_port = sys.argv[1]
try:
    p = int(raw_port)
    if not (1 <= p <= 65535):
        raise ValueError()
except ValueError:
    sys.exit(3)

try:
    c = h.HTTPConnection('127.0.0.1', p, timeout=2)
    c.request('GET', '/api/health')
    r = c.getresponse()
    body = r.read()
    c.close()
    d = json.loads(body.decode('utf-8')) if r.status == 200 else {}
    if r.status == 200 and d.get('ok') is True and d.get('app')=='antigravity-token-dashboard':
        sys.exit(0)
    sys.exit(2)
except SystemExit:
    raise
except Exception:
    pass

s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        except OSError:
            pass
    else:
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except OSError:
            pass
    s.bind(('127.0.0.1', p))
except OSError:
    sys.exit(2)
finally:
    s.close()
sys.exit(1)
PY
PROBE_ERR=$?
set -e

if [ "$PROBE_ERR" -eq 3 ]; then
  echo "[ERROR] Invalid PORT value: '${PORT}'. Expected an integer between 1 and 65535." >&2
  exit 1
elif [ "$PROBE_ERR" -eq 2 ]; then
  echo "[ERROR] 127.0.0.1:${PORT} is already in use by another process (not Antigravity Token Dashboard)." >&2
  echo "[ERROR] Please free port ${PORT} or run with PORT=<other_port> ./refresh.sh" >&2
  exit 1
elif [ "$PROBE_ERR" -eq 0 ]; then
  echo "[INFO] Local dashboard server is already running on ${BASE_URL}."
  echo "[INFO] Triggering POST /api/sync ..."
  for attempt in 1 2 3 4; do
    set +e
    "$PY_CMD" -c "import sys,json,http.client as h; c=h.HTTPConnection('127.0.0.1',int(sys.argv[1]),timeout=180); c.request('POST','/api/sync',b'',{'Content-Length':'0'}); r=c.getresponse(); raw=r.read(); st=r.status; c.close(); d=(json.loads(raw.decode('utf-8','replace')) if st==200 else {}); print('[INFO] /api/sync HTTP 200 (mode={0}, records={1}, elapsed={2}ms, cache={3}/{4})'.format(d.get('mode','incremental'), d.get('records','?'), d.get('elapsed_ms', d.get('duration_ms','?')), d.get('cache_hits','?'), d.get('cache_misses','?'))) if st==200 else print('[INFO] /api/sync HTTP {0}'.format(st)); sys.exit(0 if st==200 else (2 if st==409 else 1))" "$PORT"
    err=$?
    set -e
    if [ "$err" -eq 0 ]; then
      open_url "${BASE_URL}/index.html"
      exit 0
    elif [ "$err" -eq 2 ] && [ "$attempt" -lt 4 ]; then
      echo "[INFO] Sync already in progress, waiting 2s before retry (${attempt}/3)..."
      sleep 2
      continue
    elif [ "$err" -eq 2 ]; then
      echo "[INFO] Sync still in progress on server; opening dashboard."
      open_url "${BASE_URL}/index.html"
      exit 0
    else
      echo "[ERROR] Failed to refresh running server via /api/sync (exit code ${err})." >&2
      exit "$err"
    fi
  done
fi

"$PY_CMD" collect.py
exec "$PY_CMD" server.py --port "$PORT"
