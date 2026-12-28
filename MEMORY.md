# Project Memory

## Environment/Constraints
- Target production host is Raspberry Pi 4 Model B (8GB RAM, `linux/arm64`, headless Raspberry Pi OS Lite 64-bit); all containers must be ARM64-native with `restart: unless-stopped`, explicit `mem_limit`, JSON log rotation (`10m` x 3), and persistent data under `/srv/orbit-pi/`.
- SD card wear protection: `dphys-swapfile` disabled, `log2ram` active, temp/cache paths mounted on `tmpfs`.
- Network exposure uses Tailscale and Cloudflare Tunnel (`cloudflared`) with no router port forwarding.
- Secrets, tokens, and browser cookies (`cookies*.txt`, `.env`) must never be hardcoded or committed.
- Windows dev host Python does not have the container virtualenv (`yt_dlp`, `gallery_dl`, `curl_cffi`) installed globally; full runtime verification runs inside the Docker container or target Pi.

## Tried & Failed
- Routing `facebook.com/stories/...` URLs through `yt-dlp` or `gallery-dl` fails (`Unsupported URL` / no native Facebook Stories extractor).
- Fetching `facebook.com/stories/...` without authenticated Facebook cookies redirects immediately to `facebook.com/login.php`.

## Working Decisions
- Handle Facebook Stories via a dedicated custom extractor in Media Downloader that parses Facebook Relay `<script type="application/json">` payloads (supporting `progressive_urls`, `browser_native_hd_url`/`playable_url`, DASH manifests, and `scontent` photo stories) and decodes base64 story tokens to target the exact story slide.
- Require Netscape `cookies-facebook.txt` (with `c_user` and `xs`) for Facebook Stories and return actionable Thai guidance when cookies are missing or expired.
- Route `platform == "facebook"` before the generic `mode == "photo"` branch in the download worker so Facebook Stories work across video, audio, and photo modes.
