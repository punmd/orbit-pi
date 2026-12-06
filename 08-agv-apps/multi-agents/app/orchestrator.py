"""Coordinator Agent: routes Thai/English requests to Specialist Agents and synthesizes replies."""
from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List

from app.config import AgentResult, HubConfig
from app.specialists import (
    run_briefing_agent,
    run_market_agent,
    run_ops_agent,
    run_pos_agent,
)

SPECIALIST_MAP = {
    "ops": run_ops_agent,
    "pos": run_pos_agent,
    "market": run_market_agent,
    "briefing": run_briefing_agent,
}


def route_deterministic(message: str) -> List[str]:
    """Fast zero-dependency intent router used as Fallback Mode or pre-filter."""
    msg = message.lower()
    selected: List[str] = []

    if any(k in msg for k in ("ทั้งหมด", "ภาพรวม", "overview", "status all", "สถานะระบบ")):
        return ["briefing", "market", "pos", "ops"]

    if any(k in msg for k in ("adblock", "dns", "โฆษณา", "บล็อก", "wol", "ปลุก", "เปิดคอม", "remote", "รีโมท", "mqtt", "รถ")):
        selected.append("ops")
    if any(k in msg for k in ("pos", "ยอดขาย", "หน้าร้าน", "สต็อก", "สินค้า", "backup", "สำรอง")):
        selected.append("pos")
    if any(k in msg for k in ("ทอง", "gold", "xau", "บอต", "เทรด", "trading", "ตลาด", "หุ้น", "set", "btc", "ค่าเงิน")):
        selected.append("market")
    if any(k in msg for k in ("ข่าว", "briefing", "สรุปเช้า", "เทรนด์", "trend", "twitter", "google")):
        selected.append("briefing")

    return selected or ["briefing", "ops"]


def _synthesize_with_gemini(
    message: str,
    results: List[AgentResult],
    cfg: HubConfig,
) -> tuple[str, bool]:
    if not cfg.gemini_api_key:
        return _synthesize_fallback(results), False

    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=cfg.gemini_api_key)
        agent_payload = [
            {
                "agent": r.agent,
                "ok": r.ok,
                "summary": r.summary,
                "tools_used": r.tools_used,
            }
            for r in results
        ]
        prompt = (
            "คุณคือ Coordinator AI ของระบบ OrbitPi (Home Micro-Server ส่วนตัว) "
            "จงสรุปผลลัพธ์จาก Specialist Agents ด้านล่างตอบกลับผู้ใช้เป็นภาษาไทยที่กระชับ ชัดเจน อ่านง่าย:\n"
            f"คำสั่งผู้ใช้: {message}\n"
            f"ผลจาก Specialist Agents: {json.dumps(agent_payload, ensure_ascii=False)}"
        )
        resp = client.models.generate_content(model=cfg.gemini_model, contents=prompt)
        text = (resp.text or "").strip()
        if text:
            return text, True
    except Exception as exc:
        print(f"[WARN] Gemini Coordinator fallback triggered: {exc}")

    return _synthesize_fallback(results), False


def _synthesize_fallback(results: List[AgentResult]) -> str:
    lines = ["สรุปผลจากทีม OrbitPi Multi-Agents (Fallback Mode):"]
    for r in results:
        icon = "✅" if r.ok else "⚠️"
        lines.append(f"{icon} [{r.agent}] {r.summary}")
    return "\n".join(lines)


async def handle_user_message(message: str, cfg: HubConfig) -> Dict[str, Any]:
    targets = route_deterministic(message)
    tasks = [SPECIALIST_MAP[t](message, cfg) for t in targets]
    results: List[AgentResult] = await asyncio.gather(*tasks)

    reply_text, used_ai = _synthesize_with_gemini(message, results, cfg)
    return {
        "reply": reply_text,
        "mode": f"Gemini AI ({cfg.gemini_model})" if used_ai else "Fallback Router Mode",
        "delegated_agents": [
            {
                "agent": r.agent,
                "ok": r.ok,
                "tools_used": r.tools_used,
                "summary": r.summary,
            }
            for r in results
        ],
    }
