"""OrbitPi Unified Mission Control & Multi-Agent Studio — FastAPI Server."""
from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

import httpx
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.config import HubConfig
from app.docker_client import get_container_logs, list_containers, restart_container
from app.orchestrator import (
    clear_memory,
    get_provider_status,
    handle_user_message,
    send_telegram_message,
    stream_user_message,
)
from app.specialists import backup_supabase_pos, fetch_supabase_pos_summary, read_under_voltage_alarm

API_KEY = os.getenv("AGENT_HUB_API_KEY", "").strip()
TEMP_HISTORY: Deque[float] = deque(maxlen=24)
_NET_PREV: Dict[str, float] = {"ts": 0.0, "rx": 0.0, "tx": 0.0}

app = FastAPI(title="OrbitPi Mission Control & Multi-Agent Studio", version="3.0.0")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    model_override: Optional[str] = None
    history: Optional[List[Dict[str, str]]] = None


class TelegramSendRequest(BaseModel):
    text: str = Field(min_length=1, max_length=3900)
    title: Optional[str] = None


def _read_net_kbps() -> Dict[str, float]:
    """Compute live network RX/TX KB/s across non-loopback interfaces from /proc/net/dev."""
    net_file = Path("/proc/net/dev")
    if not net_file.is_file():
        return {"rx_kbps": 0.0, "tx_kbps": 0.0}
    try:
        rx_total = tx_total = 0.0
        for line in net_file.read_text().splitlines()[2:]:
            if ":" not in line:
                continue
            iface, rest = line.split(":", 1)
            iface = iface.strip()
            if iface == "lo" or iface.startswith(("veth", "br-", "docker")):
                continue
            parts = rest.split()
            if len(parts) >= 9:
                rx_total += float(parts[0])
                tx_total += float(parts[8])
        now = time.monotonic()
        prev_ts = _NET_PREV["ts"]
        rx_kbps = tx_kbps = 0.0
        if prev_ts > 0 and now > prev_ts:
            dt = now - prev_ts
            rx_kbps = max(0.0, round((rx_total - _NET_PREV["rx"]) / 1024.0 / dt, 1))
            tx_kbps = max(0.0, round((tx_total - _NET_PREV["tx"]) / 1024.0 / dt, 1))
        _NET_PREV["ts"] = now
        _NET_PREV["rx"] = rx_total
        _NET_PREV["tx"] = tx_total
        return {"rx_kbps": rx_kbps, "tx_kbps": tx_kbps}
    except Exception:
        return {"rx_kbps": 0.0, "tx_kbps": 0.0}


def _read_pi_hardware() -> Dict[str, Any]:
    """Read real Raspberry Pi 4 hardware telemetry directly from /proc & /sys (zero extra deps)."""
    cpu_temp_c: Optional[float] = None
    temp_path = Path("/sys/class/thermal/thermal_zone0/temp")
    if temp_path.is_file():
        try:
            cpu_temp_c = round(int(temp_path.read_text().strip()) / 1000.0, 1)
        except Exception:
            pass

    mem_total_gb = mem_used_gb = mem_pct = 0.0
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            vals: Dict[str, int] = {}
            for line in meminfo.read_text().splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    vals[parts[0].rstrip(":")] = int(parts[1])
            total_kb = vals.get("MemTotal", 0)
            avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
            if total_kb > 0:
                used_kb = max(total_kb - avail_kb, 0)
                mem_total_gb = round(total_kb / (1024 * 1024), 2)
                mem_used_gb = round(used_kb / (1024 * 1024), 2)
                mem_pct = round((used_kb / total_kb) * 100.0, 1)
        except Exception:
            pass

    load_1m = 0.0
    loadavg = Path("/proc/loadavg")
    if loadavg.is_file():
        try:
            load_1m = float(loadavg.read_text().split()[0])
        except Exception:
            pass

    uptime_sec = 0
    uptime_file = Path("/proc/uptime")
    if uptime_file.is_file():
        try:
            uptime_sec = int(float(uptime_file.read_text().split()[0]))
        except Exception:
            pass

    disk = shutil.disk_usage("/")
    disk_total_gb = round(disk.total / (1024**3), 1)
    disk_used_gb = round(disk.used / (1024**3), 1)
    disk_pct = round((disk.used / disk.total) * 100.0, 1) if disk.total else 0.0
    net = _read_net_kbps()

    return {
        "hostname": platform.node(),
        "arch": platform.machine(),
        "cpu_temp_c": cpu_temp_c,
        "under_voltage": read_under_voltage_alarm(),
        "load_1m": load_1m,
        "cpu_cores": os.cpu_count() or 4,
        "mem_used_gb": mem_used_gb,
        "mem_total_gb": mem_total_gb,
        "mem_percent": mem_pct,
        "disk_used_gb": disk_used_gb,
        "disk_total_gb": disk_total_gb,
        "disk_percent": disk_pct,
        "uptime_sec": uptime_sec,
        "net_rx_kbps": net["rx_kbps"],
        "net_tx_kbps": net["tx_kbps"],
    }


async def _probe_json(client: httpx.AsyncClient, url: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    try:
        r = await client.get(url)
        ms = int((time.perf_counter() - t0) * 1000)
        if r.status_code < 400:
            return {"online": True, "latency_ms": ms, "data": r.json()}
        return {"online": False, "latency_ms": ms}
    except Exception:
        return {"online": False, "latency_ms": None}


async def _probe_http(client: httpx.AsyncClient, url: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    try:
        r = await client.get(url)
        ms = int((time.perf_counter() - t0) * 1000)
        return {"online": r.status_code < 500, "latency_ms": ms}
    except Exception:
        return {"online": False, "latency_ms": None}


@app.get("/", response_class=HTMLResponse)
def web_ui():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/adblock", response_class=HTMLResponse)
def adblock_ui():
    return (Path(__file__).parent / "static" / "adblock.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    cfg = HubConfig()
    return {
        "status": "ok",
        "version": "3.0.0",
        "ai_enabled": bool(cfg.nvidia_api_key or cfg.gemini_api_key or cfg.openrouter_api_key),
        "model": cfg.nvidia_model if cfg.nvidia_api_key else (cfg.gemini_model if cfg.gemini_api_key else "fallback"),
        "agents": [
            "Coordinator Agent",
            "System & Docker Agent",
            "Ops & Adblock Agent",
            "POS & Business Agent",
            "Market & Trading Agent",
            "Briefing & Trends Agent",
            "Media & Utility Agent",
        ],
    }


@app.get("/api/providers")
def api_providers():
    return get_provider_status(HubConfig())


@app.get("/api/overview")
async def system_overview():
    """Aggregated real-time Raspberry Pi 4 hardware + Docker + OrbitPi module status for Mission Control."""
    cfg = HubConfig()
    hw = _read_pi_hardware()
    if hw["cpu_temp_c"] is not None:
        TEMP_HISTORY.append(hw["cpu_temp_c"])
    hw["temp_history"] = list(TEMP_HISTORY)

    async with httpx.AsyncClient(timeout=2.5) as client:
        (
            adblock,
            pos_http,
            trading,
            n8n_st,
            portainer_st,
            fb_st,
            briefing_st,
            media_st,
            kuma_st,
            docker_info,
        ) = await asyncio.gather(
            _probe_json(client, f"{cfg.adblock_url}/stats"),
            _probe_http(client, cfg.pos_url),
            _probe_json(client, f"{cfg.trading_url}/status"),
            _probe_http(client, "http://127.0.0.1:5678/healthz"),
            _probe_http(client, "http://127.0.0.1:9000"),
            _probe_http(client, "http://127.0.0.1:8085"),
            _probe_http(client, "http://127.0.0.1:8080"),
            _probe_json(client, "http://127.0.0.1:8088/api/system-status"),
            _probe_http(client, "http://127.0.0.1:3001"),
            list_containers(),
        )
        if cfg.supabase_url and cfg.supabase_anon_key:
            sb = await fetch_supabase_pos_summary(cfg)
            pos = {
                "online": pos_http["online"] or sb.get("ok", False),
                "latency_ms": pos_http.get("latency_ms"),
                "data": sb.get("data", {}),
            }
        else:
            pos = await _probe_json(client, f"{cfg.pos_url}/api/summary/today")

    briefing_data = None
    if cfg.briefing_path.is_file():
        try:
            raw = json.loads(cfg.briefing_path.read_text(encoding="utf-8"))
            briefing_data = {
                "generated_at": raw.get("generated_at"),
                "headline": raw.get("summary", {}).get("headline"),
                "is_ai": raw.get("summary", {}).get("is_ai"),
                "model": raw.get("summary", {}).get("model"),
                "indices": raw.get("markets", {}).get("indices", []),
            }
        except Exception:
            pass

    return {
        "hardware": hw,
        "docker": docker_info,
        "ai": get_provider_status(cfg),
        "modules": {
            "adblock": adblock,
            "pos": pos,
            "trading": trading,
            "n8n": n8n_st,
            "portainer": portainer_st,
            "filebrowser": fb_st,
            "uptime_kuma": kuma_st,
            "briefing_web": briefing_st,
            "media_downloader": media_st,
        },
        "briefing": briefing_data,
    }


@app.get("/api/docker/containers")
async def api_docker_containers():
    return await list_containers()


@app.post("/api/docker/containers/{name}/restart")
async def api_docker_restart(name: str):
    res = await restart_container(name)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Restart failed"))
    return res


@app.get("/api/docker/containers/{name}/logs")
async def api_docker_logs(name: str, tail: int = Query(default=80, ge=10, le=300)):
    res = await get_container_logs(name, tail=tail)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to read logs"))
    return res


@app.get("/api/adblock/stats")
async def get_adblock_stats():
    cfg = HubConfig()
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.get(f"{cfg.adblock_url}/stats")
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ad Blocker stats failed: {exc}") from exc


@app.post("/api/adblock/toggle")
async def toggle_adblock():
    cfg = HubConfig()
    headers = {"X-API-Key": cfg.adblock_admin_key} if cfg.adblock_admin_key else {}
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.post(f"{cfg.adblock_url}/toggle", headers=headers)
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ad Blocker toggle failed: {exc}") from exc


@app.post("/api/adblock/reload")
async def reload_adblock():
    cfg = HubConfig()
    headers = {"X-API-Key": cfg.adblock_admin_key} if cfg.adblock_admin_key else {}
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            r = await client.post(f"{cfg.adblock_url}/reload", headers=headers)
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ad Blocker reload failed: {exc}") from exc


class WhitelistRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=255)


@app.post("/api/adblock/whitelist")
async def whitelist_adblock(req: WhitelistRequest):
    cfg = HubConfig()
    headers = {"X-API-Key": cfg.adblock_admin_key} if cfg.adblock_admin_key else {}
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.post(f"{cfg.adblock_url}/whitelist", json={"domain": req.domain}, headers=headers)
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ad Blocker whitelist failed: {exc}") from exc


@app.post("/api/pos/backup")
async def quick_pos_backup():
    cfg = HubConfig()
    if cfg.supabase_url and cfg.supabase_anon_key:
        res = await backup_supabase_pos(cfg)
        if res.get("ok"):
            return res["data"]
        raise HTTPException(status_code=502, detail=f"Supabase POS backup failed: {res.get('error')}")
    headers = {"X-API-Key": cfg.pos_backup_key} if cfg.pos_backup_key else {}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(f"{cfg.pos_url}/api/backup", headers=headers)
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"POS backup failed: {exc}") from exc


@app.post("/api/telegram/send")
async def api_telegram_send(req: TelegramSendRequest):
    cfg = HubConfig()
    prefix = f"🤖 <b>{req.title}</b>\n\n" if req.title else ""
    res = await send_telegram_message(cfg, prefix + req.text, parse_mode="")
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("error", "Telegram send failed"))
    return {"ok": True}


@app.post("/api/system/report-telegram")
async def api_system_report_telegram():
    cfg = HubConfig()
    hw = _read_pi_hardware()
    dk = await list_containers()
    pwr = "✅ 5.1V Stable" if hw["under_voltage"] is False else ("🔴 Under-Voltage!" if hw["under_voltage"] is True else "ℹ️ N/A")
    msg = (
        "🛰️ <b>ORBITPI MISSION CONTROL • HEALTH SNAPSHOT</b>\n"
        f"<blockquote><b>Host:</b> <code>{hw['hostname']}</code> ({hw['arch']})\n"
        f"<b>CPU Temp:</b> {hw['cpu_temp_c']}°C | <b>Power:</b> {pwr}\n"
        f"<b>RAM:</b> {hw['mem_used_gb']}/{hw['mem_total_gb']} GB ({hw['mem_percent']}%)\n"
        f"<b>microSD:</b> {hw['disk_used_gb']}/{hw['disk_total_gb']} GB ({hw['disk_percent']}%)\n"
        f"<b>Docker:</b> {dk.get('running', 0)}/{dk.get('total', 0)} Running</blockquote>"
    )
    res = await send_telegram_message(cfg, msg, parse_mode="HTML")
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("error", "Telegram report failed"))
    return {"ok": True}


@app.post("/api/chat")
async def chat(req: ChatRequest, x_api_key: Optional[str] = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key")
    cfg = HubConfig()
    return await handle_user_message(req.message, cfg, model_override=req.model_override)


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest, x_api_key: Optional[str] = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key")
    cfg = HubConfig()
    return StreamingResponse(
        stream_user_message(req.message, cfg, model_override=req.model_override, history=req.history),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/chat/reset")
def reset_chat_memory():
    clear_memory()
    return {"cleared": True}


_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-encoding",
    "content-length",
    "host",
}


@app.get("/portainer")
async def portainer_root_redirect():
    return RedirectResponse(url="/portainer/", status_code=307)


@app.api_route("/portainer/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
async def proxy_portainer(path: str, request: Request):
    """Same-origin reverse proxy for Portainer (/portainer/ -> :9000/) allowing Control Center iframe."""
    target_url = f"http://127.0.0.1:9000/{path}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    fwd_headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in (_HOP_BY_HOP | {"origin", "referer", "sec-fetch-site"})
    }
    fwd_headers["Origin"] = "http://127.0.0.1:9000"
    fwd_headers["Referer"] = "http://127.0.0.1:9000/"
    fwd_headers["Sec-Fetch-Site"] = "same-origin"
    fwd_headers["X-Forwarded-Host"] = request.headers.get("host", "")
    fwd_headers["X-Forwarded-Proto"] = request.url.scheme
    if request.client:
        fwd_headers["X-Forwarded-For"] = request.client.host

    body = await request.body()
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
        upstream = await client.request(
            request.method,
            target_url,
            headers=fwd_headers,
            content=body,
        )

    strip_headers = _HOP_BY_HOP | {"content-security-policy", "x-frame-options"}
    resp = Response(content=upstream.content, status_code=upstream.status_code)
    for k, v in upstream.headers.multi_items():
        lk = k.lower()
        if lk in strip_headers:
            continue
        if lk == "location" and v.startswith("/") and not v.startswith("/portainer/"):
            v = f"/portainer{v}"
        resp.headers.append(k, v)
    return resp


@app.get("/n8n")
async def n8n_root_redirect():
    return RedirectResponse(url="/n8n/", status_code=307)


@app.api_route("/n8n/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
async def proxy_n8n(path: str, request: Request):
    """Same-origin reverse proxy for n8n (/n8n/ -> upstream /) so iframe embedding passes X-Frame-Options: SAMEORIGIN."""
    target_url = f"http://127.0.0.1:5678/{path}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    fwd_headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in _HOP_BY_HOP
    }
    fwd_headers["X-Forwarded-Host"] = request.headers.get("host", "")
    fwd_headers["X-Forwarded-Proto"] = request.url.scheme
    if request.client:
        fwd_headers["X-Forwarded-For"] = request.client.host

    accept_hdr = request.headers.get("accept", "").lower()
    is_sse = "text/event-stream" in accept_hdr or path.rstrip("/") == "rest/push"

    if is_sse:
        client = httpx.AsyncClient(timeout=None, follow_redirects=False)
        req = client.build_request(request.method, target_url, headers=fwd_headers)
        upstream = await client.send(req, stream=True)

        async def _sse_stream():
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()

        resp = StreamingResponse(_sse_stream(), status_code=upstream.status_code)
        for k, v in upstream.headers.multi_items():
            if k.lower() not in _HOP_BY_HOP:
                resp.headers.append(k, v)
        return resp

    body = await request.body()
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
        upstream = await client.request(
            request.method,
            target_url,
            headers=fwd_headers,
            content=body,
        )

    resp = Response(content=upstream.content, status_code=upstream.status_code)
    for k, v in upstream.headers.multi_items():
        lk = k.lower()
        if lk in _HOP_BY_HOP:
            continue
        if lk == "location" and v.startswith("/") and not v.startswith("/n8n/"):
            v = f"/n8n{v}"
        resp.headers.append(k, v)
    return resp
