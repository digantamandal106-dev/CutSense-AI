@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

set "VENV_PY=%ROOT%\backend\.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [CutSense AI] Backend Python virtual environment not found:
    echo   "%VENV_PY%"
    echo.
    echo Please run "%ROOT%\scripts\install_windows.bat" first.
    pause
    exit /b 1
)

echo [CutSense AI] Starting FastAPI backend on http://127.0.0.1:8000 ...
pushd "%ROOT%\backend"
"%VENV_PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
set "EXIT_CODE=%ERRORLEVEL%"
popd

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [CutSense AI] Backend exited with error code %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
