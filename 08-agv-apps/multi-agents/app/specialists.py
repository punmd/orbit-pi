"""Specialist Agents for OrbitPi: System/Docker (+Logs), Ops/Adblock, POS, Market/Trading, Briefing, and Media."""
from __future__ import annotations

import html as _html
import json
import os
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, unquote

import httpx

from app.config import AgentResult, HubConfig
from app.docker_client import find_container_in_text, get_container_logs, list_containers
from app.security import redact_secrets

HTTP_TIMEOUT = 5.0
CACHE_TTL_SEC = 10.0
BKK_TZ = timezone(timedelta(hours=7))

# Shared HTTP connection pool (managed via FastAPI lifespan) + short-TTL RAM cache
_SHARED_CLIENT: Optional[httpx.AsyncClient] = None
_GET_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def init_http_client() -> httpx.AsyncClient:
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None or _SHARED_CLIENT.is_closed:
        limits = httpx.Limits(max_keepalive_connections=20, max_connections=40, keepalive_expiry=30.0)
        _SHARED_CLIENT = httpx.AsyncClient(timeout=HTTP_TIMEOUT, limits=limits)
    return _SHARED_CLIENT


async def close_http_client() -> None:
    global _SHARED_CLIENT
    if _SHARED_CLIENT is not None and not _SHARED_CLIENT.is_closed:
        await _SHARED_CLIENT.aclose()
    _SHARED_CLIENT = None


def get_http_client() -> httpx.AsyncClient:
    return init_http_client()


def clear_specialist_cache() -> None:
    _GET_CACHE.clear()


async def fetch_supabase_pos_summary(cfg: HubConfig) -> Dict[str, Any]:
    """Query live today's income/expense from Family Shop POS Supabase."""
    if not cfg.supabase_url or not cfg.supabase_anon_key:
        return {"ok": False, "error": "Supabase not configured"}
    now_bkk = datetime.now(BKK_TZ)
    today_start = now_bkk.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    headers = {
        "apikey": cfg.supabase_anon_key,
        "Authorization": f"Bearer {cfg.supabase_anon_key}",
    }
    try:
        client = get_http_client()
        r = await client.get(
            f"{cfg.supabase_url}/rest/v1/transactions",
            params={"select": "amount,type,payment_method,category,created_at", "created_at": f"gte.{today_start}"},
            headers=headers,
            timeout=HTTP_TIMEOUT,
        )
        r.raise_for_status()
        rows = r.json()
        income = sum(float(x.get("amount") or 0) for x in rows if x.get("type") == "income")
        expense = sum(float(x.get("amount") or 0) for x in rows if x.get("type") == "expense")
        orders_count = sum(1 for x in rows if x.get("type") == "income")
        expense_count = sum(1 for x in rows if x.get("type") == "expense")
        return {
            "ok": True,
            "data": {
                "date": now_bkk.strftime("%Y-%m-%d"),
                "revenue": round(income, 2),
                "expense": round(expense, 2),
                "net": round(income - expense, 2),
                "orders_count": orders_count,
                "expense_count": expense_count,
                "source": "Zero-Token POS (Supabase)",
            },
        }
    except Exception as exc:
        return {"ok": False, "error": redact_secrets(str(exc))}


async def backup_supabase_pos(cfg: HubConfig) -> Dict[str, Any]:
    """Trigger immediate Supabase POS Keep-Alive + local JSON snapshot."""
    if not cfg.supabase_url or not cfg.supabase_anon_key:
        return {"ok": False, "error": "Supabase not configured"}
    headers = {
        "apikey": cfg.supabase_anon_key,
        "Authorization": f"Bearer {cfg.supabase_anon_key}",
    }
    try:
        client = get_http_client()
        r_set = await client.get(f"{cfg.supabase_url}/rest/v1/shop_settings?select=*", headers=headers, timeout=15.0)
        r_tx = await client.get(
            f"{cfg.supabase_url}/rest/v1/transactions?select=*&order=created_at.desc&limit=5000",
            headers=headers,
            timeout=15.0,
        )
        r_set.raise_for_status()
        r_tx.raise_for_status()
        settings_rows = r_set.json()
        tx_rows = r_tx.json()

        cfg.pos_backup_dir.mkdir(parents=True, exist_ok=True)
        now_bkk = datetime.now(BKK_TZ)
        fname = f"pos-supabase-{now_bkk.strftime('%Y%m%d-%H%M%S')}.json"
        out_path = cfg.pos_backup_dir / fname
        payload = {
            "backup_at_ict": now_bkk.isoformat(),
            "source": "orbitpi-control-center",
            "shop_settings_count": len(settings_rows),
            "transactions_count": len(tx_rows),
            "shop_settings": settings_rows,
            "transactions": tx_rows,
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        size_kb = round(out_path.stat().st_size / 1024.0, 1)
        return {
            "ok": True,
            "data": {
                "backup_file": fname,
                "size_kb": size_kb,
                "transactions_count": len(tx_rows),
            },
        }
    except Exception as exc:
        return {"ok": False, "error": redact_secrets(str(exc))}


async def _safe_get(url: str, headers: Dict[str, str] | None = None, use_cache: bool = True) -> Dict[str, Any]:
    now = time.monotonic()
    if use_cache and not headers:
        cached = _GET_CACHE.get(url)
        if cached and (now - cached[0]) < CACHE_TTL_SEC:
            return cached[1]
    try:
        client = get_http_client()
        r = await client.get(url, headers=headers or {}, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        res = {"ok": True, "data": r.json()}
        if use_cache and not headers:
            if len(_GET_CACHE) > 64:
                _GET_CACHE.clear()
            _GET_CACHE[url] = (now, res)
        return res
    except Exception as exc:
        return {"ok": False, "error": redact_secrets(str(exc))}


async def _safe_post(
    url: str,
    payload: Dict[str, Any] | None = None,
    headers: Dict[str, str] | None = None,
) -> Dict[str, Any]:
    try:
        client = get_http_client()
        r = await client.post(url, json=payload, headers=headers or {}, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        return {"ok": True, "data": r.json()}
    except Exception as exc:
        return {"ok": False, "error": redact_secrets(str(exc))}


def _load_briefing_json(cfg: HubConfig) -> Dict[str, Any] | None:
    if not cfg.briefing_path.is_file():
        return None
    try:
        return json.loads(cfg.briefing_path.read_text(encoding="utf-8"))
    except Exception:
        return None


async def run_ops_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Handles 03-adblock stats and safe action proposals (toggle/reload)."""
    t0 = time.perf_counter()
    msg = message.lower()
    tools: List[str] = ["adblock:GET /stats"]
    data: Dict[str, Any] = {}
    notes: List[str] = []
    actions: List[Dict[str, str]] = []

    res = await _safe_get(f"{cfg.adblock_url}/stats")
    data["adblock_stats"] = res
    if res["ok"]:
        st = res["data"]
        enabled = st.get("enabled", True)
        state_txt = "เปิดใช้งานปกติ" if enabled else "พักการบล็อกชั่วคราว"
        notes.append(
            f"Ad Blocker ({state_txt}): บล็อกไปแล้ว {st.get('blocked_queries', 0):,} / "
            f"{st.get('total_queries', 0):,} queries ({st.get('blocked_domains', 0):,} โดเมนในลิสต์)"
        )
    else:
        notes.append("Ad Blocker ยังไม่ได้เปิดรันบนเครื่องนี้ (ออฟไลน์)")

    if any(k in msg for k in ("reload", "รีโหลด", "อัปเดตกฎ")):
        actions.append({"label": "🔄 ยืนยันอัปเดตกฎ Ad Blocker", "method": "POST", "url": "/api/adblock/reload"})
    if any(k in msg for k in ("ปิด", "พัก", "เปิด", "toggle", "สลับ")):
        actions.append({"label": "🛡️ ยืนยันสลับเปิด/ปิด Ad Blocker", "method": "POST", "url": "/api/adblock/toggle"})

    return AgentResult(
        agent="Ops & Adblock Agent",
        ok=bool(res["ok"]),
        summary=" | ".join(notes),
        data=data,
        tools_used=tools,
        duration_ms=int((time.perf_counter() - t0) * 1000),
        suggested_actions=actions,
    )


async def run_pos_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Handles Zero-Token POS (Supabase) or fallback local POS (sales, expenses, backup proposal)."""
    t0 = time.perf_counter()
    msg = message.lower()
    tools: List[str] = []
    data: Dict[str, Any] = {}
    notes: List[str] = []
    actions: List[Dict[str, str]] = []
    use_supabase = bool(cfg.supabase_url and cfg.supabase_anon_key)

    if any(k in msg for k in ("backup", "สำรอง")):
        actions.append({"label": "💾 ยืนยันสำรองข้อมูล POS (Supabase Snapshot)", "method": "POST", "url": "/api/pos/backup"})

    if use_supabase:
        tools.append("supabase:GET /rest/v1/transactions (today)")
        res = await fetch_supabase_pos_summary(cfg)
        data["pos_summary"] = res
        if res["ok"]:
            s = res["data"]
            notes.append(
                f"ยอดขายร้านวันนี้ ({s.get('date')}): รายรับ ฿{s.get('revenue', 0):,.2f} "
                f"({s.get('orders_count', 0)} บิล) | รายจ่าย ฿{s.get('expense', 0):,.2f} "
                f"| คงเหลือสุทธิ ฿{s.get('net', 0):,.2f}"
            )
        else:
            notes.append(f"ไม่สามารถเชื่อมต่อ Supabase POS ได้ ({res['error']})")
    else:
        tools.append("pos:GET /api/summary/today")
        res = await _safe_get(f"{cfg.pos_url}/api/summary/today")
        data["pos_summary"] = res
        if res["ok"]:
            s = res["data"]
            notes.append(f"ยอดขาย POS วันนี้ ({s.get('date')}): ฿{s.get('revenue', 0):,.2f} ({s.get('orders_count', 0)} บิล)")
        else:
            notes.append("ระบบ POS ยังไม่ได้เปิดรันบนเครื่องนี้ (ออฟไลน์)")

    return AgentResult(
        agent="POS & Business Agent",
        ok=any(v.get("ok") for v in data.values()),
        summary=" | ".join(notes),
        data=data,
        tools_used=tools,
        duration_ms=int((time.perf_counter() - t0) * 1000),
        suggested_actions=actions,
    )


async def run_market_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Handles 07-trading-bot deep quant metrics (runner, adaptive health, shadow, backtest, AI models) + market tickers."""
    t0 = time.perf_counter()
    tools: List[str] = ["trading:GET /status", "briefing:read data.json"]
    data: Dict[str, Any] = {}
    notes: List[str] = []

    bot_res = await _safe_get(f"{cfg.trading_url}/status")
    data["trading_bot"] = bot_res
    if bot_res["ok"]:
        b = bot_res["data"]
        runner = b.get("runner") or {}
        risk = b.get("risk_limits") or {}
        shadow = b.get("shadow_stats") or {}
        bt = b.get("backtest_report") or {}
        ai_models = b.get("ai_models") or {}

        auto_mode = runner.get("auto_mode", "-")
        mkt_status = runner.get("market_status") or ("ตลาดปิด" if runner.get("market_closed") else "ตลาดเปิด")
        notes.append(
            f"Gold Bot ({b.get('mode')} / {auto_mode} / {b.get('symbol')}): สถานะตลาด={mkt_status} | "
            f"วันนี้ {b.get('today_trades', 0)} ออเดอร์ (PnL ${b.get('today_pnl_usd', 0):+.2f}) | "
            f"Risk Limit: max_lot={risk.get('max_lot_size')}, max_daily_loss={risk.get('max_daily_loss_r')}R/{risk.get('max_daily_loss_pct')}%, "
            f"AI Gatekeeper: {len(ai_models)} โมเดล LightGBM"
        )

        # Adaptive health per bot
        ah = runner.get("adaptive_health") or {}
        if ah:
            ah_bits = []
            for k in ("portfolio", "xau_sniper", "xau_scalper", "xau_ny_night"):
                item = ah.get(k)
                if isinstance(item, dict):
                    ah_bits.append(
                        f"{k}={item.get('status')}({item.get('wins',0)}W/{item.get('losses',0)}L, WR {item.get('win_rate',0)}%, Net {item.get('net_r',0):+.2f}R)"
                    )
            if ah_bits:
                notes.append("Adaptive Health: " + " | ".join(ah_bits))

        # Shadow stats + AI/Guard blocked saves
        if shadow:
            blk = shadow.get("blocked_stats") or {}
            notes.append(
                f"Shadow Live ({shadow.get('closed', 0)} ไม้ปิด): WR {shadow.get('win_rate', 0)}%, "
                f"PF {shadow.get('profit_factor', 0)}, Net {shadow.get('net_r', 0):+.2f}R | "
                f"AI/Guard บล็อกไว้ {blk.get('total', 0)} สัญญาณ (ช่วยเซฟไม้แพ้ {blk.get('saved_losses', 0)} ไม้, เซฟขาดทุน {blk.get('net_r', 0):+.2f}R)"
            )

        # Backtest report summary
        bt_port = bt.get("portfolio_raw") or {}
        bt_bots = bt.get("bots") or {}
        if bt_port:
            bt_bits = [
                f"รวม {bt_port.get('trades')} ไม้ WR {bt_port.get('win_rate')}% PF {bt_port.get('profit_factor')} Net {bt_port.get('net_r'):+.2f}R MaxDD {bt_port.get('max_dd_r')}R"
            ]
            for bk in ("xau_sniper", "xau_scalper", "xau_ny_night", "usoil_ft"):
                bi = (bt_bots.get(bk) or {}).get("with_adaptive_guard") or (bt_bots.get(bk) or {}).get("raw")
                if isinstance(bi, dict):
                    bt_bits.append(
                        f"{bk}: {bi.get('trades')}ไม้ WR {bi.get('win_rate')}% PF {bi.get('profit_factor')} Net {bi.get('net_r'):+.2f}R MaxDD {bi.get('max_dd_r')}R"
                    )
            notes.append("Backtest (M15 730d / M5 365d): " + " | ".join(bt_bits))

        # Latest technical signals
        sigs = runner.get("last_signals") or {}
        if sigs:
            sig_bits = [f"{k}:{v.get('signal')}({v.get('reason')})" for k, v in sigs.items() if isinstance(v, dict)]
            if sig_bits:
                notes.append("สัญญาณล่าสุดก่อนตลาดปิด: " + " | ".join(sig_bits))
    else:
        notes.append("Gold Trading Bot ยังไม่ได้เปิดรันบนเครื่องนี้ (ออฟไลน์)")

    briefing = _load_briefing_json(cfg)
    if briefing:
        indices = briefing.get("markets", {}).get("indices", [])
        data["markets"] = indices
        bits = [
            f"{m['label']} {m['price']:,.2f} ({m['change_pct']:+.2f}%)"
            for m in indices
            if m.get("ok")
        ]
        if bits:
            notes.append("ตลาดล่าสุด: " + " • ".join(bits))

    return AgentResult(
        agent="Market & Trading Agent",
        ok=bool(bot_res["ok"] or briefing),
        summary="\n".join(notes),
        data=data,
        tools_used=tools,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


async def run_briefing_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Reads Morning Briefing data.json for news, executive summary, and Thailand trends."""
    t0 = time.perf_counter()
    tools = ["briefing:read data.json"]
    briefing = _load_briefing_json(cfg)
    if not briefing:
        return AgentResult(
            agent="Briefing & Trends Agent",
            ok=False,
            summary="ไม่พบไฟล์ Morning Briefing (dist/data.json) — กรุณารัน briefing.py ก่อน",
            tools_used=tools,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )

    trends = briefing.get("trends", {})
    x_top = trends.get("x_thailand", [])[:5]
    g_top = trends.get("google_thailand", [])[:5]
    headline = briefing.get("summary", {}).get("headline", "")
    gen_at = briefing.get("generated_at", "")

    summary = (
        f"อัปเดตเมื่อ {gen_at} — {headline} | "
        f"เทรนด์ X ไทย: {', '.join(x_top) if x_top else '-'} | "
        f"Google Trends: {', '.join(g_top) if g_top else '-'}"
    )
    return AgentResult(
        agent="Briefing & Trends Agent",
        ok=True,
        summary=summary,
        data={
            "generated_at": gen_at,
            "summary": briefing.get("summary"),
            "trends": {"x_top5": x_top, "google_top5": g_top},
        },
        tools_used=tools,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


def read_under_voltage_alarm() -> bool | None:
    """Read Raspberry Pi rpi_volt hwmon alarm (0=OK, 1=Under-voltage)."""
    hwmon_root = Path("/sys/class/hwmon")
    if not hwmon_root.is_dir():
        return None
    for entry in hwmon_root.iterdir():
        try:
            name_file = entry / "name"
            if name_file.is_file() and name_file.read_text().strip() == "rpi_volt":
                alarm_file = entry / "in0_lcrit_alarm"
                if alarm_file.is_file():
                    return alarm_file.read_text().strip() != "0"
        except Exception:
            continue
    return None


async def run_system_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Inspects Raspberry Pi 4 hardware, power health, Docker containers, and self-diagnostic logs."""
    t0 = time.perf_counter()
    msg = message.lower()
    tools: List[str] = ["pi4:sysfs/proc", "docker:GET /containers/json"]
    notes: List[str] = []
    data: Dict[str, Any] = {}
    actions: List[Dict[str, str]] = []

    cpu_temp = None
    temp_path = Path("/sys/class/thermal/thermal_zone0/temp")
    if temp_path.is_file():
        try:
            cpu_temp = round(int(temp_path.read_text().strip()) / 1000.0, 1)
        except Exception:
            pass

    under_volt = read_under_voltage_alarm()
    mem_used_gb = mem_total_gb = mem_pct = 0.0
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            vals = {}
            for line in meminfo.read_text().splitlines():
                p = line.split()
                if len(p) >= 2:
                    vals[p[0].rstrip(":")] = int(p[1])
            tot = vals.get("MemTotal", 0)
            avail = vals.get("MemAvailable", vals.get("MemFree", 0))
            if tot > 0:
                used = max(tot - avail, 0)
                mem_total_gb = round(tot / (1024 * 1024), 2)
                mem_used_gb = round(used / (1024 * 1024), 2)
                mem_pct = round((used / tot) * 100.0, 1)
        except Exception:
            pass

    disk = shutil.disk_usage("/")
    disk_free_gb = round(disk.free / (1024**3), 1)
    disk_total_gb = round(disk.total / (1024**3), 1)

    power_txt = "ไฟนิ่งปกติ (5.1V OK)" if under_volt is False else ("พบอาการไฟตก!" if under_volt is True else "ไม่ทราบสถานะไฟ")
    temp_txt = f"{cpu_temp}°C" if cpu_temp is not None else "N/A"
    notes.append(f"Pi 4: CPU {temp_txt} | {power_txt} | RAM {mem_used_gb}/{mem_total_gb} GB ({mem_pct}%) | พื้นที่ว่าง {disk_free_gb}/{disk_total_gb} GB")

    docker_info = await list_containers()
    data["hardware"] = {
        "cpu_temp_c": cpu_temp,
        "under_voltage": under_volt,
        "mem_used_gb": mem_used_gb,
        "mem_total_gb": mem_total_gb,
        "mem_percent": mem_pct,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "cpu_cores": os.cpu_count() or 4,
    }
    data["docker"] = docker_info

    mentioned = find_container_in_text(message)
    wants_diag = any(k in msg for k in ("log", "error", "err", "พัง", "ค้าง", "ทำไม", "ไม่ทำงาน", "ไม่เทรด", "ปัญหา", "วิเคราะห์"))
    wants_restart = any(k in msg for k in ("restart", "รีสตาร์ท", "เริ่มใหม่"))

    if docker_info.get("available"):
        running = docker_info.get("running", 0)
        total = docker_info.get("total", 0)
        stopped = [c["name"] for c in docker_info.get("containers", []) if c["state"] != "running"]
        unhealthy = [c["name"] for c in docker_info.get("containers", []) if c["health"] == "unhealthy"]
        if stopped or unhealthy:
            notes.append(f"Docker {running}/{total} ทำงาน (หยุด: {', '.join(stopped) or '-'}, unhealthy: {', '.join(unhealthy) or '-'})")
        else:
            notes.append(f"Docker ทั้งหมด {running}/{total} คอนเทนเนอร์ทำงานปกติ")

        # Self-diagnostic redacted log fetch
        diag_target = mentioned or (stopped[0] if stopped else (unhealthy[0] if unhealthy else None))
        if wants_diag and diag_target:
            tools.append(f"docker:GET /containers/{diag_target}/logs?tail=35")
            log_res = await get_container_logs(diag_target, tail=35)
            if log_res.get("ok"):
                snippet = (log_res.get("logs") or "").strip()[-1400:]
                data["diagnostic_logs"] = {"container": diag_target, "tail": snippet}
                notes.append(f"Log ล่าสุดของ {diag_target} (คัดกรองความลับแล้ว):\n{snippet}")

        # Safe confirmation button for restart requests (never auto-executes)
        if wants_restart and mentioned and mentioned != "orbit-multi-agents":
            actions.append(
                {
                    "label": f"🔄 ยืนยันรีสตาร์ท {mentioned}",
                    "method": "POST",
                    "url": f"/api/docker/containers/{mentioned}/restart",
                }
            )
    else:
        notes.append("ไม่สามารถเชื่อม Docker socket ได้")

    return AgentResult(
        agent="System & Docker Agent",
        ok=True,
        summary=" | ".join(notes),
        data=data,
        tools_used=tools,
        duration_ms=int((time.perf_counter() - t0) * 1000),
        suggested_actions=actions,
    )


async def run_media_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Inspects Media Downloader Pro status, engines, disk space, and saved library count."""
    t0 = time.perf_counter()
    tools: List[str] = ["media:GET /api/system-status", "media:GET /api/files"]
    st = await _safe_get(f"{cfg.media_url}/api/system-status")
    files = await _safe_get(f"{cfg.media_url}/api/files")
    notes: List[str] = []
    data: Dict[str, Any] = {"status": st, "files": files}

    if st["ok"]:
        d = st["data"]
        disk = d.get("disk") or {}
        engines = d.get("engines") or {}
        free_str = disk.get("free_formatted") or f"{disk.get('free_gb', '?')} GB"
        notes.append(
            f"Media Downloader พร้อมใช้งาน (yt-dlp {engines.get('yt_dlp', '-')}, gallery-dl {engines.get('gallery_dl', '-')}) "
            f"| พื้นที่ว่าง {free_str}"
        )
    else:
        notes.append("Media Downloader ออฟไลน์")

    if files["ok"]:
        raw_files = files["data"]
        items = raw_files.get("files", []) if isinstance(raw_files, dict) else (raw_files if isinstance(raw_files, list) else [])
        notes.append(f"ไฟล์ในคลังทั้งหมด {len(items)} รายการ")

    return AgentResult(
        agent="Media & Utility Agent",
        ok=bool(st["ok"]),
        summary=" | ".join(notes),
        data=data,
        tools_used=tools,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )


_WEB_PREFIX_RE = re.compile(
    r"^(?:ช่วย)?(?:ค้นเว็บ|ค้นหาเว็บ|หาข้อมูลเว็บ|ค้นหาออนไลน์|ค้นหาจากเน็ต|เช็กเว็บ|search\s+web|google\s+หา|ค้นหา)\s*[:：]?\s*",
    re.IGNORECASE,
)
_DDG_LINK_RE = re.compile(
    r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_DDG_SNIP_RE = re.compile(
    r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>|<div[^>]*class="result__snippet"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_html_text(raw: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(_HTML_TAG_RE.sub(" ", raw or ""))).strip()


def _extract_ddg_url(href: str) -> str:
    m = re.search(r"[?&]uddg=([^&]+)", href)
    if m:
        return unquote(m.group(1))
    return href


async def run_web_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Lightweight async web search (DuckDuckGo HTML + Instant Answer fallback) & optional n8n webhook plug-in."""
    t0 = time.perf_counter()
    query = _WEB_PREFIX_RE.sub("", (message or "").strip()).strip() or (message or "").strip()
    tools: List[str] = []
    hits: List[Dict[str, str]] = []
    notes: List[str] = []

    client = get_http_client()
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept-Language": "th-TH,th;q=0.9,en;q=0.8",
    }

    # 1) DuckDuckGo lightweight HTML search (no API key, 4s timeout)
    try:
        tools.append("web:ddg_html")
        r = await client.get(
            f"https://html.duckduckgo.com/html/?q={quote_plus(query)}",
            headers=headers,
            timeout=4.0,
            follow_redirects=True,
        )
        if r.status_code == 200 and r.text:
            links = _DDG_LINK_RE.findall(r.text)
            snips = _DDG_SNIP_RE.findall(r.text)
            for idx, (href, raw_title) in enumerate(links[:4]):
                title = _clean_html_text(raw_title)
                snip_raw = (snips[idx][0] or snips[idx][1]) if idx < len(snips) else ""
                snippet = _clean_html_text(snip_raw)[:220]
                url = _extract_ddg_url(href)
                if title:
                    hits.append({"title": title, "snippet": snippet, "url": url})
    except Exception as exc:
        notes.append(f"DDG HTML ไม่พร้อมใช้งาน ({redact_secrets(str(exc))[:60]})")

    # 2) Fallback to DuckDuckGo Instant Answer JSON if HTML returned no hits
    if not hits:
        try:
            tools.append("web:ddg_instant")
            r2 = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"},
                headers=headers,
                timeout=3.5,
            )
            if r2.status_code == 200:
                d = r2.json()
                abstract = (d.get("AbstractText") or "").strip()
                if abstract:
                    hits.append(
                        {
                            "title": d.get("Heading") or query,
                            "snippet": abstract[:260],
                            "url": d.get("AbstractURL") or "",
                        }
                    )
                for topic in (d.get("RelatedTopics") or [])[:3]:
                    if isinstance(topic, dict) and topic.get("Text"):
                        hits.append(
                            {
                                "title": topic.get("Text", "")[:80],
                                "snippet": topic.get("Text", "")[:220],
                                "url": topic.get("FirstURL") or "",
                            }
                        )
        except Exception as exc:
            notes.append(f"DDG Instant API error ({redact_secrets(str(exc))[:60]})")

    # 3) Optional n8n Tool Webhook Plug-in
    if cfg.n8n_tool_webhook_url and any(k in (message or "").lower() for k in ("webhook", "n8n tool", "ทริกเกอร์")):
        tools.append("tool:n8n_webhook")
        wh_res = await _safe_post(cfg.n8n_tool_webhook_url, payload={"query": query, "source": "orbitpi-ai"})
        if wh_res.get("ok"):
            notes.append(f"n8n Tool ตอบกลับ: {redact_secrets(json.dumps(wh_res['data'], ensure_ascii=False))[:300]}")
        else:
            notes.append(f"n8n Tool ไม่ตอบสนอง ({wh_res.get('error', '')[:80]})")

    if hits:
        lines = [f"ผลการค้นหาเว็บสำหรับ '{query}':"]
        for i, h in enumerate(hits[:4], 1):
            lines.append(f"{i}. {h['title']} — {h['snippet']} ({h['url']})")
        summary = "\n".join(lines)
    else:
        summary = f"ไม่พบผลค้นหาเว็บสำหรับ '{query}'" + (f" ({' | '.join(notes)})" if notes else "")

    return AgentResult(
        agent="Web Search & Tools Agent",
        ok=bool(hits),
        summary=redact_secrets(summary),
        data={"query": query, "hits": hits},
        tools_used=tools,
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )
