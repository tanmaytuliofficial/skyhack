@echo off
setlocal EnableDelayedExpansion
title BUDDY by HackLab - Windows Setup
color 0F
echo.
echo   ==============================================
echo        BUDDY by HackLab - 1-Click PC Setup
echo   ==============================================
echo.

cd /d "%~dp0"
set "ROOT=%CD%"

:: 1) Check Python (auto-install Python 3.11 via winget if missing)
set "PYCMD="
where py >nul 2>&1 && set "PYCMD=py -3"
if not defined PYCMD (
    where python >nul 2>&1 && set "PYCMD=python"
)
if not defined PYCMD (
    echo [1/5] Python not found. Installing Python 3.11 via winget...
    where winget >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Please install Python 3.11+ from https://www.python.org/downloads/
        echo         Tick "Add python.exe to PATH" during install, then re-run INSTALL_BUDDY.bat.
        pause
        exit /b 1
    )
    winget install -e --id Python.Python.3.11 --scope user --accept-source-agreements --accept-package-agreements
    if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
        set "PYCMD=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    ) else (
        echo [!] Python installed. Close this window and double-click INSTALL_BUDDY.bat again.
        pause
        exit /b 0
    )
)

echo [1/5] Using Python: %PYCMD%

:: 2) Create isolated virtual environment inside this folder
if not exist ".venv\Scripts\python.exe" (
    echo [2/5] Creating private Python workspace (.venv)...
    %PYCMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create .venv. Make sure Python 3.10+ is installed cleanly.
        pause
        exit /b 1
    )
) else (
    echo [2/5] Virtual workspace (.venv) already ready.
)

:: 3) Install lightweight dependencies (~35 MB)
echo [3/5] Installing BUDDY packages...
.venv\Scripts\python.exe -m pip install --upgrade pip --quiet
.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Package install failed. Check your internet connection and retry.
    pause
    exit /b 1
)

:: 4) Friendly 1-time personal config (.env stays strictly on YOUR PC)
echo [4/5] Personalizing your BUDDY (keys stay strictly local in .env)...
if not exist ".env" (
    echo.
    set /p USER_NAME="Your first name (Enter = friend): "
    if "!USER_NAME!"=="" set "USER_NAME=friend"
    echo.
    echo   FREE Groq key (fast voice + chat): https://console.groq.com/keys
    set /p GROQ_KEY="Paste Groq API key (Enter to skip for basic mode): "
    echo.
    echo   Optional FREE Gemini key (screen vision + web agent): https://aistudio.google.com/apikey
    set /p GEMINI_KEY="Paste Gemini API key (Enter to skip): "
    echo.
    echo   Optional FREE NVIDIA NIM key (backup AI brain): https://build.nvidia.com
    set /p NVIDIA_KEY="Paste NVIDIA NIM key (Enter to skip): "

    set "LAN_IP=127.0.0.1"
    for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.InterfaceAlias -notmatch 'Loopback|vEthernet' } | Select-Object -First 1 -ExpandProperty IPAddress)"`) do set "LAN_IP=%%I"

    set "PROVIDER=none"
    if not "!GROQ_KEY!"=="" set "PROVIDER=groq"

    (
        echo BUDDY_USER_NAME=!USER_NAME!
        echo SKYDIVE_HOST=0.0.0.0
        echo SKYDIVE_PORT=9000
        echo SKYDIVE_PC_IP=!LAN_IP!
        echo SKYDIVE_ROOT=%ROOT%
        echo SKYDIVE_APPROVED_DIRS=%ROOT%;%USERPROFILE%\Desktop;%USERPROFILE%\Downloads
        echo SKYDIVE_CLOUD_PROVIDER=!PROVIDER!
        echo SKYDIVE_CLOUD_API_KEY=!GROQ_KEY!
        echo SKYDIVE_CLOUD_MODEL=qwen/qwen3.8-27b
        echo SKYDIVE_GEMINI_API_KEY=!GEMINI_KEY!
        echo SKYDIVE_GEMINI_VISION_MODEL=gemini-flash-lite-latest
        echo SKYDIVE_NVIDIA_API_KEY=!NVIDIA_KEY!
        echo SKYDIVE_NVIDIA_CHAT_MODEL=qwen/qwen4-35b-a3b
        echo SKYDIVE_NVIDIA_VISION_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b
    ) > .env
    echo   Saved private config to .env
) else (
    echo   Existing .env found — keeping your settings. (Run RESET_KEYS.bat to change them.)
)

:: 5) Build Desktop + Start Menu standalone BUDDY app shortcuts & launch
echo [5/5] Building standalone BUDDY desktop app...
call "%ROOT%\BUILD_APP.bat" --no-pause

echo.
echo   ==============================================
echo     ALL DONE! Launching BUDDY...
echo     - Hold Caps Lock 0.3s from ANY app to talk!
echo     - Phone app pairing: http://127.0.0.1:9000/mobile/pair
echo   ==============================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\LAUNCH_BUDDY.ps1"
timeout /t 2 >nul
endlocal
