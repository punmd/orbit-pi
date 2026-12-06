"""Risk management guards for OrbitPi 24/7 Gold Trading Bot."""
from dataclasses import dataclass
from typing import Optional


@dataclass
class RiskConfig:
    max_lot_size: float = 0.10
    max_daily_trades: int = 10
    max_daily_loss_usd: float = 100.0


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
