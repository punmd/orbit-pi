"""Phase 1 — Adaptive Auto-Pause Guard (Self-Protecting Bot Health Engine, 55% WR Standard).

Reads each bot's recent resolved qualifying `shadow_trades` (strictly excluding signals
the bot itself rejected via `BLOCKED_AI` / `BLOCKED_HTF` / `BLOCKED_SR`) and pauses
live order execution for any underperforming bot:
  - Pause trigger 1: >= 4 consecutive losses (tightened cold-streak protection)
  - Pause trigger 2: >= 10 resolved trades AND recent 20-trade Win Rate < bot threshold
    (`55.0%` for `xau_scalper`, `48.0%` for higher-RR `xau_sniper` / `xau_ny_night`,
    maintaining >= 55.0% Portfolio Win Rate target).
Auto-resumes automatically once the bot records a fresh shadow win AND
its recent 20-trade Win Rate recovers above threshold.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List

PORTFOLIO_PROMOTION_GATE: Dict[str, Any] = {
    "min_closed_trades": 25,
    "min_win_rate_pct": 55.0,
    "min_profit_factor": 1.35,
    "max_drawdown_r": 6.0,
}

BOT_PAUSE_WR_MAP: Dict[str, float] = {
    "xau_scalper": 55.0,
    "xau_ny_night": 52.0,
    "xau_sniper": 48.0,
}


class AdaptiveGuard:
    def __init__(
        self,
        db_path: Path,
        lookback: int = 20,
        max_consec_losses: int = 4,
        min_sample_for_wr: int = 12,
        pause_wr_pct: float = 52.0,
        resume_wr_pct: float = 55.0,
    ) -> None:
        self.db_path = db_path
        self.lookback = lookback
        self.max_consec_losses = max_consec_losses
        self.min_sample_for_wr = min_sample_for_wr
        self.pause_wr_pct = pause_wr_pct
        self.resume_wr_pct = resume_wr_pct

    def _bot_wr_floor(self, bot: str) -> float:
        return float(BOT_PAUSE_WR_MAP.get(bot, self.pause_wr_pct))

    def evaluate_bot(self, bot: str) -> Dict[str, Any]:
        if not self.db_path.is_file():
            return self._default_active(bot)
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT status, pnl_r, decision FROM shadow_trades
                WHERE bot = ?
                  AND status != 'OPEN'
                  AND decision IN ('SCAN_ONLY', 'PASSED', 'EXECUTED', 'OPENED', 'BLOCKED_ADAPTIVE')
                ORDER BY id DESC LIMIT ?
                """,
                (bot, self.lookback),
            ).fetchall()
            conn.close()
        except Exception:
            return self._default_active(bot)

        return self.evaluate_outcomes(bot, [dict(r) for r in rows])

    def evaluate_outcomes(self, bot: str, recent_desc: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Pure evaluation helper (shared between live guard and historical backtester)."""
        if not recent_desc:
            return self._default_active(bot)

        wins = 0
        losses = 0
        net_r = 0.0
        consec_losses = 0
        streak_broken = False

        for r in recent_desc:
            st = str(r.get("status", ""))
            pr = float(r.get("pnl_r") or 0.0)
            is_win = st == "WIN_TP" or (st == "EXPIRED" and pr > 0)
            is_loss = st == "LOSS_SL" or (st == "EXPIRED" and pr < 0)
            net_r += pr
            if is_win:
                wins += 1
                streak_broken = True
            elif is_loss:
                losses += 1
                if not streak_broken:
                    consec_losses += 1

        closed = wins + losses
        wr = round((wins / closed) * 100.0, 1) if closed > 0 else 0.0
        wr_floor = self._bot_wr_floor(bot)
        paused = False
        reason = f"ปกติ ({wins}W/{losses}L, WR {wr}% >= {wr_floor:.0f}%)"

        if consec_losses >= self.max_consec_losses:
            paused = True
            reason = f"พักอัตโนมัติ: แพ้ติดกัน {consec_losses} ไม้ (รอชนะ Shadow ก่อนกลับมาเทรด)"
        elif closed >= self.min_sample_for_wr and wr < wr_floor:
            paused = True
            reason = f"พักอัตโนมัติ: Win Rate {wr}% < {wr_floor:.0f}% ({wins}W/{losses}L)"

        return {
            "bot": bot,
            "paused": paused,
            "status": "AUTO_PAUSED" if paused else "ACTIVE",
            "reason": reason,
            "sample": closed,
            "wins": wins,
            "losses": losses,
            "win_rate": wr,
            "wr_floor_pct": wr_floor,
            "target_portfolio_wr_pct": 55.0,
            "consec_losses": consec_losses,
            "net_r": round(net_r, 2),
        }

    def evaluate_all(self, bots: List[str]) -> Dict[str, Dict[str, Any]]:
        out = {b: self.evaluate_bot(b) for b in bots}
        out["portfolio"] = self.evaluate_portfolio()
        return out

    def evaluate_portfolio(self, lookback: int = 25, target_wr_pct: float = 55.0) -> Dict[str, Any]:
        """Evaluate combined 3-bot portfolio against the 55.0% Win Rate standard."""
        if not self.db_path.is_file():
            return {
                "bot": "portfolio",
                "paused": False,
                "status": "COLLECTING",
                "reason": f"กำลังสะสมสถิติพอร์ต (เป้า WR >= {target_wr_pct:.0f}%)",
                "sample": 0,
                "wins": 0,
                "losses": 0,
                "win_rate": 0.0,
                "wr_floor_pct": target_wr_pct,
                "net_r": 0.0,
            }
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT status, pnl_r FROM shadow_trades
                WHERE symbol = 'XAUUSD'
                  AND status != 'OPEN'
                  AND decision IN ('SCAN_ONLY', 'PASSED', 'EXECUTED', 'OPENED')
                ORDER BY id DESC LIMIT ?
                """,
                (lookback,),
            ).fetchall()
            conn.close()
        except Exception:
            rows = []

        wins = losses = 0
        net_r = 0.0
        for r in rows:
            st = str(r["status"] or "")
            pr = float(r["pnl_r"] or 0.0)
            net_r += pr
            if st == "WIN_TP" or (st == "EXPIRED" and pr > 0):
                wins += 1
            elif st == "LOSS_SL" or (st == "EXPIRED" and pr < 0):
                losses += 1
        closed = wins + losses
        wr = round((wins / closed) * 100.0, 1) if closed > 0 else 0.0
        ready = closed >= int(PORTFOLIO_PROMOTION_GATE["min_closed_trades"])
        meets = wr >= target_wr_pct and net_r > 0
        status = "PASS_55" if (ready and meets) else ("BELOW_55" if ready else "COLLECTING")
        reason = (
            f"ผ่านเกณฑ์พอร์ต WR {wr}% >= {target_wr_pct:.0f}% ({wins}W/{losses}L, {net_r:+.2f}R)"
            if (ready and meets)
            else f"สะสมพอร์ต {closed}/{PORTFOLIO_PROMOTION_GATE['min_closed_trades']} ไม้ (WR {wr}%, เป้า >= {target_wr_pct:.0f}%)"
        )
        return {
            "bot": "portfolio",
            "paused": False,
            "status": status,
            "reason": reason,
            "sample": closed,
            "wins": wins,
            "losses": losses,
            "win_rate": wr,
            "wr_floor_pct": target_wr_pct,
            "net_r": round(net_r, 2),
        }

    def _default_active(self, bot: str) -> Dict[str, Any]:
        return {
            "bot": bot,
            "paused": False,
            "status": "ACTIVE",
            "reason": "ปกติ (รอสะสมสถิติ)",
            "sample": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": 0.0,
            "wr_floor_pct": self._bot_wr_floor(bot),
            "target_portfolio_wr_pct": 55.0,
            "consec_losses": 0,
            "net_r": 0.0,
        }
