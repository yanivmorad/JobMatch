@echo off
rem JobMatch API server + background workers (local development).
rem Same entry point as the Dockerfile: the "src.server:app" module, run from the project root
rem (so .env, data\ and logs\ are found). Uses the project's .venv when it exists,
rem instead of whatever "uvicorn" happens to be first on PATH.
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

rem Listen address: 127.0.0.1 (this computer only) unless HOST says otherwise, from the
rem environment or from .env. Without API_TOKEN the API is open, so listening on every
rem interface would expose it (and the resume) to the whole local network.
rem HOST=0.0.0.0 = reachable from the network (then set API_TOKEN too).
rem Docker/Render ignore HOST: the Dockerfile CMD always listens on 0.0.0.0.
if not defined HOST if exist ".env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do if /i "%%A"=="HOST" set "HOST=%%B"
)
if not defined HOST set "HOST=127.0.0.1"

"%PY%" -m uvicorn src.server:app --reload --reload-dir src --host %HOST% --port 8000
