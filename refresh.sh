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

LINK_HOPS=0
while [ -L "$SCRIPT_SOURCE" ]; do
  LINK_HOPS=$((LINK_HOPS + 1))
  if [ "$LINK_HOPS" -gt 40 ]; then
    echo "[ERROR] Too many symbolic link levels resolving script path." >&2
    exit 1
  fi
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
      nohup xdg-open "$1" </dev/null >/dev/null 2>&1 &
    else
      "$PY_CMD" -B -m webbrowser "$1" </dev/null >/dev/null 2>&1 || echo "[INFO] Open in browser: $1"
    fi
  else
    echo "[INFO] Headless environment detected; open in browser: $1"
  fi
}

set +e
PORT="$PORT" "$PY_CMD" -B -m server_core.launcher_probe >/dev/null 2>&1
PROBE_ERR=$?
set -e

if [ "$PROBE_ERR" -eq 3 ]; then
  echo "[ERROR] Invalid PORT value: '${PORT}'. Expected an integer between 1 and 65535." >&2
  exit 1
fi

BASE_URL="http://127.0.0.1:${PORT}"
echo "[INFO] Checking local dashboard status on ${BASE_URL} ..."

if [ "$PROBE_ERR" -eq 2 ]; then
  echo "[ERROR] 127.0.0.1:${PORT} is already in use by another process (not Antigravity Token Dashboard)." >&2
  echo "[ERROR] Please free port ${PORT} or run with PORT=<other_port> ./refresh.sh" >&2
  exit 1
elif [ "$PROBE_ERR" -eq 0 ]; then
  echo "[INFO] Local dashboard server is already running on ${BASE_URL}."
  echo "[INFO] Triggering POST /api/sync ..."
  set +e
  PORT="$PORT" "$PY_CMD" -B -m server_core.launcher_probe --sync
  SYNC_ERR=$?
  set -e
  if [ "$SYNC_ERR" -eq 0 ]; then
    open_url "${BASE_URL}/"
    exit 0
  fi
  echo "[ERROR] Failed to refresh running server via /api/sync (exit code ${SYNC_ERR})." >&2
  exit "$SYNC_ERR"
elif [ "$PROBE_ERR" -ne 10 ]; then
  echo "[ERROR] Failed to probe local port ${PORT} (exit code ${PROBE_ERR}). Check Python/TMPDIR permissions." >&2
  exit 1
fi

echo "[INFO] Collecting local Antigravity token usage data and starting server on ${BASE_URL} ..."
exec "$PY_CMD" server.py --port "$PORT" --sync-on-start --allow-missing-default-root
