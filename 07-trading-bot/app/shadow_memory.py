"""Shadow Trade Memory & Live TP/SL Evaluator (SQLite WAL, ARM64 Native).

Records every qualifying AND filter-blocked trading setup (News Shield, S/R Guard,
H4/D1 filter, SCAN_ONLY mode) into `shadow_trades`, evaluates open shadows against
live cTrader M5 candles for TP / SL / Max-Hold expiration, and computes Win Rate,
Profit Factor, and Net R-Multiple per bot.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.quant_strategy import Candle, compute_ny_breakeven_sl, compute_ratchet_sl, compute_stagnation_sl


class ShadowMemory:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.init_table()

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def init_table(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shadow_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_ts INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    bot TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    tf TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    sl REAL NOT NULL,
                    tp REAL NOT NULL,
                    lot REAL NOT NULL,
                    decision TEXT NOT NULL,
                    reason TEXT,
                    metrics_json TEXT,
                    max_hold_min INTEGER NOT NULL DEFAULT 180,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    exit_price REAL,
                    pnl_r REAL DEFAULT 0.0,
                    resolved_at TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_shadow_status ON shadow_trades(status, symbol)"
            )

    def record_candidate(
        self,
        *,
        bot: str,
        symbol: str,
        tf: str,
        side: str,
        entry_price: float,
        sl: float,
        tp: float,
        lot: float,
        decision: str,
        reason: str,
        metrics: Optional[Dict[str, Any]] = None,
        max_hold_min: int = 180,
        dedup_minutes: int = 15,
    ) -> Optional[int]:
        """Insert a shadow trade unless an identical (bot, symbol, side) was logged within dedup_minutes."""
        if entry_price <= 0 or sl <= 0 or tp <= 0 or side.upper() not in ("BUY", "SELL"):
            return None
        now = datetime.now(timezone.utc)
        now_ts = int(now.timestamp())
        cutoff_ts = now_ts - dedup_minutes * 60
        with self._conn() as conn:
            dup = conn.execute(
                """
                SELECT id FROM shadow_trades
                WHERE bot = ? AND symbol = ? AND side = ? AND created_ts >= ?
                LIMIT 1
                """,
                (bot, symbol.upper(), side.upper(), cutoff_ts),
            ).fetchone()
            if dup:
                return None
            cur = conn.execute(
                """
                INSERT INTO shadow_trades (
                    created_ts, created_at, bot, symbol, tf, side,
                    entry_price, sl, tp, lot, decision, reason,
                    metrics_json, max_hold_min, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN')
                """,
                (
                    now_ts,
                    now.isoformat(timespec="seconds"),
                    bot,
                    symbol.upper(),
                    tf.upper(),
                    side.upper(),
                    round(float(entry_price), 3),
                    round(float(sl), 3),
                    round(float(tp), 3),
                    round(float(lot), 2),
                    decision,
                    reason[:240],
                    json.dumps(metrics or {}, ensure_ascii=False),
                    int(max_hold_min or 1440),
                ),
            )
            return int(cur.lastrowid)

    def evaluate_open_shadows(self, candles_by_symbol: Dict[str, List[Candle]]) -> List[Dict[str, Any]]:
        """Check all OPEN shadow trades against subsequent live M5 candles for TP / SL / Expiration."""
        resolved: List[Dict[str, Any]] = []
        now = datetime.now(timezone.utc)
        now_ts = int(now.timestamp())
        now_iso = now.isoformat(timespec="seconds")

        with self._conn() as conn:
            open_rows = conn.execute(
                "SELECT * FROM shadow_trades WHERE status = 'OPEN' ORDER BY id ASC"
            ).fetchall()

            for row in open_rows:
                sym = row["symbol"]
                bars = candles_by_symbol.get(sym, [])
                if not bars:
                    continue
                created_ts = int(row["created_ts"])
                bot_name = str(row["bot"] or "")
                side = row["side"].upper()
                entry = float(row["entry_price"])
                cur_sl = float(row["sl"])
                init_sl = cur_sl
                tp = float(row["tp"])
                risk_dist = abs(entry - init_sl)
                if risk_dist <= 1e-6:
                    continue
                row_atr = 0.0
                try:
                    row_atr = float(json.loads(row["metrics_json"] or "{}").get("atr") or 0.0)
                except Exception:
                    row_atr = 0.0
                max_hold_sec = int(row["max_hold_min"] or 1440) * 60
                stag_min = 120.0 if bot_name == "xau_sniper" else 60.0
                max_fav_atr = 0.0

                new_status: Optional[str] = None
                exit_price: Optional[float] = None
                pnl_r = 0.0

                for bar in bars:
                    if bar.ts < created_ts:
                        continue
                    if row_atr > 0:
                        fav = ((bar.high - entry) if side == "BUY" else (entry - bar.low)) / row_atr
                        if fav > max_fav_atr:
                            max_fav_atr = fav
                    if side == "BUY":
                        # Conservative tie-break: check SL before TP within same bar
                        if bar.low <= cur_sl:
                            exit_price = cur_sl
                            pnl_r = round((cur_sl - entry) / risk_dist, 2)
                            new_status = "WIN_TP" if pnl_r > 0 else "LOSS_SL"
                            break
                        if bar.high >= tp:
                            new_status = "WIN_TP"
                            exit_price = tp
                            pnl_r = round(abs(tp - entry) / risk_dist, 2)
                            break
                    else:
                        if bar.high >= cur_sl:
                            exit_price = cur_sl
                            pnl_r = round((entry - cur_sl) / risk_dist, 2)
                            new_status = "WIN_TP" if pnl_r > 0 else "LOSS_SL"
                            break
                        if bar.low <= tp:
                            new_status = "WIN_TP"
                            exit_price = tp
                            pnl_r = round(abs(entry - tp) / risk_dist, 2)
                            break

                    # Dynamic SL trailing + Alpha Half-Life Stagnation SL (mirrors live AUTO_DEMO & Backtest Lab 100%)
                    if row_atr > 0 and bar.ts > created_ts:
                        if bot_name == "xau_sniper":
                            nsl = compute_ratchet_sl(side, entry, bar.close, cur_sl, row_atr)
                            if nsl is not None:
                                cur_sl = nsl
                        elif bot_name == "xau_ny_night":
                            nsl = compute_ny_breakeven_sl(side, entry, bar.close, cur_sl, row_atr)
                            if nsl is not None:
                                cur_sl = nsl
                        bar_age_min = (bar.ts - created_ts) / 60.0
                        stag_sl = compute_stagnation_sl(side, entry, init_sl, cur_sl, max_fav_atr, bar_age_min, stag_min)
                        if stag_sl is not None:
                            cur_sl = stag_sl

                if new_status is None and (now_ts - created_ts) >= max_hold_sec:
                    last_close = float(bars[-1].close)
                    new_status = "EXPIRED"
                    exit_price = round(last_close, 3)
                    raw_diff = (last_close - entry) if side == "BUY" else (entry - last_close)
                    pnl_r = round(raw_diff / risk_dist, 2)

                if new_status is not None:
                    conn.execute(
                        """
                        UPDATE shadow_trades
                        SET status = ?, exit_price = ?, pnl_r = ?, resolved_at = ?
                        WHERE id = ?
                        """,
                        (new_status, exit_price, pnl_r, now_iso, row["id"]),
                    )
                    resolved.append({
                        "id": row["id"],
                        "bot": row["bot"],
                        "symbol": sym,
                        "side": side,
                        "decision": row["decision"],
                        "entry_price": entry,
                        "exit_price": exit_price,
                        "status": new_status,
                        "pnl_r": pnl_r,
                    })
        return resolved

    REAL_DECISIONS = ("SCAN_ONLY", "PASSED", "EXECUTED")

    def has_open_trade(self, bot: str) -> bool:
        """Return True if this bot already has an OPEN qualifying trade (prevents 15m spam in SCAN_ONLY)."""
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT id FROM shadow_trades
                WHERE bot = ? AND status = 'OPEN' AND decision IN ('SCAN_ONLY', 'PASSED', 'EXECUTED')
                LIMIT 1
                """,
                (bot,),
            ).fetchone()
        return row is not None

    def has_any_open_trade(self, symbol: str = "XAUUSD") -> bool:
        """Return True if ANY bot has an OPEN qualifying trade on `symbol` (Concurrent Exposure Guard)."""
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT id FROM shadow_trades
                WHERE symbol = ? AND status = 'OPEN' AND decision IN ('SCAN_ONLY', 'PASSED', 'EXECUTED')
                LIMIT 1
                """,
                (symbol.upper(),),
            ).fetchone()
        return row is not None

    def today_closed_pnl_r(self, now_utc: Optional[datetime] = None) -> float:
        """Return today's UTC realized R-multiple across qualifying trades (Daily Loss Circuit Breaker)."""
        day_prefix = (now_utc or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(pnl_r), 0.0) FROM shadow_trades
                WHERE status != 'OPEN'
                  AND decision IN ('SCAN_ONLY', 'PASSED', 'EXECUTED')
                  AND resolved_at LIKE ?
                """,
                (f"{day_prefix}%",),
            ).fetchone()
        return round(float(row[0] or 0.0), 2) if row else 0.0

    def active_drawdown_r(self) -> float:
        """Return current portfolio drawdown from equity peak in R-multiples (for Prado Drawdown Throttle)."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT pnl_r FROM shadow_trades
                WHERE status != 'OPEN' AND decision IN ('SCAN_ONLY', 'PASSED', 'EXECUTED')
                ORDER BY id ASC
                """
            ).fetchall()
        cum = peak = 0.0
        for r in rows:
            cum += float(r[0] or 0.0)
            if cum > peak:
                peak = cum
        return round(max(0.0, peak - cum), 2)

    def get_stats(self, recent_limit: int = 25) -> Dict[str, Any]:
        with self._conn() as conn:
            all_rows = conn.execute("SELECT * FROM shadow_trades ORDER BY id DESC").fetchall()

        rows = [r for r in all_rows if r["decision"] in self.REAL_DECISIONS]
        blocked_rows = [r for r in all_rows if r["decision"] not in self.REAL_DECISIONS]

        total = len(rows)
        open_cnt = wins = losses = expired = 0
        gross_win_r = gross_loss_r = net_r = 0.0
        per_bot: Dict[str, Dict[str, Any]] = {}

        for r in rows:
            bot = r["bot"]
            b = per_bot.setdefault(
                bot,
                {"bot": bot, "total": 0, "open": 0, "wins": 0, "losses": 0, "expired": 0, "win_rate": 0.0, "net_r": 0.0},
            )
            b["total"] += 1
            st = r["status"]
            pr = float(r["pnl_r"] or 0.0)
            if st == "OPEN":
                open_cnt += 1
                b["open"] += 1
            else:
                net_r += pr
                b["net_r"] = round(b["net_r"] + pr, 2)
                if st == "WIN_TP" or (st == "EXPIRED" and pr > 0):
                    wins += 1
                    b["wins"] += 1
                    gross_win_r += max(pr, 0.0)
                elif st == "LOSS_SL" or (st == "EXPIRED" and pr < 0):
                    losses += 1
                    b["losses"] += 1
                    gross_loss_r += abs(min(pr, 0.0))
                if st == "EXPIRED":
                    expired += 1
                    b["expired"] += 1

        closed = wins + losses
        win_rate = round((wins / closed) * 100.0, 1) if closed > 0 else 0.0
        if gross_loss_r > 0:
            pf = round(gross_win_r / gross_loss_r, 2)
        else:
            pf = round(gross_win_r, 2) if gross_win_r > 0 else 0.0

        for b in per_bot.values():
            bc = b["wins"] + b["losses"]
            b["win_rate"] = round((b["wins"] / bc) * 100.0, 1) if bc > 0 else 0.0

        saved_losses = sum(1 for r in blocked_rows if r["status"] != "OPEN" and float(r["pnl_r"] or 0.0) < 0)
        blocked_net_r = round(sum(float(r["pnl_r"] or 0.0) for r in blocked_rows if r["status"] != "OPEN"), 2)

        recent = [dict(r) for r in rows[:recent_limit]]
        return {
            "total": total,
            "open": open_cnt,
            "closed": closed,
            "wins": wins,
            "losses": losses,
            "expired": expired,
            "win_rate": win_rate,
            "profit_factor": pf,
            "net_r": round(net_r, 2),
            "blocked_stats": {
                "total": len(blocked_rows),
                "saved_losses": saved_losses,
                "net_r": blocked_net_r,
            },
            "per_bot": list(per_bot.values()),
            "recent": recent,
        }
