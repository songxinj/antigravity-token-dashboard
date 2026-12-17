@echo off
setlocal
cd /d "%~dp0"

set "PY_CMD="
where python >nul 2>&1
if errorlevel 1 goto try_py_launcher
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"

:try_py_launcher
if defined PY_CMD goto have_python
where py >nul 2>&1
if errorlevel 1 goto no_python
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"

:have_python
if not defined PY_CMD goto no_python

if not defined PORT set "PORT=8765"
set "BASE_URL=http://127.0.0.1:%PORT%"

%PY_CMD% -c "import sys; p=int(sys.argv[1]); sys.exit(0 if 1<=p<=65535 else 1)" "%PORT%" >nul 2>&1
if errorlevel 1 goto invalid_port

%PY_CMD% -c "import sys,json,http.client as h; c=h.HTTPConnection('127.0.0.1',int(sys.argv[1]),timeout=2); c.request('GET','/api/health'); r=c.getresponse(); body=r.read(); c.close(); d=json.loads(body.decode('utf-8')) if r.status==200 else {}; sys.exit(0 if (r.status==200 and d.get('ok') is True and d.get('app')=='antigravity-token-dashboard') else 1)" "%PORT%" >nul 2>&1
if not errorlevel 1 goto sync_running

%PY_CMD% -c "import sys,socket; s=socket.socket(socket.AF_INET,socket.SOCK_STREAM); (s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1) if hasattr(socket,'SO_EXCLUSIVEADDRUSE') else None); s.bind(('127.0.0.1',int(sys.argv[1]))); s.close()" "%PORT%" >nul 2>&1
if errorlevel 1 goto port_in_use

%PY_CMD% collect.py
set "ERR=%errorlevel%"
if not "%ERR%"=="0" goto collect_failed

%PY_CMD% server.py --port %PORT%
set "ERR=%errorlevel%"
if not "%ERR%"=="0" goto server_failed
exit /b 0

:sync_running
echo [INFO] Local dashboard server is already running on %BASE_URL%.
echo [INFO] Triggering POST /api/sync ...
set "SYNC_TRY=0"

:sync_retry_loop
set /a SYNC_TRY+=1
%PY_CMD% -c "import sys,json,http.client as h; c=h.HTTPConnection('127.0.0.1',int(sys.argv[1]),timeout=180); c.request('POST','/api/sync',b'',{'Content-Length':'0'}); r=c.getresponse(); raw=r.read(); st=r.status; c.close(); d=(json.loads(raw.decode('utf-8','replace')) if st==200 else {}); print('[INFO] /api/sync HTTP 200 (mode={0}, records={1}, elapsed={2}ms, cache={3}/{4})'.format(d.get('mode','incremental'), d.get('records','?'), d.get('elapsed_ms', d.get('duration_ms','?')), d.get('cache_hits','?'), d.get('cache_misses','?'))) if st==200 else print('[INFO] /api/sync HTTP {0}'.format(st)); sys.exit(0 if st==200 else (2 if st==409 else 1))" "%PORT%"
set "ERR=%errorlevel%"
if "%ERR%"=="0" goto open_browser
if "%ERR%"=="2" (
    if %SYNC_TRY% LSS 4 (
        echo [INFO] Sync already in progress, waiting 2s before retry ^(%SYNC_TRY%/3^)...
        %PY_CMD% -c "import time; time.sleep(2)"
        goto sync_retry_loop
    )
    echo [INFO] Sync still in progress on server; opening dashboard.
    goto open_browser
)
goto sync_failed

:open_browser
start "" "%BASE_URL%/index.html"
exit /b 0

:no_python
echo [ERROR] Python 3.9+ was not found in PATH (tried 'python' and 'py -3').
pause
exit /b 1

:invalid_port
echo [ERROR] Invalid PORT value: "%PORT%". Expected an integer between 1 and 65535.
pause
exit /b 1

:port_in_use
echo [ERROR] 127.0.0.1:%PORT% is already in use by another process (not Antigravity Token Dashboard).
echo [ERROR] Please free port %PORT% or set a different PORT environment variable (e.g. set PORT=8766).
pause
exit /b 1

:collect_failed
echo [ERROR] collect.py failed with exit code %ERR%.
pause
exit /b %ERR%

:sync_failed
echo [ERROR] Failed to refresh running server via /api/sync (exit code %ERR%).
pause
exit /b %ERR%

:server_failed
echo [ERROR] server.py exited with code %ERR%.
pause
exit /b %ERR%
