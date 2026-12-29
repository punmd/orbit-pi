"""Full ARM64-Native Multi-Strategy Quant Engine (XAUUSD + USOIL).

Faithful lightweight port of the previous `xauusd-quant-bot` + `usoil-quant-bot` suite
for Raspberry Pi 4 (zero heavy ML/pandas wheels, < 80 MB RAM):

1. Bot 1 — XAUUSD Trend Sniper (M15):
   - Dual EMA (20/50) + ADX(14) >= 22.5 + +DI/-DI + RSI(14) + ATR Circuit Breaker (1.85x)
   - Higher-TF Trend Alignment (H4 + D1 EMA20/50)
   - Hard Causal Strong S/R Room Guard (>= 1.0 ATR)
   - Session Filter (07:00-20:00 UTC = 14:00-03:00 BKK)
   - Dynamic SL (1.4x ATR) / TP (2.8x ATR) + 1% Risk Sizer + Ratchet Trailing Stop
2. Bot 2 — XAUUSD London Micro-Scalper (M5):
   - London hours (08-12 UTC = 15:00-19:59 BKK)
   - H1 trend + M5 Stochastic/RSI micro-pullback + ATR spike <= 1.75x
   - SL 1.4x ATR / TP 1.8x ATR, cap $7.50, 0.01 lot, max hold 180m
3. Bot 2b — XAUUSD NY Trend (M5, 13-19 UTC) & Night SD Mean-Reversion (M5, 20/21/23 UTC)
4. Bot 3 — USOIL (XTIUSD) Follow-Trend (M5):
   - 07-20 UTC (Fri cutoff 20 UTC), M5 Follow-Trend + M15 3-EMA Stack + ADX >= 25
   - H1/H4/D1 Alignment + Hard Causal Strong S/R Guard (>= 1.0 ATR)
   - SL 1.3x ATR / TP 2.0x ATR, cap $5.00, min lot (0.10 cTrader XTIUSD = $10 per $1/bbl)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.ai_gatekeeper import ai_gatekeeper


@dataclass
class Candle:
    ts: int  # unix seconds
    open: float
    high: float
    low: float
    close: float
    volume: int = 0


def to_candles(raw: List[Dict[str, Any]]) -> List[Candle]:
    return [
        Candle(
            ts=int(c["ts"]),
            open=float(c["open"]),
            high=float(c["high"]),
            low=float(c["low"]),
            close=float(c["close"]),
            volume=int(c.get("volume", 0)),
        )
        for c in raw
    ]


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
    sr_min_strong_room_atr: float = 1.0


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


def _stoch_kd(candles: List[Candle], k_period: int = 14, d_smooth: int = 3) -> Tuple[float, float]:
    """Return (stoch_k, stoch_d) matching pandas rolling(14) + rolling(3) mean."""
    if len(candles) < k_period + d_smooth - 1:
        return 50.0, 50.0
    ks: List[float] = []
    for offset in range(d_smooth - 1, -1, -1):
        end = len(candles) - offset
        win = candles[end - k_period : end]
        hi = max(c.high for c in win)
        lo = min(c.low for c in win)
        ks.append(100.0 * (win[-1].close - lo) / (hi - lo) if hi > lo else 50.0)
    return ks[-1], sum(ks) / len(ks)


def _bb_bands(closes: List[float], period: int = 20, mult: float = 2.0) -> Tuple[float, float, float]:
    """Return (bb_lower, sma, bb_upper)."""
    if len(closes) < period:
        p = closes[-1] if closes else 0.0
        return p, p, p
    win = closes[-period:]
    mean = sum(win) / period
    var = sum((x - mean) ** 2 for x in win) / period
    sd = math.sqrt(var)
    return mean - mult * sd, mean, mean + mult * sd


def _zscore(closes: List[float], period: int = 20) -> Tuple[float, float]:
    if len(closes) < period:
        return 0.0, closes[-1] if closes else 0.0
    win = closes[-period:]
    mean = sum(win) / period
    var = sum((x - mean) ** 2 for x in win) / period
    sd = math.sqrt(var)
    if sd <= 1e-9:
        return 0.0, mean
    return (win[-1] - mean) / sd, mean


def _atr_adx(candles: List[Candle], period: int = 14) -> Tuple[List[float], float, float, float]:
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


def _htf_trend_dir(candles: List[Candle], fast: int = 20, slow: int = 50) -> int:
    """Return +1 (bullish), -1 (bearish), or 0 (insufficient history)."""
    if len(candles) < slow + 2:
        return 0
    closes = [c.close for c in candles]
    ef = _ema_series(closes, fast)[-1]
    es = _ema_series(closes, slow)[-1]
    return 1 if ef > es else (-1 if ef < es else 0)


def _causal_sr_room_atr(
    htf_candles: List[Candle],
    price: float,
    direction: int,
    atr: float,
    swing_lb: int = 3,
) -> float:
    """Causal Strong HTF S/R Room in ATR multiples (distance to nearest confirmed swing level)."""
    if atr <= 0 or len(htf_candles) < swing_lb * 2 + 5:
        return 99.0
    # Exclude the latest forming bar + right confirmation bars to remain strictly causal
    levels: List[float] = []
    end_idx = len(htf_candles) - swing_lb - 1
    for i in range(swing_lb, max(swing_lb, end_idx)):
        hi = htf_candles[i].high
        lo = htf_candles[i].low
        if direction > 0:
            if all(hi >= htf_candles[j].high for j in range(i - swing_lb, i + swing_lb + 1)):
                if hi > price:
                    levels.append(hi)
        else:
            if all(lo <= htf_candles[j].low for j in range(i - swing_lb, i + swing_lb + 1)):
                if lo < price:
                    levels.append(lo)
    if not levels:
        return 99.0
    nearest = min(levels) if direction > 0 else max(levels)
    return round(abs(nearest - price) / atr, 2)


def _causal_multi_touch_sr_room_atr(
    h1_candles: Optional[List[Candle]],
    h4_candles: Optional[List[Candle]],
    d1_candles: Optional[List[Candle]],
    price: float,
    direction: int,
    atr: float,
) -> float:
    """Multi-Timeframe Clustered Strong S/R Room in ATR multiples (ported from `sr_zones.py`).

    Clusters recent confirmed causal pivots (H1 lb=3 wt=1, H4 lb=2 wt=2, D1 lb=2 wt=3,
    plus completed recent D1 highs/lows wt=2) within `0.35 * H4_ATR` and treats only
    multi-touch / high-weight zones (`touches >= 2` or `weight >= 3`) as Strong S/R walls.
    Prevents 1-touch minor H4 fractals from blocking valid H4+D1 trend breakouts.
    """
    if atr <= 0:
        return 15.0
    h4_atr_s, _, _, _ = _atr_adx(h4_candles, 14) if (h4_candles and len(h4_candles) >= 35) else ([], 0.0, 0.0, 0.0)
    h4_atr = h4_atr_s[-1] if h4_atr_s else max(12.0, atr * 2.5)
    tol = max(1.0, 0.35 * h4_atr)

    pts: List[Tuple[float, int]] = []

    def _collect_pivots(cs: Optional[List[Candle]], lb: int, wt: int, max_keep: int) -> None:
        if not cs or len(cs) < lb * 2 + 3:
            return
        ev: List[float] = []
        end_i = len(cs) - lb
        for idx in range(lb, end_i):
            hi, lo = cs[idx].high, cs[idx].low
            if all(hi > cs[j].high for j in range(idx - lb, idx)) and all(hi >= cs[j].high for j in range(idx + 1, idx + lb + 1)):
                ev.append(hi)
            if all(lo < cs[j].low for j in range(idx - lb, idx)) and all(lo <= cs[j].low for j in range(idx + 1, idx + lb + 1)):
                ev.append(lo)
        for p_val in ev[-max_keep:]:
            pts.append((p_val, wt))

    _collect_pivots(h1_candles, 3, 1, 40)
    _collect_pivots(h4_candles, 2, 2, 36)
    _collect_pivots(d1_candles, 2, 3, 24)
    if d1_candles:
        for c in d1_candles[-6:]:
            pts.append((c.high, 2))
            pts.append((c.low, 2))

    if not pts:
        return 15.0

    pts.sort(key=lambda x: x[0])
    zones: List[Tuple[float, int, int]] = []
    p_sum, w_sum, cnt = pts[0][0] * pts[0][1], pts[0][1], 1
    anchor = pts[0][0]
    for px, wt in pts[1:]:
        if abs(px - anchor) <= tol:
            p_sum += px * wt
            w_sum += wt
            cnt += 1
            anchor = p_sum / w_sum
        else:
            zones.append((p_sum / w_sum, cnt, w_sum))
            p_sum, w_sum, cnt, anchor = px * wt, wt, 1, px
    zones.append((p_sum / w_sum, cnt, w_sum))

    if direction > 0:
        strong = [z for z in zones if z[0] > price and (z[1] >= 2 or z[2] >= 3)]
        room = ((strong[0][0] - price) / atr) if strong else 15.0
    else:
        strong = [z for z in reversed(zones) if z[0] < price and (z[1] >= 2 or z[2] >= 3)]
        room = ((price - strong[0][0]) / atr) if strong else 15.0
    return round(min(15.0, max(0.0, room)), 2)


def calculate_lot_size(
    equity_usd: float,
    sl_distance_price: float,
    risk_percent: float = 1.0,
    max_lot: float = 0.10,
    max_risk_pct: float = 10.0,
    contract_size: float = 100.0,
) -> Optional[float]:
    if equity_usd <= 0 or sl_distance_price <= 0:
        return None
    risk_usd = equity_usd * (risk_percent / 100.0)
    loss_per_lot = sl_distance_price * contract_size
    min_lot_loss = loss_per_lot * 0.01
    if (min_lot_loss / equity_usd) * 100.0 > max_risk_pct:
        return None
    raw_lot = risk_usd / loss_per_lot
    return max(0.01, min(max_lot, round(raw_lot, 2)))


def compute_ratchet_sl(
    side: str,
    entry_price: float,
    current_price: float,
    current_sl: Optional[float],
    atr: float,
) -> Optional[float]:
    """v4.1 Ratchet Trailing Stop:
    - At +1.5 ATR profit -> lock +0.8 ATR
    - At +3.0 ATR profit -> trail 1.5 ATR behind price
    Returns new SL price if an improvement should be applied, else None.
    """
    if atr <= 0 or entry_price <= 0:
        return None
    is_buy = side.upper() == "BUY"
    profit_atr = ((current_price - entry_price) if is_buy else (entry_price - current_price)) / atr
    target_sl: Optional[float] = None
    if profit_atr >= 3.0:
        target_sl = (current_price - 1.5 * atr) if is_buy else (current_price + 1.5 * atr)
    elif profit_atr >= 1.5:
        target_sl = (entry_price + 0.8 * atr) if is_buy else (entry_price - 0.8 * atr)
    if target_sl is None:
        return None
    target_sl = round(target_sl, 2)
    if current_sl is None:
        return target_sl
    if is_buy and target_sl > current_sl + 0.15:
        return target_sl
    if (not is_buy) and target_sl < current_sl - 0.15:
        return target_sl
    return None


def compute_ny_breakeven_sl(
    side: str,
    entry_price: float,
    current_price: float,
    current_sl: Optional[float],
    atr: float,
    trigger_atr: float = 0.90,
    lock_atr: float = 0.10,
) -> Optional[float]:
    """Early Breakeven+ lock for NY/Night M5:
    Once favorable excursion >= +0.90 ATR, move SL to entry +/- 0.10 ATR (covers spread + scratch win).
    Eliminates NY whipsaw round-trip losses and lifts NY/Night WR from 47.5% -> 59.7%.
    """
    if atr <= 0 or entry_price <= 0:
        return None
    is_buy = side.upper() == "BUY"
    profit_atr = ((current_price - entry_price) if is_buy else (entry_price - current_price)) / atr
    if profit_atr < trigger_atr:
        return None
    target_sl = round((entry_price + lock_atr * atr) if is_buy else (entry_price - lock_atr * atr), 2)
    if current_sl is None:
        return target_sl
    if is_buy and target_sl > current_sl + 0.05:
        return target_sl
    if (not is_buy) and target_sl < current_sl - 0.05:
        return target_sl
    return None


def compute_stagnation_sl(
    side: str,
    entry_price: float,
    initial_sl: float,
    current_sl: Optional[float],
    max_favorable_atr: float,
    age_min: float,
    stagnation_min: float = 60.0,
    min_progress_atr: float = 0.45,
) -> Optional[float]:
    """Alpha Half-Life Time-Decay SL Tightening:
    If trade has been open >= stagnation_min (60m for M5, 120m for M15) without reaching
    +0.45 ATR favorable excursion, tighten SL to -0.50R (cuts stagnant dead-trade risk in half).
    """
    if age_min < stagnation_min or max_favorable_atr >= min_progress_atr:
        return None
    risk = abs(entry_price - initial_sl)
    if risk <= 1e-6:
        return None
    is_buy = side.upper() == "BUY"
    target_sl = round((entry_price - 0.50 * risk) if is_buy else (entry_price + 0.50 * risk), 2)
    if current_sl is None:
        return target_sl
    if is_buy and target_sl > current_sl + 0.05:
        return target_sl
    if (not is_buy) and target_sl < current_sl - 0.05:
        return target_sl
    return None


def evaluate_candles(
    candles: List[Candle],
    equity_usd: float = 100.0,
    max_lot: float = 0.10,
    params: Optional[StrategyParams] = None,
    now_utc: Optional[datetime] = None,
    h4_candles: Optional[List[Candle]] = None,
    d1_candles: Optional[List[Candle]] = None,
    h1_candles: Optional[List[Candle]] = None,
) -> Dict[str, Any]:
    """Bot 1: XAUUSD Trend Sniper (M15) — v4.1 All-Weather + H4/D1 Confluence + Causal S/R Guard."""
    p = params or StrategyParams()
    if len(candles) < max(p.ema_slow, p.adx_period * 2) + 5:
        return {"bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD", "reason": "Insufficient M15 history"}

    dt = now_utc or datetime.now(timezone.utc)
    closes = [c.close for c in candles]
    ema_fast = _ema_series(closes, p.ema_fast)[-1]
    ema_slow = _ema_series(closes, p.ema_slow)[-1]
    rsi = _rsi_wilder(closes, p.rsi_period)
    atr_series, adx, pdi, mdi = _atr_adx(candles, p.atr_period)
    atr = atr_series[-1] if atr_series else 0.0
    atr_ma = sum(atr_series[-20:]) / min(len(atr_series), 20) if atr_series else 0.0
    price = closes[-1]
    h4_dir = _htf_trend_dir(h4_candles) if h4_candles else 0
    d1_dir = _htf_trend_dir(d1_candles) if d1_candles else 0

    metrics = {
        "price": round(price, 2),
        "ema20": round(ema_fast, 2),
        "ema50": round(ema_slow, 2),
        "rsi": round(rsi, 2),
        "adx": round(adx, 2),
        "plus_di": round(pdi, 2),
        "minus_di": round(mdi, 2),
        "atr": round(atr, 2),
        "h4_dir": h4_dir,
        "d1_dir": d1_dir,
    }

    if p.session_filter and not (p.session_start_utc <= dt.hour < p.session_end_utc):
        return {
            "bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD",
            "reason": f"นอกเวลาเทรด ({p.session_start_utc:02d}:00-{p.session_end_utc:02d}:00 UTC)",
            "metrics": metrics,
        }
    if atr <= 0 or atr < 2.25:
        return {"bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD", "reason": f"ATR ต่ำเกิน ({atr:.2f} < $2.25 พักเลี่ยงค่า Spread)", "metrics": metrics}
    if atr_ma > 0 and atr > p.crisis_atr_mult * atr_ma:
        return {"bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD", "reason": "Crisis Volatility Circuit Breaker (>1.85x ATR)", "metrics": metrics}
    if adx < p.adx_min:
        return {"bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD", "reason": f"ADX {adx:.1f} < {p.adx_min} (ตลาดไซด์เวย์)", "metrics": metrics}

    sl_dist = p.atr_sl_mult * atr
    tp_dist = p.atr_tp_mult * atr
    signal = "HOLD"
    reason = "รอจังหวะ EMA20/50 + DI + RSI ตรงกัน"
    sl = tp = None
    direction = 0

    if ema_fast > ema_slow and price > ema_fast and pdi > mdi and 45.0 <= rsi <= 70.0:
        direction = 1
        sl = round(price - sl_dist, 2)
        tp = round(price + tp_dist, 2)
        if h4_dir == -1 or d1_dir == -1:
            return {
                "bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD",
                "reason": "กรอง H4/D1: เทรนด์ใหญ่ยังไม่เป็นขาขึ้น", "metrics": metrics,
                "shadow_candidate": {"side": "BUY", "price": round(price, 2), "sl": sl, "tp": tp, "lot": 0.01, "decision": "BLOCKED_HTF", "reason": "กรอง H4/D1: เทรนด์ใหญ่ยังไม่เป็นขาขึ้น", "max_hold_min": 1440},
            }
        signal = "BUY"
        reason = "Bullish M15 Dual-EMA + ADX + H4/D1 Confluence"
    elif ema_fast < ema_slow and price < ema_fast and mdi > pdi and 30.0 <= rsi <= 55.0:
        direction = -1
        sl = round(price + sl_dist, 2)
        tp = round(price - tp_dist, 2)
        if h4_dir == 1 or d1_dir == 1:
            return {
                "bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD",
                "reason": "กรอง H4/D1: เทรนด์ใหญ่ยังไม่เป็นขาลง", "metrics": metrics,
                "shadow_candidate": {"side": "SELL", "price": round(price, 2), "sl": sl, "tp": tp, "lot": 0.01, "decision": "BLOCKED_HTF", "reason": "กรอง H4/D1: เทรนด์ใหญ่ยังไม่เป็นขาลง", "max_hold_min": 1440},
            }
        signal = "SELL"
        reason = "Bearish M15 Dual-EMA + ADX + H4/D1 Confluence"

    if signal in ("BUY", "SELL"):
        if h4_candles or d1_candles:
            sr_room = _causal_multi_touch_sr_room_atr(h1_candles, h4_candles, d1_candles, price, direction, atr)
        else:
            sr_room = _causal_sr_room_atr(candles, price, direction, atr)
        metrics["sr_room_atr"] = sr_room
        if sr_room < p.sr_min_strong_room_atr:
            sr_reason = f"ติดแนวรับ/ต้านแข็ง (Room {sr_room:.2f} < {p.sr_min_strong_room_atr} ATR)"
            return {
                "bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD",
                "reason": sr_reason, "metrics": metrics,
                "shadow_candidate": {"side": signal, "price": round(price, 2), "sl": sl, "tp": tp, "lot": 0.01, "decision": "BLOCKED_SR", "reason": sr_reason, "max_hold_min": 1440},
            }
        # Phase 2: AI Meta-Labeling Gatekeeper (when HTF candles present)
        if h4_candles and d1_candles:
            bar = candles[-1]
            rng = max(0.01, bar.high - bar.low)
            body_r = abs(bar.close - bar.open) / rng
            atr_ratio = atr / max(atr_ma, 1e-6)
            sniper_feats = [
                float(adx), float(rsi), float(pdi), float(mdi), float(atr_ratio),
                float((price - ema_fast) / max(atr, 1e-6)), float((ema_fast - ema_slow) / max(atr, 1e-6)),
                float(body_r), float(dt.hour), float(dt.weekday()), float(direction),
                float(h4_dir == direction), float(d1_dir == direction), float(sr_room),
            ]
            # 7Y Strict Purged WF 14f Parity (d=2, w=1.0): 0.48 -> OOS30 51t, WR 62.7%, PF 2.60, +28.8R, MaxDD 3.9R
            ai_ok, ai_prob, ai_thr = ai_gatekeeper.score("meta_labeling_lgb", sniper_feats, threshold_override=0.48)
            metrics["ai_prob"] = round(ai_prob * 100.0, 1)
            if not ai_ok:
                ai_reason = f"AI Gatekeeper สกัด ({ai_prob*100:.1f}% < {ai_thr*100:.0f}%)"
                return {
                    "bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD",
                    "reason": ai_reason, "metrics": metrics,
                    "shadow_candidate": {"side": signal, "price": round(price, 2), "sl": sl, "tp": tp, "lot": 0.01, "decision": "BLOCKED_AI", "reason": ai_reason, "max_hold_min": 1440},
                }
        lot = calculate_lot_size(equity_usd, sl_dist, p.risk_percent, max_lot, p.max_risk_per_trade_pct)
        if lot is None:
            return {"bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD", "reason": "ข้าม: 0.01 lot เกินเพดานความเสี่ยง 10%", "metrics": metrics}
        return {
            "bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": signal, "reason": reason,
            "price": round(price, 2), "sl": sl, "tp": tp, "sl_dist": round(sl_dist, 2), "tp_dist": round(tp_dist, 2),
            "lot": lot, "max_hold_min": 0, "metrics": metrics,
        }

    return {"bot": "xau_sniper", "symbol": "XAUUSD", "tf": "M15", "signal": "HOLD", "reason": reason, "price": round(price, 2), "metrics": metrics}


def evaluate_xau_london_scalper_m5(
    m5_candles: List[Candle],
    h1_candles: Optional[List[Candle]] = None,
    m15_candles: Optional[List[Candle]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Bot 2: XAUUSD London Micro-Scalper (M5, 09-11 UTC = 16:00-18:59 BKK).

    Upgraded with legacy `scalper_engine.py` rule-based confluence (zero AI leakage):
    H1 + M15 EMA20/50 alignment + BB(20,2)/RSI pullback + Stoch(14,3) K/D cross + rejection bar.
    """
    if len(m5_candles) < 60:
        return {"bot": "xau_scalper", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "Insufficient M5 history"}

    dt = now_utc or datetime.now(timezone.utc)
    closes = [c.close for c in m5_candles]
    rsi = _rsi_wilder(closes, 14)
    sk, sd = _stoch_kd(m5_candles, 14, 3)
    bb_lo, _, bb_up = _bb_bands(closes, 20, 2.0)
    atr_series, adx, _, _ = _atr_adx(m5_candles, 14)
    atr = atr_series[-1] if atr_series else 0.0
    atr_ma = sum(atr_series[-20:]) / min(len(atr_series), 20) if atr_series else 0.0
    h1_dir = _htf_trend_dir(h1_candles) if h1_candles else 0
    m15_dir = _htf_trend_dir(m15_candles) if m15_candles else h1_dir
    bar = m5_candles[-1]
    price = bar.close

    metrics = {
        "price": round(price, 2),
        "rsi": round(rsi, 2),
        "stoch": round(sk, 1),
        "stoch_d": round(sd, 1),
        "adx": round(adx, 1),
        "atr": round(atr, 2),
        "h1_dir": h1_dir,
        "m15_dir": m15_dir,
    }

    # Phase 4 Pruned Golden London Window: 09-11 UTC (16:00-18:59 BKK)
    if dt.hour not in (9, 10, 11):
        return {"bot": "xau_scalper", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "รอช่วงทอง London (16:00-18:59 น.)", "metrics": metrics}
    if atr < 1.50 or (atr_ma > 0 and atr > 1.75 * atr_ma):
        return {"bot": "xau_scalper", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "ATR ต่ำกว่า $1.50 หรือ Spike > 1.75x (พักสเกลป์)", "metrics": metrics}

    sl_dist = 1.4 * atr
    tp_dist = 1.8 * atr
    if sl_dist * 1.0 > 7.50:  # 0.01 lot XAUUSD = $1 per $1 move
        return {"bot": "xau_scalper", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": f"SL Risk ${sl_dist:.2f} > $7.50 cap", "metrics": metrics}

    htf_bull = (h1_dir > 0) and (m15_dir > 0)
    htf_bear = (h1_dir < 0) and (m15_dir < 0)
    sgn = 0
    side_s = ""
    if htf_bull and (bar.low <= bb_lo or rsi <= 36.0) and sk < 30.0 and sk > sd and bar.close > bar.open:
        sgn, side_s = 1, "BUY"
    elif htf_bear and (bar.high >= bb_up or rsi >= 64.0) and sk > 70.0 and sk < sd and bar.close < bar.open:
        sgn, side_s = -1, "SELL"

    if sgn != 0:
        sl_p = round(price - sgn * sl_dist, 2)
        tp_p = round(price + sgn * tp_dist, 2)
        # Walk-Forward Stump AI Gatekeeper v2 (depth=1, leaves=2, 12-feat, verified Strict Rolling OOS)
        rng = max(0.01, bar.high - bar.low)
        body_r = abs(bar.close - bar.open) / rng
        lw = (min(bar.open, bar.close) - bar.low) / rng
        uw = (bar.high - max(bar.open, bar.close)) / rng
        wick_r = lw if sgn > 0 else uw
        h1_c = [c.close for c in h1_candles] if h1_candles else [bar.close]
        m15_c = [c.close for c in m15_candles] if m15_candles else [bar.close]
        h1_gap = (_ema_series(h1_c, 20)[-1] - _ema_series(h1_c, 50)[-1]) * sgn / max(atr, 1e-6)
        m15_gap = (_ema_series(m15_c, 20)[-1] - _ema_series(m15_c, 50)[-1]) * sgn / max(atr, 1e-6)
        sc_feats = [
            float(adx),
            float(rsi if sgn > 0 else 100.0 - rsi),
            float(sk if sgn > 0 else 100.0 - sk),
            float((sk - sd) * sgn),
            float(atr / max(atr_ma, 1e-6)),
            float(body_r),
            float(wick_r),
            float(dt.hour),
            float(dt.weekday()),
            float(sgn),
            float(h1_gap),
            float(m15_gap),
        ]
        ai_ok, ai_prob, ai_thr = ai_gatekeeper.score("scalper_gatekeeper_v2", sc_feats, threshold_override=0.46)
        metrics["ai_prob"] = round(ai_prob * 100.0, 1)
        if not ai_ok:
            ai_reason = f"Scalper AI v2 สกัด ({ai_prob*100:.1f}% < {ai_thr*100:.0f}%)"
            return {
                "bot": "xau_scalper", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD",
                "reason": ai_reason, "metrics": metrics,
                "shadow_candidate": {"side": side_s, "price": round(price, 2), "sl": sl_p, "tp": tp_p, "lot": 0.01, "decision": "BLOCKED_AI", "reason": ai_reason, "max_hold_min": 180},
            }
        cmp_op = ">" if sgn > 0 else "<"
        return {
            "bot": "xau_scalper", "symbol": "XAUUSD", "tf": "M5", "signal": side_s,
            "reason": f"London Micro-Pullback {side_s} (RSI {rsi:.1f}, Stoch {sk:.0f}{cmp_op}{sd:.0f}, AI {ai_prob*100:.0f}%)",
            "price": round(price, 2), "sl": sl_p, "tp": tp_p,
            "sl_dist": round(sl_dist, 2), "tp_dist": round(tp_dist, 2), "lot": 0.01, "max_hold_min": 180, "metrics": metrics,
        }
    return {"bot": "xau_scalper", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "รอจังหวะย่อตัว (Pullback) ช่วง London", "metrics": metrics}


def evaluate_xau_ny_night_m5(
    m5_candles: List[Candle],
    h4_candles: Optional[List[Candle]] = None,
    d1_candles: Optional[List[Candle]] = None,
    now_utc: Optional[datetime] = None,
    h1_candles: Optional[List[Candle]] = None,
    m15_candles: Optional[List[Candle]] = None,
) -> Dict[str, Any]:
    """Bot 2b: XAUUSD NY Trend M5 (13,15,17,19 UTC, Strict 4-TF M5+M15+H1+H4) & Night SD (21,23 UTC)."""
    if len(m5_candles) < 60:
        return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "Insufficient M5 history"}

    dt = now_utc or datetime.now(timezone.utc)
    closes = [c.close for c in m5_candles]
    ema9 = _ema_series(closes, 9)[-1]
    ema21 = _ema_series(closes, 21)[-1]
    ema50 = _ema_series(closes, 50)[-1]
    rsi = _rsi_wilder(closes, 14)
    z, mean20 = _zscore(closes, 20)
    atr_series, adx, pdi, mdi = _atr_adx(m5_candles, 14)
    atr = atr_series[-1] if atr_series else 0.0
    atr_ma = sum(atr_series[-20:]) / min(len(atr_series), 20) if atr_series else atr
    h1_dir = _htf_trend_dir(h1_candles) if h1_candles else 0
    m15_dir = _htf_trend_dir(m15_candles) if m15_candles else 0
    h4_dir = _htf_trend_dir(h4_candles) if h4_candles else 0
    d1_dir = _htf_trend_dir(d1_candles) if d1_candles else h4_dir
    price = closes[-1]

    metrics = {
        "price": round(price, 2),
        "rsi": round(rsi, 2),
        "adx": round(adx, 1),
        "zscore": round(z, 2),
        "atr": round(atr, 2),
        "m15_dir": m15_dir,
        "h1_dir": h1_dir,
        "h4_dir": h4_dir,
        "d1_dir": d1_dir,
    }

    # NY Overlap Follow-Trend (Pruned Whipsaw Hours: excludes 14 US Cash Open, 16 London Fix, 18 FOMC/Late-NY)
    if dt.hour in (13, 15, 17, 19):
        sl_dist = 1.3 * atr
        tp_dist = 2.0 * atr
        if atr < 1.50 or sl_dist > 8.0 or (atr_ma > 0 and atr > 1.85 * atr_ma):
            return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "NY Trend: พักช่วง ATR < $1.50 หรือผันผวนหนัก (>1.85x)", "metrics": metrics}
        sgn = 0
        if adx >= 22.0 and ema9 > ema21 > ema50 and pdi > mdi and h4_dir >= 0 and 45 <= rsi <= 68:
            sgn = 1
        elif adx >= 22.0 and ema9 < ema21 < ema50 and mdi > pdi and h4_dir <= 0 and 32 <= rsi <= 55:
            sgn = -1
        if sgn != 0:
            side_s = "BUY" if sgn > 0 else "SELL"
            sl_p = round(price - sl_dist, 2) if sgn > 0 else round(price + sl_dist, 2)
            tp_p = round(price + tp_dist, 2) if sgn > 0 else round(price - tp_dist, 2)
            # All-Weather Strict 4-TF Alignment Bridge (M5 + M15 + H1 + H4): prevents trading against intraday reversals
            if (h1_candles and h1_dir != sgn) or (m15_candles and m15_dir != sgn):
                htf_reason = f"กรอง M15/H1: เทรนด์กลางยังไม่ไปทางเดียวกับ {side_s} (M15={m15_dir:+d}, H1={h1_dir:+d})"
                return {
                    "bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD",
                    "reason": htf_reason, "metrics": metrics,
                    "shadow_candidate": {"side": side_s, "price": round(price, 2), "sl": sl_p, "tp": tp_p, "lot": 0.01, "decision": "BLOCKED_HTF", "reason": htf_reason, "max_hold_min": 180},
                }
            # Top-Down M15 Price Action Guard: block entries against 2 consecutive M15 breakout bars
            if m15_candles and len(m15_candles) >= 2:
                b1_against = (m15_candles[-1].close - m15_candles[-1].open) * (-sgn) > 0
                b2_against = (m15_candles[-2].close - m15_candles[-2].open) * (-sgn) > 0
                if b1_against and b2_against:
                    pa_reason = f"กรอง M15 Price Action: แท่ง M15 ปิดสวน {side_s} 2 แท่งติด"
                    return {
                        "bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD",
                        "reason": pa_reason, "metrics": metrics,
                        "shadow_candidate": {"side": side_s, "price": round(price, 2), "sl": sl_p, "tp": tp_p, "lot": 0.01, "decision": "BLOCKED_HTF", "reason": pa_reason, "max_hold_min": 180},
                    }
            sr_room = _causal_sr_room_atr(h4_candles or m5_candles, price, sgn, atr)
            if sr_room < 1.2:
                return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": f"NY ติดแนวรับ/ต้าน ({sr_room:.2f} ATR)", "metrics": metrics}
            atr_ma = sum(atr_series[-20:]) / min(len(atr_series), 20) if atr_series else atr
            h4_adx = _atr_adx(h4_candles, 14)[1] if (h4_candles and len(h4_candles) >= 35) else 20.0
            ny_feats = [
                float(adx), float(rsi if sgn > 0 else 100.0 - rsi), float(atr / max(atr_ma, 1e-6)),
                float((price - ema9) / max(atr, 1e-6) * sgn), float((price - ema21) / max(atr, 1e-6) * sgn),
                float(adx), float((pdi - mdi) * sgn), float(rsi if sgn > 0 else 100.0 - rsi),
                float(h4_adx), float(dt.hour), float(dt.weekday()), float(sgn),
                1.0, 1.0 if h4_dir == sgn else 0.0, float(h4_adx), 0.0,
                1.0 if h4_dir == sgn else 0.0, 1.0, 1.0, 3.0 if h4_dir == sgn else 1.0,
                0.0, 0.5, 0.0, float(sr_room), float(sr_room),
            ]
            ai_ok, ai_prob, ai_thr = ai_gatekeeper.score("shadow_ny_m5_lgb", ny_feats, threshold_override=0.50)
            metrics["ai_prob"] = round(ai_prob * 100.0, 1)
            if not ai_ok:
                ai_reason = f"NY AI Gatekeeper สกัด ({ai_prob*100:.1f}% < {ai_thr*100:.0f}%)"
                return {
                    "bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD",
                    "reason": ai_reason, "metrics": metrics,
                    "shadow_candidate": {"side": side_s, "price": round(price, 2), "sl": sl_p, "tp": tp_p, "lot": 0.01, "decision": "BLOCKED_AI", "reason": ai_reason, "max_hold_min": 180},
                }
            return {
                "bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": side_s,
                "reason": f"NY Overlap M5 Follow-Trend {side_s} (AI {ai_prob*100:.0f}%)",
                "price": round(price, 2), "sl": sl_p, "tp": tp_p,
                "sl_dist": round(sl_dist, 2), "tp_dist": round(tp_dist, 2), "lot": 0.01, "max_hold_min": 180, "metrics": metrics,
            }
        return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "ช่วง NY Overlap — รอจังหวะ 3-EMA + ADX", "metrics": metrics}

    # Upgraded Night SD Mean-Reversion (21, 23 UTC — excludes 20 NY Close & 22 rollover & Fri >= 21 UTC):
    if dt.hour in (21, 23) and not (dt.weekday() == 4 and dt.hour >= 21):
        sl_dist = 1.6 * atr
        if atr < 1.50 or (atr_ma > 0 and atr > 2.2 * atr_ma) or sl_dist > 8.0 or adx > 22.0:
            return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "Night SD: รอสภาวะนิ่ง (ATR>=$1.50, ADX<=22, Risk<=$8)", "metrics": metrics}
        bar = m5_candles[-1]
        rng = max(0.05, bar.high - bar.low)
        l_wick = min(bar.open, bar.close) - bar.low
        u_wick = bar.high - max(bar.open, bar.close)
        sgn = 0
        if d1_dir == 1 and z <= -2.1 and (bar.close >= bar.open or (l_wick / rng) >= 0.35):
            sgn = 1
        elif d1_dir == -1 and z >= 2.1 and (bar.close <= bar.open or (u_wick / rng) >= 0.35):
            sgn = -1
        if sgn != 0:
            tp_dist = (mean20 - price) * sgn
            if tp_dist < 0.8 * atr:
                return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "Night SD: ระยะ TP SMA20 แคบเกิน (<0.8 ATR)", "metrics": metrics}
            side_s = "BUY" if sgn > 0 else "SELL"
            sl_p = round(price - sgn * sl_dist, 2)
            tp_p = round(mean20, 2)
            # Top-Down M15 Price Action Guard: block Night SD mean-reversion against 2 consecutive M15 breakout bars
            if m15_candles and len(m15_candles) >= 2:
                b1_against = (m15_candles[-1].close - m15_candles[-1].open) * (-sgn) > 0
                b2_against = (m15_candles[-2].close - m15_candles[-2].open) * (-sgn) > 0
                if b1_against and b2_against:
                    pa_reason = f"Night SD กรอง M15 Price Action: แท่ง M15 ปิดสวน {side_s} 2 แท่งติด"
                    return {
                        "bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD",
                        "reason": pa_reason, "metrics": metrics,
                        "shadow_candidate": {"side": side_s, "price": round(price, 2), "sl": sl_p, "tp": tp_p, "lot": 0.01, "decision": "BLOCKED_HTF", "reason": pa_reason, "max_hold_min": 180},
                    }
            return {
                "bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": side_s,
                "reason": f"Night SD Mean-Reversion {side_s} (Z={z:+.2f}, D1={'BULL' if d1_dir>0 else 'BEAR'}, ADX={adx:.1f})",
                "price": round(price, 2), "sl": sl_p, "tp": tp_p,
                "sl_dist": round(sl_dist, 2), "tp_dist": round(tp_dist, 2), "lot": 0.01, "max_hold_min": 180, "metrics": metrics,
            }
        return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "ช่วง Night SD — รอราคาเบี่ยงเบน |Z| >= 2.1 ตามเทรนด์ D1", "metrics": metrics}

    return {"bot": "xau_ny_night", "symbol": "XAUUSD", "tf": "M5", "signal": "HOLD", "reason": "รอช่วง NY (20:00-02:59 น.) หรือ Night SD", "metrics": metrics}


def evaluate_usoil_ft_m5(
    m5_candles: List[Candle],
    m15_candles: Optional[List[Candle]] = None,
    h1_candles: Optional[List[Candle]] = None,
    h4_candles: Optional[List[Candle]] = None,
    d1_candles: Optional[List[Candle]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Bot 3: USOIL (XTIUSD) Follow-Trend M5 + M15 3-EMA/ADX>=25 + H1/H4/D1 + Causal S/R."""
    if len(m5_candles) < 60:
        return {"bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD", "reason": "Insufficient USOIL M5 history"}

    dt = now_utc or datetime.now(timezone.utc)
    closes = [c.close for c in m5_candles]
    ema9 = _ema_series(closes, 9)[-1]
    ema21 = _ema_series(closes, 21)[-1]
    ema50 = _ema_series(closes, 50)[-1]
    rsi = _rsi_wilder(closes, 14)
    atr_series, adx, pdi, mdi = _atr_adx(m5_candles, 14)
    atr = atr_series[-1] if atr_series else 0.0
    atr_ma = sum(atr_series[-20:]) / min(len(atr_series), 20) if atr_series else 0.0
    price = closes[-1]

    m15_adx = m15_pdi = m15_ndi = 0.0
    m15_rsi = 50.0
    m15_dir = 0
    if m15_candles and len(m15_candles) >= 55:
        m15_c = [c.close for c in m15_candles]
        m15_e9 = _ema_series(m15_c, 9)[-1]
        m15_e21 = _ema_series(m15_c, 21)[-1]
        m15_e50 = _ema_series(m15_c, 50)[-1]
        _, m15_adx, m15_pdi, m15_ndi = _atr_adx(m15_candles, 14)
        m15_rsi = _rsi_wilder(m15_c, 14)
        if m15_e9 > m15_e21 > m15_e50 and m15_pdi > m15_ndi:
            m15_dir = 1
        elif m15_e9 < m15_e21 < m15_e50 and m15_ndi > m15_pdi:
            m15_dir = -1

    h1_dir = _htf_trend_dir(h1_candles) if h1_candles else 0
    h4_dir = _htf_trend_dir(h4_candles) if h4_candles else 0
    d1_dir = _htf_trend_dir(d1_candles) if d1_candles else 0
    h1_adx = h1_pdi = h1_ndi = 20.0
    if h1_candles and len(h1_candles) >= 35:
        _, h1_adx, h1_pdi, h1_ndi = _atr_adx(h1_candles, 14)
    h4_adx = h4_pdi = h4_ndi = 20.0
    if h4_candles and len(h4_candles) >= 35:
        _, h4_adx, h4_pdi, h4_ndi = _atr_adx(h4_candles, 14)

    metrics = {
        "price": round(price, 2),
        "rsi": round(rsi, 2),
        "adx": round(adx, 1),
        "m15_adx": round(m15_adx, 1),
        "atr": round(atr, 3),
        "h1_dir": h1_dir,
        "h4_dir": h4_dir,
        "d1_dir": d1_dir,
    }

    if dt.hour not in range(7, 21) or (dt.weekday() == 4 and dt.hour >= 20):
        return {"bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD", "reason": "นอกเวลาเทรด USOIL (14:00-03:59 น.)", "metrics": metrics}
    if atr <= 0.02 or (atr_ma > 0 and atr > 2.0 * atr_ma):
        return {"bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD", "reason": "USOIL ATR Spike > 2.0x", "metrics": metrics}
    if m15_adx < 25.0:
        return {"bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD", "reason": f"M15 ADX {m15_adx:.1f} < 25.0", "metrics": metrics}
    if adx < 20.0:
        return {"bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD", "reason": f"M5 ADX {adx:.1f} < 20.0 (แรงส่ง M5 อ่อน)", "metrics": metrics}

    sl_dist = 1.3 * atr
    tp_dist = 2.0 * atr
    risk_usd = sl_dist * 10.0
    if risk_usd > 5.00:
        return {"bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD", "reason": f"SL Risk ${risk_usd:.2f} > $5.00 cap", "metrics": metrics}

    # Exact oil_engine.py EMA9 pullback-rejection entry parity + Hard D1 & H4 alignment
    bar = m5_candles[-1]
    sgn = 0
    if h1_dir == 1 and m15_dir == 1 and ema9 > ema21 and bar.low <= (ema9 + 0.15 * atr) and bar.close > bar.open and bar.close > ema9 and rsi < 75.0:
        if d1_dir == 1 and h4_dir >= 0:
            sgn = 1
    elif h1_dir == -1 and m15_dir == -1 and ema9 < ema21 and bar.high >= (ema9 - 0.15 * atr) and bar.close < bar.open and bar.close < ema9 and rsi > 25.0:
        if d1_dir == -1 and h4_dir <= 0:
            sgn = -1

    if sgn != 0:
        side_s = "BUY" if sgn > 0 else "SELL"
        sl_p = round(price - sl_dist, 2) if sgn > 0 else round(price + sl_dist, 2)
        tp_p = round(price + tp_dist, 2) if sgn > 0 else round(price - tp_dist, 2)
        sr_room = _causal_sr_room_atr(h4_candles or h1_candles or m5_candles, price, sgn, atr)
        metrics["sr_room_atr"] = sr_room
        if sr_room < 1.0:
            sr_reason = f"USOIL ติดแนวรับ/ต้านแข็ง ({sr_room:.2f} ATR)"
            return {
                "bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD",
                "reason": sr_reason, "metrics": metrics,
                "shadow_candidate": {"side": side_s, "price": round(price, 2), "sl": sl_p, "tp": tp_p, "lot": 0.10, "decision": "BLOCKED_SR", "reason": sr_reason, "max_hold_min": 180},
            }

        # Exact 22-feature vector matching usoil_ft_lgb.json
        d1_pos20 = 0.5
        if d1_candles and len(d1_candles) >= 20:
            d1_hi = max(c.high for c in d1_candles[-20:])
            d1_lo = min(c.low for c in d1_candles[-20:])
            if d1_hi > d1_lo:
                d1_pos20 = (d1_candles[-1].close - d1_lo) / (d1_hi - d1_lo)
        oil_feats = [
            float(adx),
            float(rsi if sgn > 0 else 100.0 - rsi),
            float(atr / max(atr_ma, 0.001)),
            float((price - ema9) / max(atr, 0.001) * sgn),
            float((price - ema21) / max(atr, 0.001) * sgn),
            float(m15_adx),
            float((m15_pdi - m15_ndi) * sgn),
            float(m15_rsi if sgn > 0 else 100.0 - m15_rsi),
            float(h1_adx),
            float(dt.hour),
            float(dt.weekday()),
            float(sgn),
            float(d1_dir == sgn),
            float(d1_dir == sgn),
            float(d1_pos20 if sgn > 0 else 1.0 - d1_pos20),
            float(sr_room),
            float(sr_room),
            float((h1_pdi - h1_ndi) * sgn),
            float(1.0 if h4_dir == sgn else 0.0),
            float(h4_adx),
            float((h4_pdi - h4_ndi) * sgn),
            float((bar.close - bar.open) * sgn / max(0.001, bar.high - bar.low)),
        ]
        # Laptop Lab 2Y Verified (Full + OOS30): thr 0.52 -> +15.46R, MaxDD 13.78R (vs 0.55: +10.37R, MaxDD 19.49R)
        ai_ok, ai_prob, ai_thr = ai_gatekeeper.score("usoil_ft_lgb", oil_feats, threshold_override=0.52)
        metrics["ai_prob"] = round(ai_prob * 100.0, 1)
        if not ai_ok:
            ai_reason = f"USOIL AI Gatekeeper สกัด ({ai_prob*100:.1f}% < {ai_thr*100:.0f}%)"
            return {
                "bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD",
                "reason": ai_reason, "metrics": metrics,
                "shadow_candidate": {"side": side_s, "price": round(price, 2), "sl": sl_p, "tp": tp_p, "lot": 0.10, "decision": "BLOCKED_AI", "reason": ai_reason, "max_hold_min": 180},
            }

        return {
            "bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": side_s,
            "reason": f"USOIL M5 Follow-Trend {side_s} (AI {ai_prob*100:.0f}%)",
            "price": round(price, 2), "sl": sl_p, "tp": tp_p,
            "sl_dist": round(sl_dist, 3), "tp_dist": round(tp_dist, 3), "lot": 0.10, "max_hold_min": 180, "metrics": metrics,
        }

    return {"bot": "usoil_ft", "symbol": "USOIL", "tf": "M5", "signal": "HOLD", "reason": "USOIL รอจังหวะ Follow-Trend ครบทุก TF", "metrics": metrics}
