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
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.ctrader_client import CTraderClient
from app.news_shield import NewsShield
from app.quant_strategy import (
    compute_ratchet_sl,
    evaluate_candles,
    evaluate_usoil_ft_m5,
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
        "usoil_ft": True,
    },
    "last_scan_ts": None,
    "last_balance": None,
    "open_positions": [],
    "last_signals": {},
    "last_news": {},
    "last_error": None,
    "cooldown_until": {},
}


async def send_telegram_trading(text: str) -> None:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    payload: Dict[str, Any] = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if TELEGRAM_TOPIC_ID.isdigit():
        payload["message_thread_id"] = int(TELEGRAM_TOPIC_ID)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            await client.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json=payload,
            )
    except Exception:
        pass


class MultiBotRunner:
    def __init__(self, record_trade_cb: Callable[[Dict[str, Any]], int]) -> None:
        self.record_trade_cb = record_trade_cb
        self.news = NewsShield()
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
            "last_scan_ts": self.state["last_scan_ts"],
            "last_balance": self.state["last_balance"],
            "open_positions": self.state["open_positions"],
            "last_signals": self.state["last_signals"],
            "last_news": self.state["last_news"],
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
            now_utc = datetime.now(timezone.utc)
            news_xau = self.news.check_blocked("XAUUSD", now_utc)
            news_oil = self.news.check_blocked("USOIL", now_utc)
            self.state["last_news"] = {"XAUUSD": news_xau, "USOIL": news_oil}

            xau_data = await cli.fetch_candles_multi("XAUUSD", {"M5": 100, "M15": 100, "H1": 70, "H4": 65, "D1": 65})
            if not xau_data.get("ok"):
                self.state["last_error"] = f"XAUUSD fetch error: {xau_data.get('error')}"
                self._save_state()
                return self.snapshot()

            oil_data = await cli.fetch_candles_multi("USOIL", {"M5": 100, "M15": 80, "H1": 70, "H4": 65, "D1": 65})

            balance = float(xau_data.get("balance") or 100.0)
            positions: List[Dict[str, Any]] = xau_data.get("positions", [])
            self.state["last_balance"] = balance
            self.state["open_positions"] = positions
            self.state["last_error"] = None

            xau_m5 = to_candles(xau_data["candles"].get("M5", []))
            xau_m15 = to_candles(xau_data["candles"].get("M15", []))
            xau_h1 = to_candles(xau_data["candles"].get("H1", []))
            xau_h4 = to_candles(xau_data["candles"].get("H4", []))
            xau_d1 = to_candles(xau_data["candles"].get("D1", []))

            signals: Dict[str, Any] = {}
            signals["xau_sniper"] = evaluate_candles(
                xau_m15, equity_usd=balance, max_lot=0.10, now_utc=now_utc, h4_candles=xau_h4, d1_candles=xau_d1
            )
            signals["xau_scalper"] = evaluate_xau_london_scalper_m5(xau_m5, h1_candles=xau_h1, now_utc=now_utc)
            signals["xau_ny_night"] = evaluate_xau_ny_night_m5(xau_m5, h4_candles=xau_h4, now_utc=now_utc)

            if oil_data.get("ok"):
                oil_m5 = to_candles(oil_data["candles"].get("M5", []))
                oil_m15 = to_candles(oil_data["candles"].get("M15", []))
                oil_h1 = to_candles(oil_data["candles"].get("H1", []))
                oil_h4 = to_candles(oil_data["candles"].get("H4", []))
                oil_d1 = to_candles(oil_data["candles"].get("D1", []))
                signals["usoil_ft"] = evaluate_usoil_ft_m5(
                    oil_m5, m15_candles=oil_m15, h1_candles=oil_h1, h4_candles=oil_h4, d1_candles=oil_d1, now_utc=now_utc
                )
            else:
                signals["usoil_ft"] = {
                    "bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD",
                    "reason": f"USOIL fetch unavailable: {oil_data.get('error')}",
                }

            # Manage existing open positions (Ratchet Trailing Stop + Max-Hold 180m)
            if execute and positions:
                xau_atr = float(signals["xau_sniper"].get("metrics", {}).get("atr", 0.0))
                xau_px = float(signals["xau_sniper"].get("metrics", {}).get("price", 0.0))
                now_ts = int(time.time())
                for pos in positions:
                    lbl = (pos.get("label") or "").lower()
                    # Ratchet Trailing Stop for XAUUSD Trend Sniper
                    if pos["symbol"] == "XAUUSD" and "sniper" in lbl and xau_atr > 0 and xau_px > 0:
                        new_sl = compute_ratchet_sl(pos["side"], pos["entry_price"], xau_px, pos.get("sl"), xau_atr)
                        if new_sl is not None:
                            await cli.amend_position_sltp(pos["position_id"], stop_loss=new_sl, take_profit=pos.get("tp"))
                    # Max-Hold 180 min for M5 scalpers & USOIL
                    if any(k in lbl for k in ("scalper", "ny_night", "usoil")) and pos.get("open_ts"):
                        age_min = (now_ts - int(pos["open_ts"])) / 60.0
                        if age_min >= 180:
                            await cli.close_position(pos["position_id"], pos["volume"])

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
                    sym = sig["symbol"]
                    news_blk = news_oil if sym == "USOIL" else news_xau
                    if news_blk.get("blocked"):
                        sig["blocked_by"] = news_blk["reason"]
                        continue
                    if bot_key in open_labels:
                        sig["blocked_by"] = "มีออเดอร์ของบอทนี้อยู่แล้ว (Max 1)"
                        continue
                    cd_until = float(self.state.get("cooldown_until", {}).get(bot_key, 0))
                    if now_ts < cd_until:
                        sig["blocked_by"] = "ติด Cooldown 10 นาที"
                        continue
                    if balance < 45.0:
                        sig["blocked_by"] = f"Balance/Margin ต่ำกว่า $45 (${balance:.2f})"
                        continue

                    res = await cli.place_market_order(
                        symbol=sym,
                        side=sig["signal"],
                        lot=float(sig.get("lot") or 0.01),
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
                            f"🤖 <b>OrbitPi {bot_key}</b> ({cli.host_type.upper()})\n"
                            f"• {sig['signal']} <b>{sym}</b> {res['lot']} lot @ <code>{sig['price']}</code>\n"
                            f"• SL: <code>{sig.get('sl')}</code> | TP: <code>{sig.get('tp')}</code>\n"
                            f"• เหตุผล: {sig['reason']}"
                        )
                    else:
                        sig["exec_error"] = str(res.get("error"))

            self.state["last_signals"] = signals
            self.state["last_scan_ts"] = now_utc.isoformat(timespec="seconds")
            self._save_state()
            snap = self.snapshot()
            snap["executed"] = executed
            return snap
