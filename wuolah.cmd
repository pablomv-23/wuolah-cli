@echo off
setlocal
set "REPO_DIR=%~dp0"
if "%REPO_DIR:~-1%"=="\" set "REPO_DIR=%REPO_DIR:~0,-1%"

if defined PYTHONPATH (
    set "PYTHONPATH=%REPO_DIR%;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%REPO_DIR%"
)

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -m wuolah_cli %*
    exit /b %ERRORLEVEL%
)
if exist "%~dp0venv\Scripts\python.exe" (
    "%~dp0venv\Scripts\python.exe" -m wuolah_cli %*
    exit /b %ERRORLEVEL%
)
if exist "%LOCALAPPDATA%\wuolah\venv\Scripts\python.exe" (
    "%LOCALAPPDATA%\wuolah\venv\Scripts\python.exe" -m wuolah_cli %*
    exit /b %ERRORLEVEL%
)

python -c "import sys, requests; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if %ERRORLEVEL% equ 0 (
    python -m wuolah_cli %*
    exit /b %ERRORLEVEL%
)

py -3 -c "import sys, requests; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if %ERRORLEVEL% equ 0 (
    py -3 -m wuolah_cli %*
    exit /b %ERRORLEVEL%
)

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if %ERRORLEVEL% equ 0 (
    python -m wuolah_cli %*
    exit /b %ERRORLEVEL%
)

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if %ERRORLEVEL% equ 0 (
    py -3 -m wuolah_cli %*
    exit /b %ERRORLEVEL%
)

echo Error: Python >= 3.9 not found. Run install.ps1 to install dependencies. >&2
exit /b 1
