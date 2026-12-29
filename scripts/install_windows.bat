@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"

echo ========================================================
echo  CutSense AI - Local Windows Setup
echo ========================================================
echo Project folder: "%ROOT%"
echo.

rem 1. Check Python 3.12 (fallback to Python 3.11)
set "PY_CMD="
py -3.12 --version >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py -3.12"
) else (
    py -3.11 --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=py -3.11"
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python 3.12 or 3.11 was not found via the Windows "py" launcher.
    echo Please install Python 3.12 from https://www.python.org/downloads/windows/
    echo and check "Add python.exe to PATH" during installation.
    pause
    exit /b 1
)
echo [OK] Using Python launcher: %PY_CMD%

rem 2. Check Node.js and npm
where node >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js was not found on PATH.
    echo Please install Node.js LTS from https://nodejs.org/
    pause
    exit /b 1
)
where npm >nul 2>&1
if errorlevel 1 (
    echo [ERROR] npm was not found on PATH.
    echo Please reinstall Node.js LTS from https://nodejs.org/
    pause
    exit /b 1
)
echo [OK] Node.js and npm found.

rem 3. Check FFmpeg and FFprobe
where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo [ERROR] ffmpeg was not found on PATH.
    echo Please install FFmpeg and add its bin folder to PATH.
    echo See docs\TROUBLESHOOTING.md for Windows setup steps.
    pause
    exit /b 1
)
where ffprobe >nul 2>&1
if errorlevel 1 (
    echo [ERROR] ffprobe was not found on PATH.
    echo Please install FFmpeg full build and add its bin folder to PATH.
    pause
    exit /b 1
)
echo [OK] FFmpeg and FFprobe found.
echo.

rem 4. Create backend virtual environment
set "VENV_DIR=%ROOT%\backend\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [Step 1/4] Creating Python virtual environment...
    %PY_CMD% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo [ERROR] Failed to create backend virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [Step 1/4] Existing virtual environment found; reusing it.
)

rem 5. Install CPU-only PyTorch FIRST to avoid downloading ~2.5 GB CUDA PyTorch wheels
echo [Step 2/4] Installing CPU-only PyTorch ^(for Silero VAD on CPU^)...
"%VENV_PY%" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 (
    echo [ERROR] Failed to install CPU-only PyTorch.
    pause
    exit /b 1
)

rem 6. Install remaining backend dependencies
echo [Step 3/4] Installing backend dependencies from requirements.txt...
"%VENV_PY%" -m pip install -r "%ROOT%\backend\requirements.txt"
if errorlevel 1 (
    echo [ERROR] Failed to install backend Python dependencies.
    pause
    exit /b 1
)

rem 7. Install frontend dependencies
echo [Step 4/4] Installing frontend dependencies via npm install...
pushd "%ROOT%\frontend"
call npm install
set "NPM_ERR=%ERRORLEVEL%"
popd
if not "%NPM_ERR%"=="0" (
    echo [ERROR] Failed to install frontend npm dependencies.
    pause
    exit /b 1
)

echo.
echo ========================================================
echo  Setup complete!
echo  Start CutSense AI anytime by double-clicking:
echo    "%ROOT%\start_app.bat"
echo ========================================================
pause
exit /b 0
