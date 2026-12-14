"""OrbitPi 2-Way Interactive Telegram Command Bot (ARM64 Lightweight Long-Polling).

Listens ONLY to messages from the authorized OrbitPi Supergroup (`TELEGRAM_CHAT_ID`)
and replies directly into the same forum topic (`message_thread_id`).

Supported Commands:
  /status    - Pi 4 hardware health (Temp/RAM/Disk) + Trading Bot + cTrader Balance
  /summary   - Portfolio + XAUUSD/USOIL live prices + Shadow Trade stats + Adaptive Guard
  /scan      - Trigger an immediate live cTrader multi-TF scan
  /positions - Show live open positions on cTrader
  /mode      - Switch mode: /mode off | /mode scan | /mode demo
  /pause     - Pause bot (OFF)
  /resume    - Resume safe stats collection (SCAN_ONLY)
  /ask <q>   - Ask OrbitPi AI Multi-Agents directly from Telegram
  /help      - Show command guide
"""
from __future__ import annotations

import asyncio
import html
import os
from typing import Any, Dict, Optional

import httpx

from app.bot_runner import MultiBotRunner
from app.ctrader_client import CTraderClient

CONTROL_CENTER_URL = os.getenv("CONTROL_CENTER_URL", "http://100.114.148.34:8090").rstrip("/")

BOT_COMMANDS = [
    {"command": "status", "description": "เช็กสุขภาพ Pi 4 + ยอด cTrader + โหมดบอท"},
    {"command": "summary", "description": "สรุปพอร์ต + Shadow Trade + บอททั้ง 4 ตัว"},
    {"command": "scan", "description": "สั่งสแกนแท่งเทียนสดจาก cTrader ทันที"},
    {"command": "positions", "description": "ดูออเดอร์ที่เปิดอยู่จริงบน cTrader"},
    {"command": "mode", "description": "สลับโหมดบอท (/mode off | scan | demo)"},
    {"command": "pause", "description": "หยุดบอทชั่วคราว (OFF)"},
    {"command": "resume", "description": "กลับมาเปิดโหมด SCAN_ONLY"},
    {"command": "ask", "description": "ถาม AI Multi-Agents ของ OrbitPi"},
    {"command": "coach", "description": "ให้ AI Coach วิเคราะห์สถิติเทรด + ข่าวทองล่าสุด"},
    {"command": "help", "description": "ดูคำสั่งทั้งหมด"},
]


class TelegramCommandBot:
    def __init__(self, runner: MultiBotRunner) -> None:
        self.runner = runner
        self.token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.allowed_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        self.default_topic_id = os.getenv("TELEGRAM_TOPIC_ID", "8").strip()
        self._task: Optional[asyncio.Task] = None
        self._offset: int = 0

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.allowed_chat_id)

    def start(self) -> None:
        if not self.enabled:
            return
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._poll_loop())

    async def _api(self, method: str, payload: Dict[str, Any], timeout: float = 15.0) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(
                    f"https://api.telegram.org/bot{self.token}/{method}",
                    json=payload,
                )
                return r.json()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def _reply(
        self,
        chat_id: int,
        thread_id: Optional[int],
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> None:
        pl: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if thread_id:
            pl["message_thread_id"] = thread_id
        if reply_markup:
            pl["reply_markup"] = reply_markup
        await self._api("sendMessage", pl)

    async def _register_commands(self) -> None:
        await self._api("setMyCommands", {"commands": BOT_COMMANDS})

    async def _poll_loop(self) -> None:
        await asyncio.sleep(3)
        await self._register_commands()
        # Flush stale updates on startup so old commands aren't re-executed
        init = await self._api("getUpdates", {"offset": -1, "limit": 1, "timeout": 1}, timeout=8.0)
        if init.get("ok") and init.get("result"):
            self._offset = int(init["result"][-1]["update_id"]) + 1

        while True:
            try:
                res = await self._api(
                    "getUpdates",
                    {
                        "offset": self._offset,
                        "timeout": 25,
                        "allowed_updates": ["message"],
                    },
                    timeout=35.0,
                )
                if res.get("ok"):
                    for upd in res.get("result", []):
                        self._offset = max(self._offset, int(upd["update_id"]) + 1)
                        msg = upd.get("message")
                        if msg:
                            await self._handle_message(msg)
                else:
                    await asyncio.sleep(5)
            except Exception:
                await asyncio.sleep(5)

    async def _handle_message(self, msg: Dict[str, Any]) -> None:
        chat_id = msg.get("chat", {}).get("id")
        if str(chat_id) != self.allowed_chat_id:
            return
        text = (msg.get("text") or "").strip()
        if not text.startswith("/"):
            return

        thread_id = msg.get("message_thread_id")
        parts = text.split(maxsplit=1)
        cmd = parts[0].split("@")[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/help":
            text = (
                "⚡ <b>ORBITPI COMMAND CENTER</b>\n"
                "<i>คำสั่งควบคุมระบบผ่าน Telegram แบบ 2 ทาง</i>\n\n"
                "<b>SYSTEM &amp; AI</b>\n"
                "▪️ <code>/status</code> — สุขภาพ Pi 4 + ยอด cTrader + โหมดบอท\n"
                "▪️ <code>/ask &lt;คำถาม&gt;</code> — ถามทีม AI Multi-Agents (NVIDIA Nemotron 3.5)\n\n"
                "<b>QUANT TRADING DESK</b>\n"
                "▪️ <code>/summary</code> — สรุปพอร์ต + Shadow Trade + บอททั้ง 4 ตัว\n"
                "▪️ <code>/coach</code> — ให้ AI Coach วิเคราะห์สถิติเทรด + ข่าวทองสด\n"
                "▪️ <code>/scan</code> — สั่งสแกนแท่งเทียนสดจาก cTrader ทันที\n"
                "▪️ <code>/positions</code> — ดูออเดอร์ที่เปิดอยู่จริง\n"
                "▪️ <code>/mode off|scan|demo</code> • <code>/pause</code> • <code>/resume</code>"
            )
            await self._reply(
                chat_id,
                thread_id,
                text,
                reply_markup={"inline_keyboard": [[{"text": "🖥️ เปิด OrbitPi Control Center ↗", "url": f"{CONTROL_CENTER_URL}/"}]]},
            )
            return

        if cmd == "/status":
            await self._cmd_status(chat_id, thread_id)
            return

        if cmd == "/summary":
            cli = CTraderClient()
            st = self.runner.snapshot()
            sh = self.runner.shadow.get_stats(recent_limit=5)
            ah = st.get("adaptive_health") or {}
            sigs = st.get("last_signals") or {}
            xau_px = sigs.get("xau_sniper", {}).get("metrics", {}).get("price", "-")
            oil_px = sigs.get("usoil_ft", {}).get("metrics", {}).get("price", "-")
            bal = f"${float(st['last_balance']):.2f}" if st.get("last_balance") is not None else "-"
            mode_dot = "🟢" if st["auto_mode"] == "AUTO_DEMO" else ("🟡" if st["auto_mode"] == "SCAN_ONLY" else "⚪")
            lines = [
                f"📊 <b>ORBITPI QUANT SUMMARY</b>",
                f"<i>cTrader {cli.host_type.upper()} #{cli.account_id} • {mode_dot} {st['auto_mode']} • {'🌙 SLEEP' if st.get('market_closed') else '☀️ OPEN'}</i>",
                "",
                "<blockquote>"
                f"<b>Balance:</b> <code>{bal}</code>  |  <b>Prices:</b> XAU <code>{xau_px}</code> • OIL <code>{oil_px}</code>\n"
                f"<b>Shadow:</b> <code>{sh['total']}</code> trades • WR <b>{sh['win_rate']}%</b> ({sh['wins']}W/{sh['losses']}L) • PF <b>{sh['profit_factor']}</b> • Net <b>{sh['net_r']:+.2f}R</b>"
                "</blockquote>",
                "",
                "<b>BOT MATRIX</b>",
            ]
            enabled_map = st.get("enabled_bots") or {}
            for k, lbl in (("xau_sniper", "XAU Sniper M15"), ("xau_scalper", "XAU London M5"), ("xau_ny_night", "XAU NY/Night M5"), ("usoil_ft", "USOIL FT M5")):
                if not enabled_map.get(k, True):
                    continue
                s = sigs.get(k) or {}
                h = ah.get(k) or {}
                b = "⏸" if h.get("paused") else "🟢"
                lines.append(f"{b} <b>{lbl}</b> — <code>{html.escape(str(s.get('signal', 'HOLD')))}</code> • {html.escape(str(s.get('reason', '-'))[:85])}")
            await self._reply(
                chat_id,
                thread_id,
                "\n".join(lines),
                reply_markup={"inline_keyboard": [[{"text": "📈 เปิดหน้า Gold Trading Bot ↗", "url": f"{CONTROL_CENTER_URL}/"}]]},
            )
            return

        if cmd == "/scan":
            await self._reply(chat_id, thread_id, "🔄 กำลังสแกนแท่งเทียนสดจาก cTrader (XAUUSD + USOIL)...")
            snap = await self.runner.run_scan_once(execute=False)
            sigs = snap.get("last_signals") or {}
            lines = [f"✅ <b>สแกนตลาดสดเสร็จแล้ว</b> (Balance: <b>${float(snap.get('last_balance') or 0):.2f}</b>)"]
            for k, lbl in (("xau_sniper", "XAU Sniper"), ("xau_scalper", "XAU London"), ("xau_ny_night", "XAU NY/Night"), ("usoil_ft", "USOIL FT")):
                s = sigs.get(k) or {}
                lines.append(f"• {lbl}: <b>{html.escape(str(s.get('signal', 'HOLD')))}</b> — {html.escape(str(s.get('reason', '-')))}")
            await self._reply(chat_id, thread_id, "\n".join(lines))
            return

        if cmd == "/positions":
            res = await CTraderClient().get_open_positions()
            if not res.get("ok"):
                await self._reply(chat_id, thread_id, f"❌ ดึงออเดอร์ไม่สำเร็จ: {html.escape(str(res.get('error')))}")
                return
            pos = res.get("positions", [])
            if not pos:
                await self._reply(chat_id, thread_id, "📭 ไม่มีออเดอร์ที่เปิดอยู่บน cTrader ตอนนี้")
                return
            lines = [f"📌 <b>ออเดอร์ที่เปิดอยู่บน cTrader ({len(pos)} ไม้)</b>"]
            for p in pos:
                lines.append(f"• #{p['position_id']} <b>{p['side']} {p['symbol']}</b> {p['lot']} lot @ <code>{p['entry_price']}</code> (SL {p['sl']} / TP {p['tp']})")
            await self._reply(chat_id, thread_id, "\n".join(lines))
            return

        if cmd == "/pause":
            self.runner.update_config(auto_mode="OFF")
            await self._reply(chat_id, thread_id, "⏸️ หยุดบอทเทรดชั่วคราวแล้ว (โหมด: <b>OFF</b>)")
            return

        if cmd == "/resume":
            self.runner.update_config(auto_mode="SCAN_ONLY")
            await self._reply(chat_id, thread_id, "▶️ กลับมาเปิดโหมดเก็บสถิติแล้ว (โหมด: <b>SCAN_ONLY</b>)")
            return

        if cmd == "/mode":
            m = arg.lower()
            mapping = {"off": "OFF", "scan": "SCAN_ONLY", "scan_only": "SCAN_ONLY", "demo": "AUTO_DEMO", "auto_demo": "AUTO_DEMO"}
            if m not in mapping:
                await self._reply(chat_id, thread_id, "วิธีใช้: <code>/mode off</code> | <code>/mode scan</code> | <code>/mode demo</code>")
                return
            new_mode = mapping[m]
            self.runner.update_config(auto_mode=new_mode)
            await self._reply(chat_id, thread_id, f"⚙️ เปลี่ยนโหมดบอทเป็น <b>{new_mode}</b> เรียบร้อยแล้ว")
            return

        if cmd == "/ask":
            if not arg:
                await self._reply(chat_id, thread_id, "พิมพ์คำถามต่อท้าย เช่น <code>/ask สรุปสถานะระบบทั้งหมด</code>")
                return
            await self._cmd_ask(chat_id, thread_id, arg)
            return

        if cmd == "/coach":
            await self._cmd_coach(chat_id, thread_id)
            return

    async def _cmd_status(self, chat_id: int, thread_id: Optional[int]) -> None:
        st = self.runner.snapshot()
        cli = CTraderClient()
        pi_line = "Pi 4: ออนไลน์"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                ov = (await client.get(f"{CONTROL_CENTER_URL}/api/overview")).json()
                hw = ov.get("hardware") or {}
                temp = hw.get("cpu_temp_c") or "-"
                ram = hw.get("mem_percent") or "-"
                disk = hw.get("disk_percent") or "-"
                pi_line = f"Temp <code>{temp}°C</code> | RAM <code>{ram}%</code> | Disk <code>{disk}%</code>"
        except Exception:
            pass
        bal = f"${float(st['last_balance']):.2f}" if st.get("last_balance") is not None else "-"
        text = (
            f"🟢 <b>ORBITPI OPS • LIVE STATUS</b>\n"
            f"<i>Raspberry Pi 4B • Tailscale Mesh</i>\n\n"
            f"<blockquote><b>Hardware:</b> {pi_line}\n"
            f"<b>cTrader:</b> {cli.host_type.upper()} #{cli.account_id} • <b>{bal}</b>\n"
            f"<b>Bot Mode:</b> <code>{st['auto_mode']}</code> • <b>Market:</b> {html.escape(str(st.get('market_status', 'OPEN')))}\n"
            f"<b>Positions:</b> <code>{len(st.get('open_positions') or [])}</code> • <b>Error:</b> <code>{html.escape(str(st.get('last_error') or 'None'))}</code></blockquote>"
        )
        await self._reply(
            chat_id,
            thread_id,
            text,
            reply_markup={"inline_keyboard": [[{"text": "🖥️ เปิด Control Center ↗", "url": f"{CONTROL_CENTER_URL}/"}]]},
        )

    async def _cmd_ask(self, chat_id: int, thread_id: Optional[int], question: str) -> None:
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                r = await client.post(
                    f"{CONTROL_CENTER_URL}/api/chat",
                    json={"message": question},
                )
                data = r.json()
                reply = str(data.get("reply") or data)[:3500]
                await self._reply(chat_id, thread_id, f"🧠 <b>OrbitPi AI:</b>\n{html.escape(reply)}")
        except Exception as exc:
            await self._reply(chat_id, thread_id, f"❌ เรียก AI Multi-Agents ไม่สำเร็จ: {html.escape(str(exc))}")

    async def _cmd_coach(self, chat_id: int, thread_id: Optional[int]) -> None:
        await self._reply(chat_id, thread_id, "🎓 กำลังวิเคราะห์ข่าวทอง/น้ำมันและสถิติเทรดล่าสุดด้วย AI Coach...")
        st = self.runner.snapshot()
        sh = self.runner.shadow.get_stats(recent_limit=5)
        ah = st.get("adaptive_health") or {}
        sent = await self.runner.ai_coach.evaluate_news_sentiment(force=True)
        coach = await self.runner.ai_coach.generate_coach_review(sh, ah, st["auto_mode"])
        sent_dot = "🔴" if sent.get("risk_level") == "EXTREME" else ("🟡" if sent.get("risk_level") == "ELEVATED" else "🟢")
        text = (
            f"🎓 <b>ORBITPI AI TRADE COACH</b>\n"
            f"<i>Engine: {html.escape(str(coach.get('provider')))}</i>\n\n"
            f"<b>MARKET SENTIMENT</b>\n"
            f"<blockquote>{sent_dot} <b>{html.escape(str(sent.get('risk_level')))}</b> • Bias: <b>{html.escape(str(sent.get('bias')))}</b> • Block: <code>{'YES' if sent.get('block_new_entries') else 'NO'}</code>\n"
            f"{html.escape(str(sent.get('summary_th')))}</blockquote>\n\n"
            f"<b>WEEKLY CRITIQUE &amp; ACTION</b>\n"
            f"<blockquote>{html.escape(str(coach.get('review_th')))}</blockquote>"
        )
        await self._reply(
            chat_id,
            thread_id,
            text,
            reply_markup={"inline_keyboard": [[{"text": "📈 เปิดหน้า Gold Trading Bot ↗", "url": f"{CONTROL_CENTER_URL}/"}]]},
        )
