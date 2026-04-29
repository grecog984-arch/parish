@echo off
setlocal
cd /d "%~dp0"

set "BUNDLED_PY=C:\Users\igor\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"

if exist "%BUNDLED_PY%" (
  start "" http://127.0.0.1:8787
  "%BUNDLED_PY%" app.py
  goto :eof
)

where py >nul 2>nul
if %errorlevel%==0 (
  start "" http://127.0.0.1:8787
  py -3 app.py
  goto :eof
)

where python >nul 2>nul
if %errorlevel%==0 (
  start "" http://127.0.0.1:8787
  python app.py
  goto :eof
)

echo Python 3 not found. Install Python or edit start.bat with the correct path.
pause
