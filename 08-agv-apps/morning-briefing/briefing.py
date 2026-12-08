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

import asyncio
import json
import os
import re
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


def _clean_summary(raw_html: str, max_len: int = 200) -> str:
    if not raw_html:
        return ""
    text = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)
    text = re.sub(r"\s*The post\s+.*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[…\]|\[\.\.\.\]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rsplit(" ", 1)[0].strip() + "…"
    return text


def _trigrams(text: str) -> set[str]:
    clean = re.sub(r"\s+-\s+[^-]+$", "", text).lower()
    clean = re.sub(r"[^\w\u0e00-\u0e7f]", "", clean)
    if len(clean) < 3:
        return {clean} if clean else set()
    return {clean[i : i + 3] for i in range(len(clean) - 2)}


def _is_near_duplicate(title: str, seen_trigrams: List[set[str]], threshold: float = 0.48) -> bool:
    grams = _trigrams(title)
    if not grams:
        return True
    for prev in seen_trigrams:
        union = len(grams | prev)
        if union and (len(grams & prev) / union) >= threshold:
            return True
    return False


def fetch_rss_categories(cat_configs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Fetch RSS feeds with summary snippets, near-duplicate filtering, and true Round-Robin selection."""
    output_categories: List[Dict[str, Any]] = []
    for cat in cat_configs:
        max_items = int(cat.get("max_items", 6))
        buckets: List[List[Dict[str, str]]] = []
        seen_titles: set[str] = set()
        seen_trigrams: List[set[str]] = []

        for feed_info in cat.get("feeds", []):
            fname = feed_info.get("name", "RSS")
            furl = feed_info.get("url", "")
            if not furl:
                continue
            bucket: List[Dict[str, str]] = []
            try:
                resp = requests.get(furl, headers=HEADERS, timeout=HTTP_TIMEOUT)
                if not resp.ok:
                    continue
                parsed = feedparser.parse(resp.content)
                for entry in parsed.entries[:6]:
                    title = (entry.get("title") or "").strip()
                    link = (entry.get("link") or "#").strip()
                    norm = title.lower()
                    if not title or norm in seen_titles or _is_near_duplicate(title, seen_trigrams):
                        continue
                    seen_titles.add(norm)
                    seen_trigrams.append(_trigrams(title))
                    raw_sum = entry.get("summary") or entry.get("description") or ""
                    bucket.append({
                        "title": title,
                        "link": link,
                        "source": fname,
                        "summary": _clean_summary(raw_sum, max_len=200),
                    })
                    if len(bucket) >= 3:
                        break
            except Exception as exc:
                print(f"[WARN] RSS source failed ({fname}): {exc}")
            if bucket:
                buckets.append(bucket)

        hn_count = int(cat.get("hacker_news_top", 0))
        if hn_count > 0:
            hn_bucket: List[Dict[str, str]] = []
            for hn_item in fetch_hacker_news_top(hn_count):
                norm = hn_item["title"].lower()
                if norm not in seen_titles and not _is_near_duplicate(hn_item["title"], seen_trigrams):
                    seen_titles.add(norm)
                    seen_trigrams.append(_trigrams(hn_item["title"]))
                    hn_bucket.append({**hn_item, "summary": ""})
            if hn_bucket:
                buckets.append(hn_bucket)

        # Round-Robin interleave across all active feeds so every source is represented
        collected: List[Dict[str, str]] = []
        round_idx = 0
        while len(collected) < max_items:
            added_in_round = False
            for b in buckets:
                if round_idx < len(b):
                    collected.append(b[round_idx])
                    added_in_round = True
                    if len(collected) >= max_items:
                        break
            if not added_in_round:
                break
            round_idx += 1

        output_categories.append({
            "id": cat["id"],
            "title": cat["title"],
            "items": collected,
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


def _normalize_for_speech(text: str) -> str:
    """Make Thai/English headlines & symbols sound natural when read aloud by TTS."""
    t = text
    replacements = [
        ("S&P 500", "เอสแอนด์พี ห้าร้อย"),
        ("SET Index", "ดัชนีเซ็ต"),
        ("Gold Futures", "ราคาทองคำโลก"),
        ("USD / THB", "ค่าเงินบาทต่อดอลลาร์"),
        ("Bitcoin", "บิตคอยน์"),
        ("XAUUSD", "ทองคำสปอต"),
        ("USD", "ดอลลาร์"),
        ("THB", "บาท"),
        ("&", " และ "),
        ("%", " เปอร์เซ็นต์"),
        ("↓", ""),
        ("•", " "),
        ("#", ""),
    ]
    for src, dst in replacements:
        t = t.replace(src, dst)
    t = re.sub(r"\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\$\s*([0-9][0-9,\.]*)", r"\1 ดอลลาร์", t)
    t = re.sub(r"\+([0-9])", r"บวก \1", t)
    t = re.sub(r"(?<!\S)-([0-9])", r"ลบ \1", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def build_voice_script(
    markets: Dict[str, List[Dict[str, Any]]],
    sections: List[Dict[str, Any]],
    headline: str = "",
) -> str:
    parts: List[str] = ["สวัสดีครับ ขอต้อนรับเข้าสู่สรุปข่าวเช้า ออร์บิทพาย ประจำวันนี้ครับ."]
    if headline and "โหมดสำรอง" not in headline:
        parts.append(f"ภาพรวมเช้านี้ {_normalize_for_speech(headline)}.")

    mkt_bits = []
    for m in markets.get("indices", []):
        if m.get("ok"):
            pct = float(m.get("change_pct") or 0.0)
            direction = "ปรับตัวขึ้น" if pct > 0 else ("ปรับตัวลดลง" if pct < 0 else "ทรงตัว")
            mkt_bits.append(f"{m['label']} อยู่ที่ {m['price']:,.0f} {m['unit']} {direction} {abs(pct):.2f} เปอร์เซ็นต์")
    if mkt_bits:
        parts.append("เริ่มต้นที่ความเคลื่อนไหวตลาดการเงิน " + " , ".join(mkt_bits[:4]) + ".")

    for sec in sections:
        cat = sec.get("category", "")
        if "ตลาดการเงิน" in cat or "เทรนด์โซเชียล" in cat:
            continue
        bullets = sec.get("bullets") or []
        if bullets:
            joined = " และ ".join(_normalize_for_speech(b) for b in bullets[:2])
            parts.append(f"ด้าน{_normalize_for_speech(cat)} {joined}.")

    parts.append("สามารถกดเลือกอ่านข่าวฉบับเต็มแยกตามหมวดหมู่ด้านล่างได้เลยครับ.")
    return _normalize_for_speech(" ".join(parts))


def _parse_summary_json(raw_text: str) -> Optional[Dict[str, Any]]:
    raw = (raw_text or "").strip()
    if "```" in raw:
        parts = raw.split("```")
        if len(parts) >= 2:
            raw = parts[1].lstrip()
            if raw.lower().startswith("json"):
                raw = raw[4:].lstrip()
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        return None
    parsed = json.loads(raw[start : end + 1])
    if parsed.get("headline") and isinstance(parsed.get("sections"), list):
        return parsed
    return None


def _call_openrouter_summary(prompt: str) -> Optional[Dict[str, Any]]:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    model = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free").strip()
    if not api_key or not model:
        return None
    try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://orbitpi.local",
                "X-Title": "OrbitPi Morning Briefing",
            },
            json={"model": model, "messages": [{"role": "user", "content": prompt}]},
            timeout=25,
        )
        resp.raise_for_status()
        parsed = _parse_summary_json(resp.json()["choices"][0]["message"]["content"] or "")
        if parsed:
            return {"model": model, "parsed": parsed}
    except Exception as exc:
        print(f"[WARN] OpenRouter summary fallback failed ({model}): {exc}")
    return None


def build_fallback_summary(
    markets: Dict[str, List[Dict[str, Any]]],
    categories: List[Dict[str, Any]],
    trends: Dict[str, Any],
) -> Dict[str, Any]:
    """Grouped raw headlines & market snapshot when AI providers are unavailable."""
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

    headline = "สรุปพาดหัวข่าวและตลาดเช้านี้ (โหมดสำรองอัตโนมัติ)"
    return {
        "is_ai": False,
        "model": "fallback",
        "headline": headline,
        "sections": sections,
        "voice_script": build_voice_script(markets, sections, headline),
    }


def generate_executive_summary(
    markets: Dict[str, List[Dict[str, Any]]],
    categories: List[Dict[str, Any]],
    trends: Dict[str, Any],
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash"
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

    cat_spec = [{"id": c["id"], "category": c["title"]} for c in categories]
    compact_news = [
        {
            "id": c["id"],
            "title": c["title"],
            "items": [
                {
                    "source": it["source"],
                    "title": it["title"],
                    "summary": it.get("summary", ""),
                }
                for it in c["items"]
            ],
        }
        for c in categories
    ]

    prompt = (
        "คุณคือบรรณาธิการข่าวและผู้ประกาศข่าวส่วนตัวของระบบ OrbitPi "
        "จงอ่านทั้งพาดหัว (title) และเนื้อหาย่อ (summary) ของทุกสำนักข่าว แล้วสรุปเป็นภาษาไทยที่ถูกต้อง แม่นยำ และกระชับ "
        "โดยต้องแยกสรุปให้ครบทุกหมวดตามรายการหมวดที่กำหนด (หมวดละ 2 ข้อสั้นๆ ตรงประเด็น) "
        "พร้อมสร้าง voice_script เป็นบทพูดอ่านข่าวเช้าความยาวประมาณ 45 วินาที ภาษาพูดลื่นไหลเป็นธรรมชาติเหมือนผู้ประกาศข่าว "
        "(ขึ้นต้นด้วย 'สวัสดีครับ สรุปข่าวเช้าออร์บิทพายวันนี้...' และสะกดหน่วย/สัญลักษณ์เป็นคำอ่านภาษาไทยทั้งหมด ห้ามใส่ %, $, +, -, (), [], #) "
        "ตอบกลับเป็น JSON เท่านั้นตามโครงสร้างนี้:\n"
        '{"headline": "ประโยคสรุปภาพรวมเช้านี้ 1 ประโยค", '
        '"sections": [{"id": "id_ของหมวด", "category": "ชื่อหมวดตามที่กำหนด", "bullets": ["สรุปสั้นๆ ข้อ 1", "ข้อ 2"]}], '
        '"voice_script": "บทพูดอ่านข่าวภาษาไทยที่เป็นธรรมชาติ..."}\n\n'
        f"Required Categories: {json.dumps(cat_spec, ensure_ascii=False)}\n"
        f"Markets: {json.dumps(markets, ensure_ascii=False)}\n"
        f"News: {json.dumps(compact_news, ensure_ascii=False)}\n"
        f"Trends: {json.dumps(trends, ensure_ascii=False)}"
    )

    if api_key:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key)
        for model_name in dict.fromkeys([primary_model, fallback_model]):
            try:
                resp = client.models.generate_content(model=model_name, contents=prompt)
                parsed = _parse_summary_json(resp.text or "")
                if parsed:
                    vscript = _normalize_for_speech(parsed.get("voice_script") or "") or build_voice_script(
                        markets, parsed["sections"], parsed["headline"]
                    )
                    return {
                        "is_ai": True,
                        "model": model_name,
                        "headline": parsed["headline"],
                        "sections": parsed["sections"],
                        "voice_script": vscript,
                    }
            except Exception as exc:
                print(f"[WARN] Gemini API error ({model_name}), trying next fallback: {exc}")

    or_res = _call_openrouter_summary(prompt)
    if or_res:
        parsed = or_res["parsed"]
        vscript = _normalize_for_speech(parsed.get("voice_script") or "") or build_voice_script(
            markets, parsed["sections"], parsed["headline"]
        )
        return {
            "is_ai": True,
            "model": or_res["model"],
            "headline": parsed["headline"],
            "sections": parsed["sections"],
            "voice_script": vscript,
        }

    return build_fallback_summary(markets, categories, trends)


def synthesize_audio(voice_script: str, out_path: Path) -> bool:
    """Render natural neural Thai speech MP3 using Microsoft Edge TTS (free, zero API key)."""
    if not voice_script.strip():
        return False
    voice = os.getenv("TTS_VOICE", "th-TH-NiwatNeural").strip() or "th-TH-NiwatNeural"
    try:
        import edge_tts  # type: ignore

        async def _save() -> None:
            comm = edge_tts.Communicate(voice_script, voice=voice, rate="+4%")
            await asyncio.wait_for(comm.save(str(out_path)), timeout=25.0)

        asyncio.run(_save())
        ok = out_path.is_file() and out_path.stat().st_size > 1024
        if ok:
            print(f"[OK] Synthesized Neural TTS audio: {out_path} ({voice})")
        return ok
    except Exception as exc:
        print(f"[WARN] edge-tts failed (browser TTS fallback will be used): {exc}")
        return False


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
    now_bkk = datetime.now(BKK_TZ).strftime("%d/%m/%Y %H:%M น.")

    markets = {
        "indices": fetch_ticker_list(cfg.get("markets", {}).get("indices", [])),
        "watchlist": fetch_ticker_list(cfg.get("markets", {}).get("watchlist", [])),
    }
    categories = fetch_rss_categories(cfg.get("rss_categories", []))
    trends = fetch_trends(cfg.get("trends", {}))
    summary = generate_executive_summary(markets, categories, trends)
    has_audio = synthesize_audio(summary.get("voice_script", ""), out_dir / "briefing.mp3")
    summary["has_audio"] = has_audio
    orbitpi_status = load_orbitpi_status()

    payload: Dict[str, Any] = {
        "generated_at": now_bkk,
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
