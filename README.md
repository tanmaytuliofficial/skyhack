<div align="center">

<img src="showcase/assets/buddy_logo.png" alt="BUDDY by HackLab mascot" width="92"/>

# BUDDY by HackLab (`skyhack`)

**Stealth monochrome Windows 11 + Phone + Raspberry Pi 4 AI OS — continuous voice, auto-expanding Dynamic Island, 2-hand + body tracking, Air Strings, AirKeys paper keyboard, native UIA automation, and a global phone remote.**

![License](https://img.shields.io/github/license/tanmaytuliofficial/skyhack?style=flat-square&color=18181b)
![Python](https://img.shields.io/badge/Python-3.10%2B-18181b?style=flat-square&logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20%7C%20Web%20%7C%20Pi%204-27272a?style=flat-square)
![UI](https://img.shields.io/badge/HUD-Monochrome%20Cockpit%20%2B%20MediaPipe-fafafa?style=flat-square&logoColor=000000)
![Tests](https://img.shields.io/badge/Unit%20Tests-23%20passing-3f3f46?style=flat-square)
![API Cost](https://img.shields.io/badge/AI%20Stack-Free%20Tier%20Ready-52525b?style=flat-square)

[Live Website](https://buddy-by-hacklab.tanmaytulivlogs.workers.dev) · [Phone Web App](https://buddy-by-hacklab.tanmaytulivlogs.workers.dev/phone/) · [Download Windows v3.1](https://buddy-by-hacklab.tanmaytulivlogs.workers.dev/downloads/BUDDY-Windows-v3.1.zip) · [Quickstart](#-quickstart) · [Give to Your AI Agent](#-give-this-repo-to-your-ai-agent) · [Features](#-features)

<br/>

<img src="showcase/assets/buddy_hud_v3.png" alt="BUDDY by HackLab v3.1 monochrome cockpit HUD with 2H + BODY tracking" width="900"/>

</div>

<!-- TODO: record a short demo GIF showing Caps Lock voice, 2-hand Air Strings, and Phone Remote control -->

---

## ✨ Why BUDDY?

Most desktop assistants either stay locked behind paid subscriptions, refuse to click real apps, or steal focus from whatever you're typing in. **BUDDY by HackLab** pairs a lightweight **Python (`aiohttp`) Windows Hub** with a **Cloudflare global Web/Phone relay** and an optional **Raspberry Pi 4 visor** — powered by a free-tier multi-provider brain (`Groq → NVIDIA NIM → Gemini → offline fallback`) and native Windows UI Automation.

---

## 🚀 Quickstart

### Option A — Instant Download (Fastest, No Git Needed)
1. Download **[BUDDY-Windows-v3.1.zip](https://buddy-by-hacklab.tanmaytulivlogs.workers.dev/downloads/BUDDY-Windows-v3.1.zip)** (~2.6 MB) and unzip it anywhere (e.g., `D:\BUDDY`).
2. Double-click **`INSTALL_BUDDY.bat`**.
   - Auto-installs Python 3.11 via `winget` if missing
   - Creates a local `.venv` and installs lightweight dependencies (~35 MB)
   - Saves your name & optional free API keys privately in `.env`
   - Builds the standalone **`BUDDY`** Desktop & Start Menu shortcut and launches the HUD
3. Hold **`Caps Lock` (`0.3s`)** from *any* app to talk. Run **`RESET_KEYS.bat`** anytime to update keys.

### Option B — Clone from GitHub
```powershell
git clone https://github.com/tanmaytuliofficial/skyhack.git
cd skyhack
.\INSTALL_BUDDY.bat
```

### Free API Keys (Optional — All Have Free Tiers)
| Provider | Used For | Get Key |
|---|---|---|
| **Groq** | Fast voice STT (`whisper-large-v3-turbo`) + intent routing (`qwen/qwen3.8-27b`) | [console.groq.com/keys](https://console.groq.com/keys) |
| **Gemini** | Live screen vision + Universal Web Agent + natural neural TTS (`Charon`) | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| **NVIDIA NIM** | Free backup chat + vision model fallback | [build.nvidia.com](https://build.nvidia.com) |

---

## 🤖 Give This Repo to Your AI Agent

Using **Antigravity, Claude Code, Cursor, Codex, or Windsurf**? Paste this prompt and your agent will follow [`AGENTS.md`](AGENTS.md):

```text
Clone https://github.com/tanmaytuliofficial/skyhack.git on my Windows PC,
read AGENTS.md, create .venv and install requirements.txt, ask me for
my name and optional free Groq / Gemini / NVIDIA NIM API keys into .env,
run the 23 unit tests, build the standalone "BUDDY" Desktop & Start Menu
shortcut with BUILD_APP.bat, launch it, and verify http://127.0.0.1:9000/health.
```

> **Privacy:** `.env` stays strictly on your machine. Never commit or paste API keys, device codes, or PINs into public repos or chats.

---

## 🎯 Features

- **Monochrome Cockpit HUD & 2-Hand + Body Tracking** — Full-screen Black / Grey / White console with living ambient canvas, live `CPU`/`RAM` oscilloscope, rotary dials, and MediaPipe **`2 Hands + 33-pt Upper-Body Pose`** tracking (15 FPS cap, GPU→CPU fallback, camera on/off toggle, and **`2H + BODY`** ↔ **`2H ONLY`** header toggle).
- **Air Strings (Tile `14`)** — Pure Web Audio **Karplus-Strong** plucked-string instrument (zero audio files). Pinch & drag to draw up to 8 strings, use **both hands simultaneously** to draw and strum, fast-strum segment-crossing detection with `160 ms` cooldown, 2.5-octave **Sargam / pentatonic scale** (`Sa, Re, Ga, Pa, Dha`, C3–E5), finger-speed volume, glowing damped vibration, and loop record/playback.
- **AirKeys Paper Keyboard (Tile `13`)** — Turn a printed A3 ArUco keyboard **or a hand-drawn markerless sheet** (`C` calibrate 4 corners, `G` key grid overlay) into a real keyboard with `pynput` (`OFF` by default, `F8`/`T` toggle, `F9`/`Esc` instant kill), plus optional **ESP32 piezo tap** firmware and **Raspberry Pi USB HID** keyboard mode (`/dev/hidg0` with HMAC-checked `SKYDIVE_AUTH_TOKEN`).
- **Auto-Expanding Dynamic Island + Neural Voice** — Top-center floating black pill (`4×` supersampled, draggable, `×` close) that smoothly expands into a curved card to show full answers without truncation. 3-tier TTS waterfall (**Gemini `Charon` neural WAV** → **Google Translate `en-IN` MP3** → **offline Windows SAPI**) backed by a **3-layer acoustic echo guard** so BUDDY never triggers on its own voice.
- **Global Phone Remote (Cloud Relay)** — Control your PC from anywhere via **[`/phone/`](https://buddy-by-hacklab.tanmaytulivlogs.workers.dev/phone/)** over a Cloudflare Durable Object relay (`RelayRoom`). Pair using your loopback-only **unique `BDY-XXXX-XXXX` device code + 6-digit PIN** (`CONNECT PHONE` in HUD) for commands, live telemetry, remote screen view, and phone-side vs PC-side screenshots.
- **Native UIA Desktop Intelligence (`pc/automation/`)** — Persistent PowerShell `System.Windows.Automation` worker with state-bound `state_id` snapshots and `reconcile_ref` stale-click protection, `<untrusted_screen_data>` prompt-injection isolation, `32×18` luma/title diff verification, 2-strike loop-breaker, and JSONL traces (`logs/agent_traces.jsonl`).
- **Workflow Recorder ("Watch Me Once, Do It Forever")** — Say `"record workflow morning setup"`, run your commands once, say `"save workflow"`, then replay anytime via `"morning setup"` or `"run workflow morning setup"`. Saved in SQLite with step caps and `STOP` safety checks.
- **"Show Me Where" Screen Spotlight** — Ask `"show me where Settings is"` or `"highlight Save"` to draw an animated, click-through monochrome white corner-bracket box directly over your real Windows screen (UIA-first, Vision fallback — never steals focus or clicks).
- **Live Streaming Dynamic Island Captions** — Streams word-by-word `en-IN` interim captions onto the floating Dynamic Island (`BUDDY · LIVE`) and HUD voice bar while listening (zero-key fallback executes commands directly when no cloud STT key is configured; auto-muted while BUDDY speaks).
- **Smart Foreground Actions & Modes** — Hold `Caps Lock` (`0.3s`) anywhere for continuous listening. Supports YouTube autoplay, `"new repo"` / `"new doc"` / `"new sheet"`, WhatsApp Web chat/draft/send without hijacking focus, `CF_DIB` screenshot paste, `"polish clipboard"`, `"explain this error"`, `0 ms` safe math, async timers, self-learning `"no"` auto-undo, and `Developer` / `Focus` / `Record` modes.

### Visual Tour

<table>
  <tr>
    <td align="center" width="50%">
      <img src="showcase/assets/buddy_web.png" alt="BUDDY public web OS landing page" width="430"/><br/>
      <sub>Public Web OS & one-click download</sub>
    </td>
    <td align="center" width="50%">
      <img src="showcase/assets/air_strings.png" alt="Air Strings Karplus-Strong gesture instrument" width="430"/><br/>
      <sub>Air Strings — 2-hand Karplus-Strong synth (tile 14)</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="showcase/assets/airkeys_demo.png" alt="AirKeys synthetic ArUco homography debug view" width="430"/><br/>
      <sub>AirKeys — synthetic ArUco homography debug view (tile 13)</sub>
    </td>
    <td align="center" width="50%">
      <img src="showcase/assets/dynamic_island.png" alt="Expanded curved Dynamic Island speaking card" width="430"/><br/>
      <sub>Auto-expanding Dynamic Island (full-answer card)</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="showcase/assets/buddy_phone.png" alt="BUDDY clean mobile web app" width="210"/><br/>
      <sub>Clean Phone Web App (<code>/phone/</code>)</sub>
    </td>
    <td align="center" width="50%">
      <img src="showcase/assets/visor_hud.png" alt="Raspberry Pi 3.2-inch visor HUD" width="260"/>
      <img src="showcase/assets/desk_bot.jpg" alt="Physical Raspberry Pi desk bot" width="160"/><br/>
      <sub>Optional 3.2" Raspberry Pi 4 visor & desk build</sub>
    </td>
  </tr>
</table>

---

## 📖 Voice & Gesture Reference

| Input | What Happens |
|---|---|
| `Hold Caps Lock 0.3s` | Toggle continuous hands-free Dynamic Island listening from any app |
| `open youtube` / `play <song>` | Reuses/opens YouTube tab and starts playback |
| `inspect ui` / `on this page <goal>` | Reads live UIA controls or runs the Vision Web Agent (max 5 safe steps) |
| `open chat <name>` → `type <msg>` → `bhej de` | Stateful WhatsApp Web flow (never auto-sends without `"send"` / `"bhej de"`) |
| `new repo` / `new doc` / `new sheet` | Opens `github.com/new`, `docs.new`, `sheets.new` |
| `screenshot` / `paste screenshot` | Saves + copies `CF_DIB` image, or pastes recent screenshot (`<120s`) |
| `last trace` / `why did that fail` | Summarizes the latest desktop automation JSONL trace |
| `developer mode` / `focus mode` / `recording mode` | Switches desktop layout & apps |
| `no` / `nahi` / `wrong` | Auto-undoes last action and learns voice corrections |
| `record workflow <name>` → `save workflow` | Records commands into SQLite; replay by saying `<name>` or `run workflow <name>` |
| `show me where <button>` / `highlight <target>` | Draws click-through white corner-bracket spotlight on the real screen (`clear spotlight` hides) |
| `stop` / `ruk` | Emergency stop — halts active autonomous actions |

**HUD Hand Gestures (`CAMERA ON`):** Point = cursor · Hover `0.65s` = click · Pinch + vertical drag = dial (volume/brightness) · Open palm `0.7s` = listen · Fist `0.7s` = stop · Thumbs up = play/pause · Peace = switch PC/Pi panel.

> **AirKeys hardware status:** Synthetic homography, markerless 4-corner mapping, `pynput` safety logic, ESP32 serial ring buffer, and Pi HID encoding are unit-tested. Live webcam tracking runs in isolated `.venv_airkeys`; physical **ESP32 piezo** and **Pi `/dev/hidg0` USB HID** hardware have not yet been bench-tested.

---

## ⚙️ Configuration (`.env`)

Copy `.env.example` to `.env` (or let `INSTALL_BUDDY.bat` generate it). Blank tokens/codes auto-generate on first launch.

| Variable | Default | Description |
|---|---|---|
| `BUDDY_USER_NAME` | `friend` | Name BUDDY greets you by |
| `SKYDIVE_AUTH_TOKEN` | *(auto)* | Secret token authenticating `/ws/pi` and Pi HID TCP traffic |
| `BUDDY_DEVICE_CODE` | *(auto)* | Unique `BDY-XXXX-XXXX` code for pairing your phone remotely |
| `BUDDY_MOBILE_PIN` | *(auto)* | 6-digit phone remote PIN (shown only on local `CONNECT PHONE` modal) |
| `BUDDY_MOBILE_TOKEN` / `BUDDY_PC_SECRET` | *(auto)* | Local mobile auth & cloud relay secrets |
| `BUDDY_RELAY_URL` | `wss://buddy-by-hacklab.tanmaytulivlogs.workers.dev` | Cloud relay endpoint for global phone control |
| `SKYDIVE_HOST` / `SKYDIVE_PORT` | `0.0.0.0` / `9000` | PC Hub bind address & port |
| `SKYDIVE_PC_IP` | `127.0.0.1` | LAN IP for optional Raspberry Pi visor |
| `SKYDIVE_ROOT` | `.` | Root directory for logs, SQLite DB, screenshots, caches & models |
| `SKYDIVE_APPROVED_DIRS` | *(repo)* | Semicolon-separated allowlist for `FileAgent` |
| `SKYDIVE_CLOUD_PROVIDER` / `SKYDIVE_CLOUD_API_KEY` | `none` / *(blank)* | Optional Groq voice STT + chat key |
| `SKYDIVE_CLOUD_MODEL` | `qwen/qwen3.8-27b` | Groq chat/routing model |
| `SKYDIVE_GEMINI_API_KEY` / `SKYDIVE_GEMINI_VISION_MODEL` | *(blank)* / `gemini-flash-lite-latest` | Optional Gemini vision + neural TTS key |
| `SKYDIVE_NVIDIA_API_KEY` / `SKYDIVE_NVIDIA_CHAT_MODEL` / `SKYDIVE_NVIDIA_VISION_MODEL` | *(blank)* | Optional NVIDIA NIM backup models |

---

## 🍓 Raspberry Pi 4 Visor & USB HID (Optional)

```bash
# Copy pi/ and shared/ to ~/buddy/ on your Pi, copy SKYDIVE_AUTH_TOKEN & SKYDIVE_PC_IP into ~/buddy/.env
cd ~/buddy/pi && chmod +x setup_pi.sh start_pi.sh && ./setup_pi.sh
~/buddy/pi/start_pi.sh
```

For optional USB HID keyboard mode with AirKeys, see [`pi/hid/setup_usb_hid.sh`](pi/hid/setup_usb_hid.sh) and [`pi/hid/hid_key_server.py`](pi/hid/hid_key_server.py).

---

## 🔒 Safety & Privacy

- All registered tools run through `SafetyGuard` (`pc/automation/safety.py`) with path-traversal blocks and emergency `STOP`.
- Destructive actions (`delete_file`, `shutdown_pc`, `restart_pc`, `payment`) require explicit confirmation.
- `reconcile_ref` blocks stale UIA clicks if the target window changes; screen contents sent to vision models are wrapped inside `<untrusted_screen_data>`.
- `/api/phone_pair` rejects proxied/non-loopback headers so pairing codes stay strictly local.
- `httpx`/`httpcore` loggers stay at `WARNING` so API keys never leak into logs.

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
├── pc/
│   ├── agents/       # Specialized intent agents (browser, file, memory, etc.)
│   ├── ai/           # Multi-provider LLM router (Groq → NVIDIA NIM → Gemini → local)
│   ├── airkeys/      # AirKeys A3 ArUco PDF, markerless mapper, pynput, ESP32 & Pi HID client
│   ├── automation/   # NOCA-pattern UIA worker, action verifier, vision grounding, safety
│   ├── memory/       # SQLite conversation store & preferences
│   ├── mobile/       # Local mobile companion assets
│   └── static/       # Monochrome HUD, 2H + Body Pose tracking, Air Strings synth
├── pi/               # Optional Raspberry Pi 4 320×240 visor, voice node & USB HID server
├── shared/           # Pydantic WebSocket protocol & message schemas
├── showcase/         # Interactive showcase site & README visual assets
├── tests/            # 23 unit tests (airkeys, auth, protocol, safety, telemetry, v3.2 features)
├── INSTALL_BUDDY.bat # 1-click Windows setup
├── BUILD_APP.bat     # Creates standalone Desktop & Start Menu "BUDDY" shortcut
├── LAUNCH_BUDDY.ps1  # Zero-console Windows app launcher
├── RESET_KEYS.bat    # Reset name & API keys
├── START_HERE.txt    # Quick-start guide bundled in release zip
├── AGENTS.md         # Automated setup guide for AI coding agents
├── requirements.txt  # Lightweight Python deps (~35 MB)
├── LICENSE           # MIT License
└── .env.example      # Safe config template (zero secrets)
```

---

## 📄 License

Distributed under the [MIT License](LICENSE). Copyright © 2026 HackLab.

<div align="center">

Built by **HackLab** · If BUDDY inspired your desk setup, drop a ⭐ so others can find it!

</div>
