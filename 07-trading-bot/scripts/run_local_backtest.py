"""Fast Local Laptop Backtest Lab for OrbitPi Quant Trading Bot (with Local Candle Cache).

Usage (from repo root or 07-trading-bot/):
  python 07-trading-bot/scripts/run_local_backtest.py --days-m15 730 --days-m5 365
  python 07-trading-bot/scripts/run_local_backtest.py --refresh   # force re-download candles from cTrader

Features:
- Syncs cTrader env/tokens from Pi 4 into gitignored `07-trading-bot/.local_cache/` automatically.
- Caches downloaded historical candles locally so subsequent strategy/threshold tests run in seconds
  on your laptop CPU with zero load on Raspberry Pi 4.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

BOT_DIR = Path(__file__).resolve().parents[1]
CACHE_DIR = BOT_DIR / ".local_cache"
sys.path.insert(0, str(BOT_DIR))


def sync_creds_from_pi(pi_host: str = "orbit@100.114.148.34", force: bool = False) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    env_file = CACHE_DIR / "ctrader.env"
    tok_file = CACHE_DIR / "ctrader_tokens.json"

    if force or not env_file.is_file():
        print(f"[SYNC] Fetching cTrader config from {pi_host}...")
        res = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", pi_host,
             "grep -E '^CTRADER_' /srv/orbit-pi/07-trading-bot/.env"],
            capture_output=True, text=True, check=True,
        )
        env_file.write_text(res.stdout, encoding="utf-8")

    if force or not tok_file.is_file():
        print(f"[SYNC] Fetching cTrader tokens from {pi_host}...")
        res = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", pi_host,
             "cat /srv/orbit-pi/data/trading/ctrader_tokens.json"],
            capture_output=True, text=True, check=True,
        )
        tok_file.write_text(res.stdout, encoding="utf-8")

    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip()
    os.environ["CTRADER_TOKEN_PATH"] = str(tok_file)
    os.environ["BACKTEST_REPORT_PATH"] = str(CACHE_DIR / "backtest_report.json")


async def fetch_or_load_candles(cli: Any, symbol: str, tf: str, days_back: int, refresh: bool) -> List[Dict[str, Any]]:
    cpath = CACHE_DIR / f"candles_{symbol}_{tf}_{days_back}d.json"
    if not refresh and cpath.is_file():
        data = json.loads(cpath.read_text(encoding="utf-8"))
        if isinstance(data, list) and len(data) > 100:
            print(f"[CACHE] {symbol} {tf} ({days_back}d): {len(data):,} bars")
            return data
    print(f"[FETCH] Downloading {symbol} {tf} ({days_back}d) from cTrader Open API...")
    res = await cli.fetch_history_chunked(symbol, tf, days_back=days_back)
    bars = res.get("candles", [])
    cpath.write_text(json.dumps(bars), encoding="utf-8")
    print(f"[SAVED] {symbol} {tf}: {len(bars):,} bars -> {cpath.name}")
    return bars


def _build_scorecard(
    trades: List[Dict[str, Any]],
    oos_start_ts: int,
    summarize_fn: Any,
    stress_trades: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """Anti-overfitting quant validation scorecard (EV, RF, MaxConsecL, Half-Year, OOS30, Spread+50%)."""
    full = summarize_fn(trades)
    oos = summarize_fn([t for t in trades if t["ts"] >= oos_start_ts])
    stress = summarize_fn(stress_trades) if stress_trades is not None else full

    n = int(full["trades"])
    ev_r = round(float(full["net_r"]) / n, 3) if n > 0 else 0.0
    oos_ev_r = round(float(oos["net_r"]) / int(oos["trades"]), 3) if int(oos["trades"]) > 0 else 0.0
    stress_ev_r = round(float(stress["net_r"]) / int(stress["trades"]), 3) if int(stress["trades"]) > 0 else 0.0
    max_dd = float(full["max_dd_r"])
    rf = round(float(full["net_r"]) / max_dd, 2) if max_dd > 0 else (99.0 if float(full["net_r"]) > 0 else 0.0)

    max_cl = cur_cl = 0
    hy_buckets: Dict[str, float] = {}
    for t in sorted(trades, key=lambda x: x["ts"]):
        pr = float(t["pnl_r"])
        if pr < 0:
            cur_cl += 1
            if cur_cl > max_cl:
                max_cl = cur_cl
        elif pr > 0:
            cur_cl = 0
        dt = datetime.fromtimestamp(t["ts"], tz=timezone.utc)
        hy = f"{dt.year}-H{1 if dt.month <= 6 else 2}"
        hy_buckets[hy] = round(hy_buckets.get(hy, 0.0) + pr, 2)

    hy_pos = sum(1 for v in hy_buckets.values() if v > 0)
    hy_tot = len(hy_buckets)
    hy_ratio = (hy_pos / hy_tot) if hy_tot > 0 else 0.0
    passed = (ev_r > 0) and (oos_ev_r > 0) and (stress_ev_r > 0) and (hy_ratio >= 0.60) and (n >= 50)

    return {
        "ev_r": ev_r,
        "recovery_factor": rf,
        "max_consec_losses": max_cl,
        "half_year_positive": f"{hy_pos}/{hy_tot}",
        "half_year_net_r": hy_buckets,
        "oos30": {**oos, "ev_r": oos_ev_r},
        "spread_stress_50pct": {**stress, "ev_r": stress_ev_r},
        "gate_pass": passed,
    }


def _simulate_stress_list(
    bars: List[Any],
    entries: List[Dict[str, Any]],
    simulate_fn: Any,
    spread_cost: float,
    max_hold_bars: int,
    use_ratchet: bool,
    use_early_be: bool = False,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for e in entries:
        _, st, _, pr = simulate_fn(
            bars, e["entry_i"], e["side"], e["price"], e["sl"], e["tp"],
            e["atr"], spread_cost=spread_cost, max_hold_bars=max_hold_bars,
            use_ratchet=use_ratchet, use_early_be=use_early_be,
        )
        out.append({"ts": e["ts"], "side": e["side"], "status": st, "pnl_r": pr})
    return out


async def run_lab(days_m15: int, days_m5: int, refresh: bool) -> Dict[str, Any]:
    from app.backtester import _apply_adaptive_replay, _causal_slice, _simulate_trade, _summarize_trades
    from app.ctrader_client import CTraderClient
    from app.quant_strategy import (
        evaluate_candles,
        evaluate_xau_london_scalper_m5,
        evaluate_xau_ny_night_m5,
        to_candles,
    )

    t0 = time.time()
    cli = CTraderClient()

    xau_m15 = to_candles(await fetch_or_load_candles(cli, "XAUUSD", "M15", days_m15, refresh))
    xau_m5  = to_candles(await fetch_or_load_candles(cli, "XAUUSD", "M5",  days_m5, refresh))
    xau_h1  = to_candles(await fetch_or_load_candles(cli, "XAUUSD", "H1",  max(days_m15, 140), refresh))
    xau_h4  = to_candles(await fetch_or_load_candles(cli, "XAUUSD", "H4",  max(days_m15 + 40, 180), refresh))
    xau_d1  = to_candles(await fetch_or_load_candles(cli, "XAUUSD", "D1",  max(days_m15 + 120, 320), refresh))

    t_sim = time.time()
    x_m15_ts = [c.ts + 900 for c in xau_m15]
    x_h1_ts = [c.ts + 3600 for c in xau_h1]
    x_h4_ts = [c.ts + 14400 for c in xau_h4]
    x_d1_ts = [c.ts + 86400 for c in xau_d1]

    results: Dict[str, Any] = {}
    all_raw: List[Dict[str, Any]] = []
    all_stress: List[Dict[str, Any]] = []
    m15_oos_ts = xau_m15[int(len(xau_m15) * 0.7)].ts if xau_m15 else 0
    m5_oos_ts = xau_m5[int(len(xau_m5) * 0.7)].ts if xau_m5 else 0

    # 1. XAU Sniper M15
    b1: List[Dict[str, Any]] = []
    b1_ent: List[Dict[str, Any]] = []
    i = 65
    while i < len(xau_m15) - 2:
        bar = xau_m15[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        sig = evaluate_candles(
            xau_m15[i - 64: i + 1], equity_usd=100.0, max_lot=0.10, now_utc=dt,
            h4_candles=_causal_slice(xau_h4, x_h4_ts, bar.ts, 65),
            d1_candles=_causal_slice(xau_d1, x_d1_ts, bar.ts, 65),
            h1_candles=_causal_slice(xau_h1, x_h1_ts, bar.ts, 80),
        )
        if sig.get("signal") in ("BUY", "SELL"):
            ex_i, st, _, pr = _simulate_trade(
                xau_m15, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=96, use_ratchet=True,
            )
            b1.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
            b1_ent.append({"entry_i": i, "ts": bar.ts, "side": sig["signal"], "price": sig["price"], "sl": sig["sl"], "tp": sig["tp"], "atr": float(sig["metrics"]["atr"])})
            i = ex_i + 2
        else:
            i += 1
    b1_stress = _simulate_stress_list(xau_m15, b1_ent, _simulate_trade, 0.375, 96, True)
    results["xau_sniper"] = {
        "raw": _summarize_trades(b1),
        "with_adaptive_guard": _apply_adaptive_replay("xau_sniper", b1),
        "scorecard": _build_scorecard(b1, m15_oos_ts, _summarize_trades, b1_stress),
    }
    all_raw.extend(b1)
    all_stress.extend(b1_stress)

    # 2. XAU London Scalper M5 (Phase 4: 09-11 UTC)
    b2: List[Dict[str, Any]] = []
    b2_ent: List[Dict[str, Any]] = []
    i = 65
    while i < len(xau_m5) - 2:
        bar = xau_m5[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour in (9, 10, 11):
            sig = evaluate_xau_london_scalper_m5(
                xau_m5[i - 64: i + 1],
                h1_candles=_causal_slice(xau_h1, x_h1_ts, bar.ts, 65),
                m15_candles=_causal_slice(xau_m15, x_m15_ts, bar.ts, 65),
                now_utc=dt,
            )
            if sig.get("signal") in ("BUY", "SELL"):
                ex_i, st, _, pr = _simulate_trade(
                    xau_m5, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=36, use_ratchet=False,
                )
                b2.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
                b2_ent.append({"entry_i": i, "ts": bar.ts, "side": sig["signal"], "price": sig["price"], "sl": sig["sl"], "tp": sig["tp"], "atr": float(sig["metrics"]["atr"])})
                i = ex_i + 2
                continue
        i += 1
    b2_stress = _simulate_stress_list(xau_m5, b2_ent, _simulate_trade, 0.375, 36, False)
    results["xau_scalper"] = {
        "raw": _summarize_trades(b2),
        "with_adaptive_guard": _apply_adaptive_replay("xau_scalper", b2),
        "scorecard": _build_scorecard(b2, m5_oos_ts, _summarize_trades, b2_stress),
    }
    all_raw.extend(b2)
    all_stress.extend(b2_stress)

    # 3. XAU NY/Night M5 (Pruned 13,15,17,19,21,23 UTC + Early Breakeven)
    b2b: List[Dict[str, Any]] = []
    b2b_ent: List[Dict[str, Any]] = []
    i = 65
    while i < len(xau_m5) - 2:
        bar = xau_m5[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour in (13, 15, 17, 19, 21, 23):
            sig = evaluate_xau_ny_night_m5(
                xau_m5[i - 64: i + 1],
                h4_candles=_causal_slice(xau_h4, x_h4_ts, bar.ts, 65),
                d1_candles=_causal_slice(xau_d1, x_d1_ts, bar.ts, 65),
                now_utc=dt,
                h1_candles=_causal_slice(xau_h1, x_h1_ts, bar.ts, 65),
                m15_candles=_causal_slice(xau_m15, x_m15_ts, bar.ts, 65),
            )
            if sig.get("signal") in ("BUY", "SELL"):
                ex_i, st, _, pr = _simulate_trade(
                    xau_m5, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=36,
                    use_ratchet=False, use_early_be=True,
                )
                b2b.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
                b2b_ent.append({"entry_i": i, "ts": bar.ts, "side": sig["signal"], "price": sig["price"], "sl": sig["sl"], "tp": sig["tp"], "atr": float(sig["metrics"]["atr"])})
                i = ex_i + 2
                continue
        i += 1
    b2b_stress = _simulate_stress_list(xau_m5, b2b_ent, _simulate_trade, 0.375, 36, False, True)
    results["xau_ny_night"] = {
        "raw": _summarize_trades(b2b),
        "with_adaptive_guard": _apply_adaptive_replay("xau_ny_night", b2b),
        "scorecard": _build_scorecard(b2b, m5_oos_ts, _summarize_trades, b2b_stress),
    }
    all_raw.extend(b2b)
    all_stress.extend(b2b_stress)

    all_raw.sort(key=lambda x: x["ts"])
    all_stress.sort(key=lambda x: x["ts"])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_sec": round(time.time() - t0, 2),
        "sim_only_sec": round(time.time() - t_sim, 2),
        "window_days": {"M15": days_m15, "M5": days_m5},
        "portfolio_raw": _summarize_trades(all_raw),
        "portfolio_scorecard": _build_scorecard(all_raw, m5_oos_ts, _summarize_trades, all_stress),
        "bots": results,
    }
    (CACHE_DIR / "backtest_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="OrbitPi Local Laptop Backtest Lab")
    ap.add_argument("--days-m15", type=int, default=120)
    ap.add_argument("--days-m5", type=int, default=60)
    ap.add_argument("--refresh", action="store_true", help="Force re-download candles from cTrader")
    ap.add_argument("--sync-creds", action="store_true", help="Force re-sync cTrader tokens from Pi 4")
    args = ap.parse_args()

    sync_creds_from_pi(force=args.sync_creds)
    rep = asyncio.run(run_lab(args.days_m15, args.days_m5, args.refresh))
    print("\n=== ORBITPI LAPTOP BACKTEST LAB RESULT ===")
    print(f"Total: {rep['total_sec']}s | Simulation-only: {rep['sim_only_sec']}s | Window: M15={args.days_m15}d, M5={args.days_m5}d")
    p = rep["portfolio_raw"]
    ps = rep["portfolio_scorecard"]
    print(
        f"PORTFOLIO: {p['trades']}t | WR {p['win_rate']}% | PF {p['profit_factor']} | Net {p['net_r']:+.2f}R "
        f"| MaxDD {p['max_dd_r']}R | EV {ps['ev_r']:+.3f}R/t | RF {ps['recovery_factor']} | MaxCL {ps['max_consec_losses']} "
        f"| HY {ps['half_year_positive']} | OOS30 {ps['oos30']['net_r']:+.2f}R (EV {ps['oos30']['ev_r']:+.3f}) "
        f"| Sp+50% {ps['spread_stress_50pct']['net_r']:+.2f}R | [{'PASS' if ps['gate_pass'] else 'FAIL'}]"
    )
    for k, v in rep["bots"].items():
        r = v["raw"]
        sc = v["scorecard"]
        print(
            f"  - {k:13s}: {r['trades']:3d}t | WR {r['win_rate']:5.1f}% | PF {r['profit_factor']:4.2f} | Net {r['net_r']:+7.2f}R "
            f"| DD {r['max_dd_r']:5.2f}R | EV {sc['ev_r']:+.3f} | RF {sc['recovery_factor']:4.2f} | CL {sc['max_consec_losses']:2d} "
            f"| HY {sc['half_year_positive']} | OOS {sc['oos30']['net_r']:+6.2f}R | Sp+50% {sc['spread_stress_50pct']['net_r']:+6.2f}R "
            f"| [{'PASS' if sc['gate_pass'] else 'FAIL'}]"
        )


if __name__ == "__main__":
    main()
