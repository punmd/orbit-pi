"""Lightweight cTrader Open API JSON-WebSocket Client (Port 5036, ARM64 Native).

Connects directly to wss://demo.ctraderapi.com:5036 (or live) without heavy Twisted/Protobuf deps.
Stores OAuth access_token / refresh_token persistently in /data/ctrader_tokens.json.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
import websockets

PT_APP_AUTH_REQ = 2100
PT_APP_AUTH_RES = 2101
PT_ACCOUNT_AUTH_REQ = 2102
PT_ACCOUNT_AUTH_RES = 2103
PT_NEW_ORDER_REQ = 2106
PT_TRADER_REQ = 2121
PT_TRADER_RES = 2122
PT_ERROR_RES = 2142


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
            if resp.get("clientMsgId") == msg_id or resp.get("payloadType") == PT_ERROR_RES:
                return resp

    async def test_connection(self) -> Dict[str, Any]:
        """Authenticate App + Demo/Live Account via JSON WebSocket and fetch live balance."""
        tokens = self.load_tokens()
        access_token = tokens.get("access_token", "").strip()
        if not (self.client_id and self.client_secret and self.account_id):
            return {"ok": False, "error": "Missing CTRADER_CLIENT_ID / SECRET / ACCOUNT_ID"}
        if not access_token:
            return {"ok": False, "error": "Missing Access Token (รอ cTrader อนุมัติ Active แล้วกด Get token)"}

        try:
            async with websockets.connect(self.ws_url, open_timeout=10, close_timeout=5) as ws:
                # 1. Application Auth
                r1 = await self._send_recv(
                    ws,
                    PT_APP_AUTH_REQ,
                    {"clientId": self.client_id, "clientSecret": self.client_secret},
                    "app-auth-1",
                )
                if r1.get("payloadType") != PT_APP_AUTH_RES:
                    return {"ok": False, "step": "app_auth", "error": r1.get("payload", r1)}

                # 2. Account Auth
                r2 = await self._send_recv(
                    ws,
                    PT_ACCOUNT_AUTH_REQ,
                    {"ctidTraderAccountId": self.account_id, "accessToken": access_token},
                    "acc-auth-1",
                )
                if r2.get("payloadType") != PT_ACCOUNT_AUTH_RES:
                    return {"ok": False, "step": "account_auth", "error": r2.get("payload", r2)}

                # 3. Fetch Trader Info (Balance & Leverage)
                r3 = await self._send_recv(
                    ws,
                    PT_TRADER_REQ,
                    {"ctidTraderAccountId": self.account_id},
                    "trader-1",
                )
                if r3.get("payloadType") != PT_TRADER_RES:
                    return {"ok": False, "step": "trader_info", "error": r3.get("payload", r3)}

                trader = r3.get("payload", {}).get("trader", {})
                digits = int(trader.get("moneyDigits", 2))
                balance = round(float(trader.get("balance", 0)) / (10**digits), 2)
                leverage_in_cents = int(trader.get("leverageInCents", 10000))
                return {
                    "ok": True,
                    "host_type": self.host_type,
                    "account_id": self.account_id,
                    "balance": balance,
                    "leverage": f"1:{leverage_in_cents // 100}",
                }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
