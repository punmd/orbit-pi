#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — Rclone VFS Cache Mount Helper (Ready for External SSD Expansion)
# Usage: bash rclone-mount-vfs.sh [REMOTE] [MOUNT_POINT] [CACHE_DIR]
# ==============================================================================
set -euo pipefail

REMOTE="${1:-gdrive:}"
MOUNT_POINT="${2:-/srv/orbit-pi/data/cloud/gdrive}"
CACHE_DIR="${3:-/tmp/rclone-vfs-cache}"

mkdir -p "${MOUNT_POINT}" "${CACHE_DIR}"

exec rclone mount "${REMOTE}" "${MOUNT_POINT}" \
  --vfs-cache-mode writes \
  --vfs-cache-max-size 512M \
  --vfs-cache-max-age 1h \
  --cache-dir "${CACHE_DIR}" \
  --dir-cache-time 30m \
  --buffer-size 16M \
  --allow-other
