#!/usr/bin/env bash
set -euo pipefail

# BUDDY Raspberry Pi 4 (64-bit Bookworm / Trixie) Setup Script
sudo apt-get update
sudo apt-get install -y python3-venv python3-pip libportaudio2 libopenblas-dev chromium || \
  sudo apt-get install -y python3-venv python3-pip libportaudio2 libopenblas-dev chromium-browser

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install sounddevice numpy websockets pydantic

echo "Setup complete! Copy SKYDIVE_AUTH_TOKEN from your PC .env into .env on this Pi, then run ./start_pi.sh"
