"""Shared Watchlist catalog, persistence, and fast concurrent yfinance fetcher."""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List

import yfinance as yf
from jinja2 import Environment, FileSystemLoader, select_autoescape

BASE_DIR = Path(__file__).resolve().parent

WATCHLIST_CATALOG: List[Dict[str, Any]] = [
    {
        "group_id": "set_th",
        "group_name": "หุ้นไทย (SET)",
        "items": [
            {"symbol": "PTT.BK", "label": "PTT", "unit": "THB"},
            {"symbol": "DELTA.BK", "label": "DELTA", "unit": "THB"},
            {"symbol": "AOT.BK", "label": "AOT", "unit": "THB"},
            {"symbol": "CPALL.BK", "label": "CPALL", "unit": "THB"},
            {"symbol": "ADVANC.BK", "label": "ADVANC", "unit": "THB"},
            {"symbol": "KBANK.BK", "label": "KBANK", "unit": "THB"},
            {"symbol": "SCB.BK", "label": "SCB", "unit": "THB"},
            {"symbol": "BBL.BK", "label": "BBL", "unit": "THB"},
            {"symbol": "BDMS.BK", "label": "BDMS", "unit": "THB"},
            {"symbol": "GULF.BK", "label": "GULF", "unit": "THB"},
            {"symbol": "PTTEP.BK", "label": "PTTEP", "unit": "THB"},
            {"symbol": "SCC.BK", "label": "SCC", "unit": "THB"},
        ],
    },
    {
        "group_id": "us_tech",
        "group_name": "หุ้นสหรัฐฯ (US)",
        "items": [
            {"symbol": "NVDA", "label": "NVIDIA", "unit": "USD"},
            {"symbol": "AAPL", "label": "Apple", "unit": "USD"},
            {"symbol": "MSFT", "label": "Microsoft", "unit": "USD"},
            {"symbol": "GOOGL", "label": "Alphabet", "unit": "USD"},
            {"symbol": "AMZN", "label": "Amazon", "unit": "USD"},
            {"symbol": "META", "label": "Meta", "unit": "USD"},
            {"symbol": "TSLA", "label": "Tesla", "unit": "USD"},
            {"symbol": "AMD", "label": "AMD", "unit": "USD"},
        ],
    },
    {
        "group_id": "commodities",
        "group_name": "ทองคำ & น้ำมัน",
        "items": [
            {"symbol": "GC=F", "label": "Gold Futures", "unit": "USD"},
            {"symbol": "SI=F", "label": "Silver", "unit": "USD"},
            {"symbol": "CL=F", "label": "WTI Crude Oil", "unit": "USD"},
            {"symbol": "BZ=F", "label": "Brent Oil", "unit": "USD"},
        ],
    },
    {
        "group_id": "crypto",
        "group_name": "คริปโต (Crypto)",
        "items": [
            {"symbol": "BTC-USD", "label": "Bitcoin", "unit": "USD"},
            {"symbol": "ETH-USD", "label": "Ethereum", "unit": "USD"},
            {"symbol": "SOL-USD", "label": "Solana", "unit": "USD"},
            {"symbol": "BNB-USD", "label": "BNB", "unit": "USD"},
            {"symbol": "XRP-USD", "label": "XRP", "unit": "USD"},
        ],
    },
    {
        "group_id": "fx_indices",
        "group_name": "ค่าเงิน & ดัชนีโลก",
        "items": [
            {"symbol": "THB=X", "label": "USD / THB", "unit": "THB"},
            {"symbol": "EURTHB=X", "label": "EUR / THB", "unit": "THB"},
            {"symbol": "JPYTHB=X", "label": "JPY / THB", "unit": "THB"},
            {"symbol": "^SET.BK", "label": "SET Index", "unit": "pts"},
            {"symbol": "^GSPC", "label": "S&P 500", "unit": "pts"},
            {"symbol": "^IXIC", "label": "Nasdaq", "unit": "pts"},
        ],
    },
]

_CATALOG_BY_SYM: Dict[str, Dict[str, str]] = {
    it["symbol"].upper(): it
    for grp in WATCHLIST_CATALOG
    for it in grp["items"]
}


def sanitize_watchlist_items(raw_items: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Validate, normalize, and deduplicate user-selected watchlist tickers (max 45)."""
    cleaned: List[Dict[str, str]] = []
    seen: set[str] = set()
    for entry in raw_items[:45]:
        sym = re.sub(r"\s+", "", str(entry.get("symbol", "")).upper())
        if not sym or not re.match(r"^[A-Z0-9\.\-\^=]{1,20}$", sym) or sym in seen:
            continue
        seen.add(sym)
        preset = _CATALOG_BY_SYM.get(sym, {})
        label = str(entry.get("label") or preset.get("label") or sym).strip()[:32]
        default_unit = "THB" if sym.endswith(".BK") or "THB=X" in sym else ("pts" if sym.startswith("^") else "USD")
        unit = str(entry.get("unit") or preset.get("unit") or default_unit).strip()[:8]
        cleaned.append({"symbol": sym, "label": label, "unit": unit})
    return cleaned


def load_watchlist(cfg: Dict[str, Any], out_dir: Path) -> List[Dict[str, str]]:
    wl_file = out_dir / "watchlist.json"
    if wl_file.is_file():
        try:
            data = json.loads(wl_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return sanitize_watchlist_items(data)
        except Exception as exc:
            print(f"[WARN] Failed to read {wl_file}: {exc}")
    default_items = cfg.get("markets", {}).get("watchlist", [])
    return sanitize_watchlist_items(default_items)


def save_watchlist(items: List[Dict[str, Any]], out_dir: Path) -> List[Dict[str, str]]:
    cleaned = sanitize_watchlist_items(items)
    out_dir.mkdir(parents=True, exist_ok=True)
    wl_file = out_dir / "watchlist.json"
    tmp_file = out_dir / "watchlist.json.tmp"
    tmp_file.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_file.replace(wl_file)
    return cleaned


def _fetch_one_ticker(item: Dict[str, str]) -> Dict[str, Any]:
    sym = item["symbol"]
    try:
        hist = yf.Ticker(sym).history(period="5d")
        closes = hist["Close"].dropna() if hist is not None and "Close" in hist else []
        if len(closes) >= 2:
            last_close = float(closes.iloc[-1])
            prev_close = float(closes.iloc[-2])
            pct = ((last_close - prev_close) / prev_close) * 100.0 if prev_close else 0.0
            digits = 4 if last_close < 1.0 else 2
            return {
                **item,
                "price": round(last_close, digits),
                "change_pct": round(pct, 2),
                "ok": True,
            }
        if len(closes) == 1:
            last_close = float(closes.iloc[-1])
            digits = 4 if last_close < 1.0 else 2
            return {
                **item,
                "price": round(last_close, digits),
                "change_pct": 0.0,
                "ok": True,
            }
    except Exception as exc:
        print(f"[WARN] Market ticker failed ({sym}): {exc}")
    return {**item, "price": None, "change_pct": 0.0, "ok": False}


def fetch_ticker_list(items: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    if not items:
        return []
    workers = min(8, len(items))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_fetch_one_ticker, items))


def render_html_from_data(payload: Dict[str, Any], out_dir: Path, templates_dir: Path | None = None) -> None:
    tpl_dir = templates_dir or (BASE_DIR / "templates")
    env = Environment(loader=FileSystemLoader(str(tpl_dir)), autoescape=select_autoescape(["html", "xml"]))
    render_ctx = {**payload, "watchlist_catalog": payload.get("watchlist_catalog") or WATCHLIST_CATALOG}
    html_out = env.get_template("index.html").render(**render_ctx)
    (out_dir / "index.html").write_text(html_out, encoding="utf-8")
