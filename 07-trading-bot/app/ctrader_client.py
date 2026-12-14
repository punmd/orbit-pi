"""Full ARM64-Native cTrader Open API JSON-WebSocket Client (Port 5036).

Supports:
- OAuth token persistence + automatic refresh (`/data/ctrader_tokens.json`)
- Live account info (Balance, Leverage, Free Margin)
- Symbol lookup & specs (`XAUUSD` #41, `XTIUSD`/USOIL #10092)
- Multi-timeframe historical & live Trendbars (`M5`, `M15`, `H1`, `H4`, `D1`)
- Live open positions (`PT_RECONCILE_REQ`)
- Market Order execution (`PT_NEW_ORDER_REQ`) with SL/TP + Position SL/TP amendment (`PT_AMEND_POSITION_SLTP_REQ`) & Close (`PT_CLOSE_POSITION_REQ`)
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import websockets

PT_APP_AUTH_REQ = 2100
PT_APP_AUTH_RES = 2101
PT_ACCOUNT_AUTH_REQ = 2102
PT_ACCOUNT_AUTH_RES = 2103
PT_NEW_ORDER_REQ = 2106
PT_AMEND_POSITION_SLTP_REQ = 2110
PT_CLOSE_POSITION_REQ = 2111
PT_SYMBOLS_LIST_REQ = 2114
PT_SYMBOLS_LIST_RES = 2115
PT_SYMBOL_BY_ID_REQ = 2116
PT_SYMBOL_BY_ID_RES = 2117
PT_TRADER_REQ = 2121
PT_TRADER_RES = 2122
PT_RECONCILE_REQ = 2124
PT_RECONCILE_RES = 2125
PT_EXECUTION_EVENT = 2126
PT_SUBSCRIBE_SPOTS_REQ = 2127
PT_UNSUBSCRIBE_SPOTS_REQ = 2129
PT_SPOT_EVENT = 2131
PT_GET_TRENDBARS_REQ = 2137
PT_GET_TRENDBARS_RES = 2138
PT_ERROR_RES = 2142
PT_ORDER_ERROR_EVENT = 2132

# cTrader ProtoOATrendbarPeriod enum values (full MT5-grade granularity)
TF_PERIOD_MAP: Dict[str, int] = {
    "M1": 1,
    "M2": 2,
    "M3": 3,
    "M4": 4,
    "M5": 5,
    "M10": 6,
    "M15": 7,
    "M30": 8,
    "H1": 9,
    "H4": 10,
    "H12": 11,
    "D1": 12,
    "W1": 13,
    "MN1": 14,
}

TF_MINUTES_MAP: Dict[str, int] = {
    "M1": 1,
    "M2": 2,
    "M3": 3,
    "M4": 4,
    "M5": 5,
    "M10": 10,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "H12": 720,
    "D1": 1440,
    "W1": 10080,
    "MN1": 43200,
}

# Verified Spotware cTrader Demo/Live symbol defaults (overridable by symbol list discovery)
DEFAULT_SYMBOL_MAP: Dict[str, Dict[str, Any]] = {
    "XAUUSD": {"symbol_id": 41, "broker_name": "XAUUSD", "digits": 2, "lot_size": 10000, "min_volume": 100, "step_volume": 100, "usd_per_point_min_lot": 1.0},
    "USOIL": {"symbol_id": 10092, "broker_name": "XTIUSD", "digits": 2, "lot_size": 10000, "min_volume": 1000, "step_volume": 1000, "usd_per_point_min_lot": 10.0},
    "XTIUSD": {"symbol_id": 10092, "broker_name": "XTIUSD", "digits": 2, "lot_size": 10000, "min_volume": 1000, "step_volume": 1000, "usd_per_point_min_lot": 10.0},
}


class CTraderClient:
    def __init__(self) -> None:
        self.host_type = os.getenv("CTRADER_HOST_TYPE", "demo").strip().lower()
        self.account_id = int(os.getenv("CTRADER_ACCOUNT_ID", "0") or "0")
        self.client_id = os.getenv("CTRADER_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("CTRADER_CLIENT_SECRET", "").strip()
        self.token_path = Path(os.getenv("CTRADER_TOKEN_PATH", "/data/ctrader_tokens.json"))

    @property
    def ws_url(self) -> str:
        return (
            "wss://live.ctraderapi.com:5036"
            if self.host_type == "live"
            else "wss://demo.ctraderapi.com:5036"
        )

    def load_tokens(self) -> Dict[str, Any]:
        env_access = os.getenv("CTRADER_ACCESS_TOKEN", "").strip()
        env_refresh = os.getenv("CTRADER_REFRESH_TOKEN", "").strip()
        data: Dict[str, Any] = {}
        if self.token_path.is_file():
            try:
                data = json.loads(self.token_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        if env_access and not data.get("access_token"):
            data["access_token"] = env_access
        if env_refresh and not data.get("refresh_token"):
            data["refresh_token"] = env_refresh
        return data

    def save_tokens(self, access_token: str, refresh_token: str = "") -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "access_token": access_token.strip(),
            "refresh_token": refresh_token.strip(),
            "updated_at": int(time.time()),
        }
        self.token_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def status_summary(self) -> Dict[str, Any]:
        tokens = self.load_tokens()
        has_creds = bool(self.client_id and self.client_secret and self.account_id)
        has_token = bool(tokens.get("access_token"))
        if has_creds and has_token:
            state = "READY_WITH_TOKEN"
            label = f"พร้อมเชื่อมต่อ cTrader {self.host_type.upper()} #{self.account_id}"
        elif has_creds:
            state = "WAITING_FOR_TOKEN"
            label = f"บันทึก Client ID แล้ว — รอ cTrader อนุมัติ Active เพื่อใส่ Access Token (#{self.account_id})"
        else:
            state = "UNCONFIGURED"
            label = "ยังไม่ได้ตั้งค่า cTrader Credentials"
        return {
            "state": state,
            "label": label,
            "host_type": self.host_type,
            "account_id": self.account_id,
            "has_credentials": has_creds,
            "has_access_token": has_token,
            "has_refresh_token": bool(tokens.get("refresh_token")),
            "updated_at": tokens.get("updated_at"),
        }

    async def refresh_access_token(self) -> Dict[str, Any]:
        tokens = self.load_tokens()
        rt = tokens.get("refresh_token", "").strip()
        if not rt or not self.client_id or not self.client_secret:
            return {"ok": False, "error": "Missing refresh_token or client credentials"}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(
                    "https://openapi.ctrader.com/apps/token",
                    params={
                        "grant_type": "refresh_token",
                        "refresh_token": rt,
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                    },
                )
                r.raise_for_status()
                data = r.json()
            if data.get("accessToken"):
                self.save_tokens(data["accessToken"], data.get("refreshToken", rt))
                return {"ok": True}
            return {"ok": False, "error": str(data)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def _send_recv(self, ws: Any, payload_type: int, payload: Dict[str, Any], msg_id: str) -> Dict[str, Any]:
        req = {
            "clientMsgId": msg_id,
            "payloadType": payload_type,
            "payload": payload,
        }
        await ws.send(json.dumps(req))
        while True:
            raw = await ws.recv()
            resp = json.loads(raw)
            pt = resp.get("payloadType")
            if resp.get("clientMsgId") == msg_id or pt in (PT_ERROR_RES, PT_ORDER_ERROR_EVENT):
                return resp

    async def _auth_session(self, ws: Any) -> Optional[Dict[str, Any]]:
        tokens = self.load_tokens()
        access_token = tokens.get("access_token", "").strip()
        if not (self.client_id and self.client_secret and self.account_id):
            return {"ok": False, "error": "Missing CTRADER_CLIENT_ID / SECRET / ACCOUNT_ID"}
        if not access_token:
            return {"ok": False, "error": "Missing Access Token"}

        r1 = await self._send_recv(
            ws,
            PT_APP_AUTH_REQ,
            {"clientId": self.client_id, "clientSecret": self.client_secret},
            "app-auth",
        )
        if r1.get("payloadType") != PT_APP_AUTH_RES:
            return {"ok": False, "step": "app_auth", "error": r1.get("payload", r1)}

        r2 = await self._send_recv(
            ws,
            PT_ACCOUNT_AUTH_REQ,
            {"ctidTraderAccountId": self.account_id, "accessToken": access_token},
            "acc-auth",
        )
        if r2.get("payloadType") != PT_ACCOUNT_AUTH_RES:
            return {"ok": False, "step": "account_auth", "error": r2.get("payload", r2)}
        return None

    def symbol_spec(self, symbol: str) -> Dict[str, Any]:
        key = symbol.upper().strip()
        return dict(DEFAULT_SYMBOL_MAP.get(key, DEFAULT_SYMBOL_MAP["XAUUSD"]))

    async def test_connection(self) -> Dict[str, Any]:
        """Authenticate App + Demo/Live Account via JSON WebSocket and fetch live balance & open positions."""
        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5) as ws:
                err = await self._auth_session(ws)
                if err:
                    return err

                r3 = await self._send_recv(
                    ws,
                    PT_TRADER_REQ,
                    {"ctidTraderAccountId": self.account_id},
                    "trader-info",
                )
                if r3.get("payloadType") != PT_TRADER_RES:
                    return {"ok": False, "step": "trader_info", "error": r3.get("payload", r3)}

                trader = r3.get("payload", {}).get("trader", {})
                digits = int(trader.get("moneyDigits", 2))
                balance = round(float(trader.get("balance", 0)) / (10**digits), 2)
                leverage_in_cents = int(trader.get("leverageInCents", 10000))

                r_rec = await self._send_recv(
                    ws,
                    PT_RECONCILE_REQ,
                    {"ctidTraderAccountId": self.account_id},
                    "reconcile",
                )
                positions = r_rec.get("payload", {}).get("position", []) if r_rec.get("payloadType") == PT_RECONCILE_RES else []

                return {
                    "ok": True,
                    "host_type": self.host_type,
                    "account_id": self.account_id,
                    "balance": balance,
                    "leverage": f"1:{leverage_in_cents // 100}",
                    "open_positions": len(positions),
                }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def fetch_candles_multi(
        self,
        symbol: str,
        timeframes: Dict[str, int],
    ) -> Dict[str, Any]:
        """Fetch multiple timeframes for a symbol over a single WebSocket connection.

        `timeframes` maps e.g. {"M5": 160, "M15": 120, "H1": 80, "H4": 70, "D1": 70}.
        Returns {"ok": True, "balance": float, "positions": [...], "candles": {"M5": [...], ...}}.
        """
        spec = self.symbol_spec(symbol)
        symbol_id = spec["symbol_id"]
        now_ms = int(time.time() * 1000)

        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5, max_size=4 * 1024 * 1024) as ws:
                err = await self._auth_session(ws)
                if err:
                    return err

                r_tr = await self._send_recv(
                    ws, PT_TRADER_REQ, {"ctidTraderAccountId": self.account_id}, "tr-1"
                )
                trader = r_tr.get("payload", {}).get("trader", {})
                digits = int(trader.get("moneyDigits", 2))
                balance = round(float(trader.get("balance", 0)) / (10**digits), 2)

                r_rec = await self._send_recv(
                    ws, PT_RECONCILE_REQ, {"ctidTraderAccountId": self.account_id}, "rec-1"
                )
                raw_positions = r_rec.get("payload", {}).get("position", []) if r_rec.get("payloadType") == PT_RECONCILE_RES else []
                positions = self._format_positions(raw_positions, digits)

                candles_out: Dict[str, List[Dict[str, Any]]] = {}
                for idx, (tf, count) in enumerate(timeframes.items()):
                    period = TF_PERIOD_MAP.get(tf.upper())
                    mins = TF_MINUTES_MAP.get(tf.upper(), 15)
                    if not period:
                        continue
                    # Pad lookback by 2.4x to safely span weekends/holidays
                    span_ms = int(count * mins * 60 * 1000 * 2.5) + 4 * 86400 * 1000
                    # cTrader caps single request window for M5/M15 at ~35 days; allow multi-year for W1/MN1
                    max_span = (
                        30 * 86400 * 1000
                        if mins <= 15
                        else (5 * 365 * 86400 * 1000 if mins >= 10080 else 365 * 86400 * 1000)
                    )
                    from_ms = now_ms - min(span_ms, max_span)
                    r_tb = await self._send_recv(
                        ws,
                        PT_GET_TRENDBARS_REQ,
                        {
                            "ctidTraderAccountId": self.account_id,
                            "symbolId": symbol_id,
                            "period": period,
                            "fromTimestamp": from_ms,
                            "toTimestamp": now_ms,
                            "count": count,
                        },
                        f"tb-{idx}-{tf}",
                    )
                    bars = r_tb.get("payload", {}).get("trendbar", []) if r_tb.get("payloadType") == PT_GET_TRENDBARS_RES else []
                    decoded: List[Dict[str, Any]] = []
                    for b in bars:
                        low_raw = int(b.get("low", 0))
                        low = low_raw / 100000.0
                        open_p = (low_raw + int(b.get("deltaOpen", 0))) / 100000.0
                        high_p = (low_raw + int(b.get("deltaHigh", 0))) / 100000.0
                        close_p = (low_raw + int(b.get("deltaClose", 0))) / 100000.0
                        ts = int(b.get("utcTimestampInMinutes", 0)) * 60
                        decoded.append({
                            "ts": ts,
                            "open": round(open_p, spec["digits"]),
                            "high": round(high_p, spec["digits"]),
                            "low": round(low, spec["digits"]),
                            "close": round(close_p, spec["digits"]),
                            "volume": int(b.get("volume", 0)),
                        })
                    decoded.sort(key=lambda x: x["ts"])
                    candles_out[tf.upper()] = decoded

                return {
                    "ok": True,
                    "symbol": symbol.upper(),
                    "broker_symbol": spec["broker_name"],
                    "symbol_id": symbol_id,
                    "balance": balance,
                    "positions": positions,
                    "candles": candles_out,
                }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _format_positions(self, raw_positions: List[Dict[str, Any]], money_digits: int = 2) -> List[Dict[str, Any]]:
        id_to_name = {41: "XAUUSD", 10092: "USOIL"}
        out = []
        for p in raw_positions:
            td = p.get("tradeData", {})
            sid = int(td.get("symbolId", 0))
            side = "BUY" if int(td.get("tradeSide", 1)) == 1 else "SELL"
            vol = int(td.get("volume", 0))
            out.append({
                "position_id": int(p.get("positionId", 0)),
                "symbol": id_to_name.get(sid, f"ID:{sid}"),
                "symbol_id": sid,
                "side": side,
                "volume": vol,
                "lot": round(vol / 10000.0, 2),
                "entry_price": round(float(p.get("price", 0.0)), 2),
                "sl": round(float(p.get("stopLoss", 0.0)), 2) if p.get("stopLoss") else None,
                "tp": round(float(p.get("takeProfit", 0.0)), 2) if p.get("takeProfit") else None,
                "swap": round(float(p.get("swap", 0)) / (10**money_digits), 2),
                "commission": round(float(p.get("commission", 0)) / (10**money_digits), 2),
                "open_ts": int(td.get("openTimestamp", 0)) // 1000,
                "label": td.get("label", ""),
                "comment": td.get("comment", ""),
            })
        return out

    async def get_open_positions(self) -> Dict[str, Any]:
        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5) as ws:
                err = await self._auth_session(ws)
                if err:
                    return err
                r_tr = await self._send_recv(ws, PT_TRADER_REQ, {"ctidTraderAccountId": self.account_id}, "tr-p")
                digits = int(r_tr.get("payload", {}).get("trader", {}).get("moneyDigits", 2))
                r_rec = await self._send_recv(ws, PT_RECONCILE_REQ, {"ctidTraderAccountId": self.account_id}, "rec-p")
                raw = r_rec.get("payload", {}).get("position", []) if r_rec.get("payloadType") == PT_RECONCILE_RES else []
                return {"ok": True, "positions": self._format_positions(raw, digits)}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "positions": []}

    async def place_market_order(
        self,
        symbol: str,
        side: str,
        lot: float,
        sl_distance: Optional[float] = None,
        tp_distance: Optional[float] = None,
        label: str = "OrbitPi",
        comment: str = "",
    ) -> Dict[str, Any]:
        """Submit a Market Order to cTrader Open API with relative SL/TP."""
        spec = self.symbol_spec(symbol)
        min_vol = int(spec["min_volume"])
        step_vol = int(spec["step_volume"])
        raw_vol = max(min_vol, int(round(lot * int(spec["lot_size"]) / step_vol)) * step_vol)
        trade_side = 1 if side.upper() == "BUY" else 2

        payload: Dict[str, Any] = {
            "ctidTraderAccountId": self.account_id,
            "symbolId": int(spec["symbol_id"]),
            "orderType": 1,  # MARKET
            "tradeSide": trade_side,
            "volume": raw_vol,
            "label": label[:32],
            "comment": comment[:64],
        }
        if sl_distance and sl_distance > 0:
            payload["relativeStopLoss"] = max(1000, int(round(sl_distance * 100000)))
        if tp_distance and tp_distance > 0:
            payload["relativeTakeProfit"] = max(1000, int(round(tp_distance * 100000)))

        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5) as ws:
                err = await self._auth_session(ws)
                if err:
                    return err
                r = await self._send_recv(ws, PT_NEW_ORDER_REQ, payload, f"ord-{int(time.time()*1000)}")
                pt = r.get("payloadType")
                if pt in (PT_ERROR_RES, PT_ORDER_ERROR_EVENT):
                    return {"ok": False, "error": r.get("payload", r)}
                return {
                    "ok": True,
                    "symbol": symbol.upper(),
                    "side": side.upper(),
                    "volume": raw_vol,
                    "lot": round(raw_vol / float(spec["lot_size"]), 2),
                    "response": r.get("payload", r),
                }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def amend_position_sltp(
        self,
        position_id: int,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "ctidTraderAccountId": self.account_id,
            "positionId": int(position_id),
        }
        if stop_loss is not None:
            payload["stopLoss"] = round(float(stop_loss), 2)
        if take_profit is not None:
            payload["takeProfit"] = round(float(take_profit), 2)
        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5) as ws:
                err = await self._auth_session(ws)
                if err:
                    return err
                r = await self._send_recv(ws, PT_AMEND_POSITION_SLTP_REQ, payload, f"amd-{position_id}")
                if r.get("payloadType") in (PT_ERROR_RES, PT_ORDER_ERROR_EVENT):
                    return {"ok": False, "error": r.get("payload", r)}
                return {"ok": True, "response": r.get("payload", r)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def get_live_spread(self, symbol: str, timeout_sec: float = 3.5) -> Dict[str, Any]:
        """Subscribe briefly to Spotware spot feed to read real Bid/Ask spread before order entry."""
        spec = self.symbol_spec(symbol)
        sid = int(spec["symbol_id"])
        digits = int(spec["digits"])
        try:
            async with websockets.connect(self.ws_url, open_timeout=8, close_timeout=4) as ws:
                err = await self._auth_session(ws)
                if err:
                    return {"ok": False, "error": err.get("error")}
                await ws.send(json.dumps({
                    "clientMsgId": "sp-sub",
                    "payloadType": PT_SUBSCRIBE_SPOTS_REQ,
                    "payload": {"ctidTraderAccountId": self.account_id, "symbolId": [sid]},
                }))
                bid = ask = None
                deadline = time.time() + timeout_sec
                while time.time() < deadline:
                    rem = max(0.2, deadline - time.time())
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=rem)
                    except asyncio.TimeoutError:
                        break
                    msg = json.loads(raw)
                    if msg.get("payloadType") == PT_SPOT_EVENT:
                        pl = msg.get("payload", {})
                        if pl.get("bid"):
                            bid = round(int(pl["bid"]) / 100000.0, digits)
                        if pl.get("ask"):
                            ask = round(int(pl["ask"]) / 100000.0, digits)
                        if bid is not None and ask is not None:
                            break
                try:
                    await ws.send(json.dumps({
                        "clientMsgId": "sp-unsub",
                        "payloadType": PT_UNSUBSCRIBE_SPOTS_REQ,
                        "payload": {"ctidTraderAccountId": self.account_id, "symbolId": [sid]},
                    }))
                except Exception:
                    pass
                if bid is not None and ask is not None and ask >= bid:
                    return {"ok": True, "symbol": symbol.upper(), "bid": bid, "ask": ask, "spread": round(ask - bid, digits)}
                return {"ok": False, "error": "No spot tick within timeout (market may be closed)"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def fetch_history_chunked(
        self,
        symbol: str,
        tf: str,
        days_back: int = 90,
    ) -> Dict[str, Any]:
        """Fetch deep historical candles (e.g. 90-180 days of M15 or 45 days of M5) by chunking requests."""
        spec = self.symbol_spec(symbol)
        sid = int(spec["symbol_id"])
        period = TF_PERIOD_MAP.get(tf.upper())
        mins = TF_MINUTES_MAP.get(tf.upper(), 15)
        if not period:
            return {"ok": False, "error": f"Unsupported timeframe: {tf}"}

        chunk_days = 7 if mins <= 5 else (25 if mins <= 15 else (90 if mins <= 240 else 365))
        cache_file = Path(f"/tmp/bt_cache_{symbol.upper()}_{tf.upper()}_{days_back}d.json")
        if cache_file.is_file() and (time.time() - cache_file.stat().st_mtime) < 6 * 3600:
            try:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                if cached.get("ok") and cached.get("count", 0) > 100:
                    return cached
            except Exception:
                pass

        now_ms = int(time.time() * 1000)
        start_ms = now_ms - days_back * 86400 * 1000
        all_bars: Dict[int, Dict[str, Any]] = {}

        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5, max_size=16 * 1024 * 1024) as ws:
                err = await self._auth_session(ws)
                if err:
                    return err
                cursor_to = now_ms
                req_idx = 0
                while cursor_to > start_ms and req_idx < 100:
                    cursor_from = max(start_ms, cursor_to - chunk_days * 86400 * 1000)
                    r_tb = await self._send_recv(
                        ws,
                        PT_GET_TRENDBARS_REQ,
                        {
                            "ctidTraderAccountId": self.account_id,
                            "symbolId": sid,
                            "period": period,
                            "fromTimestamp": cursor_from,
                            "toTimestamp": cursor_to,
                        },
                        f"hist-{tf}-{req_idx}",
                    )
                    bars = r_tb.get("payload", {}).get("trendbar", []) if r_tb.get("payloadType") == PT_GET_TRENDBARS_RES else []
                    for b in bars:
                        low_raw = int(b.get("low", 0))
                        ts = int(b.get("utcTimestampInMinutes", 0)) * 60
                        all_bars[ts] = {
                            "ts": ts,
                            "open": round((low_raw + int(b.get("deltaOpen", 0))) / 100000.0, spec["digits"]),
                            "high": round((low_raw + int(b.get("deltaHigh", 0))) / 100000.0, spec["digits"]),
                            "low": round(low_raw / 100000.0, spec["digits"]),
                            "close": round((low_raw + int(b.get("deltaClose", 0))) / 100000.0, spec["digits"]),
                            "volume": int(b.get("volume", 0)),
                        }
                    cursor_to = cursor_from - 60_000
                    req_idx += 1
                    await asyncio.sleep(0.08)
            ordered = [all_bars[k] for k in sorted(all_bars.keys())]
            res = {"ok": True, "symbol": symbol.upper(), "tf": tf.upper(), "count": len(ordered), "candles": ordered}
            try:
                cache_file.write_text(json.dumps(res), encoding="utf-8")
            except Exception:
                pass
            return res
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def close_position(self, position_id: int, volume: int) -> Dict[str, Any]:
        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5) as ws:
                err = await self._auth_session(ws)
                if err:
                    return err
                r = await self._send_recv(
                    ws,
                    PT_CLOSE_POSITION_REQ,
                    {
                        "ctidTraderAccountId": self.account_id,
                        "positionId": int(position_id),
                        "volume": int(volume),
                    },
                    f"cls-{position_id}",
                )
                if r.get("payloadType") in (PT_ERROR_RES, PT_ORDER_ERROR_EVENT):
                    return {"ok": False, "error": r.get("payload", r)}
                return {"ok": True, "response": r.get("payload", r)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
