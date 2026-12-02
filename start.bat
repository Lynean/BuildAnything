@echo off
rem Starts BuildAnything headless HTTP API (http://127.0.0.1:8787, OpenAPI at /docs)
rem Pass --mcp to start the streamable-HTTP MCP server on http://127.0.0.1:8788 instead.
setlocal
cd /d "%~dp0"

where uv >nul 2>nul || (echo uv isn't installed. Get it from https://docs.astral.sh/uv/ & pause & exit /b 1)

if not exist "backend\.venv\Scripts\python.exe" (
  echo Setting up the backend, first run only...
  pushd backend
  call uv sync || (popd & echo The backend setup failed. & pause & exit /b 1)
  popd
)

if "%~1"=="--mcp" (
  echo Starting BuildAnything MCP server on http://127.0.0.1:8788 ...
  pushd backend
  .venv\Scripts\python.exe -m buildanything.cli mcp --http --host 127.0.0.1 --port 8788
  set ERR=%ERRORLEVEL%
  popd
  if not "%ERR%"=="0" pause
  exit /b %ERR%
)

echo Starting BuildAnything Mission Control GUI and API on http://127.0.0.1:8787
echo OpenAPI docs: http://127.0.0.1:8787/docs
pushd backend
.venv\Scripts\python.exe -m buildanything.cli serve --host 127.0.0.1 --port 8787
set ERR=%ERRORLEVEL%
popd
if not "%ERR%"=="0" pause
exit /b %ERR%
