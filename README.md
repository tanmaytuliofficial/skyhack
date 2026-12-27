<div align="center">

<img src="showcase/assets/buddy_logo.png" alt="BUDDY by HackLab mascot" width="96"/>

# BUDDY by HackLab (`skyhack`)

**Local-first Windows 11 + Raspberry Pi 4 AI desk companion — voice, Dynamic Island, hand gestures, universal web vision agent, and a 3.2" smart visor.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20%2B%20Pi%204-0078D4?style=flat-square)
![UI](https://img.shields.io/badge/HUD-Frosted%20Glass%20%2B%20MediaPipe-35e0ff?style=flat-square)
![Budget](https://img.shields.io/badge/API%20Cost-Free%20Tier%20Ready-22c55e?style=flat-square)

[Give to Your AI Agent](#-give-this-repo-to-your-ai-agent) · [1-Click Setup](#-1-click-setup-no-coding) · [Build the App](#-build-the-desktop-app) · [Features](#-features) · [Raspberry Pi](#-raspberry-pi-4-visor-optional)

<br/>

<img src="showcase/assets/console_v5.png" alt="BUDDY by HackLab frosted-glass console with hand gesture deck" width="880"/>

</div>

---

## ✨ Why BUDDY?

Most voice assistants either lock you into paid subscriptions, refuse to click real websites, or steal focus from the app you're using. **BUDDY by HackLab** connects a fast **Python (`aiohttp`) Windows PC Hub** to an optional **Raspberry Pi 4 smart visor** with a multi-provider free-tier brain (Groq → NVIDIA NIM → Gemini → offline local fallback) that actually controls your desktop safely.

---

## 🤖 Give This Repo to Your AI Agent

Using **Antigravity, Claude Code, Cursor, Codex, or Windsurf**? Just paste this prompt to your agent — it handles everything using [`AGENTS.md`](AGENTS.md):

```text
Clone https://github.com/tanmaytuliofficial/skyhack.git on my Windows PC,
read AGENTS.md, set up the virtual environment and dependencies, ask me for
my name and optional free Groq / Gemini / NVIDIA NIM API keys into .env,
run the unit tests, build the standalone Desktop & Start Menu app
("BUDDY by HackLab") with BUILD_APP.bat, launch it, and verify /health.
```

> **Privacy note:** Your `.env` stays strictly local on your machine. Never commit or paste API keys into public chats or repositories.

---

## 🚀 1-Click Setup (No Coding)

1. Download or clone this repo anywhere on Windows 10/11 (e.g., `D:\BUDDY` or `Desktop\skyhack`):
   ```powershell
   git clone https://github.com/tanmaytuliofficial/skyhack.git
   cd skyhack
   ```
2. Double-click **`INSTALL_BUDDY.bat`**.
   - Auto-installs Python 3.11 via `winget` if missing
   - Creates an isolated `.venv` and installs lightweight packages (~35 MB)
   - Walks you through your name + optional free API keys (saved locally in `.env`)
   - Builds the **BUDDY by HackLab** Desktop & Start Menu app shortcut
   - Launches the standalone frosted-glass app window
3. Want to change your name or API keys later? Double-click **`RESET_KEYS.bat`**.

### Free API Keys (Optional — All Have Free Tiers)
| Provider | Used For | Get Key |
|---|---|---|
| **Groq** | Ultra-fast voice STT (`whisper-large-v3-turbo`) + intent routing (`qwen/qwen3.8-27b`) | [console.groq.com/keys](https://console.groq.com/keys) |
| **Gemini** | Live screen reader + Universal Vision Web Agent (strict JSON mode) + audio fallback | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| **NVIDIA NIM** | Free backup chat (`qwen/qwen4-35b-a3b`) + vision VL fallback | [build.nvidia.com](https://build.nvidia.com) |

---

## 🖥️ Build the Desktop App

`INSTALL_BUDDY.bat` runs this automatically, or run it manually anytime:

```cmd
BUILD_APP.bat
```

This creates a standalone **BUDDY by HackLab** app shortcut (with the mascot `.ico` icon, zero console window, Chrome/Edge `--app=` window at `1366×768`) in **both**:
- **Desktop:** `BUDDY by HackLab.lnk`
- **Start Menu:** searchable by typing `BUDDY`

Under the hood, `LAUNCH_BUDDY.ps1` boots `pc.main` silently via `pythonw.exe`, waits for `http://127.0.0.1:9000/health`, and opens the cache-busted HUD window.

---

## 🎯 Features

- **Dynamic Island Voice Overlay + Hold `Caps Lock` (`0.3s`)** — Pure-black top-center floating pill (4× supersampled PIL anti-aliasing, animated mascot, 7 real voice-reactive bars, drag-to-move, tiny `×` close button). Hold `Caps Lock` for `0.3s` from *any* app for continuous always-on listening; normal quick Caps taps still work.
- **Universal Vision Web Agent** — Understands arbitrary websites from live screenshots with strict JSON mode + tolerant parser + multi-model fallback. Say `"on this page ..."` or `"search here for ..."`. Pauses before sensitive actions (`Pay`, `Checkout`, `Delete`, `Send`) unless explicitly requested.
- **Active-Window Smart Actions** — `"enter"`, `"send"` / `"bhej de"`, `"paste and send"`, and `"type ..."` act on your **active foreground app** (Antigravity, VS Code, Terminal, Discord, ChatGPT, WhatsApp, Gmail uses `Ctrl+Enter`). Background WhatsApp tabs never hijack your typing.
- **Instant Shortcuts & Workflows** — `"new repo"` → `github.com/new`, `"new doc"` / `"new sheet"` / `"new slide"`, stateful WhatsApp Web chat/draft/send with tab reuse, `"paste screenshot"` (real Win32 `CF_DIB` image paste!), `"polish clipboard"`, `"draft reply"`, `"explain this error"`, `"my briefing"`, 0 ms safe math/unit converter, and async timers.
- **Hand-Gesture Deck (MediaPipe in browser)** — Point with index finger (cursor), hover `0.65s` to click (no pinching needed), pinch + vertical drag on volume/brightness dials, open palm (`0.7s`) listen, fist (`0.7s`) stop, peace sign switch PC/Pi panel, thumbs up play/pause.
- **Self-Learning Voice & Auto-Undo** — Say `"no"` / `"nahi"` / `"wrong"` to reverse the last action and teach Buddy the right contact name (persisted locally in SQLite).
- **Workspace Modes** — `Developer Mode`, `Recording Mode`, `Focus Mode`, `Desk Clock`, and `Normal Mode`.
- **Interactive Showcase Site** — Visit `http://127.0.0.1:9000/showcase/` once running.

<table>
  <tr>
    <td align="center"><img src="showcase/assets/visor_hud.png" alt="Raspberry Pi 3.2-inch visor HUD" width="320"/><br/><sub>3.2" Raspberry Pi smart visor HUD</sub></td>
    <td align="center"><img src="showcase/assets/desk_bot.jpg" alt="Physical Raspberry Pi desk companion" width="320"/><br/><sub>Physical desk-bot hardware build</sub></td>
  </tr>
</table>

---

## 📖 Voice Command Cheat Sheet

| Say | What Happens |
|---|---|
| `Hold Caps Lock 0.3s` | Toggle continuous always-on Dynamic Island listening |
| `open youtube` / `play <song>` | Reuses/opens tab, searches & plays in YouTube |
| `new repo` / `new doc` / `new sheet` | Opens `github.com/new`, `docs.new`, `sheets.new` instantly |
| `on this page <goal>` | Universal Vision Web Agent executes up to 5 safe steps |
| `open chat <name>` → `type <msg>` → `bhej de` | WhatsApp Web flow (never auto-sends without `"bhej de"` / `"send"`) |
| `send` / `bhej de` / `enter` | Sends/submits inside your **current active app** (`Ctrl+Enter` in Gmail) |
| `screenshot` / `paste screenshot` | Saves + copies image as `CF_DIB`, or pastes recent screenshot (`<120s`) |
| `yahaan paste kar` / `paste and send` | Pastes clipboard (and sends only when you explicitly say `"and send"`) |
| `read my screen` / `explain this error` | Live screen analysis via Vision |
| `polish clipboard` / `draft reply` | Rewrites clipboard or drafts a reply safely into clipboard |
| `set timer for 5 minutes` / `15% of 2400` | Async timer with chime / 0 ms safe AST math |
| `developer mode` / `focus mode` / `recording mode` | Switches open windows & visor state |
| `no` / `nahi` / `wrong` | Auto-undoes last action and learns corrections |
| `stop` / `ruk` | Emergency stop — halts autonomous actions immediately |

---

## ⚙️ Configuration (`.env`)

Copy `.env.example` to `.env` (or let `INSTALL_BUDDY.bat` generate it).

| Variable | Default | Description |
|---|---|---|
| `BUDDY_USER_NAME` | `friend` | Name Buddy greets you by |
| `SKYDIVE_AUTH_TOKEN` | *(auto)* | Random secret token generated on first run for `/ws/pi` |
| `SKYDIVE_HOST` / `SKYDIVE_PORT` | `0.0.0.0` / `9000` | PC Hub bind host & port |
| `SKYDIVE_PC_IP` | `127.0.0.1` | LAN IP used by the optional Raspberry Pi node |
| `SKYDIVE_ROOT` | `.` | Root folder for logs, SQLite memory, screenshots, and caches |
| `SKYDIVE_APPROVED_DIRS` | *(repo)* | Semicolon-separated allowlist for `FileAgent` |
| `SKYDIVE_CLOUD_PROVIDER` | `none` | `groq` or `none` |
| `SKYDIVE_CLOUD_API_KEY` | *(blank)* | Groq API key (optional) |
| `SKYDIVE_GEMINI_API_KEY` | *(blank)* | Gemini API key (optional, enables Vision Web Agent) |
| `SKYDIVE_NVIDIA_API_KEY` | *(blank)* | NVIDIA NIM API key (optional backup) |

---

## 🍓 Raspberry Pi 4 Visor (Optional)

1. Copy `pi/` and `shared/` to your Pi (e.g., `~/buddy/`).
2. Run setup:
   ```bash
   cd ~/buddy/pi && chmod +x setup_pi.sh start_pi.sh && ./setup_pi.sh
   ```
3. Copy `SKYDIVE_AUTH_TOKEN` and `SKYDIVE_PC_IP` from your PC's `.env` into `~/buddy/.env`.
4. Start the 320×240 kiosk visor + USB mic node:
   ```bash
   ~/buddy/pi/start_pi.sh
   ```

---

## 🔒 Safety & Privacy

- All registered tools pass through `pc/automation/safety.py` (`SafetyGuard`) with path-traversal protection and emergency `STOP`.
- High-risk actions (`delete_file`, `shutdown_pc`, `restart_pc`, `payment`) require explicit confirmation.
- The Vision Web Agent checks Chrome foreground state and blocks `Pay`/`Checkout`/`Delete`/`Send` buttons without explicit user intent.
- `httpx` and `httpcore` loggers are silenced at `WARNING` so API keys never leak into log files.
- `.gitignore` excludes `.env`, `*.db`, `logs/`, `cache/`, `data/`, `models/`, and `dist/`.

---

## 🧪 Running Tests

```powershell
$env:PYTHONPATH = (Get-Location).Path
$env:SKYDIVE_ROOT = (Get-Location).Path
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## 📁 Repo Structure

```text
skyhack/
├── pc/               # Windows PC Hub (aiohttp backend, AI router, Vision agent, Dynamic Island, static HUD)
├── pi/               # Optional Raspberry Pi 4 visor HUD (320×240), buttons & mic node
├── shared/           # Pydantic WebSocket protocol & intent schemas
├── showcase/         # Interactive showcase web page (/showcase/)
├── tests/            # Unit tests (auth, protocol, safety, telemetry)
├── INSTALL_BUDDY.bat # 1-click Windows setup
├── BUILD_APP.bat     # Creates Desktop & Start Menu standalone app shortcuts
├── LAUNCH_BUDDY.ps1  # Zero-console app launcher
├── RESET_KEYS.bat    # Reset name & API keys
├── AGENTS.md         # Automated instructions for AI coding agents
├── requirements.txt  # Lightweight Python deps (~35 MB)
└── .env.example      # Safe config template (zero secrets)
```

---

<div align="center">

Built by **HackLab** · If BUDDY saved you time or inspired your desk setup, drop a ⭐ so others can find it!

</div>
