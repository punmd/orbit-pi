"""OrbitPi 24/7 Gold & Oil Trading Bot — FastAPI Backend, cTrader Multi-Bot Runner & Trade Journal."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.ai_gatekeeper import ai_gatekeeper
from app.backtester import load_last_backtest_report, run_long_backtest
from app.bot_runner import MultiBotRunner
from app.broker import execute_order
from app.ctrader_client import CTraderClient
from app.quant_strategy import Candle, evaluate_candles
from app.risk import RiskConfig, validate_signal
from app.telegram_bot import TelegramCommandBot

TRADING_MODE = os.getenv("TRADING_MODE", "PAPER").upper()
DEFAULT_SYMBOL = os.getenv("SYMBOL", "XAUUSD")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "changeme")
BROKER_API_URL = os.getenv("BROKER_API_URL", "")
BROKER_API_KEY = os.getenv("BROKER_API_KEY", "")
ALERT_WEBHOOK_URL = os.getenv("ALERT_WEBHOOK_URL", "")
DB_PATH = Path(os.getenv("BOT_DB_PATH", "./data/trades.sqlite"))

RISK_CFG = RiskConfig(
    max_lot_size=float(os.getenv("MAX_LOT_SIZE", "0.10")),
    max_daily_trades=int(os.getenv("MAX_DAILY_TRADES", "10")),
    max_daily_loss_usd=float(os.getenv("MAX_DAILY_LOSS_USD", "100.0")),
)

app = FastAPI(title="OrbitPi 24/7 Gold & Oil Trading Bot", version="2.1.0")

FRAME_ANCESTORS_CSP = (
    "frame-ancestors 'self' http://100.114.148.34:8090 http://127.0.0.1:8090 "
    "http://localhost:8090 http://orbitpi:8090 https://*.ts.net"
)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Content-Security-Policy", FRAME_ANCESTORS_CSP)
    return resp


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                mode TEXT NOT NULL,
                symbol TEXT NOT NULL,
                action TEXT NOT NULL,
                lot REAL NOT NULL,
                price REAL NOT NULL,
                sl REAL,
                tp REAL,
                pnl_usd REAL DEFAULT 0.0,
                status TEXT NOT NULL,
                note TEXT
            )
            """
        )


def record_trade(item: Dict[str, Any]) -> int:
    now_iso = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO trades (created_at, mode, symbol, action, lot, price, sl, tp, status, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso,
                item.get("mode", TRADING_MODE),
                str(item.get("symbol", DEFAULT_SYMBOL)).upper(),
                str(item.get("action", "BUY")).upper(),
                float(item.get("lot", 0.01)),
                float(item.get("price", 0.0)),
                item.get("sl"),
                item.get("tp"),
                item.get("status", "FILLED"),
                item.get("note", ""),
            ),
        )
        return int(cur.lastrowid)


runner = MultiBotRunner(record_trade_cb=record_trade, db_path=DB_PATH)
tg_bot = TelegramCommandBot(runner=runner)


@app.on_event("startup")
def on_startup():
    init_db()
    runner.start()
    tg_bot.start()


class SignalPayload(BaseModel):
    secret: str
    symbol: str = DEFAULT_SYMBOL
    action: str  # BUY | SELL | CLOSE
    lot: float = Field(default=0.01, gt=0)
    price: float = Field(gt=0)
    sl: Optional[float] = None
    tp: Optional[float] = None
    note: str = ""


async def send_alert(message: str) -> None:
    if not ALERT_WEBHOOK_URL:
        return
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(ALERT_WEBHOOK_URL, json={"text": message})
    except Exception:
        pass


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok", "mode": TRADING_MODE, "symbol": DEFAULT_SYMBOL, "auto_mode": runner.state["auto_mode"]}


@app.get("/status")
def status():
    today = datetime.now().strftime("%Y-%m-%d")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(pnl_usd), 0) AS pnl FROM trades WHERE created_at LIKE ?",
            (f"{today}%",),
        ).fetchone()
    return {
        "mode": TRADING_MODE,
        "symbol": DEFAULT_SYMBOL,
        "today_trades": row["cnt"],
        "today_pnl_usd": round(row["pnl"], 2),
        "risk_limits": RISK_CFG.__dict__,
        "runner": runner.snapshot(),
        "shadow_stats": runner.shadow.get_stats(recent_limit=25),
        "ai_models": ai_gatekeeper.summary(),
        "backtest_report": load_last_backtest_report(),
    }


@app.get("/trades")
def list_trades(limit: int = 50):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


class PaperOrderIn(BaseModel):
    symbol: str = DEFAULT_SYMBOL
    action: str = "BUY"
    lot: float = Field(default=0.01, gt=0)
    price: float = Field(default=2650.0, gt=0)
    sl: Optional[float] = None
    tp: Optional[float] = None
    note: str = "Paper test from Dashboard"


@app.post("/api/paper-order")
async def create_paper_order(req: PaperOrderIn):
    if TRADING_MODE != "PAPER":
        raise HTTPException(status_code=403, detail="Dashboard test orders are allowed only in PAPER mode")
    sig = SignalPayload(
        secret=WEBHOOK_SECRET,
        symbol=req.symbol,
        action=req.action,
        lot=req.lot,
        price=req.price,
        sl=req.sl,
        tp=req.tp,
        note=req.note,
    )
    return await receive_signal(sig)


class CTraderTokenIn(BaseModel):
    access_token: str = Field(min_length=8)
    refresh_token: str = ""


@app.get("/api/ctrader/status")
def ctrader_status():
    return CTraderClient().status_summary()


@app.post("/api/ctrader/token")
async def save_ctrader_token(req: CTraderTokenIn):
    cli = CTraderClient()
    cli.save_tokens(req.access_token, req.refresh_token)
    conn = await cli.test_connection()
    return {"saved": True, "connection": conn, "status": cli.status_summary()}


@app.get("/api/ctrader/test")
async def test_ctrader_connection():
    return await CTraderClient().test_connection()


@app.get("/api/ctrader/positions")
async def ctrader_positions():
    return await CTraderClient().get_open_positions()


class CTraderDemoOrderIn(BaseModel):
    symbol: str = "XAUUSD"
    side: str = "BUY"
    lot: float = Field(default=0.01, gt=0, le=0.10)
    sl_distance: Optional[float] = None
    tp_distance: Optional[float] = None
    label: str = "manual_demo"


@app.post("/api/ctrader/demo-order")
async def ctrader_demo_order(req: CTraderDemoOrderIn):
    cli = CTraderClient()
    if cli.host_type != "demo":
        raise HTTPException(status_code=403, detail="Manual test orders are restricted to DEMO accounts")
    res = await cli.place_market_order(
        symbol=req.symbol,
        side=req.side,
        lot=req.lot,
        sl_distance=req.sl_distance,
        tp_distance=req.tp_distance,
        label=req.label,
        comment="OrbitPi Demo Test",
    )
    if res.get("ok"):
        record_trade({
            "mode": "CTRADER_DEMO",
            "symbol": req.symbol,
            "action": req.side,
            "lot": res["lot"],
            "price": 0.0,
            "sl": None,
            "tp": None,
            "status": "FILLED_CTRADER_DEMO",
            "note": f"Manual cTrader Demo order ({req.label})",
        })
    return res


@app.post("/api/ctrader/close/{position_id}")
async def ctrader_close_position(position_id: int, volume: int = 100):
    cli = CTraderClient()
    return await cli.close_position(position_id, volume)


class BotConfigIn(BaseModel):
    auto_mode: Optional[str] = None
    enabled_bots: Optional[Dict[str, bool]] = None


@app.get("/api/bots/state")
def get_bots_state():
    return runner.snapshot()


@app.post("/api/bots/config")
def set_bots_config(req: BotConfigIn):
    return runner.update_config(auto_mode=req.auto_mode, enabled_bots=req.enabled_bots)


@app.post("/api/bots/scan")
async def scan_bots_now(execute: bool = False):
    return await runner.run_scan_once(execute=execute)


@app.get("/api/shadow/stats")
def get_shadow_stats(limit: int = 25):
    return runner.shadow.get_stats(recent_limit=limit)


@app.post("/api/telegram/summary")
async def push_telegram_summary():
    return await runner.send_telegram_summary()


@app.get("/api/backtest/report")
def get_backtest_report():
    rep = load_last_backtest_report()
    return rep or {"status": "empty"}


@app.post("/api/backtest/run")
async def trigger_backtest(days_m15: int = 120, days_m5: int = 45):
    return await run_long_backtest(days_m15=days_m15, days_m5=days_m5)


@app.post("/api/strategy/selftest")
def strategy_selftest():
    """Verify v4.1 Sniper All-Weather quant engine math on a synthetic bullish trend."""
    candles = []
    price = 2600.0
    for i in range(80):
        o = price
        c = price + (0.9 if i % 4 != 0 else -0.25)
        h = max(o, c) + 0.6
        l = min(o, c) - 0.5
        candles.append(Candle(ts=1700000000 + i * 900, open=o, high=h, low=l, close=c))
        price = c
    from datetime import timezone
    test_time = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    return evaluate_candles(candles, equity_usd=100.0, max_lot=RISK_CFG.max_lot_size, now_utc=test_time)


@app.post("/webhook/signal")
async def receive_signal(sig: SignalPayload):
    if sig.secret != WEBHOOK_SECRET:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")

    today = datetime.now().strftime("%Y-%m-%d")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(pnl_usd), 0) AS pnl FROM trades WHERE created_at LIKE ?",
            (f"{today}%",),
        ).fetchone()

    err = validate_signal(
        action=sig.action,
        lot=sig.lot,
        price=sig.price,
        sl=sig.sl,
        tp=sig.tp,
        today_trades=row["cnt"],
        today_pnl=row["pnl"],
        cfg=RISK_CFG,
    )
    if err:
        raise HTTPException(status_code=422, detail=f"Risk guard rejected signal: {err}")

    order_payload = {
        "symbol": sig.symbol.upper(),
        "action": sig.action.upper(),
        "lot": sig.lot,
        "price": sig.price,
        "sl": sig.sl,
        "tp": sig.tp,
    }
    exec_result = await execute_order(TRADING_MODE, BROKER_API_URL, BROKER_API_KEY, order_payload)
    trade_id = record_trade({
        "mode": TRADING_MODE,
        "symbol": order_payload["symbol"],
        "action": order_payload["action"],
        "lot": sig.lot,
        "price": sig.price,
        "sl": sig.sl,
        "tp": sig.tp,
        "status": exec_result["status"],
        "note": sig.note,
    })

    await send_alert(
        f"[OrbitPi GoldBot | {TRADING_MODE}] #{trade_id} {order_payload['action']} {order_payload['symbol']} "
        f"lot={sig.lot} @ {sig.price} (SL={sig.sl}, TP={sig.tp})"
    )
    return {"trade_id": trade_id, "execution": exec_result}


@app.get("/api/ai/sentiment")
async def api_ai_sentiment(force: bool = False):
    sent = await runner.ai_coach.evaluate_news_sentiment(force=force)
    return {"sentiment": sent, "circuit": runner.ai_coach.circuit_status()}


@app.get("/api/ai/coach")
async def api_ai_coach():
    st = runner.snapshot()
    sh = runner.shadow.get_stats(recent_limit=5)
    ah = st.get("adaptive_health") or {}
    coach = await runner.ai_coach.generate_coach_review(sh, ah, st["auto_mode"])
    return {"coach": coach, "circuit": runner.ai_coach.circuit_status()}


_REPLAY_CACHE: Dict[str, Any] = {}


@app.get("/api/chart/replay")
async def api_chart_replay(symbol: str = "XAUUSD", tf: str = "M5", limit: int = 260):
    """Return real cTrader candlesticks + MT5-style entry/exit markers & SL/TP lines from trades.sqlite."""
    import bisect
    import sqlite3
    import time as _time
    from datetime import datetime as _dt, timezone as _tz

    sym = "USOIL" if symbol.upper() in ("USOIL", "XTIUSD") else "XAUUSD"
    allowed_tfs = ("M1", "M2", "M3", "M4", "M5", "M10", "M15", "M30", "H1", "H4", "H12", "D1", "W1", "MN1", "Y1")
    tf_u = tf.upper() if tf.upper() in allowed_tfs else "M5"
    lim = max(80, min(int(limit), 400))
    ckey = f"{sym}:{tf_u}:{lim}"
    now_t = _time.time()
    cached = _REPLAY_CACHE.get(ckey)
    if cached and (now_t - cached["ts"]) < 10.0:
        return cached["data"]

    cli = CTraderClient()
    fetch_tf = "MN1" if tf_u == "Y1" else tf_u
    fetch_lim = 120 if tf_u in ("MN1", "Y1") else lim
    res = await cli.fetch_candles_multi(sym, {fetch_tf: fetch_lim})
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error", "cTrader fetch failed"), "candles": [], "markers": [], "trades": []}

    raw_bars = res.get("candles", {}).get(fetch_tf, [])
    seen_ts = set()
    candles = []
    if tf_u == "Y1":
        by_year: Dict[int, Dict[str, Any]] = {}
        for b in sorted(raw_bars, key=lambda x: int(x["ts"])):
            t_sec = int(b["ts"])
            yr = _dt.fromtimestamp(t_sec, tz=_tz.utc).year
            o, h, l, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
            if yr not in by_year:
                by_year[yr] = {"time": int(_dt(yr, 1, 1, tzinfo=_tz.utc).timestamp()), "open": o, "high": h, "low": l, "close": c}
            else:
                by_year[yr]["high"] = max(by_year[yr]["high"], h)
                by_year[yr]["low"] = min(by_year[yr]["low"], l)
                by_year[yr]["close"] = c
        candles = [by_year[y] for y in sorted(by_year.keys())]
    else:
        for b in sorted(raw_bars, key=lambda x: int(x["ts"])):
            t_sec = int(b["ts"])
            if t_sec in seen_ts:
                continue
            seen_ts.add(t_sec)
            candles.append({
                "time": t_sec,
                "open": float(b["open"]),
                "high": float(b["high"]),
                "low": float(b["low"]),
                "close": float(b["close"]),
            })

    bar_times = [c["time"] for c in candles]
    min_t = bar_times[0] if bar_times else 0
    max_t = bar_times[-1] if bar_times else 0

    def _snap_time(ts_val: int) -> Optional[int]:
        if not bar_times or ts_val < min_t - 3600 or ts_val > max_t + 3600:
            return None
        idx = bisect.bisect_left(bar_times, ts_val)
        if idx <= 0:
            return bar_times[0]
        if idx >= len(bar_times):
            return bar_times[-1]
        return bar_times[idx] if (bar_times[idx] - ts_val) < (ts_val - bar_times[idx - 1]) else bar_times[idx - 1]

    markers = []
    trades_out = []
    active_lines = None

    if DB_PATH.is_file() and bar_times:
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT id, created_ts, bot, symbol, tf, side, entry_price, sl, tp, decision, status, exit_price, pnl_r, resolved_at
                FROM shadow_trades
                WHERE symbol = ? AND decision IN ('SCAN_ONLY', 'PASSED', 'EXECUTED')
                ORDER BY created_ts DESC
                LIMIT 40
                """,
                (sym,),
            ).fetchall()

        for row in reversed(rows):
            d = dict(row)
            t_in = _snap_time(int(d["created_ts"]))
            if t_in is not None:
                is_buy = str(d["side"]).upper() == "BUY"
                bot_short = str(d["bot"]).replace("xau_", "").replace("_ft", "").upper()
                markers.append({
                    "time": t_in,
                    "position": "belowBar" if is_buy else "aboveBar",
                    "color": "#22C55E" if is_buy else "#EF4444",
                    "shape": "arrowUp" if is_buy else "arrowDown",
                    "text": f"{'BUY' if is_buy else 'SELL'} {bot_short}",
                })
                trades_out.append(d)

                if d.get("status") != "OPEN" and d.get("resolved_at"):
                    try:
                        r_dt = _dt.fromisoformat(str(d["resolved_at"]).replace("Z", "+00:00"))
                        if r_dt.tzinfo is None:
                            r_dt = r_dt.replace(tzinfo=_tz.utc)
                        t_out = _snap_time(int(r_dt.timestamp()))
                        if t_out is not None:
                            pr = float(d.get("pnl_r") or 0.0)
                            markers.append({
                                "time": t_out,
                                "position": "aboveBar" if is_buy else "belowBar",
                                "color": "#10B981" if pr >= 0 else "#F97316",
                                "shape": "circle",
                                "text": f"{'✓' if pr >= 0 else '✕'} {pr:+.1f}R",
                            })
                    except Exception:
                        pass

        # Show MT5 Entry/SL/TP horizontal lines ONLY when a trade is actively OPEN (like real MT5)
        open_tr = [t for t in trades_out if t.get("status") == "OPEN"]
        pick = open_tr[-1] if open_tr else None
        if pick:
            active_lines = {
                "id": pick["id"],
                "bot": pick["bot"],
                "side": pick["side"],
                "status": pick["status"],
                "entry": float(pick["entry_price"]),
                "sl": float(pick["sl"]),
                "tp": float(pick["tp"]),
                "pnl_r": float(pick.get("pnl_r") or 0.0),
            }

    # Compute EMA 20 / EMA 50 & Causal Swing Support/Resistance for TradingView-style overlays
    def _ema_pts(bars_in: list, period: int) -> list:
        if len(bars_in) < period:
            return []
        k = 2.0 / (period + 1)
        val = sum(b["close"] for b in bars_in[:period]) / period
        pts = [{"time": bars_in[period - 1]["time"], "value": round(val, 2)}]
        for b in bars_in[period:]:
            val = b["close"] * k + val * (1.0 - k)
            pts.append({"time": b["time"], "value": round(val, 2)})
        return pts

    ema20_pts = _ema_pts(candles, 20)
    ema50_pts = _ema_pts(candles, 50)

    sr_levels = {"resistance": None, "support": None}
    if len(candles) >= 20:
        last_close = candles[-1]["close"]
        piv_hi, piv_lo = [], []
        for idx in range(3, len(candles) - 3):
            h = candles[idx]["high"]
            l = candles[idx]["low"]
            if all(h >= candles[j]["high"] for j in range(idx - 3, idx + 4)):
                piv_hi.append(h)
            if all(l <= candles[j]["low"] for j in range(idx - 3, idx + 4)):
                piv_lo.append(l)
        above = [p for p in piv_hi if p > last_close]
        below = [p for p in piv_lo if p < last_close]
        if above:
            sr_levels["resistance"] = round(min(above), 2)
        if below:
            sr_levels["support"] = round(max(below), 2)

    markers.sort(key=lambda m: m["time"])
    payload = {
        "ok": True,
        "symbol": sym,
        "tf": tf_u,
        "candles": candles,
        "ema20": ema20_pts,
        "ema50": ema50_pts,
        "sr_levels": sr_levels,
        "markers": markers,
        "trades_plotted": len(trades_out),
        "active_lines": active_lines,
    }
    _REPLAY_CACHE[ckey] = {"ts": now_t, "data": payload}
    return payload
