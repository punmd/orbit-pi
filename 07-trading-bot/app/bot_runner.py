"""Background Multi-Bot Runner for OrbitPi Gold & Oil Trading Bot (ARM64 Native).

Coordinates all 4 strategies ported from `xauusd-quant-bot` + `usoil-quant-bot`:
  - xau_sniper   : XAUUSD M15 Trend Sniper (v4.1 + H4/D1 + Causal S/R + Ratchet Trail)
  - xau_scalper  : XAUUSD M5 London Micro-Scalper (08-12 UTC)
  - xau_ny_night : XAUUSD M5 NY Overlap Trend (13-19 UTC) & Night SD (20/21/23 UTC)
  - usoil_ft     : USOIL (XTIUSD) M5 Follow-Trend (M15+H1+H4+D1 + Causal S/R)

Modes:
  - OFF       : Idle (manual scan only)
  - SCAN_ONLY : Scans live cTrader candles every 60s & logs signals, never sends real orders
  - AUTO_DEMO : Executes qualifying signals on cTrader DEMO + manages Ratchet SL & Max-Hold
"""
from __future__ import annotations

import asyncio
import html
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.adaptive_guard import AdaptiveGuard
from app.ai_coach import TradingAICoach
from app.ctrader_client import CTraderClient
from app.dxy_guard import MacroDXYGuard
from app.news_shield import NewsShield
from app.risk import compute_prado_risk_pct, max_concurrent_positions
from app.shadow_memory import ShadowMemory
from app.quant_strategy import (
    calculate_lot_size,
    compute_ny_breakeven_sl,
    compute_ratchet_sl,
    compute_stagnation_sl,
    evaluate_candles,
    evaluate_xau_london_scalper_m5,
    evaluate_xau_ny_night_m5,
    to_candles,
)

STATE_PATH = Path(os.getenv("BOT_STATE_PATH", "/data/bot_state.json"))
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_TOPIC_ID = os.getenv("TELEGRAM_TOPIC_ID", "").strip()

DEFAULT_STATE: Dict[str, Any] = {
    "auto_mode": "SCAN_ONLY",  # OFF | SCAN_ONLY | AUTO_DEMO
    "enabled_bots": {
        "xau_sniper": True,
        "xau_scalper": True,
        "xau_ny_night": True,
    },
    "market_closed": False,
    "market_status": "OPEN",
    "last_scan_ts": None,
    "last_balance": None,
    "open_positions": [],
    "last_signals": {},
    "last_news": {},
    "last_error": None,
    "cooldown_until": {},
    "sl_cooldown_until": {},
    "last_acted_bar_ts": {},
}


def _closed_candles(candles: List[Any], period_sec: int, now_ts: int) -> List[Any]:
    """Strip any still-forming (unclosed) candle so live evaluation matches closed-bar backtests 100%."""
    if len(candles) <= 1:
        return candles
    closed = [c for c in candles if (int(c.ts) + period_sec) <= now_ts]
    return closed if closed else candles[:-1]


def is_weekend_market_closed(now_utc: Optional[datetime] = None) -> bool:
    """Forex/Gold/Oil weekend closure: Fri 21:00 UTC (Sat 04:00 BKK) -> Sun 22:00 UTC (Mon 05:00 BKK)."""
    dt = now_utc or datetime.now(timezone.utc)
    wd = dt.weekday()  # Mon=0 .. Fri=4, Sat=5, Sun=6
    return (wd == 4 and dt.hour >= 21) or (wd == 5) or (wd == 6 and dt.hour < 22)


async def send_telegram_trading(text: str, reply_markup: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return {"ok": False, "error": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not configured"}
    payload: Dict[str, Any] = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if TELEGRAM_TOPIC_ID.isdigit():
        payload["message_thread_id"] = int(TELEGRAM_TOPIC_ID)
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json=payload,
            )
            data = r.json()
            return {"ok": bool(data.get("ok")), "message_id": data.get("result", {}).get("message_id"), "error": data.get("description")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


class MultiBotRunner:
    def __init__(self, record_trade_cb: Callable[[Dict[str, Any]], int], db_path: Path) -> None:
        self.record_trade_cb = record_trade_cb
        self.news = NewsShield()
        self.dxy = MacroDXYGuard()
        self.shadow = ShadowMemory(db_path)
        self.adaptive = AdaptiveGuard(db_path)
        self.ai_coach = TradingAICoach()
        self.state: Dict[str, Any] = self._load_state()
        self._task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    def _load_state(self) -> Dict[str, Any]:
        st = json.loads(json.dumps(DEFAULT_STATE))
        if STATE_PATH.is_file():
            try:
                saved = json.loads(STATE_PATH.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    st.update(saved)
                    if isinstance(saved.get("enabled_bots"), dict):
                        st["enabled_bots"] = {**DEFAULT_STATE["enabled_bots"], **saved["enabled_bots"]}
            except Exception:
                pass
        return st

    def _save_state(self) -> None:
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            STATE_PATH.write_text(json.dumps(self.state, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def update_config(
        self,
        auto_mode: Optional[str] = None,
        enabled_bots: Optional[Dict[str, bool]] = None,
    ) -> Dict[str, Any]:
        if auto_mode is not None:
            mode = auto_mode.upper().strip()
            if mode in ("OFF", "SCAN_ONLY", "AUTO_DEMO"):
                self.state["auto_mode"] = mode
        if enabled_bots:
            for k, v in enabled_bots.items():
                if k in self.state["enabled_bots"]:
                    self.state["enabled_bots"][k] = bool(v)
        self._save_state()
        return self.snapshot()

    def snapshot(self) -> Dict[str, Any]:
        return {
            "auto_mode": self.state["auto_mode"],
            "enabled_bots": self.state["enabled_bots"],
            "market_closed": bool(self.state.get("market_closed", False)),
            "market_status": self.state.get("market_status", "OPEN"),
            "adaptive_health": self.adaptive.evaluate_all(["xau_sniper", "xau_scalper", "xau_ny_night"]),
            "last_scan_ts": self.state["last_scan_ts"],
            "last_balance": self.state["last_balance"],
            "open_positions": self.state["open_positions"],
            "last_signals": self.state["last_signals"],
            "last_news": self.state["last_news"],
            "ai_sentiment": self.ai_coach.cached_sentiment(),
            "ai_circuit": self.ai_coach.circuit_status(),
            "last_error": self.state["last_error"],
        }

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        await asyncio.sleep(5)
        while True:
            try:
                mode = self.state.get("auto_mode", "SCAN_ONLY")
                if mode in ("SCAN_ONLY", "AUTO_DEMO"):
                    now_utc = datetime.now(timezone.utc)
                    closed_now = is_weekend_market_closed(now_utc)
                    was_closed = bool(self.state.get("market_closed", False))
                    if closed_now:
                        if not was_closed:
                            self.state["market_closed"] = True
                            self.state["market_status"] = "WEEKEND_SLEEP (พักสแกน เสาร์ 04:00 – จันทร์ 05:00 น.)"
                            self._save_state()
                            await self.send_telegram_summary(header_override="🌙 <b>Weekly Report & Weekend Auto-Sleep</b>")
                        await asyncio.sleep(300)  # Check every 5 min during weekend sleep
                        continue
                    else:
                        self.state["market_closed"] = False
                        self.state["market_status"] = "OPEN"
                        if was_closed:
                            self._save_state()
                            await send_telegram_trading(
                                f"☀️ <b>ตลาดเปิดแล้ว! (จันทร์ 05:00 น.)</b>\n"
                                f"• OrbitPi Quant Bot ตื่นจาก Weekend Sleep แล้ว (โหมด <b>{mode}</b>)\n"
                                f"• เริ่มสแกนแท่งเทียนสด <code>XAUUSD</code> ทุก 60 วินาที"
                            )
                    await self.run_scan_once(execute=(mode == "AUTO_DEMO"))
            except Exception as exc:
                self.state["last_error"] = str(exc)
            await asyncio.sleep(60)

    async def run_scan_once(self, execute: bool = False) -> Dict[str, Any]:
        async with self._lock:
            cli = CTraderClient()
            status = cli.status_summary()
            if status["state"] != "READY_WITH_TOKEN":
                self.state["last_error"] = "cTrader token not configured"
                return self.snapshot()

            # Auto-refresh token if older than 20 days (expires ~30 days)
            updated_at = status.get("updated_at")
            if updated_at and (time.time() - float(updated_at)) > 20 * 86400:
                await cli.refresh_access_token()

            await self.news.sync()
            dxy_info = await self.dxy.refresh()
            now_utc = datetime.now(timezone.utc)
            news_xau = self.news.check_blocked("XAUUSD", now_utc)
            self.state["last_news"] = {"XAUUSD": news_xau, "DXY": dxy_info}

            xau_data = await cli.fetch_candles_multi("XAUUSD", {"M5": 105, "M15": 105, "H1": 85, "H4": 70, "D1": 70})
            if not xau_data.get("ok"):
                self.state["last_error"] = f"XAUUSD fetch error: {xau_data.get('error')}"
                self._save_state()
                return self.snapshot()

            balance = float(xau_data.get("balance") or 100.0)
            positions: List[Dict[str, Any]] = xau_data.get("positions", [])
            self.state["last_balance"] = balance
            self.state["open_positions"] = positions
            self.state["last_error"] = None

            xau_m5_raw = to_candles(xau_data["candles"].get("M5", []))
            xau_m15_raw = to_candles(xau_data["candles"].get("M15", []))
            xau_h1_raw = to_candles(xau_data["candles"].get("H1", []))
            xau_h4_raw = to_candles(xau_data["candles"].get("H4", []))
            xau_d1_raw = to_candles(xau_data["candles"].get("D1", []))

            now_epoch = int(now_utc.timestamp())
            xau_m5 = _closed_candles(xau_m5_raw, 300, now_epoch)
            xau_m15 = _closed_candles(xau_m15_raw, 900, now_epoch)
            xau_h1 = _closed_candles(xau_h1_raw, 3600, now_epoch)
            xau_h4 = _closed_candles(xau_h4_raw, 14400, now_epoch)
            xau_d1 = _closed_candles(xau_d1_raw, 86400, now_epoch)

            dt_m15 = datetime.fromtimestamp(xau_m15[-1].ts, tz=timezone.utc) if xau_m15 else now_utc
            dt_m5 = datetime.fromtimestamp(xau_m5[-1].ts, tz=timezone.utc) if xau_m5 else now_utc

            signals: Dict[str, Any] = {}
            signals["xau_sniper"] = evaluate_candles(
                xau_m15, equity_usd=balance, max_lot=0.10, now_utc=dt_m15,
                h4_candles=xau_h4, d1_candles=xau_d1, h1_candles=xau_h1,
            )
            signals["xau_scalper"] = evaluate_xau_london_scalper_m5(
                xau_m5, h1_candles=xau_h1, m15_candles=xau_m15, now_utc=dt_m5
            )
            signals["xau_ny_night"] = evaluate_xau_ny_night_m5(
                xau_m5, h4_candles=xau_h4, d1_candles=xau_d1, now_utc=dt_m5,
                h1_candles=xau_h1, m15_candles=xau_m15,
            )

            # Closed-bar freshness gate: only trigger new entries/shadows within 120s of bar close & once per bar
            acted_bars = self.state.setdefault("last_acted_bar_ts", {})
            bar_info: Dict[str, tuple[int, int]] = {
                "xau_sniper": ((xau_m15[-1].ts if xau_m15 else 0), 900),
                "xau_scalper": ((xau_m5[-1].ts if xau_m5 else 0), 300),
                "xau_ny_night": ((xau_m5[-1].ts if xau_m5 else 0), 300),
            }

            # Evaluate OPEN Shadow Trades against latest live M5 candles (including live tick/forming bar)
            candles_for_shadow: Dict[str, List[Any]] = {"XAUUSD": xau_m5_raw or xau_m5}
            resolved_shadows = self.shadow.evaluate_open_shadows(candles_for_shadow)
            for rs in resolved_shadows:
                if float(rs.get("pnl_r") or 0.0) < 0:
                    sl_key = f"{rs['bot']}:{rs['side']}"
                    self.state.setdefault("sl_cooldown_until", {})[sl_key] = time.time() + 3600
                # Shadow outcomes are persisted to trades.sqlite silently (Zero-Noise Telegram)

            # Record shadow candidates ONLY for enabled bots, enforcing Max 1 OPEN + 60m SL Cooldown in SCAN_ONLY
            scan_now_ts = time.time()
            for bot_key, sig in signals.items():
                if not self.state["enabled_bots"].get(bot_key, False):
                    continue
                b_ts, b_sec = bar_info.get(bot_key, (0, 300))
                age_after_close = now_epoch - (b_ts + b_sec)
                is_fresh_bar = (b_ts > 0) and (0 <= age_after_close <= 120) and (int(acted_bars.get(bot_key, 0)) != b_ts)
                sc = sig.get("shadow_candidate")
                if sc:
                    if not is_fresh_bar:
                        continue
                    acted_bars[bot_key] = b_ts
                    self.shadow.record_candidate(
                        bot=bot_key,
                        symbol=sig["symbol"],
                        tf=sig.get("tf", "M5"),
                        side=sc["side"],
                        entry_price=sc["price"],
                        sl=sc["sl"],
                        tp=sc["tp"],
                        lot=sc.get("lot", 0.01),
                        decision=sc["decision"],
                        reason=sc["reason"],
                        metrics=sig.get("metrics"),
                        max_hold_min=sc.get("max_hold_min", 180),
                        dedup_minutes=60,
                    )
                elif sig.get("signal") in ("BUY", "SELL") and not execute:
                    if not is_fresh_bar:
                        sig["blocked_by"] = "รอแท่งเทียนใหม่ปิดจบ (Closed-Bar Guard)"
                        continue
                    dxy_chk = self.dxy.check_veto(sig["signal"])
                    if dxy_chk["blocked"]:
                        sig["blocked_by"] = dxy_chk["reason"]
                        acted_bars[bot_key] = b_ts
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sig["symbol"], tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_DXY", reason=dxy_chk["reason"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue
                    if self.shadow.today_closed_pnl_r(now_utc) <= -2.0:
                        sig["blocked_by"] = "ติด Daily Loss Stop (-2.0R/วัน พักถึงพรุ่งนี้)"
                        continue
                    # Enforce identical Concurrent Exposure Guard in SCAN_ONLY as AUTO_DEMO
                    if self.shadow.has_open_trade(bot_key) or (balance < 500.0 and self.shadow.has_any_open_trade("XAUUSD")):
                        sig["blocked_by"] = "มีไม้ทองเปิดอยู่แล้ว (Concurrent Portfolio Guard)"
                        continue
                    sl_cd_until = float(self.state.get("sl_cooldown_until", {}).get(f"{bot_key}:{sig['signal']}", 0))
                    if scan_now_ts < sl_cd_until:
                        sig["blocked_by"] = "ติด Same-Side SL Cooldown 60m"
                        continue
                    acted_bars[bot_key] = b_ts
                    self.shadow.record_candidate(
                        bot=bot_key,
                        symbol=sig["symbol"],
                        tf=sig.get("tf", "M5"),
                        side=sig["signal"],
                        entry_price=sig["price"],
                        sl=sig["sl"],
                        tp=sig["tp"],
                        lot=sig.get("lot", 0.01),
                        decision="SCAN_ONLY",
                        reason=sig["reason"],
                        metrics=sig.get("metrics"),
                        max_hold_min=sig.get("max_hold_min") or 1440,
                    )

            # Manage existing open positions (Ratchet Trailing Stop + NY Early Breakeven + Max-Hold 180m)
            if execute and positions:
                xau_atr = float(signals["xau_sniper"].get("metrics", {}).get("atr", 0.0))
                ny_atr = float(signals["xau_ny_night"].get("metrics", {}).get("atr", 0.0))
                live_px = float(xau_m5_raw[-1].close) if xau_m5_raw else float(signals["xau_sniper"].get("metrics", {}).get("price", 0.0))
                xau_px = live_px
                now_ts = int(time.time())
                for pos in positions:
                    lbl = (pos.get("label") or "").lower()
                    # Ratchet Trailing Stop for XAUUSD Trend Sniper
                    if pos["symbol"] == "XAUUSD" and "sniper" in lbl and xau_atr > 0 and xau_px > 0:
                        new_sl = compute_ratchet_sl(pos["side"], pos["entry_price"], xau_px, pos.get("sl"), xau_atr)
                        if new_sl is not None:
                            await cli.amend_position_sltp(pos["position_id"], stop_loss=new_sl, take_profit=pos.get("tp"))
                    # Early Breakeven+ (+0.9 ATR -> lock +0.10 ATR) for XAUUSD NY/Night M5
                    if pos["symbol"] == "XAUUSD" and "ny_night" in lbl and ny_atr > 0 and xau_px > 0:
                        new_be_sl = compute_ny_breakeven_sl(pos["side"], pos["entry_price"], xau_px, pos.get("sl"), ny_atr)
                        if new_be_sl is not None:
                            await cli.amend_position_sltp(pos["position_id"], stop_loss=new_be_sl, take_profit=pos.get("tp"))
                    # Alpha Half-Life Stagnation Time-Decay SL (tighten to -0.50R if stagnant >= 60m M5 / 120m M15)
                    if pos["symbol"] == "XAUUSD" and pos.get("open_ts") and pos.get("sl"):
                        age_min = (now_ts - int(pos["open_ts"])) / 60.0
                        is_sniper = "sniper" in lbl
                        pos_atr = xau_atr if is_sniper else (ny_atr or xau_atr)
                        stag_lim = 120.0 if is_sniper else 60.0
                        if age_min >= stag_lim and pos_atr > 0:
                            bars_since = [c for c in (xau_m5_raw or xau_m5) if c.ts >= int(pos["open_ts"])]
                            if bars_since:
                                ep = float(pos["entry_price"])
                                fav_atr = (
                                    (max(c.high for c in bars_since) - ep)
                                    if pos["side"].upper() == "BUY"
                                    else (ep - min(c.low for c in bars_since))
                                ) / pos_atr
                                init_sl_est = round(ep - (1.4 * pos_atr if pos["side"].upper() == "BUY" else -1.4 * pos_atr), 2)
                                stag_sl = compute_stagnation_sl(
                                    pos["side"], ep, init_sl_est, pos.get("sl"), fav_atr, age_min, stag_lim
                                )
                                if stag_sl is not None:
                                    await cli.amend_position_sltp(pos["position_id"], stop_loss=stag_sl, take_profit=pos.get("tp"))
                    # Max-Hold 180 min for M5 scalpers
                    if any(k in lbl for k in ("scalper", "ny_night")) and pos.get("open_ts"):
                        age_min = (now_ts - int(pos["open_ts"])) / 60.0
                        if age_min >= 180:
                            await cli.close_position(pos["position_id"], pos["volume"])

            # Refresh AI News Sentiment (cached 20m in RAM; strict Fail-Safe Open)
            ai_sent = await self.ai_coach.evaluate_news_sentiment(force=False)

            # Execute qualifying signals if AUTO_DEMO enabled
            executed: List[Dict[str, Any]] = []
            if execute:
                now_ts = time.time()
                open_labels = {(p.get("label") or "").lower() for p in positions}
                for bot_key, sig in signals.items():
                    if not self.state["enabled_bots"].get(bot_key, False):
                        continue
                    if sig.get("signal") not in ("BUY", "SELL"):
                        continue
                    b_ts, b_sec = bar_info.get(bot_key, (0, 300))
                    age_after_close = now_epoch - (b_ts + b_sec)
                    if not ((b_ts > 0) and (0 <= age_after_close <= 120) and (int(acted_bars.get(bot_key, 0)) != b_ts)):
                        sig["blocked_by"] = "รอแท่งเทียนใหม่ปิดจบ (Closed-Bar Guard)"
                        continue
                    acted_bars[bot_key] = b_ts
                    sym = sig["symbol"]
                    news_blk = news_xau
                    if news_blk.get("blocked"):
                        sig["blocked_by"] = news_blk["reason"]
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_NEWS", reason=news_blk["reason"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue
                    if ai_sent.get("block_new_entries") and ai_sent.get("risk_level") == "EXTREME":
                        sig["blocked_by"] = f"AI News Shock ({ai_sent.get('summary_th', 'EXTREME')})"
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_AI_NEWS", reason=sig["blocked_by"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue
                    dxy_chk = self.dxy.check_veto(sig["signal"])
                    if dxy_chk["blocked"]:
                        sig["blocked_by"] = dxy_chk["reason"]
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_DXY", reason=dxy_chk["reason"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue
                    day_r = self.shadow.today_closed_pnl_r(now_utc)
                    if day_r <= -2.0:
                        sig["blocked_by"] = f"ติด Daily Loss Stop ({day_r:+.2f}R <= -2.0R พักถึงพรุ่งนี้)"
                        continue
                    max_conc = max_concurrent_positions(balance)
                    if bot_key in open_labels or len(positions) >= max_conc:
                        sig["blocked_by"] = f"ติดเพดานไม้เปิดพร้อมกัน (Concurrent Guard <= {max_conc} ไม้)"
                        continue
                    cd_until = float(self.state.get("cooldown_until", {}).get(bot_key, 0))
                    if now_ts < cd_until:
                        sig["blocked_by"] = "ติด Cooldown 10 นาที"
                        continue
                    sl_cd_until = float(self.state.get("sl_cooldown_until", {}).get(f"{bot_key}:{sig['signal']}", 0))
                    if now_ts < sl_cd_until:
                        rem_m = int((sl_cd_until - now_ts) / 60) + 1
                        sig["blocked_by"] = f"ติด Same-Side SL Cooldown 60m (เหลือ {rem_m} นาที)"
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_SL_COOLDOWN", reason=sig["blocked_by"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue
                    if balance < 45.0:
                        sig["blocked_by"] = f"Balance/Margin ต่ำกว่า $45 (${balance:.2f})"
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_RISK", reason=sig["blocked_by"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue

                    # Phase 1: Adaptive Auto-Pause Guard
                    health = self.adaptive.evaluate_bot(bot_key)
                    if health["paused"]:
                        sig["blocked_by"] = health["reason"]
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_ADAPTIVE", reason=health["reason"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue

                    # Phase 1: Live Spread Guard (XAUUSD <= $0.45, USOIL <= $0.15)
                    sp = await cli.get_live_spread(sym)
                    max_sp = 0.15 if sym == "USOIL" else 0.45
                    if sp.get("ok") and float(sp["spread"]) > max_sp:
                        sig["blocked_by"] = f"Live Spread กว้างเกิน ({sp['spread']} > {max_sp})"
                        self.shadow.record_candidate(
                            bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                            entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                            decision="BLOCKED_SPREAD", reason=sig["blocked_by"], metrics=sig.get("metrics"),
                            max_hold_min=sig.get("max_hold_min") or 1440,
                        )
                        continue

                    # Record PASSED shadow for apples-to-apples Win Rate comparison
                    self.shadow.record_candidate(
                        bot=bot_key, symbol=sym, tf=sig.get("tf", "M5"), side=sig["signal"],
                        entry_price=sig["price"], sl=sig["sl"], tp=sig["tp"], lot=sig.get("lot", 0.01),
                        decision="PASSED", reason=sig["reason"], metrics=sig.get("metrics"),
                        max_hold_min=sig.get("max_hold_min") or 1440,
                    )

                    # Marcos Lopez de Prado AI Confidence Bet-Sizing + Drawdown Throttle
                    ai_p_val = sig.get("metrics", {}).get("ai_prob")
                    dd_r_now = self.shadow.active_drawdown_r()
                    dyn_risk_pct = compute_prado_risk_pct(1.0, float(ai_p_val) if ai_p_val is not None else None, dd_r_now)
                    dyn_lot = calculate_lot_size(balance, float(sig.get("sl_dist") or 5.0), dyn_risk_pct, max_lot=0.10) or float(sig.get("lot") or 0.01)

                    res = await cli.place_market_order(
                        symbol=sym,
                        side=sig["signal"],
                        lot=dyn_lot,
                        sl_distance=sig.get("sl_dist"),
                        tp_distance=sig.get("tp_dist"),
                        label=bot_key,
                        comment=f"OrbitPi {bot_key}",
                    )
                    if res.get("ok"):
                        self.state.setdefault("cooldown_until", {})[bot_key] = now_ts + 600
                        trade_id = self.record_trade_cb({
                            "mode": f"CTRADER_{cli.host_type.upper()}",
                            "symbol": sym,
                            "action": sig["signal"],
                            "lot": res["lot"],
                            "price": sig["price"],
                            "sl": sig.get("sl"),
                            "tp": sig.get("tp"),
                            "status": "FILLED_CTRADER",
                            "note": f"[{bot_key}] {sig['reason']}",
                        })
                        executed.append({"bot": bot_key, "trade_id": trade_id, "order": res})
                        await send_telegram_trading(
                            f"⚡ <b>ORDER FILLED • {html.escape(str(bot_key).upper())}</b>\n"
                            f"<i>cTrader {cli.host_type.upper()} #{cli.account_id}</i>\n\n"
                            f"<blockquote><b>Action:</b> <b>{sig['signal']} {sym}</b> ({res['lot']} lot)\n"
                            f"<b>Entry:</b> <code>{sig['price']}</code>  |  <b>SL:</b> <code>{sig.get('sl')}</code>  |  <b>TP:</b> <code>{sig.get('tp')}</code>\n"
                            f"<b>Signal:</b> {html.escape(str(sig['reason']))}</blockquote>",
                            reply_markup={"inline_keyboard": [[{"text": "📈 เปิดหน้า Gold Trading Bot ↗", "url": "http://100.114.148.34:8090/"}]]},
                        )
                    else:
                        sig["exec_error"] = str(res.get("error"))

            self.state["last_signals"] = signals
            self.state["last_scan_ts"] = now_utc.isoformat(timespec="seconds")
            self._save_state()
            snap = self.snapshot()
            snap["executed"] = executed
            snap["resolved_shadows"] = resolved_shadows
            return snap

    async def send_telegram_summary(self, header_override: Optional[str] = None) -> Dict[str, Any]:
        cli = CTraderClient()
        st = self.snapshot()
        sh = self.shadow.get_stats(recent_limit=5)
        ah = st.get("adaptive_health") or {}
        sigs = st.get("last_signals") or {}
        xau_px = sigs.get("xau_sniper", {}).get("metrics", {}).get("price", "-")
        news_xau = (st.get("last_news") or {}).get("XAUUSD", {})
        news_txt = "BLOCKED" if news_xau.get("blocked") else "Clear"
        bal = f"${float(st['last_balance']):.2f}" if st.get("last_balance") is not None else "-"
        mode_dot = "🟢" if st["auto_mode"] == "AUTO_DEMO" else ("🟡" if st["auto_mode"] == "SCAN_ONLY" else "⚪")
        title = header_override or "📊 <b>ORBITPI GOLD DESK</b>"
        lines = [
            title,
            f"<i>cTrader {cli.host_type.upper()} #{cli.account_id} • {mode_dot} {st['auto_mode']}</i>",
            "",
            "<blockquote>"
            f"<b>Balance:</b> <code>{bal}</code>  |  <b>Open:</b> <code>{len(st.get('open_positions') or [])}</code>\n"
            f"<b>XAUUSD:</b> <code>{xau_px}</code>  |  <b>News Shield:</b> <b>{news_txt}</b>"
            "</blockquote>",
            "",
            f"<b>SHADOW PERFORMANCE</b> (<code>{sh['total']}</code> total • <code>{sh['closed']}</code> closed)",
            f"<code>WR {sh['win_rate']}% ({sh['wins']}W/{sh['losses']}L)  |  PF {sh['profit_factor']}  |  Net {sh['net_r']:+.2f}R</code>",
            "",
            "<b>BOT MATRIX (3 GOLD STRATEGIES)</b>",
        ]
        enabled_map = st.get("enabled_bots") or {}
        for k, label in (
            ("xau_sniper", "XAU Sniper M15"),
            ("xau_scalper", "XAU London M5"),
            ("xau_ny_night", "XAU NY/Night M5"),
        ):
            if not enabled_map.get(k, True):
                continue
            s = sigs.get(k) or {}
            h = ah.get(k) or {}
            dot = "⏸" if h.get("paused") else "🟢"
            lines.append(f"{dot} <b>{label}</b> — <code>{html.escape(str(s.get('signal', 'HOLD')))}</code> • {html.escape(str(s.get('reason', '-'))[:90])}")
        coach = await self.ai_coach.generate_coach_review(sh, ah, st["auto_mode"])
        sent = self.ai_coach.cached_sentiment()
        lines.extend([
            "",
            f"<b>AI NEWS &amp; COACH</b> (<code>{html.escape(str(coach.get('provider', 'local-failsafe')))}</code>)",
            "<blockquote>"
            f"<b>Sentiment [{html.escape(str(sent.get('risk_level', 'IDLE')))}]:</b> {html.escape(str(sent.get('summary_th', '-')))}\n\n"
            f"{html.escape(str(coach.get('review_th', '-')))}"
            "</blockquote>",
        ])
        return await send_telegram_trading(
            "\n".join(lines)[:3950],
            reply_markup={"inline_keyboard": [[{"text": "📈 เปิดหน้า Gold Trading Bot ↗", "url": "http://100.114.148.34:8090/"}]]},
        )
