#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — Trigger POS SQLite Snapshot & Prune Backups Older Than 14 Days
# ==============================================================================
set -euo pipefail

POS_URL="${POS_URL:-http://127.0.0.1:8060/api/backup}"
POS_BACKUP_KEY="${POS_BACKUP_KEY:-changeme}"
BACKUP_DIR="${ORBIT_DATA_DIR:-/srv/orbit-pi/data}/backups/pos"

curl -fsS -X POST "${POS_URL}" -H "X-API-Key: ${POS_BACKUP_KEY}"
echo ""
find "${BACKUP_DIR}" -name "pos-*.sqlite" -type f -mtime +14 -delete 2>/dev/null || true
