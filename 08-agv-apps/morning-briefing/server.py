"""Morning Briefing Web Server (ARM64): Serves static dist/ + live customizable Watchlist API."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Dict, List

import yaml
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from watchlist_catalog import (
    WATCHLIST_CATALOG,
    fetch_ticker_list,
    load_watchlist,
    render_html_from_data,
    sanitize_watchlist_items,
    save_watchlist,
)

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.getenv("CONFIG_PATH", str(BASE_DIR / "config.yaml")))
OUT_DIR = Path(os.getenv("OUTPUT_DIR", str(BASE_DIR / "dist")))

app = FastAPI(title="OrbitPi Morning Briefing & Watchlist", version="2.0.0")


class WatchlistItemIn(BaseModel):
    symbol: str
    label: str = ""
    unit: str = ""


class WatchlistUpdateIn(BaseModel):
    items: List[WatchlistItemIn]


def _load_cfg() -> Dict[str, Any]:
    if CONFIG_PATH.is_file():
        return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    return {}


def _sync_dist_quotes(quotes: List[Dict[str, Any]]) -> None:
    data_path = OUT_DIR / "data.json"
    if not data_path.is_file():
        return
    try:
        payload = json.loads(data_path.read_text(encoding="utf-8"))
        payload.setdefault("markets", {})["watchlist"] = quotes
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


@app.get("/api/watchlist")
def get_watchlist():
    cfg = _load_cfg()
    items = load_watchlist(cfg, OUT_DIR)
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


@app.put("/api/watchlist")
async def update_watchlist(body: WatchlistUpdateIn):
    raw_list = [it.model_dump() for it in body.items]
    saved = save_watchlist(raw_list, OUT_DIR)
    quotes = await asyncio.to_thread(fetch_ticker_list, saved)
    await asyncio.to_thread(_sync_dist_quotes, quotes)
    return {"ok": True, "items": saved, "watchlist": quotes}


@app.post("/api/watchlist/refresh")
async def refresh_watchlist():
    cfg = _load_cfg()
    items = load_watchlist(cfg, OUT_DIR)
    quotes = await asyncio.to_thread(fetch_ticker_list, items)
    await asyncio.to_thread(_sync_dist_quotes, quotes)
    return {"ok": True, "watchlist": quotes}


@app.get("/", response_class=HTMLResponse)
def index_page():
    idx = OUT_DIR / "index.html"
    if not idx.is_file():
        return HTMLResponse("<h1>Morning Briefing is generating...</h1>", status_code=200)
    return HTMLResponse(
        content=idx.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/{file_name}")
def static_asset(file_name: str):
    if file_name not in ("briefing.mp3", "data.json", "watchlist.json"):
        raise HTTPException(status_code=404, detail="Not found")
    fp = OUT_DIR / file_name
    if not fp.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    media = "audio/mpeg" if file_name.endswith(".mp3") else "application/json"
    return FileResponse(fp, media_type=media, headers={"Cache-Control": "no-cache"})
