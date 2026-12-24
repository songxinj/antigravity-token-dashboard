@echo off
setlocal DisableDelayedExpansion
set "ERRORLEVEL="
cd /d "%~dp0" 2>nul || pushd "%~dp0" || (
    echo [ERROR] Failed to enter script directory: "%~dp0"
    pause
    exit /b 1
)
title Antigravity Token Dashboard

set "WT_CHILD=0"
:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="--wt-child" set "WT_CHILD=1"
shift /1
goto parse_args
:args_done

set "PY_CMD="
python -B -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if "%errorlevel%"=="0" set "PY_CMD=python"
if defined PY_CMD goto have_python

py -3 -B -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if "%errorlevel%"=="0" set "PY_CMD=py -3"
if defined PY_CMD goto have_python

python3 -B -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if "%errorlevel%"=="0" set "PY_CMD=python3"

:have_python
if not defined PY_CMD goto no_python

if "%WT_CHILD%"=="1" goto skip_wt
if defined WT_SESSION goto skip_wt
%PY_CMD% -B -m server_core.win_terminal "%~nx0" >nul 2>&1
if "%errorlevel%"=="0" exit /b 0
:skip_wt

if not defined PORT set "PORT=8765"
if exist "server_core\launcher_probe.py" (
    %PY_CMD% -B -m server_core.launcher_probe >nul 2>&1
) else (
    %PY_CMD% -B -c "import os,sys; s=os.environ.get('PORT',''); sys.exit(10 if (s.isascii() and s.isdigit() and not s.startswith('0') and 1<=int(s)<=65535) else 3)" >nul 2>&1
)
set "ERR=%errorlevel%"
if "%ERR%"=="3" goto invalid_port
set "BASE_URL=http://127.0.0.1:%PORT%"
echo [INFO] Checking local dashboard status on %BASE_URL% ...
if "%ERR%"=="0" goto sync_running
if not "%ERR%"=="10" goto port_in_use

echo [INFO] Collecting local Antigravity token usage data and starting server on %BASE_URL% ...
%PY_CMD% server.py --port %PORT% --sync-on-start --allow-missing-default-root
set "ERR=%errorlevel%"
if not "%ERR%"=="0" goto server_failed
exit /b 0

:sync_running
echo [INFO] Local dashboard server is already running on %BASE_URL%.
echo [INFO] Triggering POST /api/sync ...
set "SYNC_TRY=0"

:sync_retry_loop
set /a SYNC_TRY+=1
%PY_CMD% -B -c "import sys,json,http.client as h; c=h.HTTPConnection('127.0.0.1',int(sys.argv[1]),timeout=180); c.request('POST','/api/sync',b'',{'Content-Length':'0','Content-Type':'application/json'}); r=c.getresponse(); raw=r.read(1048576); st=r.status; c.close(); d=(json.loads(raw.decode('utf-8','replace')) if st in (200,422) else {}); empty_def=(st==422 and d.get('code')=='MISSING_DEFAULT_ROOT'); print('[INFO] /api/sync HTTP 200 (mode={0}, records={1}, elapsed={2}ms, cache={3}/{4})'.format(d.get('mode','incremental'), d.get('records','?'), d.get('elapsed_ms', d.get('duration_ms','?')), d.get('cache_hits','?'), d.get('cache_misses','?'))) if st==200 else (print('[INFO] No local Antigravity conversation directory detected yet; opening dashboard in empty mode.') if empty_def else print('[INFO] /api/sync HTTP {0}'.format(st))); sys.exit(0 if (st==200 or empty_def) else (2 if st==409 else 1))" "%PORT%"
set "ERR=%errorlevel%"
if "%ERR%"=="0" goto open_browser
if "%ERR%"=="2" (
    if %SYNC_TRY% LSS 4 (
        echo [INFO] Sync already in progress, waiting 0.5s before retry ^(%SYNC_TRY%/3^)...
        %PY_CMD% -B -c "import time; time.sleep(0.5)"
        goto sync_retry_loop
    )
    echo [INFO] Sync still in progress on server; opening dashboard.
    goto open_browser
)
goto sync_failed

:open_browser
echo [INFO] Opening dashboard at %BASE_URL%/ ...
start "" "%BASE_URL%/"
exit /b 0

:no_python
echo [ERROR] Python 3.9+ was not found in PATH (tried 'python', 'py -3', and 'python3').
pause
exit /b 1

:invalid_port
setlocal EnableDelayedExpansion
echo [ERROR] Invalid PORT value: "!PORT!". Expected an integer between 1 and 65535.
endlocal
pause
exit /b 1

:port_in_use
echo [ERROR] 127.0.0.1:%PORT% is already in use by another process (not Antigravity Token Dashboard).
echo [ERROR] Please free port %PORT% or set a different PORT environment variable (e.g. set PORT=8766).
pause
exit /b 1

:sync_failed
echo [ERROR] Failed to refresh running server via /api/sync (exit code %ERR%).
pause
exit /b %ERR%

:server_failed
echo [ERROR] server.py exited with code %ERR%.
pause
exit /b %ERR%
