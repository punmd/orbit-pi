"""OrbitPi Unified Home Portal & Multi-Agent Command Hub — FastAPI Server."""
from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, Optional

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config import HubConfig
from app.orchestrator import clear_memory, handle_user_message
from app.specialists import backup_supabase_pos, fetch_supabase_pos_summary

API_KEY = os.getenv("AGENT_HUB_API_KEY", "").strip()
TEMP_HISTORY: Deque[float] = deque(maxlen=24)
app = FastAPI(title="OrbitPi Command Center & Multi-Agent Hub", version="2.2.0")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    model_override: Optional[str] = None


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

    return {
        "hostname": platform.node(),
        "arch": platform.machine(),
        "cpu_temp_c": cpu_temp_c,
        "load_1m": load_1m,
        "cpu_cores": os.cpu_count() or 4,
        "mem_used_gb": mem_used_gb,
        "mem_total_gb": mem_total_gb,
        "mem_percent": mem_pct,
        "disk_used_gb": disk_used_gb,
        "disk_total_gb": disk_total_gb,
        "disk_percent": disk_pct,
        "uptime_sec": uptime_sec,
    }


async def _probe_json(client: httpx.AsyncClient, url: str) -> Dict[str, Any]:
    try:
        r = await client.get(url)
        if r.status_code < 400:
            return {"online": True, "data": r.json()}
        return {"online": False}
    except Exception:
        return {"online": False}


async def _probe_http(client: httpx.AsyncClient, url: str) -> bool:
    try:
        r = await client.get(url)
        return r.status_code < 500
    except Exception:
        return False


@app.get("/", response_class=HTMLResponse)
def web_ui():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    cfg = HubConfig()
    return {
        "status": "ok",
        "ai_enabled": bool(cfg.gemini_api_key),
        "model": cfg.gemini_model if cfg.gemini_api_key else "fallback",
        "agents": [
            "Coordinator Agent",
            "Ops & Remote Agent",
            "POS & Business Agent",
            "Market & Trading Agent",
            "Briefing & Trends Agent",
        ],
    }


@app.get("/api/overview")
async def system_overview():
    """Aggregated real-time Raspberry Pi 4 hardware + OrbitPi module status for Home Portal."""
    cfg = HubConfig()
    hw = _read_pi_hardware()
    if hw["cpu_temp_c"] is not None:
        TEMP_HISTORY.append(hw["cpu_temp_c"])
    hw["temp_history"] = list(TEMP_HISTORY)

    async with httpx.AsyncClient(timeout=2.5) as client:
        adblock, remote, pos_http, trading, n8n_ok, portainer_ok, fb_ok, briefing_ok = await asyncio.gather(
            _probe_json(client, f"{cfg.adblock_url}/stats"),
            _probe_json(client, f"{cfg.remote_url}/health"),
            _probe_http(client, cfg.pos_url),
            _probe_json(client, f"{cfg.trading_url}/status"),
            _probe_http(client, "http://127.0.0.1:5678"),
            _probe_http(client, "http://127.0.0.1:9000"),
            _probe_http(client, "http://127.0.0.1:8085"),
            _probe_http(client, "http://127.0.0.1:8080"),
        )
        if cfg.supabase_url and cfg.supabase_anon_key:
            sb = await fetch_supabase_pos_summary(cfg)
            pos = {"online": pos_http or sb.get("ok", False), "data": sb.get("data", {})}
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
        "ai": {
            "enabled": bool(cfg.gemini_api_key),
            "model": cfg.gemini_model if cfg.gemini_api_key else "fallback",
        },
        "modules": {
            "adblock": adblock,
            "remote": remote,
            "pos": pos,
            "trading": trading,
            "n8n": {"online": n8n_ok},
            "portainer": {"online": portainer_ok},
            "filebrowser": {"online": fb_ok},
            "briefing_web": {"online": briefing_ok},
        },
        "briefing": briefing_data,
    }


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


@app.post("/api/remote/wol")
async def quick_wol():
    cfg = HubConfig()
    headers = {"Authorization": f"Bearer {cfg.remote_token}"} if cfg.remote_token else {}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.post(f"{cfg.remote_url}/api/wol", json={}, headers=headers)
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"WoL failed: {exc}") from exc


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


@app.post("/api/chat")
async def chat(req: ChatRequest, x_api_key: Optional[str] = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key")
    cfg = HubConfig()
    return await handle_user_message(req.message, cfg, model_override=req.model_override)


@app.post("/api/chat/reset")
def reset_chat_memory():
    clear_memory()
    return {"cleared": True}
