"""Lightweight ARM64 Quant Strategy Engine — Port of v4.1 Sniper All-Weather Core.

Zero heavy dependencies (no pandas/numpy/lightgbm) so orbit-gold-bot stays < 60MB RAM on Pi 4.
Parameters matched to xauusd-quant-bot ($100 USD / 1:200 leverage):
- Dual EMA (20 / 50) + ADX (14) >= 22.5 + RSI (14) + ATR (14)
- Volatility Circuit Breaker (ATR > 1.85x 20-bar avg ATR)
- Session Filter (07:00 - 20:00 UTC = 14:00 - 03:00 BKK)
- Dynamic SL (1.4x ATR) / TP (2.8x ATR) + 1% Risk Position Sizer
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass
class Candle:
    ts: int  # unix seconds
    open: float
    high: float
    low: float
    close: float


@dataclass
class StrategyParams:
    ema_fast: int = 20
    ema_slow: int = 50
    rsi_period: int = 14
    atr_period: int = 14
    adx_period: int = 14
    adx_min: float = 22.5
    atr_sl_mult: float = 1.4
    atr_tp_mult: float = 2.8
    crisis_atr_mult: float = 1.85
    risk_percent: float = 1.0
    max_risk_per_trade_pct: float = 10.0
    session_start_utc: int = 7
    session_end_utc: int = 20
    session_filter: bool = True


def _ema_series(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _rsi_wilder(closes: List[float], period: int = 14) -> float:
    if len(closes) <= period:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _atr_adx(candles: List[Candle], period: int = 14) -> tuple[List[float], float, float, float]:
    """Compute ATR series, latest ADX, latest +DI, latest -DI."""
    if len(candles) < period * 2 + 2:
        return [], 0.0, 0.0, 0.0

    trs, plus_dms, minus_dms = [], [], []
    for i in range(1, len(candles)):
        h, l, pc = candles[i].high, candles[i].low, candles[i - 1].close
        ph, pl = candles[i - 1].high, candles[i - 1].low
        tr = max(h - l, abs(h - pc), abs(l - pc))
        up = h - ph
        down = pl - l
        trs.append(tr)
        plus_dms.append(up if (up > down and up > 0) else 0.0)
        minus_dms.append(down if (down > up and down > 0) else 0.0)

    atr = sum(trs[:period]) / period
    s_plus = sum(plus_dms[:period])
    s_minus = sum(minus_dms[:period])
    s_tr = sum(trs[:period])
    atr_series = [atr]
    dx_list: List[float] = []
    last_pdi = last_mdi = 0.0

    for i in range(period, len(trs)):
        atr = (atr * (period - 1) + trs[i]) / period
        atr_series.append(atr)
        s_tr = s_tr - (s_tr / period) + trs[i]
        s_plus = s_plus - (s_plus / period) + plus_dms[i]
        s_minus = s_minus - (s_minus / period) + minus_dms[i]
        if s_tr > 0:
            last_pdi = 100.0 * (s_plus / s_tr)
            last_mdi = 100.0 * (s_minus / s_tr)
            denom = last_pdi + last_mdi
            dx = 100.0 * abs(last_pdi - last_mdi) / denom if denom > 0 else 0.0
            dx_list.append(dx)

    if len(dx_list) < period:
        return atr_series, 0.0, last_pdi, last_mdi

    adx = sum(dx_list[:period]) / period
    for dx in dx_list[period:]:
        adx = (adx * (period - 1) + dx) / period
    return atr_series, adx, last_pdi, last_mdi


def calculate_lot_size(
    equity_usd: float,
    sl_distance_price: float,
    risk_percent: float = 1.0,
    max_lot: float = 0.10,
    max_risk_pct: float = 10.0,
    contract_size: float = 100.0,
) -> Optional[float]:
    """Dynamic lot sizer for XAUUSD (1.00 lot = 100 oz -> $1 move = $100, 0.01 lot = $1)."""
    if equity_usd <= 0 or sl_distance_price <= 0:
        return None
    risk_usd = equity_usd * (risk_percent / 100.0)
    loss_per_lot = sl_distance_price * contract_size
    min_lot_loss = loss_per_lot * 0.01
    if (min_lot_loss / equity_usd) * 100.0 > max_risk_pct:
        return None  # Skip trade: even 0.01 lot exceeds max_risk_pct safety cap
    raw_lot = risk_usd / loss_per_lot
    clamped = max(0.01, min(max_lot, round(raw_lot, 2)))
    return clamped


def evaluate_candles(
    candles: List[Candle],
    equity_usd: float = 100.0,
    max_lot: float = 0.10,
    params: Optional[StrategyParams] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Evaluate closed candles and return BUY / SELL / HOLD decision + indicators."""
    p = params or StrategyParams()
    if len(candles) < max(p.ema_slow, p.adx_period * 2) + 5:
        return {"signal": "HOLD", "reason": "Insufficient candle history"}

    dt = now_utc or datetime.now(timezone.utc)
    if p.session_filter and not (p.session_start_utc <= dt.hour < p.session_end_utc):
        return {
            "signal": "HOLD",
            "reason": f"Outside active session ({p.session_start_utc:02d}:00-{p.session_end_utc:02d}:00 UTC)",
        }

    closes = [c.close for c in candles]
    ema_fast = _ema_series(closes, p.ema_fast)[-1]
    ema_slow = _ema_series(closes, p.ema_slow)[-1]
    rsi = _rsi_wilder(closes, p.rsi_period)
    atr_series, adx, pdi, mdi = _atr_adx(candles, p.atr_period)
    atr = atr_series[-1] if atr_series else 0.0
    atr_ma = sum(atr_series[-20:]) / min(len(atr_series), 20) if atr_series else 0.0
    price = closes[-1]

    metrics = {
        "price": round(price, 2),
        "ema20": round(ema_fast, 2),
        "ema50": round(ema_slow, 2),
        "rsi": round(rsi, 2),
        "adx": round(adx, 2),
        "plus_di": round(pdi, 2),
        "minus_di": round(mdi, 2),
        "atr": round(atr, 2),
    }

    if atr <= 0:
        return {"signal": "HOLD", "reason": "ATR unavailable", "metrics": metrics}
    if atr_ma > 0 and atr > p.crisis_atr_mult * atr_ma:
        return {"signal": "HOLD", "reason": "Crisis Volatility Circuit Breaker triggered", "metrics": metrics}
    if adx < p.adx_min:
        return {"signal": "HOLD", "reason": f"ADX {adx:.1f} < {p.adx_min} (no strong trend)", "metrics": metrics}

    sl_dist = p.atr_sl_mult * atr
    tp_dist = p.atr_tp_mult * atr

    signal = "HOLD"
    reason = "No confluence"
    sl = tp = None

    if ema_fast > ema_slow and price > ema_fast and pdi > mdi and 45.0 <= rsi <= 70.0:
        signal = "BUY"
        sl = round(price - sl_dist, 2)
        tp = round(price + tp_dist, 2)
        reason = "Bullish Dual-EMA + ADX + +DI Confluence"
    elif ema_fast < ema_slow and price < ema_fast and mdi > pdi and 30.0 <= rsi <= 55.0:
        signal = "SELL"
        sl = round(price + sl_dist, 2)
        tp = round(price - tp_dist, 2)
        reason = "Bearish Dual-EMA + ADX + -DI Confluence"

    lot = None
    if signal in ("BUY", "SELL"):
        lot = calculate_lot_size(
            equity_usd=equity_usd,
            sl_distance_price=sl_dist,
            risk_percent=p.risk_percent,
            max_lot=max_lot,
            max_risk_pct=p.max_risk_per_trade_pct,
        )
        if lot is None:
            return {
                "signal": "HOLD",
                "reason": "Skipped: 0.01 lot SL risk exceeds max_risk_per_trade_pct safety cap",
                "metrics": metrics,
            }

    return {
        "signal": signal,
        "reason": reason,
        "price": round(price, 2),
        "sl": sl,
        "tp": tp,
        "lot": lot,
        "metrics": metrics,
    }
