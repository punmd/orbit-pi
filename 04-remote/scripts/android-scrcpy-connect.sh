#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — Wireless Android ADB & Scrcpy Helper over Tailscale
# Usage: bash android-scrcpy-connect.sh <TAILSCALE_OR_LAN_IP> [PORT=5555]
# ==============================================================================
set -euo pipefail

TARGET_IP="${1:-}"
PORT="${2:-5555}"

if [[ -z "${TARGET_IP}" ]]; then
  echo "Usage: bash $0 <ANDROID_TAILSCALE_IP> [PORT]"
  exit 1
fi

echo "Connecting ADB to ${TARGET_IP}:${PORT}..."
adb connect "${TARGET_IP}:${PORT}"
echo "Launching Scrcpy (low-bandwidth mode for remote Tailscale)..."
scrcpy -s "${TARGET_IP}:${PORT}" --video-bit-rate 2M --max-size 1080 --max-fps 30
