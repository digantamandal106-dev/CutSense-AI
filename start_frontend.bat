@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

if not exist "%ROOT%\frontend\node_modules" (
    echo [CutSense AI] Frontend dependencies not found:
    echo   "%ROOT%\frontend\node_modules"
    echo.
    echo Please run "%ROOT%\scripts\install_windows.bat" first.
    pause
    exit /b 1
)

echo [CutSense AI] Starting React/Vite frontend on http://localhost:5173 ...
pushd "%ROOT%\frontend"
call npm run dev -- --host localhost --port 5173
set "EXIT_CODE=%ERRORLEVEL%"
popd

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [CutSense AI] Frontend exited with error code %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
