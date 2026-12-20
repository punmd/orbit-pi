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


async def run_lab(days_m15: int, days_m5: int, refresh: bool) -> Dict[str, Any]:
    from app.backtester import _apply_adaptive_replay, _causal_slice, _simulate_trade, _summarize_trades
    from app.ctrader_client import CTraderClient
    from app.quant_strategy import (
        evaluate_candles,
        evaluate_usoil_ft_m5,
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
    xau_d1  = to_candles(await fetch_or_load_candles(cli, "XAUUSD", "D1",  320, refresh))

    oil_m5  = to_candles(await fetch_or_load_candles(cli, "USOIL", "M5",  days_m5, refresh))
    oil_m15 = to_candles(await fetch_or_load_candles(cli, "USOIL", "M15", days_m5 + 15, refresh))
    oil_h1  = to_candles(await fetch_or_load_candles(cli, "USOIL", "H1",  days_m5 + 40, refresh))
    oil_h4  = to_candles(await fetch_or_load_candles(cli, "USOIL", "H4",  days_m5 + 90, refresh))
    oil_d1  = to_candles(await fetch_or_load_candles(cli, "USOIL", "D1",  240, refresh))

    t_sim = time.time()
    x_m15_ts = [c.ts + 900 for c in xau_m15]
    x_h1_ts = [c.ts + 3600 for c in xau_h1]
    x_h4_ts = [c.ts + 14400 for c in xau_h4]
    x_d1_ts = [c.ts + 86400 for c in xau_d1]
    o_m15_ts = [c.ts + 900 for c in oil_m15]
    o_h1_ts = [c.ts + 3600 for c in oil_h1]
    o_h4_ts = [c.ts + 14400 for c in oil_h4]
    o_d1_ts = [c.ts + 86400 for c in oil_d1]

    results: Dict[str, Any] = {}
    all_raw: List[Dict[str, Any]] = []

    # 1. XAU Sniper M15
    b1: List[Dict[str, Any]] = []
    i = 65
    while i < len(xau_m15) - 2:
        bar = xau_m15[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        sig = evaluate_candles(
            xau_m15[i - 64: i + 1], equity_usd=100.0, max_lot=0.10, now_utc=dt,
            h4_candles=_causal_slice(xau_h4, x_h4_ts, bar.ts, 65),
            d1_candles=_causal_slice(xau_d1, x_d1_ts, bar.ts, 65),
        )
        if sig.get("signal") in ("BUY", "SELL"):
            ex_i, st, _, pr = _simulate_trade(
                xau_m15, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=96, use_ratchet=True,
            )
            b1.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
            i = ex_i + 2
        else:
            i += 1
    results["xau_sniper"] = {"raw": _summarize_trades(b1), "with_adaptive_guard": _apply_adaptive_replay("xau_sniper", b1)}
    all_raw.extend(b1)

    # 2. XAU London Scalper M5 (Phase 4: 09-11 UTC)
    b2: List[Dict[str, Any]] = []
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
                i = ex_i + 2
                continue
        i += 1
    results["xau_scalper"] = {"raw": _summarize_trades(b2), "with_adaptive_guard": _apply_adaptive_replay("xau_scalper", b2)}
    all_raw.extend(b2)

    # 3. XAU NY/Night M5 (Phase 4 Pruned Hours)
    b2b: List[Dict[str, Any]] = []
    i = 65
    while i < len(xau_m5) - 2:
        bar = xau_m5[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour in (13, 15, 16, 17, 18, 19, 20, 21, 23):
            sig = evaluate_xau_ny_night_m5(
                xau_m5[i - 64: i + 1],
                h4_candles=_causal_slice(xau_h4, x_h4_ts, bar.ts, 65),
                d1_candles=_causal_slice(xau_d1, x_d1_ts, bar.ts, 65),
                now_utc=dt,
            )
            if sig.get("signal") in ("BUY", "SELL"):
                ex_i, st, _, pr = _simulate_trade(
                    xau_m5, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), spread_cost=0.25, max_hold_bars=36, use_ratchet=False,
                )
                b2b.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
                i = ex_i + 2
                continue
        i += 1
    results["xau_ny_night"] = {"raw": _summarize_trades(b2b), "with_adaptive_guard": _apply_adaptive_replay("xau_ny_night", b2b)}
    all_raw.extend(b2b)

    # 4. USOIL FT M5
    b3: List[Dict[str, Any]] = []
    i = 65
    while i < len(oil_m5) - 2:
        bar = oil_m5[i]
        dt = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        if dt.hour in range(7, 21):
            sig = evaluate_usoil_ft_m5(
                oil_m5[i - 64: i + 1],
                m15_candles=_causal_slice(oil_m15, o_m15_ts, bar.ts, 65),
                h1_candles=_causal_slice(oil_h1, o_h1_ts, bar.ts, 65),
                h4_candles=_causal_slice(oil_h4, o_h4_ts, bar.ts, 65),
                d1_candles=_causal_slice(oil_d1, o_d1_ts, bar.ts, 65),
                now_utc=dt,
            )
            if sig.get("signal") in ("BUY", "SELL"):
                ex_i, st, _, pr = _simulate_trade(
                    oil_m5, i, sig["signal"], sig["price"], sig["sl"], sig["tp"],
                    float(sig["metrics"]["atr"]), spread_cost=0.05, max_hold_bars=36, use_ratchet=False,
                )
                b3.append({"ts": bar.ts, "side": sig["signal"], "status": st, "pnl_r": pr})
                i = ex_i + 2
                continue
        i += 1
    results["usoil_ft"] = {"raw": _summarize_trades(b3), "with_adaptive_guard": _apply_adaptive_replay("usoil_ft", b3)}
    all_raw.extend(b3)

    all_raw.sort(key=lambda x: x["ts"])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_sec": round(time.time() - t0, 2),
        "sim_only_sec": round(time.time() - t_sim, 2),
        "window_days": {"M15": days_m15, "M5": days_m5},
        "portfolio_raw": _summarize_trades(all_raw),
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
    print(f"PORTFOLIO: {p['trades']} trades | WR {p['win_rate']}% | PF {p['profit_factor']} | Net {p['net_r']:+.2f}R | MaxDD {p['max_dd_r']}R")
    for k, v in rep["bots"].items():
        r = v["raw"]
        print(f"  - {k:13s}: {r['trades']:3d} trades | WR {r['win_rate']:5.1f}% | PF {r['profit_factor']:4.2f} | Net {r['net_r']:+7.2f}R | MaxDD {r['max_dd_r']:5.2f}R")


if __name__ == "__main__":
    main()
