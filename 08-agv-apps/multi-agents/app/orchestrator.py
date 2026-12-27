"""Coordinator Agent: smart routing, 6 Specialists, SSE token streaming, and Smart LLM Fallback Chain."""
from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from typing import Any, AsyncGenerator, Deque, Dict, List, Optional, Tuple

import httpx

from app.config import AgentResult, HubConfig
from app.specialists import (
    run_briefing_agent,
    run_market_agent,
    run_media_agent,
    run_ops_agent,
    run_pos_agent,
    run_system_agent,
)

SPECIALIST_MAP = {
    "system": run_system_agent,
    "ops": run_ops_agent,
    "pos": run_pos_agent,
    "market": run_market_agent,
    "briefing": run_briefing_agent,
    "media": run_media_agent,
}

SPECIALIST_LABELS = {
    "system": "System & Docker Agent",
    "ops": "Ops & Adblock Agent",
    "pos": "POS & Business Agent",
    "market": "Market & Trading Agent",
    "briefing": "Briefing & Trends Agent",
    "media": "Media & Utility Agent",
}

# Short-term conversation memory (last 8 turns, RAM-only — zero SD writes)
CHAT_MEMORY: Deque[Dict[str, str]] = deque(maxlen=8)


def clear_memory() -> None:
    CHAT_MEMORY.clear()


def route_deterministic(message: str) -> List[str]:
    """Fast zero-dependency intent router with Direct LLM mode for general questions."""
    msg = message.lower()
    selected: List[str] = []

    if any(k in msg for k in ("ทั้งหมด", "ภาพรวม", "overview", "status all", "สถานะระบบ", "ทั้งบ้าน", "สรุประบบ", "health report")):
        return ["system", "briefing", "market", "pos", "ops", "media"]

    if any(k in msg for k in ("pi", "cpu", "ram", "temp", "อุณหภูมิ", "ไฟตก", "voltage", "power", "docker", "container", "คอนเทนเนอร์", "เครื่อง", "ฮาร์ดแวร์", "disk", "พื้นที่")):
        selected.append("system")
    if any(k in msg for k in ("adblock", "dns", "โฆษณา", "บล็อก")):
        selected.append("ops")
    if any(k in msg for k in ("pos", "ยอดขาย", "หน้าร้าน", "สต็อก", "สินค้า", "backup", "สำรอง", "ร้าน")):
        selected.append("pos")
    if any(k in msg for k in ("ทอง", "gold", "xau", "บอต", "เทรด", "trading", "ตลาด", "หุ้น", "set", "btc", "ค่าเงิน", "พอร์ต")):
        selected.append("market")
    if any(k in msg for k in ("ข่าว", "briefing", "สรุปเช้า", "เทรนด์", "trend", "twitter", "google")):
        selected.append("briefing")
    if any(k in msg for k in ("media", "โหลด", "download", "youtube", "tiktok", "instagram", "yt-dlp", "ไฟล์ในคลัง")):
        selected.append("media")

    # If none matched, return [] -> Direct AI Assistant mode (fast, no unnecessary tool calls)
    return selected


def _build_prompt(
    message: str,
    results: List[AgentResult],
    history: Optional[List[Dict[str, str]]] = None,
) -> str:
    turns_src = history[-6:] if history else list(CHAT_MEMORY)[-6:]
    history_block = ""
    if turns_src:
        lines = []
        for t in turns_src:
            u = (t.get("user") or "").strip()
            a = (t.get("assistant") or "").strip()[:360]
            if u:
                lines.append(f"- ผู้ใช้: {u}\n  OrbitPi: {a}")
        if lines:
            history_block = "\nประวัติการคุยล่าสุด:\n" + "\n".join(lines) + "\n"

    if results:
        agent_payload = [
            {
                "agent": r.agent,
                "ok": r.ok,
                "duration_ms": r.duration_ms,
                "summary": r.summary,
                "tools_used": r.tools_used,
            }
            for r in results
        ]
        return (
            "คุณคือ Coordinator AI ระดับผู้เชี่ยวชาญของระบบ OrbitPi (Home Micro-Server ส่วนตัวบน Raspberry Pi 4)\n"
            "จงใช้ข้อมูลสดจาก Specialist Agents ด้านล่างตอบผู้ใช้เป็นภาษาไทยที่กระชับ คมชัด จัดโครงสร้างด้วย Markdown สวยงาม (หัวข้อ, Bullet, ตัวหนา, ตารางเมื่อเหมาะ) และแนะนำ Action ต่อไปถ้ามีจุดที่ควรระวัง:\n"
            f"{history_block}\n"
            f"คำสั่งผู้ใช้ปัจจุบัน: {message}\n"
            f"ผลจาก Specialist Agents: {json.dumps(agent_payload, ensure_ascii=False)}"
        )

    return (
        "คุณคือ OrbitPi AI Assistant ผู้ช่วยอัจฉริยะส่วนตัวบน Raspberry Pi 4\n"
        "ตอบคำถามผู้ใช้เป็นภาษาไทยที่ชัดเจน ตรงประเด็น จัดรูปแบบ Markdown ให้อ่านง่าย (หัวข้อ, ข้อย่อย, โค้ดบล็อกเมื่อจำเป็น):\n"
        f"{history_block}\n"
        f"คำสั่งผู้ใช้ปัจจุบัน: {message}"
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


def get_provider_status(cfg: HubConfig) -> Dict[str, Any]:
    """Return live configured LLM providers & Circuit Breaker status for UI model selector."""
    now = time.time()
    nv_cooldown = max(0, int(float(_NVIDIA_CB["open_until"]) - now))
    options: List[Dict[str, str]] = [
        {"value": "", "label": "Auto Smart Chain (NVIDIA → Gemini → OpenRouter)", "provider": "auto"}
    ]
    if cfg.nvidia_api_key:
        cb_tag = f" [พัก {nv_cooldown}s]" if nv_cooldown > 0 else ""
        options.append(
            {
                "value": f"nvidia:{cfg.nvidia_model}",
                "label": f"NVIDIA NIM • {cfg.nvidia_model.split('/')[-1]}{cb_tag}",
                "provider": "nvidia",
            }
        )
    if cfg.gemini_api_key:
        options.append(
            {
                "value": f"gemini:{cfg.gemini_model}",
                "label": f"Gemini • {cfg.gemini_model}",
                "provider": "gemini",
            }
        )
        if cfg.gemini_fallback_model and cfg.gemini_fallback_model != cfg.gemini_model:
            options.append(
                {
                    "value": f"gemini:{cfg.gemini_fallback_model}",
                    "label": f"Gemini Fast • {cfg.gemini_fallback_model}",
                    "provider": "gemini",
                }
            )
    if cfg.openrouter_api_key:
        options.append(
            {
                "value": f"openrouter:{cfg.openrouter_model}",
                "label": f"OpenRouter • {cfg.openrouter_model.split('/')[-1]}",
                "provider": "openrouter",
            }
        )
    return {
        "options": options,
        "providers": {
            "nvidia": {"configured": bool(cfg.nvidia_api_key), "model": cfg.nvidia_model, "cooldown_sec": nv_cooldown},
            "gemini": {"configured": bool(cfg.gemini_api_key), "model": cfg.gemini_model},
            "openrouter": {"configured": bool(cfg.openrouter_api_key), "model": cfg.openrouter_model},
        },
    }


async def send_telegram_message(cfg: HubConfig, text: str, parse_mode: str = "HTML") -> Dict[str, Any]:
    if not cfg.telegram_bot_token or not cfg.telegram_chat_id:
        return {"ok": False, "error": "ยังไม่ได้ตั้งค่า TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID"}
    payload: Dict[str, Any] = {
        "chat_id": cfg.telegram_chat_id,
        "text": text[:3900],
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if cfg.telegram_system_topic_id.isdigit():
        payload["message_thread_id"] = int(cfg.telegram_system_topic_id)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(
                f"https://api.telegram.org/bot{cfg.telegram_bot_token}/sendMessage",
                json=payload,
            )
            if r.status_code >= 400 and parse_mode:
                payload.pop("parse_mode", None)
                r = await client.post(
                    f"https://api.telegram.org/bot{cfg.telegram_bot_token}/sendMessage",
                    json=payload,
                )
            r.raise_for_status()
            return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def _notify_system_telegram(cfg: HubConfig, text: str) -> None:
    await send_telegram_message(cfg, text, parse_mode="HTML")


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
            "max_tokens": 1400,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        async with httpx.AsyncClient(timeout=22.0) as client:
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


async def _stream_openai_compat(
    url: str,
    api_key: str,
    model: str,
    prompt: str,
    extra_headers: Optional[Dict[str, str]] = None,
    extra_payload: Optional[Dict[str, Any]] = None,
) -> AsyncGenerator[str, None]:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    payload: Dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 1600,
        "stream": True,
    }
    if extra_payload:
        payload.update(extra_payload)
    async with httpx.AsyncClient(timeout=35.0) as client:
        async with client.stream("POST", url, json=payload, headers=headers) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    obj = json.loads(chunk)
                    delta = obj["choices"][0].get("delta", {}).get("content")
                    if delta:
                        yield delta
                except Exception:
                    continue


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
    if not results:
        return "ขออภัยครับ ขณะนี้ไม่สามารถเชื่อมต่อ AI Provider ได้ กรุณาตรวจสอบ API Key หรือเครือข่าย"
    lines = ["### สรุปผลจากทีม OrbitPi Multi-Agents (Offline Fallback Mode)"]
    for r in results:
        icon = "✅" if r.ok else "⚠️"
        lines.append(f"- {icon} **{r.agent}** ({r.duration_ms}ms): {r.summary}")
    return "\n".join(lines)


async def _run_specialist_timed(key: str, message: str, cfg: HubConfig) -> AgentResult:
    t0 = time.perf_counter()
    res = await SPECIALIST_MAP[key](message, cfg)
    if not res.duration_ms:
        res.duration_ms = int((time.perf_counter() - t0) * 1000)
    return res


async def _run_llm_chain(
    prompt: str,
    cfg: HubConfig,
    model_override: Optional[str] = None,
) -> Tuple[Optional[str], str]:
    """Smart Fallback Chain: NVIDIA NIM (with Circuit Breaker) -> Gemini -> OpenRouter -> Offline."""
    ov = (model_override or "").strip()

    if ov.startswith("nvidia:"):
        nv_model = ov.split(":", 1)[1]
        text = await _call_nvidia(prompt, cfg, nv_model)
        if text:
            return text, f"NVIDIA NIM ({nv_model})"

    if ov.startswith("openrouter:"):
        or_model = ov.split(":", 1)[1]
        if cfg.openrouter_api_key:
            text = await _call_openrouter(prompt, cfg.openrouter_api_key, or_model)
            if text:
                return text, f"OpenRouter ({or_model})"

    if ov.startswith("gemini:"):
        gm = ov.split(":", 1)[1]
        text = await asyncio.to_thread(_call_gemini, prompt, cfg.gemini_api_key, gm)
        if text:
            return text, f"Gemini AI ({gm})"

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
    results: List[AgentResult] = []
    if targets:
        results = await asyncio.gather(*[_run_specialist_timed(t, message, cfg) for t in targets])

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
                "duration_ms": r.duration_ms,
                "tools_used": r.tools_used,
                "summary": r.summary,
            }
            for r in results
        ],
    }


def _sse(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_user_message(
    message: str,
    cfg: HubConfig,
    model_override: Optional[str] = None,
    history: Optional[List[Dict[str, str]]] = None,
) -> AsyncGenerator[str, None]:
    """Real-time SSE pipeline: route -> live specialist trace -> streaming LLM tokens -> done."""
    t_start = time.perf_counter()
    targets = route_deterministic(message)
    yield _sse(
        "route",
        {
            "targets": [{"key": t, "label": SPECIALIST_LABELS.get(t, t)} for t in targets],
            "direct_mode": len(targets) == 0,
        },
    )

    results: List[AgentResult] = []
    if targets:
        tasks = [asyncio.create_task(_run_specialist_timed(t, message, cfg)) for t in targets]
        for coro in asyncio.as_completed(tasks):
            res = await coro
            results.append(res)
            yield _sse(
                "agent",
                {
                    "agent": res.agent,
                    "ok": res.ok,
                    "duration_ms": res.duration_ms,
                    "tools_used": res.tools_used,
                    "summary": res.summary,
                },
            )

    yield _sse("status", {"stage": "synthesizing"})
    prompt = _build_prompt(message, results, history=history)
    ov = (model_override or "").strip()

    # Build ordered streaming/fallback provider candidates
    candidates: List[Tuple[str, str]] = []
    if ov.startswith("nvidia:"):
        candidates.append(("nvidia", ov.split(":", 1)[1]))
    elif ov.startswith("gemini:"):
        candidates.append(("gemini", ov.split(":", 1)[1]))
    elif ov.startswith("openrouter:"):
        candidates.append(("openrouter", ov.split(":", 1)[1]))

    if cfg.nvidia_api_key and ("nvidia", cfg.nvidia_model) not in candidates:
        candidates.append(("nvidia", cfg.nvidia_model))
    if cfg.gemini_api_key:
        for gm in dict.fromkeys([cfg.gemini_model, cfg.gemini_fallback_model]):
            if gm and ("gemini", gm) not in candidates:
                candidates.append(("gemini", gm))
    if cfg.openrouter_api_key and ("openrouter", cfg.openrouter_model) not in candidates:
        candidates.append(("openrouter", cfg.openrouter_model))

    full_text = ""
    mode_label = "Offline Fallback Mode"

    for prov, model in candidates:
        if prov == "nvidia":
            now = time.time()
            if not cfg.nvidia_api_key or now < float(_NVIDIA_CB["open_until"]):
                continue
            try:
                got = []
                async for tok in _stream_openai_compat(
                    f"{cfg.nvidia_base_url}/chat/completions",
                    cfg.nvidia_api_key,
                    model,
                    prompt,
                    extra_payload={"chat_template_kwargs": {"enable_thinking": False}},
                ):
                    got.append(tok)
                    yield _sse("delta", {"text": tok})
                if got:
                    reset_nvidia_circuit_breaker()
                    full_text = "".join(got).strip()
                    mode_label = f"NVIDIA NIM ({model})"
                    break
            except Exception as exc:
                print(f"[WARN] NVIDIA stream ({model}) failed: {exc}")
                _NVIDIA_CB["failures"] = int(_NVIDIA_CB["failures"]) + 1
                if _NVIDIA_CB["failures"] >= _NVIDIA_CB_THRESHOLD:
                    _NVIDIA_CB["open_until"] = time.time() + _NVIDIA_CB_COOLDOWN_SEC
                continue

        elif prov == "openrouter":
            if not cfg.openrouter_api_key:
                continue
            try:
                got = []
                async for tok in _stream_openai_compat(
                    "https://openrouter.ai/api/v1/chat/completions",
                    cfg.openrouter_api_key,
                    model,
                    prompt,
                    extra_headers={
                        "HTTP-Referer": "https://orbitpi.local",
                        "X-Title": "OrbitPi Multi-Agent Hub",
                    },
                ):
                    got.append(tok)
                    yield _sse("delta", {"text": tok})
                if got:
                    full_text = "".join(got).strip()
                    mode_label = f"OpenRouter ({model})"
                    break
            except Exception as exc:
                print(f"[WARN] OpenRouter stream ({model}) failed: {exc}")
                continue

        elif prov == "gemini":
            if not cfg.gemini_api_key:
                continue
            text = await asyncio.to_thread(_call_gemini, prompt, cfg.gemini_api_key, model)
            if text:
                full_text = text
                mode_label = f"Gemini AI ({model})"
                # Stream smoothly in small slices for responsive UI rendering
                step = 32
                for i in range(0, len(text), step):
                    yield _sse("delta", {"text": text[i : i + step]})
                    await asyncio.sleep(0.008)
                break

    if not full_text:
        full_text = _synthesize_fallback(results)
        yield _sse("delta", {"text": full_text})

    CHAT_MEMORY.append({"user": message, "assistant": full_text})
    total_ms = int((time.perf_counter() - t_start) * 1000)
    yield _sse(
        "done",
        {
            "mode": mode_label,
            "total_ms": total_ms,
            "memory_turns": len(CHAT_MEMORY),
            "delegated_agents": [
                {
                    "agent": r.agent,
                    "ok": r.ok,
                    "duration_ms": r.duration_ms,
                    "tools_used": r.tools_used,
                    "summary": r.summary,
                }
                for r in results
            ],
        },
    )
