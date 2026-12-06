#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — Daily Rclone Cloud Backup (SD-Card Safe)
# Backs up POS snapshots, n8n data, and configs to configured rclone remote
# Cron example (02:30 daily): 30 2 * * * /path/to/05-cloud/scripts/rclone-backup.sh
# ==============================================================================
set -euo pipefail

ORBIT_DATA_DIR="${ORBIT_DATA_DIR:-/srv/orbit-pi/data}"
RCLONE_REMOTE="${RCLONE_REMOTE:-gdrive:OrbitPi-Backups}"
STAMP="$(date +%Y-%m-%d)"

if ! command -v rclone >/dev/null 2>&1; then
  echo "[ERROR] rclone is not installed. Run: curl https://rclone.org/install.sh | sudo bash"
  exit 1
fi

echo "[$(date -Iseconds)] Starting OrbitPi daily backup -> ${RCLONE_REMOTE}/${STAMP}"

# 1. Sync POS SQLite Snapshots
if [[ -d "${ORBIT_DATA_DIR}/backups/pos" ]]; then
  rclone copy "${ORBIT_DATA_DIR}/backups/pos" "${RCLONE_REMOTE}/pos" \
    --temp-dir /tmp --transfers 2 --bwlimit 5M --log-level NOTICE
fi

# 2. Sync n8n Workflows/Config (excluding large temp/cache)
if [[ -d "${ORBIT_DATA_DIR}/automation/n8n" ]]; then
  rclone copy "${ORBIT_DATA_DIR}/automation/n8n" "${RCLONE_REMOTE}/n8n/${STAMP}" \
    --exclude "binaryData/**" --exclude "*.log" \
    --temp-dir /tmp --transfers 2 --bwlimit 5M --log-level NOTICE
fi

echo "[$(date -Iseconds)] Daily backup finished."
