"""Institutional Risk & Bet-Sizing Guards for OrbitPi 24/7 Gold Trading Bot."""
from dataclasses import dataclass
from typing import Optional


@dataclass
class RiskConfig:
    max_lot_size: float = 0.10
    max_daily_trades: int = 10
    max_daily_loss_usd: float = 15.0
    max_daily_loss_r: float = 2.0
    max_daily_loss_pct: float = 3.0


def compute_prado_risk_pct(
    base_risk_pct: float = 1.0,
    ai_prob_pct: Optional[float] = None,
    portfolio_dd_r: float = 0.0,
) -> float:
    """Marcos Lopez de Prado Meta-Label Confidence Bet-Sizing + Anti-Ruin Drawdown Throttle.

    - High AI confidence (>= 60%): 1.20x base risk
    - Marginal AI confidence (< 53%): 0.80x base risk
    - Active portfolio drawdown >= 3.5R: 0.60x throttle until recovery
    """
    mult = 1.0
    if ai_prob_pct is not None:
        if ai_prob_pct >= 60.0:
            mult = 1.20
        elif ai_prob_pct < 53.0:
            mult = 0.80
    if portfolio_dd_r >= 3.5:
        mult *= 0.60
    return round(max(0.30, min(1.50, base_risk_pct * mult)), 3)


def max_concurrent_positions(equity_usd: float) -> int:
    """Prevent correlated XAUUSD double-stacking on small accounts (< $500 -> max 1 open trade)."""
    return 1 if equity_usd < 500.0 else 2


def validate_signal(
    action: str,
    lot: float,
    price: float,
    sl: Optional[float],
    tp: Optional[float],
    today_trades: int,
    today_pnl: float,
    cfg: RiskConfig,
) -> Optional[str]:
    """Return error message if signal violates risk rules, otherwise None."""
    act = action.upper()
    if act not in {"BUY", "SELL", "CLOSE"}:
        return f"Unsupported action: {action}"
    if act == "CLOSE":
        return None
    if lot <= 0 or lot > cfg.max_lot_size:
        return f"Lot {lot} exceeds allowed range (0, {cfg.max_lot_size}]"
    if today_trades >= cfg.max_daily_trades:
        return f"Daily trade limit reached ({today_trades}/{cfg.max_daily_trades})"
    if today_pnl <= -abs(cfg.max_daily_loss_usd):
        return f"Daily max loss reached (${today_pnl:.2f} <= -${cfg.max_daily_loss_usd:.2f})"
    if sl is not None:
        if act == "BUY" and sl >= price:
            return "BUY stop-loss must be below entry price"
        if act == "SELL" and sl <= price:
            return "SELL stop-loss must be above entry price"
    if tp is not None:
        if act == "BUY" and tp <= price:
            return "BUY take-profit must be above entry price"
        if act == "SELL" and tp >= price:
            return "SELL take-profit must be below entry price"
    return None
