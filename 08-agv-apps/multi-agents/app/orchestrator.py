"""Coordinator Agent: routes requests, runs Smart LLM Fallback Chain (Gemini + OpenRouter), and keeps short-term memory."""
from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

import httpx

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

# Short-term conversation memory (last 6 turns, RAM-only — zero SD writes)
CHAT_MEMORY: Deque[Dict[str, str]] = deque(maxlen=6)


def clear_memory() -> None:
    CHAT_MEMORY.clear()


def route_deterministic(message: str) -> List[str]:
    """Fast zero-dependency intent router."""
    msg = message.lower()
    selected: List[str] = []

    if any(k in msg for k in ("ทั้งหมด", "ภาพรวม", "overview", "status all", "สถานะระบบ")):
        return ["briefing", "market", "pos", "ops"]

    if any(k in msg for k in ("adblock", "dns", "โฆษณา", "บล็อก")):
        selected.append("ops")
    if any(k in msg for k in ("pos", "ยอดขาย", "หน้าร้าน", "สต็อก", "สินค้า", "backup", "สำรอง")):
        selected.append("pos")
    if any(k in msg for k in ("ทอง", "gold", "xau", "บอต", "เทรด", "trading", "ตลาด", "หุ้น", "set", "btc", "ค่าเงิน")):
        selected.append("market")
    if any(k in msg for k in ("ข่าว", "briefing", "สรุปเช้า", "เทรนด์", "trend", "twitter", "google")):
        selected.append("briefing")

    return selected or ["briefing", "ops"]


def _build_prompt(message: str, results: List[AgentResult]) -> str:
    agent_payload = [
        {"agent": r.agent, "ok": r.ok, "summary": r.summary, "tools_used": r.tools_used}
        for r in results
    ]
    history_block = ""
    if CHAT_MEMORY:
        turns = "\n".join(f"- ผู้ใช้: {t['user']}\n  OrbitPi: {t['assistant'][:300]}" for t in CHAT_MEMORY)
        history_block = f"\nประวัติการคุยล่าสุด:\n{turns}\n"

    return (
        "คุณคือ Coordinator AI ของระบบ OrbitPi (Home Micro-Server ส่วนตัวบน Raspberry Pi 4) "
        "จงใช้ข้อมูลจริงจาก Specialist Agents และบริบทการคุยล่าสุดเพื่อตอบผู้ใช้เป็นภาษาไทยที่กระชับ ชัดเจน และตรงประเด็น:\n"
        f"{history_block}\n"
        f"คำสั่งผู้ใช้ปัจจุบัน: {message}\n"
        f"ผลจาก Specialist Agents: {json.dumps(agent_payload, ensure_ascii=False)}"
    )


# In-memory Circuit Breaker for NVIDIA NIM (3 consecutive failures -> 30 min cooldown)
_NVIDIA_CB: Dict[str, Any] = {
    "failures": 0,
    "open_until": 0.0,
    "alerted": False,
}
_NVIDIA_CB_THRESHOLD = 3
_NVIDIA_CB_COOLDOWN_SEC = 1800.0


def reset_nvidia_circuit_breaker() -> None:
    _NVIDIA_CB["failures"] = 0
    _NVIDIA_CB["open_until"] = 0.0
    _NVIDIA_CB["alerted"] = False


async def _notify_system_telegram(cfg: HubConfig, text: str) -> None:
    if not cfg.telegram_bot_token or not cfg.telegram_chat_id:
        return
    payload: Dict[str, Any] = {
        "chat_id": cfg.telegram_chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if cfg.telegram_system_topic_id.isdigit():
        payload["message_thread_id"] = int(cfg.telegram_system_topic_id)
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            await client.post(
                f"https://api.telegram.org/bot{cfg.telegram_bot_token}/sendMessage",
                json=payload,
            )
    except Exception:
        pass


async def _call_nvidia(prompt: str, cfg: HubConfig, model: Optional[str] = None) -> Optional[str]:
    if not cfg.nvidia_api_key:
        return None
    now = time.time()
    if now < float(_NVIDIA_CB["open_until"]):
        return None
    target_model = (model or cfg.nvidia_model).strip()
    if not target_model:
        return None
    try:
        headers = {
            "Authorization": f"Bearer {cfg.nvidia_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": target_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": 1200,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        async with httpx.AsyncClient(timeout=18.0) as client:
            r = await client.post(f"{cfg.nvidia_base_url}/chat/completions", json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
            text = (data["choices"][0]["message"]["content"] or "").strip()
            if text:
                reset_nvidia_circuit_breaker()
                return text
    except Exception as exc:
        print(f"[WARN] NVIDIA NIM ({target_model}) failed: {exc}")
        _NVIDIA_CB["failures"] = int(_NVIDIA_CB["failures"]) + 1
        if _NVIDIA_CB["failures"] >= _NVIDIA_CB_THRESHOLD:
            _NVIDIA_CB["open_until"] = now + _NVIDIA_CB_COOLDOWN_SEC
            if not _NVIDIA_CB["alerted"]:
                _NVIDIA_CB["alerted"] = True
                await _notify_system_telegram(
                    cfg,
                    "🟡 <b>ORBITPI OPS • AI FAILOVER</b>\n"
                    f"<blockquote><b>Provider:</b> NVIDIA NIM (<code>{target_model}</code>)\n"
                    f"<b>Trigger:</b> ขัดข้องติดกัน {_NVIDIA_CB_THRESHOLD} ครั้ง\n"
                    "<b>Action:</b> พักเรียก 30 นาที และสลับใช้ Gemini / OpenRouter อัตโนมัติแล้ว</blockquote>",
                )
    return None


def _call_gemini(prompt: str, api_key: str, model: str) -> Optional[str]:
    if not api_key or not model:
        return None
    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(model=model, contents=prompt)
        text = (resp.text or "").strip()
        return text or None
    except Exception as exc:
        print(f"[WARN] Gemini ({model}) failed: {exc}")
        return None


async def _call_openrouter(prompt: str, api_key: str, model: str) -> Optional[str]:
    if not api_key or not model:
        return None
    try:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://orbitpi.local",
            "X-Title": "OrbitPi Multi-Agent Hub",
        }
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
        }
        async with httpx.AsyncClient(timeout=25.0) as client:
            r = await client.post("https://openrouter.ai/api/v1/chat/completions", json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
            text = (data["choices"][0]["message"]["content"] or "").strip()
            return text or None
    except Exception as exc:
        print(f"[WARN] OpenRouter ({model}) failed: {exc}")
        return None


def _synthesize_fallback(results: List[AgentResult]) -> str:
    lines = ["สรุปผลจากทีม OrbitPi Multi-Agents (Offline Fallback Mode):"]
    for r in results:
        icon = "[OK]" if r.ok else "[OFFLINE]"
        lines.append(f"{icon} [{r.agent}] {r.summary}")
    return "\n".join(lines)


async def _run_llm_chain(
    prompt: str,
    cfg: HubConfig,
    model_override: Optional[str] = None,
) -> Tuple[Optional[str], str]:
    """Smart Fallback Chain: NVIDIA NIM (with Circuit Breaker) -> Gemini -> OpenRouter -> Offline."""
    ov = (model_override or "").strip()

    # Explicit NVIDIA NIM model selected (e.g. nvidia:meta/llama-3.3-70b-instruct)
    if ov.startswith("nvidia:"):
        nv_model = ov.split(":", 1)[1]
        text = await _call_nvidia(prompt, cfg, nv_model)
        if text:
            return text, f"NVIDIA NIM ({nv_model})"

    # Explicit OpenRouter model selected (e.g. deepseek/deepseek-r1:free or qwen/...)
    if ov.startswith("openrouter:"):
        or_model = ov.split(":", 1)[1]
        if cfg.openrouter_api_key:
            text = await _call_openrouter(prompt, cfg.openrouter_api_key, or_model)
            if text:
                return text, f"OpenRouter ({or_model})"
        else:
            print("[WARN] OpenRouter selected but OPENROUTER_API_KEY is not set; falling back.")

    # Explicit Gemini model selected
    if ov.startswith("gemini:"):
        gm = ov.split(":", 1)[1]
        text = await asyncio.to_thread(_call_gemini, prompt, cfg.gemini_api_key, gm)
        if text:
            return text, f"Gemini AI ({gm})"

    # Default Smart Fallback Chain: NVIDIA NIM -> Gemini -> OpenRouter -> Offline
    if cfg.nvidia_api_key:
        text = await _call_nvidia(prompt, cfg, cfg.nvidia_model)
        if text:
            return text, f"NVIDIA NIM ({cfg.nvidia_model})"

    for gm in dict.fromkeys([cfg.gemini_model, cfg.gemini_fallback_model]):
        text = await asyncio.to_thread(_call_gemini, prompt, cfg.gemini_api_key, gm)
        if text:
            return text, f"Gemini AI ({gm})"

    if cfg.openrouter_api_key:
        text = await _call_openrouter(prompt, cfg.openrouter_api_key, cfg.openrouter_model)
        if text:
            return text, f"OpenRouter ({cfg.openrouter_model})"

    return None, "Offline Fallback Mode"


async def handle_user_message(
    message: str,
    cfg: HubConfig,
    model_override: Optional[str] = None,
) -> Dict[str, Any]:
    targets = route_deterministic(message)
    tasks = [SPECIALIST_MAP[t](message, cfg) for t in targets]
    results: List[AgentResult] = await asyncio.gather(*tasks)

    prompt = _build_prompt(message, results)
    reply_text, mode_label = await _run_llm_chain(prompt, cfg, model_override=model_override)
    if not reply_text:
        reply_text = _synthesize_fallback(results)

    CHAT_MEMORY.append({"user": message, "assistant": reply_text})

    return {
        "reply": reply_text,
        "mode": mode_label,
        "memory_turns": len(CHAT_MEMORY),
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
