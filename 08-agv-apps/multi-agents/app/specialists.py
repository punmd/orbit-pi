"""Specialist Agents for OrbitPi: Ops/Remote, POS, Market/Trading, and Briefing/Trends."""
from __future__ import annotations

import json
from typing import Any, Dict, List

import httpx

from app.config import AgentResult, HubConfig

HTTP_TIMEOUT = 5.0


async def _safe_get(url: str, headers: Dict[str, str] | None = None) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r = await client.get(url, headers=headers or {})
            r.raise_for_status()
            return {"ok": True, "data": r.json()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def _safe_post(
    url: str,
    payload: Dict[str, Any] | None = None,
    headers: Dict[str, str] | None = None,
) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r = await client.post(url, json=payload, headers=headers or {})
            r.raise_for_status()
            return {"ok": True, "data": r.json()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _load_briefing_json(cfg: HubConfig) -> Dict[str, Any] | None:
    if not cfg.briefing_path.is_file():
        return None
    try:
        return json.loads(cfg.briefing_path.read_text(encoding="utf-8"))
    except Exception:
        return None


async def run_ops_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Handles 03-adblock (stats/reload) and 04-remote (health, WoL, PC metrics)."""
    msg = message.lower()
    tools: List[str] = []
    data: Dict[str, Any] = {}
    notes: List[str] = []

    if any(k in msg for k in ("adblock", "dns", "โฆษณา", "บล็อก", "ทั้งหมด", "สถานะ")):
        if any(k in msg for k in ("reload", "รีโหลด", "อัปเดตกฎ")):
            tools.append("adblock:POST /reload")
            res = await _safe_post(f"{cfg.adblock_url}/reload")
            data["adblock_reload"] = res
            notes.append("รีโหลดกฎ Ad Blocker สำเร็จ" if res["ok"] else f"Ad Blocker ออฟไลน์ ({res['error']})")
        else:
            tools.append("adblock:GET /stats")
            res = await _safe_get(f"{cfg.adblock_url}/stats")
            data["adblock_stats"] = res
            if res["ok"]:
                st = res["data"]
                notes.append(
                    f"Ad Blocker ทำงานปกติ: บล็อกไปแล้ว {st.get('blocked_queries', 0):,} / "
                    f"{st.get('total_queries', 0):,} queries ({st.get('blocked_domains', 0):,} โดเมนในลิสต์)"
                )
            else:
                notes.append("Ad Blocker ยังไม่ได้เปิดรันบนเครื่องนี้ (ออฟไลน์)")

    if any(k in msg for k in ("wol", "ปลุก", "เปิดคอม", "เปิด pc")):
        tools.append("remote:POST /api/wol")
        headers = {"Authorization": f"Bearer {cfg.remote_token}"} if cfg.remote_token else {}
        res = await _safe_post(f"{cfg.remote_url}/api/wol", payload={}, headers=headers)
        data["wol"] = res
        notes.append("ส่งสัญญาณ Wake-on-LAN ปลุก PC แล้ว" if res["ok"] else f"ส่ง WoL ไม่สำเร็จ ({res['error']})")
    elif any(k in msg for k in ("remote", "รีโมท", "pc", "คอม", "mqtt", "รถ", "ทั้งหมด", "สถานะ")):
        tools.append("remote:GET /health")
        res = await _safe_get(f"{cfg.remote_url}/health")
        data["remote_health"] = res
        notes.append("Remote Controller ออนไลน์พร้อมใช้งาน" if res["ok"] else "Remote Controller ยังไม่ได้เปิดรัน (ออฟไลน์)")

    return AgentResult(
        agent="Ops & Remote Agent",
        ok=any(v.get("ok") for v in data.values()) if data else True,
        summary=" | ".join(notes) if notes else "ตรวจสอบสถานะ Ops & Remote เรียบร้อย",
        data=data,
        tools_used=tools,
    )


async def run_pos_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Handles 06-pos (today's sales summary, low stock check, online SQLite backup)."""
    msg = message.lower()
    tools: List[str] = []
    data: Dict[str, Any] = {}
    notes: List[str] = []

    if any(k in msg for k in ("backup", "สำรอง")):
        tools.append("pos:POST /api/backup")
        headers = {"X-API-Key": cfg.pos_backup_key} if cfg.pos_backup_key else {}
        res = await _safe_post(f"{cfg.pos_url}/api/backup", headers=headers)
        data["pos_backup"] = res
        if res["ok"]:
            b = res["data"]
            notes.append(f"สำรองฐานข้อมูล POS สำเร็จ: {b.get('backup_file')} ({b.get('size_kb')} KB)")
        else:
            notes.append(f"ไม่สามารถสำรอง POS ได้ ({res['error']})")
    else:
        tools.append("pos:GET /api/summary/today")
        res = await _safe_get(f"{cfg.pos_url}/api/summary/today")
        data["pos_summary"] = res
        if res["ok"]:
            s = res["data"]
            notes.append(f"ยอดขาย POS วันนี้ ({s.get('date')}): ฿{s.get('revenue', 0):,.2f} ({s.get('orders_count', 0)} บิล)")
        else:
            notes.append("ระบบ POS ยังไม่ได้เปิดรันบนเครื่องนี้ (ออฟไลน์)")

        if any(k in msg for k in ("สต็อก", "สินค้า", "stock", "ใกล้หมด")):
            tools.append("pos:GET /api/products")
            prod_res = await _safe_get(f"{cfg.pos_url}/api/products")
            data["pos_products"] = prod_res
            if prod_res["ok"]:
                low = [p["name"] for p in prod_res["data"] if p.get("stock", 0) <= 10]
                notes.append(f"สินค้าใกล้หมด (<=10 ชิ้น): {', '.join(low)}" if low else "สต็อกสินค้าทุกรายการอยู่ในเกณฑ์ปกติ")

    return AgentResult(
        agent="POS & Business Agent",
        ok=any(v.get("ok") for v in data.values()),
        summary=" | ".join(notes),
        data=data,
        tools_used=tools,
    )


async def run_market_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Handles 07-trading-bot status/PnL and market tickers from Morning Briefing."""
    tools: List[str] = ["trading:GET /status", "briefing:read data.json"]
    data: Dict[str, Any] = {}
    notes: List[str] = []

    bot_res = await _safe_get(f"{cfg.trading_url}/status")
    data["trading_bot"] = bot_res
    if bot_res["ok"]:
        b = bot_res["data"]
        notes.append(
            f"Gold Bot ({b.get('mode')} / {b.get('symbol')}): "
            f"เทรดวันนี้ {b.get('today_trades', 0)} ออเดอร์ | PnL ${b.get('today_pnl_usd', 0):+.2f}"
        )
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
        summary=" | ".join(notes),
        data=data,
        tools_used=tools,
    )


async def run_briefing_agent(message: str, cfg: HubConfig) -> AgentResult:
    """Reads Morning Briefing data.json for news, executive summary, and Thailand trends."""
    tools = ["briefing:read data.json"]
    briefing = _load_briefing_json(cfg)
    if not briefing:
        return AgentResult(
            agent="Briefing & Trends Agent",
            ok=False,
            summary="ไม่พบไฟล์ Morning Briefing (dist/data.json) — กรุณารัน briefing.py ก่อน",
            tools_used=tools,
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
    )
