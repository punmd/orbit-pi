"""Specialist Agents for OrbitPi: Ops/Remote, POS, Market/Trading, and Briefing/Trends."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import httpx

from app.config import AgentResult, HubConfig

HTTP_TIMEOUT = 5.0
BKK_TZ = timezone(timedelta(hours=7))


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
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r = await client.get(
                f"{cfg.supabase_url}/rest/v1/transactions",
                params={"select": "amount,type,payment_method,category,created_at", "created_at": f"gte.{today_start}"},
                headers=headers,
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
        return {"ok": False, "error": str(exc)}


async def backup_supabase_pos(cfg: HubConfig) -> Dict[str, Any]:
    """Trigger immediate Supabase POS Keep-Alive + local JSON snapshot."""
    if not cfg.supabase_url or not cfg.supabase_anon_key:
        return {"ok": False, "error": "Supabase not configured"}
    headers = {
        "apikey": cfg.supabase_anon_key,
        "Authorization": f"Bearer {cfg.supabase_anon_key}",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r_set = await client.get(f"{cfg.supabase_url}/rest/v1/shop_settings?select=*", headers=headers)
            r_tx = await client.get(
                f"{cfg.supabase_url}/rest/v1/transactions?select=*&order=created_at.desc&limit=5000",
                headers=headers,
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
        return {"ok": False, "error": str(exc)}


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
    """Handles Zero-Token POS (Supabase) or fallback local POS (sales, expenses, backup)."""
    msg = message.lower()
    tools: List[str] = []
    data: Dict[str, Any] = {}
    notes: List[str] = []
    use_supabase = bool(cfg.supabase_url and cfg.supabase_anon_key)

    if any(k in msg for k in ("backup", "สำรอง")):
        if use_supabase:
            tools.append("supabase:backup_pos_snapshot")
            res = await backup_supabase_pos(cfg)
        else:
            tools.append("pos:POST /api/backup")
            headers = {"X-API-Key": cfg.pos_backup_key} if cfg.pos_backup_key else {}
            res = await _safe_post(f"{cfg.pos_url}/api/backup", headers=headers)
        data["pos_backup"] = res
        if res["ok"]:
            b = res["data"]
            extra = f" ({b.get('transactions_count')} รายการ)" if "transactions_count" in b else ""
            notes.append(f"สำรองฐานข้อมูล POS สำเร็จ: {b.get('backup_file')} ({b.get('size_kb')} KB){extra}")
        else:
            notes.append(f"ไม่สามารถสำรอง POS ได้ ({res['error']})")
    else:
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
