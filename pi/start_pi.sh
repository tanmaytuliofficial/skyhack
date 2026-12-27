#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
PC_IP="${SKYDIVE_PC_IP:-127.0.0.1}"
PORT="${SKYDIVE_PORT:-9000}"

# Load optional overrides from ~/jarvis/.env
if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$ROOT_DIR/.env"
  set +a
  PC_IP="${SKYDIVE_PC_IP:-$PC_IP}"
  PORT="${SKYDIVE_PORT:-$PORT}"
fi

# Give desktop/network a moment on fresh boot
export DISPLAY="${DISPLAY:-:0}"
for _ in $(seq 1 15); do
  if [ -e /tmp/.X11-unix/X0 ]; then
    break
  fi
  sleep 1
done

# Disable X11 screen blanking / DPMS sleep so the visor NEVER freezes after 5-10 min
if command -v xset >/dev/null 2>&1; then
  xset s off >/dev/null 2>&1 || true
  xset -dpms >/dev/null 2>&1 || true
  xset s noblank >/dev/null 2>&1 || true
fi

# Kill any leftover Chromium instance so we never stack windows
pkill -9 -f chromium >/dev/null 2>&1 || true

# Launch BUDDY Visor Face HUD in Chromium kiosk mode (served live from PC Hub)
CHROME_BIN="$(command -v chromium || command -v chromium-browser || true)"
if [ -n "$CHROME_BIN" ]; then
  rm -rf /tmp/buddy_ui >/dev/null 2>&1 || true
  "$CHROME_BIN" \
    --kiosk \
    --noerrdialogs \
    --disable-infobars \
    --disable-gpu \
    --disable-gpu-compositing \
    --disable-http-cache \
    --disk-cache-size=1 \
    --user-data-dir=/tmp/buddy_ui \
    --password-store=basic \
    --window-position=0,0 \
    --window-size=320,240 \
    --force-device-scale-factor=1 \
    --autoplay-policy=no-user-gesture-required \
    "http://${PC_IP}:${PORT}/pi/?v=$(date +%s)" >/dev/null 2>&1 &
fi

# Hide mouse cursor if unclutter is installed (optional extra guarantee)
if command -v unclutter >/dev/null 2>&1; then
  unclutter -idle 0 -root >/dev/null 2>&1 &
fi

# Prevent duplicate voice_node processes
pkill -f "pi.voice.voice_node" >/dev/null 2>&1 || true

# Start Edge Voice Node (auto-reconnects forever to PC Hub)
cd "$ROOT_DIR"
exec "$SCRIPT_DIR/.venv/bin/python3" -m pi.voice.voice_node
