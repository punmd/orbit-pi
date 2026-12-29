"""Morning Briefing Web Server (ARM64): Serves static dist/ + live customizable Market & Watchlist API."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Dict, List

import yaml
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from watchlist_catalog import (
    WATCHLIST_CATALOG,
    fetch_ticker_list,
    load_tickers,
    render_html_from_data,
    sanitize_watchlist_items,
    save_tickers,
)

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.getenv("CONFIG_PATH", str(BASE_DIR / "config.yaml")))
OUT_DIR = Path(os.getenv("OUTPUT_DIR", str(BASE_DIR / "dist")))
VALID_KINDS = ("indices", "watchlist")

app = FastAPI(title="OrbitPi Morning Briefing & Markets", version="2.2.0")

FRAME_ANCESTORS_CSP = (
    "frame-ancestors 'self' http://100.114.148.34:8090 http://127.0.0.1:8090 "
    "http://localhost:8090 http://orbitpi:8090 https://*.ts.net"
)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Content-Security-Policy", FRAME_ANCESTORS_CSP)
    return resp


class TickerItemIn(BaseModel):
    symbol: str
    label: str = ""
    unit: str = ""


class TickerGroupUpdateIn(BaseModel):
    items: List[TickerItemIn]


def _load_cfg() -> Dict[str, Any]:
    if CONFIG_PATH.is_file():
        return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    return {}


def _sync_dist_markets(updates: Dict[str, List[Dict[str, Any]]]) -> None:
    data_path = OUT_DIR / "data.json"
    if not data_path.is_file():
        return
    try:
        payload = json.loads(data_path.read_text(encoding="utf-8"))
        mkts = payload.setdefault("markets", {})
        for k, v in updates.items():
            mkts[k] = v
        payload["watchlist_catalog"] = WATCHLIST_CATALOG
        tmp = OUT_DIR / "data.json.tmp"
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(data_path)
        render_html_from_data(payload, OUT_DIR, BASE_DIR / "templates")
    except Exception as exc:
        print(f"[WARN] Failed syncing dist HTML/data.json: {exc}")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/markets/all")
def get_all_markets():
    cfg = _load_cfg()
    return {
        "indices": load_tickers("indices", cfg, OUT_DIR),
        "watchlist": load_tickers("watchlist", cfg, OUT_DIR),
        "catalog": WATCHLIST_CATALOG,
    }


@app.get("/api/watchlist")
def get_watchlist():
    cfg = _load_cfg()
    items = load_tickers("watchlist", cfg, OUT_DIR)
    quotes: List[Dict[str, Any]] = []
    data_path = OUT_DIR / "data.json"
    if data_path.is_file():
        try:
            quotes = json.loads(data_path.read_text(encoding="utf-8")).get("markets", {}).get("watchlist", [])
        except Exception:
            pass
    return {"items": items, "catalog": WATCHLIST_CATALOG, "quotes": quotes}


@app.get("/api/watchlist/lookup")
async def lookup_symbol(symbol: str = Query(..., min_length=1, max_length=24)):
    cleaned = sanitize_watchlist_items([{"symbol": symbol}])
    if not cleaned:
        raise HTTPException(status_code=400, detail="รูปแบบรหัสสินทรัพย์ไม่ถูกต้อง")
    res = await asyncio.to_thread(fetch_ticker_list, cleaned)
    item = res[0]
    if not item.get("ok"):
        raise HTTPException(
            status_code=404,
            detail=f"ไม่พบรหัส {cleaned[0]['symbol']} บน Yahoo Finance (หุ้นไทยให้เติม .BK เช่น KBANK.BK)",
        )
    return {"ok": True, "item": item}


@app.put("/api/markets/{kind}")
async def update_market_group(kind: str, body: TickerGroupUpdateIn):
    if kind not in VALID_KINDS:
        raise HTTPException(status_code=400, detail="Invalid market group")
    saved = save_tickers(kind, [it.model_dump() for it in body.items], OUT_DIR)
    quotes = await asyncio.to_thread(fetch_ticker_list, saved)
    await asyncio.to_thread(_sync_dist_markets, {kind: quotes})
    return {"ok": True, "kind": kind, "items": saved, "quotes": quotes}


@app.put("/api/watchlist")
async def update_watchlist(body: TickerGroupUpdateIn):
    res = await update_market_group("watchlist", body)
    return {"ok": True, "items": res["items"], "watchlist": res["quotes"]}


@app.post("/api/markets/refresh")
async def refresh_markets(kind: str = Query(default="all")):
    cfg = _load_cfg()
    targets = VALID_KINDS if kind == "all" else (kind,)
    if any(t not in VALID_KINDS for t in targets):
        raise HTTPException(status_code=400, detail="Invalid market kind")
    updates: Dict[str, List[Dict[str, Any]]] = {}
    for t in targets:
        items = load_tickers(t, cfg, OUT_DIR)
        updates[t] = await asyncio.to_thread(fetch_ticker_list, items)
    await asyncio.to_thread(_sync_dist_markets, updates)
    return {"ok": True, **updates}


@app.post("/api/watchlist/refresh")
async def refresh_watchlist():
    res = await refresh_markets(kind="watchlist")
    return {"ok": True, "watchlist": res["watchlist"]}


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def index_page():
    idx = OUT_DIR / "index.html"
    if not idx.is_file():
        return HTMLResponse("<h1>Morning Briefing is generating...</h1>", status_code=200)
    return HTMLResponse(
        content=idx.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.api_route("/{file_name}", methods=["GET", "HEAD"])
def static_asset(file_name: str):
    if file_name not in ("briefing.mp3", "briefing.wav", "data.json", "watchlist.json", "indices.json"):
        raise HTTPException(status_code=404, detail="Not found")
    fp = OUT_DIR / file_name
    if not fp.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    media = "audio/wav" if file_name.endswith(".wav") else ("audio/mpeg" if file_name.endswith(".mp3") else "application/json")
    return FileResponse(fp, media_type=media, headers={"Cache-Control": "no-cache"})
