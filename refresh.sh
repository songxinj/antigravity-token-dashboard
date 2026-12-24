#!/usr/bin/env bash
if [ -z "${BASH_VERSION:-}" ] && command -v bash >/dev/null 2>&1; then
  exec bash "$0" "$@"
fi
set -eu
if [ -n "${BASH_VERSION:-}" ]; then
  set -o pipefail
  eval 'SCRIPT_SOURCE="${BASH_SOURCE[0]}"'
else
  SCRIPT_SOURCE="$0"
fi

while [ -L "$SCRIPT_SOURCE" ]; do
  LINK_DIR="$(cd -P -- "$(dirname -- "$SCRIPT_SOURCE")" && pwd)"
  LINK_TARGET="$(readlink -- "$SCRIPT_SOURCE" 2>/dev/null || readlink "$SCRIPT_SOURCE")"
  case "$LINK_TARGET" in
    /*) SCRIPT_SOURCE="$LINK_TARGET" ;;
    *) SCRIPT_SOURCE="$LINK_DIR/$LINK_TARGET" ;;
  esac
done
SCRIPT_DIR="$(cd -P -- "$(dirname -- "$SCRIPT_SOURCE")" && pwd)"
cd "$SCRIPT_DIR"

PY_CMD=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -B -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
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
  os_name="$(uname -s 2>/dev/null || echo unknown)"
  if [ "$os_name" = "Darwin" ] && command -v open >/dev/null 2>&1; then
    open "$1" </dev/null >/dev/null 2>&1 || true
  elif [ -n "${WSL_DISTRO_NAME:-}" ] || [ -n "${WSL_INTEROP:-}" ]; then
    if command -v wslview >/dev/null 2>&1; then
      wslview "$1" </dev/null >/dev/null 2>&1 || true
    elif command -v explorer.exe >/dev/null 2>&1; then
      explorer.exe "$1" </dev/null >/dev/null 2>&1 || true
    else
      echo "[INFO] Open in browser: $1"
    fi
  elif command -v cygstart >/dev/null 2>&1; then
    cygstart "$1" </dev/null >/dev/null 2>&1 || true
  elif case "$os_name" in MINGW*|MSYS*|CYGWIN*) true ;; *) false ;; esac; then
    "$PY_CMD" -B -m webbrowser "$1" </dev/null >/dev/null 2>&1 || echo "[INFO] Open in browser: $1"
  elif [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
    if command -v xdg-open >/dev/null 2>&1; then
      xdg-open "$1" </dev/null >/dev/null 2>&1 &
    else
      "$PY_CMD" -B -m webbrowser "$1" </dev/null >/dev/null 2>&1 || echo "[INFO] Open in browser: $1"
    fi
  else
    echo "[INFO] Headless environment detected; open in browser: $1"
  fi
}

echo "[INFO] Checking local dashboard status on ${BASE_URL} ..."
set +e
"$PY_CMD" -B - "$PORT" <<'PY' >/dev/null 2>&1
import http.client as h
import json
import socket
import sys

raw_port = sys.argv[1]
if not (raw_port.isascii() and raw_port.isdigit() and not raw_port.startswith('0')):
    sys.exit(3)
p = int(raw_port)
if not (1 <= p <= 65535):
    sys.exit(3)

c = h.HTTPConnection('127.0.0.1', p, timeout=0.5)
try:
    c.connect()
    connected = True
except OSError:
    connected = False

if connected:
    try:
        c.sock.settimeout(2.0)
        c.request('GET', '/api/health')
        r = c.getresponse()
        body = r.read(4096)
        d = json.loads(body.decode('utf-8')) if r.status == 200 else {}
        if r.status == 200 and d.get('ok') is True and d.get('app')=='antigravity-token-dashboard':
            sys.exit(0)
        sys.exit(2)
    except SystemExit:
        raise
    except Exception:
        sys.exit(2)
    finally:
        c.close()
c.close()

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
sys.exit(10)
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
    "$PY_CMD" -B -c "import sys,json,http.client as h; c=h.HTTPConnection('127.0.0.1',int(sys.argv[1]),timeout=180); c.request('POST','/api/sync',b'',{'Content-Length':'0','Content-Type':'application/json'}); r=c.getresponse(); raw=r.read(1048576); st=r.status; c.close(); d=(json.loads(raw.decode('utf-8','replace')) if st in (200,422) else {}); empty_def=(st==422 and d.get('code')=='MISSING_DEFAULT_ROOT'); print('[INFO] /api/sync HTTP 200 (mode={0}, records={1}, elapsed={2}ms, cache={3}/{4})'.format(d.get('mode','incremental'), d.get('records','?'), d.get('elapsed_ms', d.get('duration_ms','?')), d.get('cache_hits','?'), d.get('cache_misses','?'))) if st==200 else (print('[INFO] No local Antigravity conversation directory detected yet; opening dashboard in empty mode.') if empty_def else print('[INFO] /api/sync HTTP {0}'.format(st))); sys.exit(0 if (st==200 or empty_def) else (2 if st==409 else 1))" "$PORT"
    err=$?
    set -e
    if [ "$err" -eq 0 ]; then
      open_url "${BASE_URL}/"
      exit 0
    elif [ "$err" -eq 2 ] && [ "$attempt" -lt 4 ]; then
      echo "[INFO] Sync already in progress, waiting 0.5s before retry (${attempt}/3)..."
      sleep 0.5 2>/dev/null || sleep 1
      continue
    elif [ "$err" -eq 2 ]; then
      echo "[INFO] Sync still in progress on server; opening dashboard."
      open_url "${BASE_URL}/"
      exit 0
    else
      echo "[ERROR] Failed to refresh running server via /api/sync (exit code ${err})." >&2
      exit "$err"
    fi
  done
elif [ "$PROBE_ERR" -ne 10 ]; then
  echo "[ERROR] Failed to probe local port ${PORT} (exit code ${PROBE_ERR}). Check TMPDIR/TEMP permissions." >&2
  exit 1
fi

echo "[INFO] Collecting local Antigravity token usage data and starting server on ${BASE_URL} ..."
exec "$PY_CMD" server.py --port "$PORT" --sync-on-start --allow-missing-default-root
