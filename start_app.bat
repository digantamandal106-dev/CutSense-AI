@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

if not exist "%ROOT%\backend\.venv\Scripts\python.exe" (
    echo [CutSense AI] Backend environment is missing.
    echo Please run "%ROOT%\scripts\install_windows.bat" first.
    pause
    exit /b 1
)

if not exist "%ROOT%\frontend\node_modules" (
    echo [CutSense AI] Frontend dependencies are missing.
    echo Please run "%ROOT%\scripts\install_windows.bat" first.
    pause
    exit /b 1
)

echo [CutSense AI] Launching backend and frontend windows...
start "CutSense AI - Backend" /D "%ROOT%" cmd /k call "%ROOT%\start_backend.bat"
start "CutSense AI - Frontend" /D "%ROOT%" cmd /k call "%ROOT%\start_frontend.bat"

echo [CutSense AI] Waiting for servers to start...
ping -n 4 127.0.0.1 >nul

echo [CutSense AI] Opening http://localhost:5173 ...
start "" "http://localhost:5173"
exit /b 0
