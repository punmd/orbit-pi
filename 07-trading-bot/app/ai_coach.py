"""Fail-Safe AI News Sentiment Guard & Weekly Coach for OrbitPi Gold Trading Bot.

Design principles (OrbitPi ARM64 + Zero-Single-Point-of-Failure):
- Provider-agnostic Fallback Chain: NVIDIA NIM -> Gemini REST -> OpenRouter -> Local Rule-Based Fail-Safe.
- In-memory Circuit Breaker on NVIDIA NIM: 3 consecutive failures -> 30-min cooldown + 1x Telegram System alert.
- Strict Fail-Safe: if external RSS or all LLMs fail/timeout, NEVER blocks trading; falls back cleanly to
  local News Shield (ForexFactory calendar) + LightGBM 5 models.
- Zero extra dependencies beyond httpx + Python stdlib (zero RAM/SD overhead on Pi 4).
"""
from __future__ import annotations

import json
import os
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

import httpx

RSS_FEEDS = [
    ("Yahoo Gold", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC=F&region=US&lang=en-US"),
    ("Yahoo Oil", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=CL=F&region=US&lang=en-US"),
    ("Reuters/CNBC Macro", "https://news.google.com/rss/search?q=when:24h+(site:reuters.com+OR+site:cnbc.com)+(Fed+OR+CPI+OR+gold+OR+oil+OR+tariff)&hl=en-US&gl=US&ceid=US:en"),
    ("Investing Macro", "https://www.investing.com/rss/news_25.rss"),
]

SENTIMENT_CACHE_TTL_SEC = 1200.0  # 20 minutes RAM cache
CB_THRESHOLD = 3
CB_COOLDOWN_SEC = 1800.0  # 30 minutes


def _extract_json_obj(raw_text: str) -> Optional[Dict[str, Any]]:
    raw = (raw_text or "").strip()
    if "```" in raw:
        parts = raw.split("```")
        if len(parts) >= 2:
            raw = parts[1].lstrip()
            if raw.lower().startswith("json"):
                raw = raw[4:].lstrip()
    s, e = raw.find("{"), raw.rfind("}")
    if s == -1 or e <= s:
        return None
    try:
        obj = json.loads(raw[s : e + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


class TradingAICoach:
    def __init__(self) -> None:
        self._cb_failures: int = 0
        self._cb_open_until: float = 0.0
        self._cb_alerted: bool = False
        self._sentiment_cache: Optional[Dict[str, Any]] = None
        self._sentiment_ts: float = 0.0

    def reset_circuit_breaker(self) -> None:
        self._cb_failures = 0
        self._cb_open_until = 0.0
        self._cb_alerted = False

    def circuit_status(self) -> Dict[str, Any]:
        now = time.time()
        is_open = now < self._cb_open_until
        return {
            "nvidia_configured": bool(os.getenv("NVIDIA_API_KEY", "").strip()),
            "circuit_open": is_open,
            "consecutive_failures": self._cb_failures,
            "cooldown_remaining_sec": max(0, int(self._cb_open_until - now)) if is_open else 0,
        }

    def cached_sentiment(self) -> Dict[str, Any]:
        if self._sentiment_cache:
            return self._sentiment_cache
        return {
            "risk_level": "IDLE",
            "block_new_entries": False,
            "bias": "NEUTRAL",
            "provider": "local-failsafe",
            "summary_th": "รอสแกนข่าวรอบถัดไป (ระบบใช้ News Shield + LightGBM 5 โมเดลตามปกติ)",
            "updated_at": None,
        }

    async def _notify_system_alert(self, text: str) -> None:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        topic_id = os.getenv("TELEGRAM_SYSTEM_TOPIC_ID", "4").strip()
        if not token or not chat_id:
            return
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if topic_id.isdigit():
            payload["message_thread_id"] = int(topic_id)
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                await client.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload)
        except Exception:
            pass

    async def _call_nvidia(self, prompt: str, timeout: float = 8.0, max_tokens: int = 500) -> Optional[Tuple[str, str]]:
        api_key = os.getenv("NVIDIA_API_KEY", "").strip()
        base_url = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").strip().rstrip("/")
        model = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b").strip()
        if not api_key or not model:
            return None
        now = time.time()
        if now < self._cb_open_until:
            return None
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(
                    f"{base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                        "max_tokens": max_tokens,
                        "chat_template_kwargs": {"enable_thinking": False},
                    },
                )
                r.raise_for_status()
                text = (r.json()["choices"][0]["message"]["content"] or "").strip()
                if text:
                    self.reset_circuit_breaker()
                    return text, f"nvidia/{model.split('/')[-1]}"
        except Exception as exc:
            print(f"[WARN] TradingBot NVIDIA NIM failed ({model}): {exc}")
            self._cb_failures += 1
            if self._cb_failures >= CB_THRESHOLD:
                self._cb_open_until = now + CB_COOLDOWN_SEC
                if not self._cb_alerted:
                    self._cb_alerted = True
                    await self._notify_system_alert(
                        "🟡 <b>ORBITPI OPS • TRADING AI FAILOVER</b>\n"
                        f"<blockquote><b>Provider:</b> NVIDIA NIM (<code>{model}</code>)\n"
                        f"<b>Trigger:</b> ขัดข้องติดกัน {CB_THRESHOLD} ครั้ง\n"
                        "<b>Action:</b> พักเรียก 30 นาที • บอทเทรดใช้ News Shield + LightGBM 5 โมเดลต่อตามปกติ</blockquote>"
                    )
        return None

    async def _call_gemini_rest(self, prompt: str, timeout: float = 10.0) -> Optional[Tuple[str, str]]:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash"
        if not api_key:
            return None
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
                r.raise_for_status()
                cands = r.json().get("candidates") or []
                parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                text = "".join(str(p.get("text") or "") for p in parts).strip()
                if text:
                    return text, f"gemini/{model}"
        except Exception as exc:
            print(f"[WARN] TradingBot Gemini REST failed ({model}): {exc}")
        return None

    async def _call_openrouter(self, prompt: str, timeout: float = 12.0, max_tokens: int = 500) -> Optional[Tuple[str, str]]:
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        model = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free").strip()
        if not api_key or not model:
            return None
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                        "HTTP-Referer": "https://orbitpi.local",
                        "X-Title": "OrbitPi Gold Trading Bot",
                    },
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                        "max_tokens": max_tokens,
                        "chat_template_kwargs": {"enable_thinking": False},
                    },
                )
                r.raise_for_status()
                text = (r.json()["choices"][0]["message"]["content"] or "").strip()
                if text:
                    return text, f"openrouter/{model.split('/')[-1]}"
        except Exception as exc:
            print(f"[WARN] TradingBot OpenRouter failed ({model}): {exc}")
        return None

    async def call_llm_with_fallback(
        self,
        prompt: str,
        timeout: float = 8.0,
        max_tokens: int = 500,
    ) -> Tuple[Optional[str], str]:
        """Fallback Chain: NVIDIA NIM -> Gemini REST -> OpenRouter -> local-failsafe."""
        for fn in (
            lambda: self._call_nvidia(prompt, timeout=timeout, max_tokens=max_tokens),
            lambda: self._call_gemini_rest(prompt, timeout=max(timeout, 10.0)),
            lambda: self._call_openrouter(prompt, timeout=max(timeout, 12.0), max_tokens=max_tokens),
        ):
            res = await fn()
            if res:
                return res
        return None, "local-failsafe"

    async def _fetch_headlines(self, limit: int = 10) -> List[str]:
        headlines: List[str] = []
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
            for source, url in RSS_FEEDS:
                try:
                    r = await client.get(url, headers={"User-Agent": "OrbitPi-QuantBot/2.0"})
                    if r.status_code != 200:
                        continue
                    root = ET.fromstring(r.text)
                    for item in root.findall(".//item")[:4]:
                        title = (item.findtext("title") or "").strip()
                        if title:
                            headlines.append(f"[{source}] {title}")
                except Exception:
                    continue
        return headlines[:limit]

    async def evaluate_news_sentiment(self, force: bool = False) -> Dict[str, Any]:
        """Evaluate breaking Gold/Oil headlines. Fails OPEN cleanly if RSS or all LLMs fail."""
        now = time.time()
        if not force and self._sentiment_cache and (now - self._sentiment_ts) < SENTIMENT_CACHE_TTL_SEC:
            return self._sentiment_cache

        headlines = await self._fetch_headlines()
        if not headlines:
            result = {
                "risk_level": "FAIL_SAFE",
                "block_new_entries": False,
                "bias": "NEUTRAL",
                "provider": "local-failsafe",
                "summary_th": "ดึงพาดหัวข่าวไม่สำเร็จ — ใช้ News Shield + LightGBM ตามปกติ",
                "headlines_count": 0,
                "updated_at": int(now),
            }
            self._sentiment_cache = result
            self._sentiment_ts = now
            return result

        prompt = (
            "You are a conservative risk manager for an intraday XAUUSD (Gold) and USOIL (Crude Oil) quant bot.\n"
            "Inspect these latest headlines ONLY for sudden extreme black-swan shocks (e.g., surprise war outbreak, "
            "emergency central bank rate action, major oil supply shock) that normal economic calendars miss.\n"
            "Return ONLY valid JSON with this exact schema:\n"
            '{"risk_level": "CALM"|"ELEVATED"|"EXTREME", "block_new_entries": true|false, '
            '"bias": "BULLISH"|"BEARISH"|"NEUTRAL", "summary_th": "สรุปภาวะข่าวสั้นๆ 1 ประโยคภาษาไทย"}\n'
            "Rule: Set block_new_entries=true ONLY when risk_level is EXTREME.\n\n"
            "Headlines:\n- " + "\n- ".join(headlines)
        )

        text, provider = await self.call_llm_with_fallback(prompt, timeout=8.0, max_tokens=260)
        parsed = _extract_json_obj(text or "") if text else None

        if not parsed:
            result = {
                "risk_level": "FAIL_SAFE",
                "block_new_entries": False,
                "bias": "NEUTRAL",
                "provider": "local-failsafe",
                "summary_th": "AI Sentiment พักชั่วคราว — ใช้ News Shield + LightGBM 5 โมเดลตามปกติ",
                "headlines_count": len(headlines),
                "updated_at": int(now),
            }
        else:
            lvl = str(parsed.get("risk_level") or "CALM").upper()
            if lvl not in ("CALM", "ELEVATED", "EXTREME"):
                lvl = "CALM"
            block = bool(parsed.get("block_new_entries", False)) and lvl == "EXTREME"
            bias = str(parsed.get("bias") or "NEUTRAL").upper()
            if bias not in ("BULLISH", "BEARISH", "NEUTRAL"):
                bias = "NEUTRAL"
            result = {
                "risk_level": lvl,
                "block_new_entries": block,
                "bias": bias,
                "provider": provider,
                "summary_th": str(parsed.get("summary_th") or "ตลาดข่าวปกติ").strip()[:220],
                "headlines_count": len(headlines),
                "updated_at": int(now),
            }

        self._sentiment_cache = result
        self._sentiment_ts = now
        return result

    async def generate_coach_review(
        self,
        shadow_stats: Dict[str, Any],
        adaptive_health: Dict[str, Any],
        auto_mode: str,
    ) -> Dict[str, Any]:
        """Generate a concise 3-bullet Thai trading coach critique with deterministic local fallback."""
        compact = {
            "auto_mode": auto_mode,
            "total": shadow_stats.get("total", 0),
            "closed": shadow_stats.get("closed", 0),
            "open": shadow_stats.get("open", 0),
            "win_rate_pct": shadow_stats.get("win_rate", 0),
            "profit_factor": shadow_stats.get("profit_factor", 0),
            "net_r": shadow_stats.get("net_r", 0),
            "by_bot": shadow_stats.get("by_bot", {}),
            "adaptive_health": {
                k: {"paused": v.get("paused"), "reason": v.get("reason")}
                for k, v in (adaptive_health or {}).items()
            },
        }
        prompt = (
            "คุณคือ Quant Trading Coach ส่วนตัวของระบบ OrbitPi (เทรด XAUUSD & USOIL ด้วย 4 บอท + LightGBM 5 โมเดล)\n"
            "จงวิเคราะห์สถิติ Shadow/Demo ล่าสุดนี้แล้วสรุปเป็นภาษาไทยกระชับ 3 ข้อสั้นๆ:\n"
            "1) จุดแข็งที่ทำได้ดี\n"
            "2) จุดเสี่ยงหรือบอทที่ต้องระวัง\n"
            "3) คำแนะนำเชิงปฏิบัติ 1 อย่างสำหรับสัปดาห์นี้\n"
            "ห้ามใช้ Markdown header (#) ตอบเป็นข้อย่อยสั้นๆ อ่านง่ายบน Telegram\n\n"
            f"Stats: {json.dumps(compact, ensure_ascii=False)}"
        )

        text, provider = await self.call_llm_with_fallback(prompt, timeout=16.0, max_tokens=450)
        if text:
            return {"ok": True, "provider": provider, "review_th": text}

        # Deterministic Local Rule-Based Coach (100% Fail-Safe)
        closed = int(compact["closed"] or 0)
        wr = float(compact["win_rate_pct"] or 0.0)
        pf = float(compact["profit_factor"] or 0.0)
        net_r = float(compact["net_r"] or 0.0)
        paused_bots = [k for k, v in compact["adaptive_health"].items() if v.get("paused")]
        fallback_lines = [
            f"• ภาพรวม ({closed} ไม้ปิด): Win Rate {wr:.1f}% | PF {pf:.2f} | Net {net_r:+.2f}R",
            f"• บอทที่ติด Adaptive Pause: {', '.join(paused_bots) if paused_bots else 'ไม่มี (ทุกตัวปกติ)'}",
            (
                "• คำแนะนำ: เก็บสถิติ SCAN_ONLY ต่อให้ครบอย่างน้อย 30 ไม้ปิดก่อนพิจารณาเพิ่ม Lot"
                if closed < 30
                else (
                    "• คำแนะนำ: สถิติเป็นบวก รักษาวินัยความเสี่ยงและปล่อย Adaptive Guard คุม Drawdown ต่อ"
                    if pf >= 1.2
                    else "• คำแนะนำ: PF ยังต่ำกว่า 1.2 แนะนำเปิด SCAN_ONLY ดูพฤติกรรมบอทที่ขาดทุนก่อนเปิด AUTO_DEMO"
                )
            ),
        ]
        return {"ok": True, "provider": "local-failsafe", "review_th": "\n".join(fallback_lines)}
