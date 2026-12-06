---
trigger: always_on
---

# OrbitPi Hardware & Deployment Constraints

- **Target Hardware:** Raspberry Pi 4 Model B (8GB RAM, `linux/arm64`, Raspberry Pi OS Lite 64-bit headless).
- **Standard Server Path:** Map all persistent paths/volumes under `/srv/orbit-pi/` (for future USB 3.0 UASP External SSD migration).
- **ARM64 Native Only:** Every `Dockerfile` and `docker-compose.yml` image must support `linux/arm64` (no x86-only binaries/MT4/MT5).
- **Container Resilience & RAM Budget (8GB):** Every service must set `restart: unless-stopped` and explicit `mem_limit` (Idle ~1.9–2.8 GB, Peak <= 5.5 GB). Keep heavy tools (e.g., Gotenberg) memory-capped or on-demand.
- **SD Card Write Wear Protection (microSD 64GB):**
  - Keep `dphys-swapfile` disabled; route system logs via `log2ram` (~256MB).
  - Every Docker service must set `logging`: `driver: "json-file"`, `max-size: "10m"`, `max-file: "3"`.
  - Mount caches, temp files, and high-frequency logs (e.g., DNS query logs) on `tmpfs`.
  - Enable auto-prune on `n8n` executions; defer large media storage until External SSD is attached.
- **Network & Exposure:** No router port forwarding — use Tailscale (private mesh + Global DNS) and Cloudflare Tunnel (`cloudflared`) for HTTPS exposure.
- **Secrets & Resilience:** Never hardcode API keys/tokens; always use `.env` + `.env.example`. External API/scrape scripts must include timeouts, per-source error handling, and a fallback mode.
- **De-conflicted Cron (UTC+7):** `02:00` Rclone backup | `03:30` Adblock lists | `04:30` n8n prune | `06:25` Morning Briefing | `06:35` Chat summary.
