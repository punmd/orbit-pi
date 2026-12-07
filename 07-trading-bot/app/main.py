"""OrbitPi 24/7 Gold Trading Bot — FastAPI Webhook Receiver & Trade Journal."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.broker import execute_order
from app.ctrader_client import CTraderClient
from app.quant_strategy import Candle, evaluate_candles
from app.risk import RiskConfig, validate_signal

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

app = FastAPI(title="OrbitPi 24/7 Gold Trading Bot", version="1.0.0")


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


@app.on_event("startup")
def on_startup():
    init_db()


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
    return {"status": "ok", "mode": TRADING_MODE, "symbol": DEFAULT_SYMBOL}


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

    now_iso = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO trades (created_at, mode, symbol, action, lot, price, sl, tp, status, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso,
                TRADING_MODE,
                order_payload["symbol"],
                order_payload["action"],
                sig.lot,
                sig.price,
                sig.sl,
                sig.tp,
                exec_result["status"],
                sig.note,
            ),
        )
        trade_id = cur.lastrowid

    await send_alert(
        f"[OrbitPi GoldBot | {TRADING_MODE}] #{trade_id} {order_payload['action']} {order_payload['symbol']} "
        f"lot={sig.lot} @ {sig.price} (SL={sig.sl}, TP={sig.tp})"
    )
    return {"trade_id": trade_id, "execution": exec_result}
