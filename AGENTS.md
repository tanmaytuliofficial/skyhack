# AGENTS.md — Automated Setup Guide for AI Coding Agents

If a user handed you this repository and asked you to **"set up Buddy on my PC and create the app"**, follow these exact steps in order. Keep everything inside the cloned repo folder and never commit or log `.env` or API keys.

## Target Environment
- OS: Windows 10 / 11 (PC Hub). Optional: Raspberry Pi 4 (3.2" SPI LCD visor node in `pi/`).
- Python: 3.10+ (3.11 recommended).

## Exact Setup Steps (run from repo root)

1. **Verify Python**
   - Run `py -3 --version` or `python --version`.
   - If missing, install via `winget install -e --id Python.Python.3.11 --scope user --accept-source-agreements --accept-package-agreements` (or tell the user to install Python 3.11+ with *Add to PATH*).

2. **Create virtual environment & install dependencies**
   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --upgrade pip
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
   *(All dependencies are lightweight ~35 MB: `aiohttp`, `pydantic`, `psutil`, `numpy`, `websockets`, `httpx`, `truststore`, `pillow`, `sounddevice`.)*

3. **Create `.env` (keep keys strictly local — never invent or commit keys)**
   - Copy `.env.example` to `.env`.
   - Ask the user for:
     - Their first name (`BUDDY_USER_NAME`)
     - Optional FREE **Groq** API key (`SKYDIVE_CLOUD_API_KEY`, set `SKYDIVE_CLOUD_PROVIDER=groq`) from https://console.groq.com/keys
     - Optional FREE **Gemini** API key (`SKYDIVE_GEMINI_API_KEY`) from https://aistudio.google.com/apikey (unlocks live screen reader + universal Vision web agent + audio fallback)
     - Optional FREE **NVIDIA NIM** API key (`SKYDIVE_NVIDIA_API_KEY`) from https://build.nvidia.com (extra free backup chat + vision model)
   - Detect the user's LAN IPv4 (for optional Raspberry Pi connection) and set `SKYDIVE_PC_IP`.
   - Set `SKYDIVE_ROOT` to the absolute repo path, and `SKYDIVE_APPROVED_DIRS` to `<repo>;%USERPROFILE%\Desktop;%USERPROFILE%\Downloads`.
   - Leave `SKYDIVE_AUTH_TOKEN` blank — `pc/config.py` auto-generates a random token on first startup.

4. **Run unit tests**
   ```powershell
   $env:PYTHONPATH = (Get-Location).Path
   $env:SKYDIVE_ROOT = (Get-Location).Path
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```
   Confirm all `23` tests pass (`OK`).

5. **Build the standalone Desktop & Start Menu app**
   ```powershell
   cmd /c BUILD_APP.bat --no-pause
   ```
   This creates `BUDDY.lnk` on the Desktop and in the Start Menu with `pc\static\buddy_logo.ico`, launching `LAUNCH_BUDDY.ps1` (hidden backend + Chrome/Edge `--app=` window).

6. **Launch & verify**
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\LAUNCH_BUDDY.ps1
   Invoke-RestMethod http://127.0.0.1:9000/health
   ```
   Expect JSON with `"status": "ok"`. Tell the user they can now:
   - Double-click **BUDDY** on their Desktop anytime
   - **Hold `Caps Lock` for `0.3s`** from any app to start continuous hands-free voice (pure-black auto-expanding Dynamic Island overlay at top center)
   - Click **CONNECT PHONE** in the HUD to pair /phone/ (https://buddy-by-hacklab.tanmaytulivlogs.workers.dev/phone/) using their local BDY-XXXX-XXXX code + 6-digit PIN
   - Open `http://127.0.0.1:9000/showcase/` for the interactive showcase

## Optional: Raspberry Pi 4 Visor Node
1. Copy `pi/` and `shared/` to the Pi (e.g. `~/buddy/`).
2. Run `cd ~/buddy/pi && chmod +x setup_pi.sh start_pi.sh && ./setup_pi.sh`.
3. Copy `SKYDIVE_AUTH_TOKEN` and `SKYDIVE_PC_IP` from the PC's `.env` into `~/buddy/.env`.
4. Run `~/buddy/pi/start_pi.sh`.

## Safety & Architecture Guardrails (do not break)
- **Never** log, echo, commit, or bundle `.env` or API keys (`httpx`/`httpcore` loggers stay at `WARNING`).
- **Never** remove `SafetyGuard` allowlists (`pc/automation/safety.py`), path traversal blocks, or confirmation checks for destructive actions (`delete_file`, `shutdown_pc`, `restart_pc`, `payment`).
- Universal Vision Web Agent (`pc/automation/vision_grounding.py` + `browser_controller.py`) must remain Chrome-foreground-locked and pause before Pay/Checkout/Delete/Send unless explicitly requested.
- Universal foreground keys (`enter`, `send` / `bhej de`, `paste and send`) act on the **active** foreground window without stealing focus to Chrome or WhatsApp.
