# Project Memory

## Environment/Constraints
- Target production host is Raspberry Pi 4 Model B (8GB RAM, `linux/arm64`, headless Raspberry Pi OS Lite 64-bit) at `orbit@100.114.148.34:/srv/orbit-pi` (Tailscale); all 13 Docker containers are ARM64-native with `restart: unless-stopped`, explicit `mem_limit`, JSON log rotation (`10m` x 3), and persistent data under `/srv/orbit-pi/`.
- Power adapter upgraded to Official 5.1V 3A PSU (`vcgencmd get_throttled = 0x0`, `/sys/class/hwmon/hwmon1` `rpi_volt` `in0_lcrit_alarm = 0`).
- SD card wear protection: `dphys-swapfile` disabled, `/dev/zram0` (2GB) + `log2ram` (256MB) active, temp/cache paths mounted on `tmpfs`. Any persistent SQLite DB (e.g., AI memory) must use WAL mode and write only on explicit/meaningful events.
- Network exposure uses Tailscale and Cloudflare Tunnel (`cloudflared`) with no router port forwarding.
- Secrets, tokens, and browser cookies (`cookies*.txt`, `.env`, `ctrader_tokens.json`) must never be hardcoded or committed.
- Windows dev host Python does not have container packages globally; use `08-agv-apps/multi-agents/.venv/Scripts/python.exe` for local `unittest`, and run Docker/Next.js builds on Pi 4.
- Pi 4 `/srv/orbit-pi` working tree is deployed via targeted `scp` + `docker cp` / `docker compose up -d --build` (do not blindly run `git pull` on Pi 4 without checking local state).
- Do not run local 7B–8B LLMs (Ollama/vLLM) directly on Pi 4 CPU (no GPU, would blow the 5.5GB RAM peak budget); offload local GPU inference to a Tailscale-connected PC/Mac if desired.

## Tried & Failed
- Routing `facebook.com/stories/...` through `yt-dlp` or `gallery-dl` fails (`Unsupported URL`); fetching without Netscape Facebook cookies redirects to `login.php`.
- Morning Briefing Gemini TTS single-shot synthesis timed out at `45s` on 8 chapters; fixed via 2-batch chunked synthesis (`<= 4 chapters/batch`, `timeout=95s`).
- Running `Authorization: Bearer <JWT>` redaction after generic `key:value` regex left the JWT exposed; Bearer/JWT regexes must run first.
- Mobbin MCP requires a paid plan (`search_screens` refused); Google Stitch CLI (`@google/stitch 0.14.2`, API key connected) works smoothly for Canvas design exploration and `design-to-code`.
- Forcing 4-TF lagging EMA alignment (`D1+H4+H1+M15`) on `xau_ny_night` Night SD mean-reversion hurts OOS (`PF 1.65 -> 0.56`); retraining `xau_ny_night` NY Trend AI on 2019–2024 also overfits OOS (`PF 0.85–1.11`).

## Working Decisions
- **Morning Briefing TTS:** Gemini 2.5 Flash Preview TTS male anchor (`Algenib`, fallback `Orus`) in 2 batches -> `th-TH-NiwatNeural` -> browser male voice.
- **Media Downloader:** Custom Facebook Stories Relay JSON extractor (`cookies-facebook.txt`), Universal Direct File Engine (WAF-safe retry without `Origin:`), `yt-dlp[default]` + `nodejs` ARM64 + `gallery-dl`.
- **Control Center & AI Engine Pro v4.2 (`:8090`, `mem_limit: 256m`):**
  - 7 Specialist Agents (`System & Docker` with redacted self-diagnostic logs, `Ops & Adblock`, `POS`, `Market & Trading` with deep Gold Bot quant metrics, `Briefing`, `Media`, `Web Search & Tools` via DuckDuckGo + optional n8n webhook) + Direct LLM mode for general questions.
  - OpenJarvis-inspired upgrades: SQLite FTS5 + BM25 Long-Term Memory (`/srv/orbit-pi/data/ai-memory/ai-memory.sqlite`, WAL mode, `"จำไว้ว่า..."` auto-save & auto-recall), `👍/👎` Feedback & Trace Analytics (`/api/analytics`), and optional Tailscale Local GPU LLM Offload (`LOCAL_LLM_BASE_URL` / Ollama / OpenJarvis).
  - Multi-role `SYSTEM_PROMPT` + `<UNTRUSTED_DATA>` / `<LONG_TERM_MEMORY>` isolation, 4-provider Circuit Breaker (Local GPU, NVIDIA NIM, Gemini, OpenRouter), true native SSE streaming, shared `httpx.AsyncClient` pool, `10s` RAM cache, secret redaction, sliding-window rate limiter, RAM audit trail, and safe action confirmation buttons.
  - Full-screen Mobile PWA (`/manifest.json`, `viewport-fit=cover`, Option A 5-Tab Bottom Dock + Option C 3 Radial Gauges, multi-device responsive `360px` to ultrawide `1680px+`).
- **Unified Daily Apps & Security:** All 4 Daily Apps (`:8080`, `:8088`, `:8060`, `:8070`) sync `data-orbit-skin` (`obsidian` default / `glass` / `nordic`) via `?orbit_skin=` + origin-validated `postMessage`, hide duplicate mobile headers/theme controls when `html.in-frame`, preserve domain accents, and enforce `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Content-Security-Policy: frame-ancestors`.
- **Gold Trading Bot (`:8070`, XAUUSD-only, `SCAN_ONLY`):** Promoted 7Y strict purged Walk-Forward 14-feature `meta_labeling_lgb.json` (`d=2, 50 trees, thr=0.48`, feature parity fixed; OOS30 `51t, WR 62.7%, PF 2.60, +28.8R, MaxDD 3.9R`), kept `scalper_gatekeeper_v2` for `xau_scalper`, and upgraded `xau_ny_night` to Variant E (`NY Pullback-EMA21 Top-Down 5-TF D1+H4+H1+M15+M5`, `SL/TP 1.8/3.0 ATR`, `13–16,18–19 UTC` excluding `17 UTC`, removed broken padded `shadow_ny_m5_lgb` AI & disabled Early BE, plus `No M15 2-bar breakout` guard on NY Trend & Night SD; 7Y `PF 1.30, +41.2R`, OOS30 `PF 1.59, +27.2R, DD 4.0R`).
