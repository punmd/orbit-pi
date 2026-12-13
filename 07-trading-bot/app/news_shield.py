"""Lightweight Economic News Shield (ForexFactory JSON feed, cached in /tmp).

Protects XAUUSD (+/-15m around High/Medium USD events) and USOIL (+/-20m around
High/Medium USD + Crude Oil / EIA / OPEC / Inventories events).
Fails open gracefully if the external calendar feed is unreachable.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
CACHE_PATH = Path("/tmp/orbitpi_ff_calendar.json")
CACHE_TTL_SEC = 6 * 3600
OIL_KEYWORDS = ("crude", "oil", "eia", "opec", "inventories", "petroleum")


class NewsShield:
    def __init__(self) -> None:
        self._events: List[Dict[str, Any]] = []
        self._last_fetch: float = 0.0

    async def sync(self, force: bool = False) -> List[Dict[str, Any]]:
        now = time.time()
        if not force and self._events and (now - self._last_fetch) < CACHE_TTL_SEC:
            return self._events

        if not force and CACHE_PATH.is_file():
            try:
                age = now - CACHE_PATH.stat().st_mtime
                if age < CACHE_TTL_SEC:
                    self._events = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
                    self._last_fetch = now
                    return self._events
            except Exception:
                pass

        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(FF_URL, headers={"User-Agent": "OrbitPi-QuantBot/2.0"})
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, list):
                        self._events = data
                        self._last_fetch = now
                        try:
                            CACHE_PATH.write_text(json.dumps(data), encoding="utf-8")
                        except Exception:
                            pass
                        return self._events
        except Exception:
            pass
        return self._events

    def check_blocked(self, symbol: str = "XAUUSD", now_utc: Optional[datetime] = None) -> Dict[str, Any]:
        dt = now_utc or datetime.now(timezone.utc)
        is_oil = symbol.upper() in ("USOIL", "XTIUSD")
        buffer_min = 20 if is_oil else 15
        upcoming: Optional[Dict[str, Any]] = None
        min_delta: Optional[float] = None

        for ev in self._events:
            country = str(ev.get("country", "")).upper()
            impact = str(ev.get("impact", "")).lower()
            title = str(ev.get("title", ""))
            title_l = title.lower()

            relevant = False
            if country == "USD" and impact in ("high", "medium"):
                relevant = True
            elif is_oil and any(k in title_l for k in OIL_KEYWORDS):
                relevant = True
            if not relevant:
                continue

            raw_date = str(ev.get("date", ""))
            if not raw_date:
                continue
            try:
                ev_dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(timezone.utc)
            except Exception:
                continue

            diff_min = (ev_dt - dt).total_seconds() / 60.0
            if abs(diff_min) <= buffer_min:
                return {
                    "blocked": True,
                    "reason": f"News Shield ({title}, {impact.upper()}, {diff_min:+.0f}m)",
                    "event": {"title": title, "impact": impact, "diff_min": round(diff_min, 1)},
                }
            if diff_min > 0 and (min_delta is None or diff_min < min_delta):
                min_delta = diff_min
                upcoming = {"title": title, "impact": impact, "in_min": round(diff_min, 0)}

        return {"blocked": False, "reason": "Clear", "next_event": upcoming}
