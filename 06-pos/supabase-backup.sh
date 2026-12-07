#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — Supabase POS Keep-Alive (Prevents 7-Day Free Tier Auto-Pause)
#           & Daily Local JSON Snapshot Backup to /srv/orbit-pi/data/
# Scheduled on Pi 4 via cron at 02:15 ICT (15 2 * * *)
# ==============================================================================
set -euo pipefail

ENV_FILE="${POS_ENV_FILE:-/srv/orbit-pi/06-pos-family/.env}"
BACKUP_DIR="${POS_BACKUP_DIR:-/srv/orbit-pi/data/pos-supabase-backups}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

SUPABASE_URL="${NEXT_PUBLIC_SUPABASE_URL:-${SUPABASE_URL:-}}"
SUPABASE_KEY="${NEXT_PUBLIC_SUPABASE_ANON_KEY:-${SUPABASE_ANON_KEY:-}}"

if [ -z "$SUPABASE_URL" ] || [ -z "$SUPABASE_KEY" ]; then
  echo "[ERROR] Missing NEXT_PUBLIC_SUPABASE_URL or NEXT_PUBLIC_SUPABASE_ANON_KEY" >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT_FILE="${BACKUP_DIR}/pos-supabase-${STAMP}.json"

python3 - "$SUPABASE_URL" "$SUPABASE_KEY" "$OUT_FILE" << 'PYEOF'
import json, sys, urllib.request
from datetime import datetime, timezone, timedelta

url_base, api_key, out_file = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
headers = {
    "apikey": api_key,
    "Authorization": f"Bearer {api_key}",
    "Accept": "application/json",
}

def fetch(path: str):
    req = urllib.request.Request(f"{url_base}/rest/v1/{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))

shop_settings = fetch("shop_settings?select=*")
transactions = fetch("transactions?select=*&order=created_at.desc&limit=5000")

bkk = timezone(timedelta(hours=7))
payload = {
    "backup_at_ict": datetime.now(bkk).isoformat(),
    "source": "supabase-keepalive-backup",
    "shop_settings_count": len(shop_settings),
    "transactions_count": len(transactions),
    "shop_settings": shop_settings,
    "transactions": transactions,
}
with open(out_file, "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False, indent=2)

print(f"[OK] Supabase Keep-Alive & Backup saved: {out_file} ({len(transactions)} transactions)")
PYEOF

# Prune old snapshots to protect microSD
find "$BACKUP_DIR" -name "pos-supabase-*.json" -type f -mtime +"$RETENTION_DAYS" -delete || true
