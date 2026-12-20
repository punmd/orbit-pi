"""Causal Multi-Month Backtest Engine on Real cTrader Historical Candles (ARM64 Native).

Fetches deep historical candles directly from cTrader Open API (`XAUUSD` + `USOIL`),
replays all 4 strategies strictly causally (zero lookahead on H1/H4/D1), simulates
spread cost, SL/TP, Ratchet Trailing Stop, and Max-Hold 180m, and compares:
  - Raw Rule-Based Baseline
  - Phase 1 (+ Adaptive Auto-Pause Guard)
Persists latest report to `/data/backtest_report.json` as baseline for Phase 2 (AI Gatekeeper).
"""
from __future__ import annotations

import json
import os
import time
from bisect import bisect_right
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.adaptive_guard import AdaptiveGuard
from app.ctrader_client import CTraderClient
from app.quant_strategy import (
    Candle,
    compute_ratchet_sl,
    evaluate_candles,
    evaluate_usoil_ft_m5,
    evaluate_xau_london_scalper_m5,
    evaluate_xau_ny_night_m5,
    to_candles,
)

REPORT_PATH = Path(os.getenv("BACKTEST_REPORT_PATH", "/data/backtest_report.json"))


def _causal_slice(candles: List[Candle], close_ts_arr: List[int], current_ts: int, max_len: int = 80) -> List[Candle]:
    """Return completed HTF candles whose close timestamp <= current_ts (strictly zero lookahead)."""
    idx = bisect_right(close_ts_arr, current_ts)
    if idx <= 0:
        return []
    start = max(0, idx - max_len)
    return candles[start:idx]


def _simulate_trade(
    exec_bars: List[Candle],
    entry_idx: int,
    side: str,
    entry_price: float,
    sl: float,
    tp: float,
    atr: float,
    spread_cost: float,
    max_hold_bars: int,
    use_ratchet: bool,
) -> Tuple[int, str, float, float]:
    """Simulate a single trade forward from entry_idx+1; returns (exit_idx, status, exit_price, pnl_r)."""
    is_buy = side.upper() == "BUY"
    eff_entry = entry_price + (spread_cost * 0.5 if is_buy else -spread_cost * 0.5)
    risk = abs(eff_entry - sl)
    if risk <= 1e-6:
        return entry_idx, "EXPIRED", eff_entry, 0.0

    cur_sl = sl
    end_idx = min(len(exec_bars) - 1, entry_idx + max_hold_bars)

    for j in range(entry_idx + 1, end_idx + 1):
        bar = exec_bars[j]
        if is_buy:
            # Conservative: check SL before TP within the same bar
            if bar.low <= cur_sl:
                pnl_r = round((cur_sl - eff_entry) / risk, 2)
                return j, ("WIN_TP" if pnl_r > 0 else "LOSS_SL"), cur_sl, pnl_r
            if bar.high >= tp:
                pnl_r = round((tp - eff_entry) / risk, 2)
                return j, "WIN_TP", tp, pnl_r
            if use_ratchet:
                new_sl = compute_ratchet_sl("BUY", eff_entry, bar.close, cur_sl, atr)
                if new_sl is not None:
                    cur_sl = new_sl
        else:
            if bar.high >= cur_sl:
                pnl_r = round((eff_entry - cur_sl) / risk, 2)
                return j, ("WIN_TP" if pnl_r > 0 else "LOSS_SL"), cur_sl, pnl_r
            if bar.low <= tp:
                pnl_r = round((eff_entry - tp) / risk, 2)
                return j, "WIN_TP", tp, pnl_r
            if use_ratchet:
                new_sl = compute_ratchet_sl("SELL", eff_entry, bar.close, cur_sl, atr)
                if new_sl is not None:
                    cur_sl = new_sl

    exit_p = exec_bars[end_idx].close
    raw_diff = (exit_p - eff_entry) if is_buy else (eff_entry - exit_p)
    return end_idx, "EXPIRED", exit_p, round(raw_diff / risk, 2)


def _summarize_trades(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    wins = losses = 0
    gross_win = gross_loss = net_r = 0.0
    peak_r = max_dd_r = 0.0
    for t in trades:
        pr = float(t["pnl_r"])
        net_r += pr
        if net_r > peak_r:
            peak_r = net_r
        dd = peak_r - net_r
        if dd > max_dd_r:
            max_dd_r = dd
        if pr > 0:
            wins += 1
            gross_win += pr
        elif pr < 0:
            losses += 1
            gross_loss += abs(pr)
    total = len(trades)
    wr = round((wins / total) * 100.0, 1) if total > 0 else 0.0
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else round(gross_win, 2)
    return {
        "trades": total,
        "wins": wins,
        "losses": losses,
        "win_rate": wr,
        "profit_factor": pf,
        "net_r": round(net_r, 2),
        "max_dd_r": round(max_dd_r, 2),
    }


def _apply_adaptive_replay(bot: str, raw_trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Replay trades sequentially with Phase 1 Adaptive Auto-Pause (shadow continues during pause)."""
    guard = AdaptiveGuard(Path("/tmp/unused.db"))
    shadow_history: List[Dict[str, Any]] = []
    taken: List[Dict[str, Any]] = []
    skipped = 0

    for tr in raw_trades:
        recent_desc = list(reversed(shadow_history[-20:]))
        verdict = guard.evaluate_outcomes(bot, recent_desc)
        if not verdict["paused"]:
            taken.append(tr)
        else:
            skipped += 1
        shadow_history.append(tr)

    summary = _summarize_trades(taken)
    summary["skipped_by_guard"] = skipped
    return summary


async def run_long_backtest(days_m15: int = 120, days_m5: int = 45) -> Dict[str, Any]:
    """Fetch real cTrader historical candles and backtest all 4 strategies."""
    t0 = time.time()
    cli = CTraderClient()

    # Fetch XAUUSD history
    xau_m15_r = await cli.fetch_history_chunked("XAUUSD", "M15", days_back=days_m15)
    xau_m5_r = await cli.fetch_history_chunked("XAUUSD", "M5", days_back=days_m5)
    xau_h1_r = await cli.fetch_history_chunked("XAUUSD", "H1", days_back=max(days_m15, 140))
    xau_h4_r = await cli.fetch_history_chunked("XAUUSD", "H4", days_back=max(days_m15 + 40, 180))
    xau_d1_r = await cli.fetch_history_chunked("XAUUSD", "D1", days_back=320)

    # Fetch USOIL history
    oil_m5_r = await cli.fetch_history_chunked("USOIL", "M5", days_back=days_m5)
    oil_m15_r = await cli.fetch_history_chunked("USOIL", "M15", days_back=days_m5 + 15)
    oil_h1_r = await cli.fetch_history_chunked("USOIL", "H1", days_back=days_m5 + 40)
    oil_h4_r = await cli.fetch_history_chunked("USOIL", "H4", days_back=days_m5 + 90)
    oil_d1_r = await cli.fetch_history_chunked("USOIL", "D1", days_back=240)

    xau_m15 = to_candles(xau_m15_r.get("candles", []))
    xau_m5 = to_candles(xau_m5_r.get("candles", []))
    xau_h1 = to_candles(xau_h1_r.get("candles", []))
    xau_h4 = to_candles(xau_h4_r.get("candles", []))
    xau_d1 = to_candles(xau_d1_r.get("candles", []))

    oil_m5 = to_candles(oil_m5_r.get("candles", []))
    oil_m15 = to_candles(oil_m15_r.get("candles", []))
    oil_h1 = to_candles(oil_h1_r.get("candles", []))
    oil_h4 = to_candles(oil_h4_r.get("candles", []))
    oil_d1 = to_candles(oil_d1_r.get("candles", []))

    # Precompute close timestamps for strictly causal HTF slicing
    x_m15_ts = [c.ts + 900 for c in xau_m15]
    x_h1_ts = [c.ts + 3600 for c in xau_h1]
    x_h4_ts = [c.ts + 14400 for c in xau_h4]
    x_d1_ts = [c.ts + 86400 for c in xau_d1]

    o_m15_ts = [c.ts + 900 for c in oil_m15]
    o_h1_ts = [c.ts + 3600 for c in oil_h1]
    o_h4_ts = [c.ts + 14400 for c in oil_h4]
    o_d1_ts = [c.ts + 86400 for c in oil_d1]

    results: Dict[str, Any] = {}

    # 1. Bot 1 — XAUUSD Trend Sniper (M15)
    b1_trades: List[Dict[str, Any]] = []
    next_i = 65
    while next_i < len(xau_m15) - 2:
        bar = xau_m15[next_i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        h4_sl = _causal_slice(xau_h4, x_h4_ts, bar.ts, 65)
        d1_sl = _causal_slice(xau_d1, x_d1_ts, bar.ts, 65)
        sig = evaluate_candles(xau_m15[next_i - 64: next_i + 1], equity_usd=100.0, max_lot=0.10, now_utc=dt, h4_candles=h4_sl, d1_candles=d1_sl)
        if sig.get("signal") in ("BUY", "SELL"):
            ex_i, st, ex_p, pr = _simulate_trade(
                xau_m15, next_i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=96, use_ratchet=True,
            )
            b1_trades.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
            next_i = ex_i + 2
        else:
            next_i += 1
    results["xau_sniper"] = {
        "symbol": "XAUUSD", "tf": "M15", "bars": len(xau_m15),
        "raw": _summarize_trades(b1_trades),
        "with_adaptive_guard": _apply_adaptive_replay("xau_sniper", b1_trades),
    }

    # 2. Bot 2 — XAUUSD London Micro-Scalper (M5, Phase 4: 09-11 UTC = 16:00-18:59 BKK)
    b2_trades: List[Dict[str, Any]] = []
    next_i = 65
    while next_i < len(xau_m5) - 2:
        bar = xau_m5[next_i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour in (9, 10, 11):
            h1_sl = _causal_slice(xau_h1, x_h1_ts, bar.ts, 65)
            m15_sl = _causal_slice(xau_m15, x_m15_ts, bar.ts, 65)
            sig = evaluate_xau_london_scalper_m5(
                xau_m5[next_i - 64: next_i + 1], h1_candles=h1_sl, m15_candles=m15_sl, now_utc=dt
            )
            if sig.get("signal") in ("BUY", "SELL"):
                ex_i, st, ex_p, pr = _simulate_trade(
                    xau_m5, next_i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=36, use_ratchet=False,
                )
                b2_trades.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
                next_i = ex_i + 2
                continue
        next_i += 1
    results["xau_scalper"] = {
        "symbol": "XAUUSD", "tf": "M5", "bars": len(xau_m5),
        "raw": _summarize_trades(b2_trades),
        "with_adaptive_guard": _apply_adaptive_replay("xau_scalper", b2_trades),
    }

    # 3. Bot 2b — XAUUSD NY Trend & Night SD (M5, Phase 4 Pruned Hours)
    b2b_trades: List[Dict[str, Any]] = []
    next_i = 65
    while next_i < len(xau_m5) - 2:
        bar = xau_m5[next_i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour in (13, 15, 16, 17, 18, 19, 20, 21, 23):
            h4_sl = _causal_slice(xau_h4, x_h4_ts, bar.ts, 65)
            d1_sl = _causal_slice(xau_d1, x_d1_ts, bar.ts, 65)
            sig = evaluate_xau_ny_night_m5(
                xau_m5[next_i - 64: next_i + 1], h4_candles=h4_sl, d1_candles=d1_sl, now_utc=dt
            )
            if sig.get("signal") in ("BUY", "SELL"):
                ex_i, st, ex_p, pr = _simulate_trade(
                    xau_m5, next_i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=36, use_ratchet=False,
                )
                b2b_trades.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
                next_i = ex_i + 2
                continue
        next_i += 1
    results["xau_ny_night"] = {
        "symbol": "XAUUSD", "tf": "M5", "bars": len(xau_m5),
        "raw": _summarize_trades(b2b_trades),
        "with_adaptive_guard": _apply_adaptive_replay("xau_ny_night", b2b_trades),
    }

    # 4. Bot 3 — USOIL Follow-Trend (M5)
    b3_trades: List[Dict[str, Any]] = []
    next_i = 65
    while next_i < len(oil_m5) - 2:
        bar = oil_m5[next_i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour in range(7, 21):
            m15_sl = _causal_slice(oil_m15, o_m15_ts, bar.ts, 65)
            h1_sl = _causal_slice(oil_h1, o_h1_ts, bar.ts, 65)
            h4_sl = _causal_slice(oil_h4, o_h4_ts, bar.ts, 65)
            d1_sl = _causal_slice(oil_d1, o_d1_ts, bar.ts, 65)
            sig = evaluate_usoil_ft_m5(
                oil_m5[next_i - 64: next_i + 1],
                m15_candles=m15_sl, h1_candles=h1_sl, h4_candles=h4_sl, d1_candles=d1_sl, now_utc=dt,
            )
            if sig.get("signal") in ("BUY", "SELL"):
                ex_i, st, ex_p, pr = _simulate_trade(
                    oil_m5, next_i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), spread_cost=0.04, max_hold_bars=36, use_ratchet=False,
                )
                b3_trades.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
                next_i = ex_i + 2
                continue
        next_i += 1
    results["usoil_ft"] = {
        "symbol": "USOIL", "tf": "M5", "bars": len(oil_m5),
        "raw": _summarize_trades(b3_trades),
        "with_adaptive_guard": _apply_adaptive_replay("usoil_ft", b3_trades),
    }

    all_raw = b1_trades + b2_trades + b2b_trades + b3_trades
    all_raw.sort(key=lambda x: x["ts"])

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_sec": round(time.time() - t0, 1),
        "window_days": {"M15": days_m15, "M5": days_m5},
        "portfolio_raw": _summarize_trades(all_raw),
        "bots": results,
    }

    try:
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return report


def load_last_backtest_report() -> Optional[Dict[str, Any]]:
    if REPORT_PATH.is_file():
        try:
            return json.loads(REPORT_PATH.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None
