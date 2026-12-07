#!/usr/bin/env python3
"""
OrbitPi — Personal Morning Briefing Dashboard Pipeline (Module 1)
Follows PROJECT_BRIEF.md specifications:
- Configurable via config.yaml
- Market Indices + Watchlist via yfinance (period="5d")
- Multi-source RSS (Economy, Thai/World, Tech/AI) + Hacker News API Top Stories
- Social Pulse: X Thailand Top 10 (Trends24 -> GetDayTrends fallback) + Google Trends TH RSS
- Gemini AI (google-genai) categorized Thai bullet summary + resilient Fallback Mode
- Renders templates/index.html -> dist/index.html + dist/data.json (supports Phase 2 orbitpi_status)
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import feedparser
import requests
import yaml
import yfinance as yf
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, select_autoescape

BASE_DIR = Path(__file__).resolve().parent
BKK_TZ = timezone(timedelta(hours=7))
HTTP_TIMEOUT = 10
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "th-TH,th;q=0.9,en-US;q=0.8,en;q=0.7",
}


def load_config(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def fetch_ticker_list(items: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for item in items:
        sym = item["symbol"]
        try:
            hist = yf.Ticker(sym).history(period="5d")
            closes = hist["Close"].dropna() if hist is not None and "Close" in hist else []
            if len(closes) >= 2:
                last_close = float(closes.iloc[-1])
                prev_close = float(closes.iloc[-2])
                pct = ((last_close - prev_close) / prev_close) * 100.0 if prev_close else 0.0
                results.append({
                    **item,
                    "price": round(last_close, 2),
                    "change_pct": round(pct, 2),
                    "ok": True,
                })
                continue
            if len(closes) == 1:
                results.append({
                    **item,
                    "price": round(float(closes.iloc[-1]), 2),
                    "change_pct": 0.0,
                    "ok": True,
                })
                continue
        except Exception as exc:
            print(f"[WARN] Market ticker failed ({sym}): {exc}")
        results.append({**item, "price": None, "change_pct": 0.0, "ok": False})
    return results


def fetch_hacker_news_top(count: int = 4) -> List[Dict[str, str]]:
    stories: List[Dict[str, str]] = []
    if count <= 0:
        return stories
    try:
        ids_resp = requests.get(
            "https://hacker-news.firebaseio.com/v0/topstories.json",
            headers=HEADERS,
            timeout=HTTP_TIMEOUT,
        )
        ids_resp.raise_for_status()
        top_ids = ids_resp.json()[: count * 2]
        for sid in top_ids:
            item_resp = requests.get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                headers=HEADERS,
                timeout=HTTP_TIMEOUT,
            )
            if not item_resp.ok:
                continue
            data = item_resp.json() or {}
            title = (data.get("title") or "").strip()
            link = data.get("url") or f"https://news.ycombinator.com/item?id={sid}"
            if title:
                stories.append({"title": title, "link": link, "source": "Hacker News"})
            if len(stories) >= count:
                break
    except Exception as exc:
        print(f"[WARN] Hacker News API failed: {exc}")
    return stories


def fetch_rss_categories(cat_configs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    output_categories: List[Dict[str, Any]] = []
    for cat in cat_configs:
        max_items = int(cat.get("max_items", 6))
        collected: List[Dict[str, str]] = []
        seen_titles: set[str] = set()

        for feed_info in cat.get("feeds", []):
            fname = feed_info.get("name", "RSS")
            furl = feed_info.get("url", "")
            if not furl:
                continue
            try:
                resp = requests.get(furl, headers=HEADERS, timeout=HTTP_TIMEOUT)
                if not resp.ok:
                    continue
                parsed = feedparser.parse(resp.content)
                for entry in parsed.entries[:3]:
                    title = (entry.get("title") or "").strip()
                    link = (entry.get("link") or "#").strip()
                    norm = title.lower()
                    if title and norm not in seen_titles:
                        seen_titles.add(norm)
                        collected.append({"title": title, "link": link, "source": fname})
            except Exception as exc:
                print(f"[WARN] RSS source failed ({fname}): {exc}")

        hn_count = int(cat.get("hacker_news_top", 0))
        if hn_count > 0:
            for hn_item in fetch_hacker_news_top(hn_count):
                norm = hn_item["title"].lower()
                if norm not in seen_titles:
                    seen_titles.add(norm)
                    collected.append(hn_item)

        output_categories.append({
            "id": cat["id"],
            "title": cat["title"],
            "items": collected[:max_items],
        })
    return output_categories


def fetch_trends(trends_cfg: Dict[str, Any]) -> Dict[str, Any]:
    x_cfg = trends_cfg.get("x_thailand", {})
    x_max = int(x_cfg.get("max_items", 10))
    x_tags: List[str] = []
    x_source = "Unavailable"

    for src in x_cfg.get("sources", []):
        try:
            resp = requests.get(src["url"], headers=HEADERS, timeout=HTTP_TIMEOUT)
            if resp.ok:
                soup = BeautifulSoup(resp.content, "html.parser", from_encoding="utf-8")
                seen: set[str] = set()
                for anchor in soup.select(src["selector"]):
                    raw = anchor.get_text(strip=True)
                    try:
                        # Fix double-encoded UTF-8 mojibake (e.g. #à¹‚à¸...) if upstream served Latin-1
                        if "à¸" in raw or "à¹" in raw:
                            raw = raw.encode("latin-1").decode("utf-8")
                    except Exception:
                        pass
                    txt = raw.lstrip("#").strip()
                    if txt and txt.lower() not in seen:
                        seen.add(txt.lower())
                        x_tags.append(f"#{txt}" if not raw.startswith("#") else raw)
                    if len(x_tags) >= x_max:
                        break
                if x_tags:
                    x_source = src["name"]
                    break
        except Exception as exc:
            print(f"[WARN] X trend source failed ({src.get('name')}): {exc}")

    google_tags: List[str] = []
    g_cfg = trends_cfg.get("google_thailand_rss", {})
    g_url = g_cfg.get("url", "https://trends.google.com/trending/rss?geo=TH")
    g_max = int(g_cfg.get("max_items", 10))
    try:
        resp = requests.get(g_url, headers=HEADERS, timeout=HTTP_TIMEOUT)
        if resp.ok:
            parsed = feedparser.parse(resp.content)
            for entry in parsed.entries[:g_max]:
                title = (entry.get("title") or "").strip()
                if title and title not in google_tags:
                    google_tags.append(title)
    except Exception as exc:
        print(f"[WARN] Google Trends RSS failed: {exc}")

    return {
        "x_thailand": x_tags,
        "x_source": x_source,
        "google_thailand": google_tags,
    }


def build_fallback_summary(
    markets: Dict[str, List[Dict[str, Any]]],
    categories: List[Dict[str, Any]],
    trends: Dict[str, Any],
) -> Dict[str, Any]:
    """Grouped raw headlines & market snapshot when GEMINI_API_KEY is absent or fails."""
    sections: List[Dict[str, Any]] = []

    mkt_bullets = []
    for m in markets["indices"]:
        if m["ok"]:
            sign = "+" if m["change_pct"] >= 0 else ""
            mkt_bullets.append(f"{m['label']}: {m['price']:,.2f} {m['unit']} ({sign}{m['change_pct']:.2f}%)")
    if mkt_bullets:
        sections.append({"category": "ตลาดการเงิน & ทองคำ", "bullets": mkt_bullets})

    for cat in categories:
        if cat["items"]:
            sections.append({
                "id": cat["id"],
                "category": cat["title"],
                "bullets": [f"[{it['source']}] {it['title']}" for it in cat["items"][:2]],
            })

    top_social = (trends["x_thailand"][:4] + trends["google_thailand"][:3])[:6]
    if top_social:
        sections.append({"category": "เทรนด์โซเชียลไทย", "bullets": [", ".join(top_social)]})

    return {
        "is_ai": False,
        "model": "fallback",
        "headline": "สรุปพาดหัวข่าวและตลาดเช้านี้ (โหมดสำรองอัตโนมัติ — ยังไม่ได้เปิดใช้ Gemini API)",
        "sections": sections,
    }


def generate_executive_summary(
    markets: Dict[str, List[Dict[str, Any]]],
    categories: List[Dict[str, Any]],
    trends: Dict[str, Any],
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash"
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    if not api_key:
        return build_fallback_summary(markets, categories, trends)

    cat_spec = [{"id": c["id"], "category": c["title"]} for c in categories]
    prompt = (
        "คุณคือนักวิเคราะห์และบรรณาธิการข่าวส่วนตัวของระบบ OrbitPi "
        "จงคัดกรองข่าวซ้ำและสรุปประเด็นสำคัญเช้านี้เป็นภาษาไทยแบบกระชับ อ่านจบไว "
        "โดยต้องแยกสรุปให้ครบทุกหมวดตามรายการหมวดที่กำหนด (หมวดละ 2 ข้อสั้นๆ ตรงประเด็น) "
        "ตอบกลับเป็น JSON เท่านั้นตามโครงสร้างนี้:\n"
        '{"headline": "ประโยคสรุปภาพรวมเช้านี้ 1 ประโยค", '
        '"sections": [{"id": "id_ของหมวด", "category": "ชื่อหมวดตามที่กำหนด", "bullets": ["สรุปสั้นๆ ข้อ 1", "ข้อ 2"]}]}\n\n'
        f"Required Categories: {json.dumps(cat_spec, ensure_ascii=False)}\n"
        f"Markets: {json.dumps(markets, ensure_ascii=False)}\n"
        f"News: {json.dumps(categories, ensure_ascii=False)}\n"
        f"Trends: {json.dumps(trends, ensure_ascii=False)}"
    )

    from google import genai  # type: ignore

    client = genai.Client(api_key=api_key)
    for model_name in dict.fromkeys([primary_model, fallback_model]):
        try:
            resp = client.models.generate_content(model=model_name, contents=prompt)
            raw = (resp.text or "").strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            parsed = json.loads(raw.strip())
            if parsed.get("headline") and isinstance(parsed.get("sections"), list):
                return {
                    "is_ai": True,
                    "model": model_name,
                    "headline": parsed["headline"],
                    "sections": parsed["sections"],
                }
        except Exception as exc:
            print(f"[WARN] Gemini API error ({model_name}), trying next fallback: {exc}")

    return build_fallback_summary(markets, categories, trends)


def load_orbitpi_status() -> Optional[Dict[str, Any]]:
    """Optional Phase 2 cross-module status hook."""
    src = os.getenv("ORBITPI_STATUS_JSON", "").strip()
    if not src:
        return None
    try:
        if src.startswith(("http://", "https://")):
            r = requests.get(src, timeout=5)
            return r.json() if r.ok else None
        p = Path(src)
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] Could not load orbitpi_status: {exc}")
    return None


def main() -> None:
    cfg_path = Path(os.getenv("CONFIG_PATH", str(BASE_DIR / "config.yaml")))
    out_dir = Path(os.getenv("OUTPUT_DIR", str(BASE_DIR / "dist")))
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = load_config(cfg_path)
    now_ict = datetime.now(BKK_TZ).strftime("%d/%m/%Y %H:%M น. (ICT)")

    markets = {
        "indices": fetch_ticker_list(cfg.get("markets", {}).get("indices", [])),
        "watchlist": fetch_ticker_list(cfg.get("markets", {}).get("watchlist", [])),
    }
    categories = fetch_rss_categories(cfg.get("rss_categories", []))
    trends = fetch_trends(cfg.get("trends", {}))
    summary = generate_executive_summary(markets, categories, trends)
    orbitpi_status = load_orbitpi_status()

    payload: Dict[str, Any] = {
        "generated_at": now_ict,
        "markets": markets,
        "categories": categories,
        "trends": trends,
        "summary": summary,
        "orbitpi_status": orbitpi_status,
    }

    (out_dir / "data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    env = Environment(
        loader=FileSystemLoader(str(BASE_DIR / "templates")),
        autoescape=select_autoescape(["html", "xml"]),
    )
    html_out = env.get_template("index.html").render(**payload)
    (out_dir / "index.html").write_text(html_out, encoding="utf-8")
    print(f"[OK] Built {out_dir / 'index.html'} and {out_dir / 'data.json'} ({summary['model']})")


if __name__ == "__main__":
    main()
