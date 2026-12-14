#!/usr/bin/env bash
# OrbitPi Nightly Automated Backup (Cron 02:00 UTC+7)
# Safely backs up SQLite databases (WAL-safe via Python sqlite3.backup),
# prunes local snapshots older than 7 days, syncs to Rclone `gdrive:` if configured,
# and sends a summary alert to Telegram System Topic (Topic 2).
set -euo pipefail

ORBIT_ROOT="/srv/orbit-pi"
DATA_DIR="${ORBIT_ROOT}/data"
BACKUP_ROOT="${ORBIT_ROOT}/backups"
DATE_TAG="$(date +%Y-%m-%d)"
DEST="${BACKUP_ROOT}/${DATE_TAG}"
mkdir -p "${DEST}"

# Load Telegram credentials from 07-trading-bot/.env (never hardcoded)
TG_TOKEN=""
TG_CHAT=""
if [ -f "${ORBIT_ROOT}/07-trading-bot/.env" ]; then
  TG_TOKEN="$(grep -E '^TELEGRAM_BOT_TOKEN=' "${ORBIT_ROOT}/07-trading-bot/.env" | cut -d= -f2- | tr -d '\r')"
  TG_CHAT="$(grep -E '^TELEGRAM_CHAT_ID=' "${ORBIT_ROOT}/07-trading-bot/.env" | cut -d= -f2- | tr -d '\r')"
fi

# Safe SQLite online backup helper using Python stdlib
backup_sqlite() {
  local src="$1"
  local dst="$2"
  if [ -f "$src" ]; then
    python3 -c "import sqlite3; s=sqlite3.connect('$src'); d=sqlite3.connect('$dst'); s.backup(d); d.close(); s.close()" 2>/dev/null || cp -f "$src" "$dst"
  fi
}

backup_sqlite "${DATA_DIR}/trading/trades.sqlite" "${DEST}/trading_trades.sqlite"
backup_sqlite "${DATA_DIR}/n8n/database.sqlite" "${DEST}/n8n_database.sqlite"
backup_sqlite "${DATA_DIR}/infra/uptime-kuma/kuma.db" "${DEST}/uptime_kuma.db"

for f in "${DATA_DIR}/trading/bot_state.json" "${DATA_DIR}/trading/backtest_report.json" "${DATA_DIR}/trading/ctrader_tokens.json"; do
  [ -f "$f" ] && cp -f "$f" "${DEST}/$(basename "$f")"
done

ARCHIVE="${BACKUP_ROOT}/orbitpi-backup-${DATE_TAG}.tar.gz"
tar -czf "${ARCHIVE}" -C "${BACKUP_ROOT}" "${DATE_TAG}"
rm -rf "${DEST}"

# Keep last 7 daily archives on microSD
find "${BACKUP_ROOT}" -maxdepth 1 -name 'orbitpi-backup-*.tar.gz' -mtime +7 -delete

SIZE_KB="$(du -k "${ARCHIVE}" | awk '{print $1}')"
CLOUD_STATUS="Local เท่านั้น (ยังไม่ผูก Rclone gdrive:)"

CLOUD_FAILED=0
if command -v rclone >/dev/null 2>&1 && rclone listremotes 2>/dev/null | grep -q '^gdrive:'; then
  if rclone copy "${ARCHIVE}" "gdrive:OrbitPi-Backups/" --transfers 1 --quiet; then
    CLOUD_STATUS="ซิงก์ขึ้น Google Drive สำเร็จ ✅"
  else
    CLOUD_STATUS="ซิงก์ Google Drive ล้มเหลว ⚠️ (เก็บ Local ไว้แล้ว)"
    CLOUD_FAILED=1
  fi
fi

echo "BACKUP_OK file=$(basename "${ARCHIVE}") size_kb=${SIZE_KB} cloud=${CLOUD_STATUS}"

# Zero-Noise Ops: notify Telegram System Topic (Topic 4) ONLY if cloud sync fails or archive is unexpectedly tiny
if [ -n "${TG_TOKEN}" ] && [ -n "${TG_CHAT}" ] && { [ "${CLOUD_FAILED}" -eq 1 ] || [ "${SIZE_KB}" -lt 5 ]; }; then
  MSG="🟡 <b>ORBITPI OPS • BACKUP WARNING</b>
<i>${DATE_TAG} • 02:00 ICT</i>

<blockquote><b>Archive:</b> <code>$(basename "${ARCHIVE}")</code> (${SIZE_KB} KB)
<b>Status:</b> ${CLOUD_STATUS}</blockquote>"
  curl -sS -X POST "https://api.telegram.org/bot${TG_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${TG_CHAT}" \
    --data-urlencode "message_thread_id=4" \
    --data-urlencode "parse_mode=HTML" \
    --data-urlencode "text=${MSG}" >/dev/null || true
fi
