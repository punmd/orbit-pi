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
from bs4 import BeautifulSoup

from watchlist_catalog import (
    WATCHLIST_CATALOG,
    fetch_ticker_list,
    load_tickers,
    render_html_from_data,
)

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
                for entry in parsed.entries[:10]:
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
                    if len(bucket) >= 5:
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


_TH_DIGITS = ("", "หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า")
_TH_UNITS = ("", "สิบ", "ร้อย", "พัน", "หมื่น", "แสน")


def _thai_under_million(n: int) -> str:
    if n == 0:
        return ""
    s = str(n)
    length = len(s)
    out: List[str] = []
    for idx, ch in enumerate(s):
        d = int(ch)
        if d == 0:
            continue
        pos = length - idx - 1
        if pos == 1:
            if d == 1:
                out.append("สิบ")
            elif d == 2:
                out.append("ยี่สิบ")
            else:
                out.append(_TH_DIGITS[d] + "สิบ")
        elif pos == 0:
            if d == 1 and length > 1:
                out.append("เอ็ด")
            else:
                out.append(_TH_DIGITS[d])
        else:
            out.append(_TH_DIGITS[d] + _TH_UNITS[pos])
    return "".join(out)


def _thai_broadcast_number(raw: str) -> str:
    """Convert large Arabic integers (e.g. 3915000000000, 540000, 6,800,000,000) to natural Thai anchor speech."""
    clean = raw.replace(",", "").strip()
    if not clean.isdigit():
        return raw
    # Preserve short numbers (<= 3 digits) and calendar years (1900-2100, 2400-2650)
    if len(clean) <= 3:
        return clean
    val = int(clean)
    if len(clean) == 4 and ((1900 <= val <= 2100) or (2400 <= val <= 2650)):
        return clean
    if val >= 1_000_000_000_000:
        # News-anchor concise trillion form: e.g. 3.92 ล้านล้าน
        tri = val / 1_000_000_000_000
        if tri == int(tri):
            return f"{_thai_under_million(int(tri))}ล้านล้าน"
        tri_s = f"{tri:.2f}".rstrip("0").rstrip(".")
        return f"{tri_s} ล้านล้าน"
    if val >= 1_000_000:
        millions, rem = divmod(val, 1_000_000)
        head = _thai_under_million(millions) + "ล้าน" if millions < 1_000_000 else f"{millions:,} ล้าน"
        if rem == 0:
            return head
        # Broadcast anchor rounds tiny remainders on multi-million numbers cleanly
        if val >= 100_000_000 and rem < 100_000:
            return head
        return head + _thai_under_million(rem)
    return _thai_under_million(val)


# Strip stray foreign-script LLM token leaks (e.g. Hebrew/Arabic/Cyrillic inside Thai words)
_ALLOWED_TEXT_RE = re.compile(r"[^\u0E00-\u0E7F\x20-\x7E\n\r\t\u2010-\u2027\u2030-\u205E\u0E3F]+")


def _strip_stray_scripts(text: str) -> str:
    return _ALLOWED_TEXT_RE.sub("", text or "")


def _normalize_for_speech(text: str) -> str:
    """Clean symbols/abbreviations and convert large integers into natural Thai news-anchor speech."""
    t = _strip_stray_scripts(text)
    replacements = [
        ("OrbitPi", "ออร์บิทพาย"),
        ("S&P 500", "เอสแอนด์พี 500"),
        ("SET Index", "ดัชนีเซ็ต"),
        ("Gold Futures", "ราคาทองคำโลก"),
        ("USD / THB", "ค่าเงินบาทต่อดอลลาร์"),
        ("Bitcoin", "บิตคอยน์"),
        ("XAUUSD", "ทองคำสปอต"),
        ("USD", "ดอลลาร์"),
        ("THB", "บาท"),
        ("ครม.", "คณะรัฐมนตรี "),
        ("รมว.", "รัฐมนตรีว่าการ"),
        ("รมช.", "รัฐมนตรีช่วยว่าการ"),
        ("ธปท.", "ธนาคารแห่งประเทศไทย "),
        ("ฯลฯ", "เป็นต้น"),
        ("&", " และ "),
        ("%", " เปอร์เซ็นต์"),
        ("ดูข่าวเต็ม", ""),
        ("↓", ""),
        ("•", " "),
        ("#", ""),
    ]
    for src, dst in replacements:
        t = t.replace(src, dst)
    t = re.sub(r"(?<![A-Za-z])AI(?![A-Za-z])", "เอไอ", t)
    t = re.sub(r"(?<!\S)ตร\.", "ตำรวจ", t)
    t = re.sub(r"\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\$\s*([0-9][0-9,\.]*)", r"\1 ดอลลาร์", t)
    t = re.sub(r"\+([0-9])", r"บวก \1", t)
    t = re.sub(r"(?<!\S)-([0-9])", r"ลบ \1", t)
    # Convert standalone integers (not decimals, not phone/code patterns with hyphens) to natural Thai words
    t = re.sub(
        r"(?<![0-9\.\-/])(\d{1,3}(?:,\d{3})+|\d{4,})(?![0-9\.\-/])",
        lambda m: _thai_broadcast_number(m.group(1)),
        t,
    )
    # Preserve linebreaks as natural pause cues while collapsing horizontal spaces
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _round_word_from_edition(edition: Optional[Dict[str, str]] = None) -> str:
    ed_key = (edition or {}).get("key", "")
    if ed_key == "morning":
        return "เช้า"
    if ed_key == "afternoon":
        return "บ่าย"
    if ed_key == "evening":
        return "ค่ำ"
    now_hr = datetime.now(BKK_TZ).hour
    if 11 <= now_hr < 17:
        return "บ่าย"
    if now_hr >= 17 or now_hr < 4:
        return "ค่ำ"
    return "เช้า"


def build_voice_chapters(
    markets: Dict[str, List[Dict[str, Any]]],
    sections: List[Dict[str, Any]],
    headline: str = "",
    edition: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Build structured conversational Thai male broadcast chapters for every news section."""
    chapters: List[Dict[str, Any]] = []
    round_word = _round_word_from_edition(edition)

    intro_lines = [f"สวัสดีตอน{round_word}ครับ ขอต้อนรับเข้าสู่สรุปข่าวรอบ{round_word} ออร์บิทพาย ครับ"]
    if headline and "โหมดสำรอง" not in headline:
        intro_lines.append(f"ประเด็นสำคัญรอบนี้ {_normalize_for_speech(headline)} ครับ")

    chapters.append({
        "id": "intro",
        "title": "เปิดข่าวเด่น",
        "text": _normalize_for_speech("\n".join(intro_lines)),
    })

    transitions = {
        "thai_news": "มาเริ่มกันที่ข่าวในประเทศครับ",
        "world_news": "ขยับไปดูสถานการณ์ต่างประเทศกันบ้างครับ",
        "economy": "ส่วนด้านเศรษฐกิจและการลงทุนครับ",
        "us_semi": "ข้ามมาดูฝั่งตลาดชิปและหุ้นสหรัฐฯ ครับ",
        "gold_crypto": "มาติดตามความเคลื่อนไหวราคาทองคำและคริปโตกันต่อครับ",
        "tech_ai": "ทางด้านเทคโนโลยีและปัญญาประดิษฐ์ครับ",
        "sports_ent": "ปิดท้ายกันที่ข่าวกีฬาและบันเทิงครับ",
    }

    news_sections = [
        sec for sec in sections
        if "ตลาดการเงิน" not in sec.get("category", "") and "เทรนด์โซเชียล" not in sec.get("category", "")
        and (sec.get("bullets") or [])
    ]
    for idx, sec in enumerate(news_sections):
        cid = sec.get("id") or f"sec_{idx}"
        cat = sec.get("category", "")
        lead = transitions.get(cid, f"ต่อกันที่ด้าน{_normalize_for_speech(cat)}ครับ")
        body_lines = [_normalize_for_speech(b) for b in sec["bullets"][:3] if b.strip()]
        if idx == len(news_sections) - 1:
            body_lines.append(
                f"ทั้งหมดนี้คือสรุปข่าวรอบ{round_word}จาก ออร์บิทพาย ครับ ขอบคุณที่ติดตามรับฟัง สวัสดีครับ"
            )
        chapters.append({
            "id": cid,
            "title": cat,
            "text": _normalize_for_speech(lead + "\n" + "\n".join(body_lines)),
        })

    return chapters


def chapters_to_script(chapters: List[Dict[str, Any]]) -> str:
    return "\n\n".join(ch.get("text", "") for ch in chapters if ch.get("text"))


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


def _call_nvidia_summary(prompt: str) -> Optional[Dict[str, Any]]:
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    base_url = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").strip().rstrip("/")
    model = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b").strip()
    if not api_key or not model:
        return None
    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
                "max_tokens": 2200,
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=12,
        )
        resp.raise_for_status()
        parsed = _parse_summary_json(resp.json()["choices"][0]["message"]["content"] or "")
        if parsed:
            return {"model": f"nvidia/{model.split('/')[-1]}", "parsed": parsed}
    except Exception as exc:
        print(f"[WARN] NVIDIA NIM summary failed ({model}), falling back to next provider: {exc}")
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
            timeout=15,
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
    edition: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Grouped raw headlines & market snapshot when AI providers are unavailable."""
    round_word = _round_word_from_edition(edition)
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

    headline = f"สรุปพาดหัวข่าวและตลาดรอบ{round_word} (โหมดสำรองอัตโนมัติ)"
    chapters = build_voice_chapters(markets, sections, headline, edition=edition)
    return {
        "is_ai": False,
        "model": "fallback",
        "headline": headline,
        "sections": sections,
        "voice_chapters": chapters,
        "voice_script": chapters_to_script(chapters),
    }


def generate_executive_summary(
    markets: Dict[str, List[Dict[str, Any]]],
    categories: List[Dict[str, Any]],
    trends: Dict[str, Any],
    edition: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash"
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    round_word = _round_word_from_edition(edition)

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
        f"คุณคือบรรณาธิการบริหารและผู้ประกาศข่าวชายมืออาชีพทางโทรทัศน์ของระบบ OrbitPi (กำลังจัดรายการสรุปข่าวรอบ{round_word}) "
        "จงอ่านทั้งพาดหัว (title) และเนื้อหาย่อ (summary) ของทุกสำนักข่าว แล้วสรุปเป็นภาษาไทยที่ถูกต้อง แม่นยำ และอ่านง่าย "
        "โดยในส่วน sections ต้องแยกสรุปให้ครบทุกหมวดตามรายการหมวดที่กำหนด (หมวดละ 2-3 ข้อสั้นๆ ตรงประเด็น ใช้ตัวเลขอารบิก เช่น 60,550 บาท, 1.24% ห้ามเขียนตัวเลขเป็นตัวหนังสือเด็ดขาด) "
        "พร้อมสร้างบทพูดอ่านข่าว voice_chapters สำหรับผู้ประกาศข่าวชายเล่าออกอากาศให้เป็นธรรมชาติเหมือนมนุษย์เล่าข่าวทีวีจริงๆ ตามกฎเหล็กนี้:\n"
        f"1. ใช้สรรพนามและคำลงท้ายของผู้ประกาศข่าวชาย ('ครับ') อย่างสุภาพ นุ่มนวล พอดีเป็นธรรมชาติ และทักทายตรงตามเวลาจริงคือ 'รอบ{round_word}' เท่านั้น (ห้ามพูดผิดเวลาเป็นข่าวเช้าหากเป็นรอบบ่ายหรือค่ำ)\n"
        "2. บท 'intro' (title: 'เปิดข่าวเด่น') ให้กล่าวทักทายผู้ฟังและเกริ่นไฮไลต์ข่าวใหญ่ที่สุดของรอบนี้ 1-2 เรื่องอย่างน่าติดตาม ห้ามท่องตัวเลขตารางดัชนีตลาดหุ้นรายตัว (เช่น S&P 500 กี่จุด SET กี่จุด Bitcoin กี่ดอลลาร์) ซ้ำซ้อน เพราะผู้ชมมองเห็นการ์ดตัวเลขบนหน้าจออยู่แล้ว\n"
        "3. เรียบเรียงเนื้อหาในแต่ละหมวดเป็นภาษาพูดของผู้ประกาศข่าวที่เชื่อมประโยคลื่นไหลต่อเนื่องกัน (เช่น 'มาเริ่มกันที่...', 'ขยับไปดูฝั่ง...', 'ส่วนประเด็น...', 'ปิดท้ายกันที่...') ห้ามพูดแบบท่องหัวข้อบูลเล็ตแข็งๆ และจบหมวดสุดท้ายด้วยการกล่าวลาผู้ฟังอย่างอบอุ่น\n"
        "4. ในบทพูดให้ใช้ตัวเลขอารบิกปกติ เว้นบรรทัด \\n ระหว่างประโยคเพื่อจังหวะหยุดหายใจตามธรรมชาติ ไม่ต้องใส่สัญลักษณ์ %, $, +, -, [], # แต่ใช้คำพูดว่า เปอร์เซ็นต์ ดอลลาร์ บาท บวก ลบ แทน และสะกดคำทับศัพท์หรือชื่อเฉพาะให้อ่านออกเสียงง่ายชัดเจน\n"
        "ตอบกลับเป็น JSON เท่านั้นตามโครงสร้างนี้:\n"
        f'{{"headline": "ประโยคสรุปภาพรวมข่าวเด่นรอบ{round_word} 1 ประโยค", '
        '"sections": [{"id": "id_ของหมวด", "category": "ชื่อหมวดตามที่กำหนด", "bullets": ["สรุปสั้นๆ ข้อ 1", "ข้อ 2"]}], '
        f'"voice_chapters": [{{"id": "intro", "title": "เปิดข่าวเด่น", "text": "สวัสดีตอน{round_word}ครับ ขอต้อนรับเข้าสู่สรุปข่าวรอบ{round_word} ออร์บิทพาย ครับ\\nประเด็นใหญ่ที่ต้องจับตารอบนี้..."}}, {{"id": "thai_news", "title": "ข่าวไทย", "text": "มาเริ่มกันที่ข่าวในประเทศครับ..."}}]}}\n'
        "หมายเหตุ: ใน voice_chapters ต้องขึ้นต้นด้วย intro ตามด้วยทุกหมวดใน Required Categories ครบทั้ง 7 หมวด\n\n"
        f"Required Categories: {json.dumps(cat_spec, ensure_ascii=False)}\n"
        f"News: {json.dumps(compact_news, ensure_ascii=False)}\n"
        f"Trends: {json.dumps(trends, ensure_ascii=False)}"
    )

    def _finalize_ai_result(model_used: str, parsed: Dict[str, Any]) -> Dict[str, Any]:
        fallback_chs = build_voice_chapters(markets, parsed["sections"], parsed["headline"], edition=edition)
        cat_title_map: Dict[str, str] = {"intro": "เปิดข่าวเด่น"}
        for c in categories:
            cat_title_map[c["id"]] = c["title"]
        for sec in parsed.get("sections", []):
            if sec.get("id") and sec.get("category"):
                cat_title_map.setdefault(str(sec["id"]), str(sec["category"]))

        raw_chs = parsed.get("voice_chapters")
        if isinstance(raw_chs, list) and len(raw_chs) >= 3:
            chapters: List[Dict[str, Any]] = []
            for ch in raw_chs:
                txt = _normalize_for_speech(str(ch.get("text") or ""))
                if not txt:
                    continue
                cid = str(ch.get("id") or f"ch_{len(chapters)}")
                raw_title = str(ch.get("title") or "").strip()
                mapped_title = cat_title_map.get(cid, "")
                if cid == "intro":
                    title = "เปิดข่าวเด่น"
                else:
                    title = raw_title if (raw_title and raw_title != "ข่าวเด่น") else (mapped_title or "ข่าวเด่น")
                chapters.append({
                    "id": cid,
                    "title": title,
                    "text": txt,
                })
            # Guarantee sign-off & coverage if short
            if len(chapters) < 3:
                chapters = fallback_chs
            elif not any(k in chapters[-1]["text"] for k in ("จบการรายงาน", "ขอให้เป็นวันที่ดี", "ขอบคุณที่ติดตาม", "สวัสดีครับ")):
                chapters[-1]["text"] = (
                    chapters[-1]["text"]
                    + f"\nทั้งหมดนี้คือสรุปข่าวรอบ{round_word}จาก ออร์บิทพาย ครับ ขอบคุณที่ติดตามรับฟัง สวัสดีครับ"
                )
        else:
            chapters = fallback_chs
        return {
            "is_ai": True,
            "model": model_used,
            "headline": parsed["headline"],
            "sections": parsed["sections"],
            "voice_chapters": chapters,
            "voice_script": chapters_to_script(chapters),
        }

    if api_key:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key)
        for model_name in dict.fromkeys([primary_model, fallback_model]):
            try:
                resp = client.models.generate_content(model=model_name, contents=prompt)
                parsed = _parse_summary_json(resp.text or "")
                if parsed:
                    return _finalize_ai_result(model_name, parsed)
            except Exception as exc:
                print(f"[WARN] Gemini API error ({model_name}), trying next fallback: {exc}")

    nv_res = _call_nvidia_summary(prompt)
    if nv_res:
        return _finalize_ai_result(nv_res["model"], nv_res["parsed"])

    or_res = _call_openrouter_summary(prompt)
    if or_res:
        return _finalize_ai_result(or_res["model"], or_res["parsed"])

    return build_fallback_summary(markets, categories, trends, edition=edition)


# MPEG-2 Layer III 24kHz 48kbps Mono silent frame = 144 bytes = 24 ms exact
_SILENT_MP3_FRAME = bytes.fromhex("fff364c4") + b"\x00" * 140
_MP3_BYTES_PER_SEC = 6000.0

_MALE_ANCHOR_DIRECTOR_NOTES = (
    "Audio Profile: ผู้ประกาศข่าวชายมืออาชีพชาวไทย วัย 35 ปี น้ำเสียงทุ้มนุ่ม สุขุม น่าเชื่อถือ "
    "(Professional Thai male television news anchor, warm natural baritone).\n"
    "Director's Notes: อ่านออกเสียงภาษาไทยให้เป็นธรรมชาติเหมือนมนุษย์ผู้ประกาศข่าวโทรทัศน์เล่าข่าวให้ผู้ชมฟังจริงๆ "
    "จังหวะจะโคนลื่นไหล เว้นวรรคหายใจระหว่างย่อหน้าตามธรรมชาติ เน้นคำสำคัญอย่างพอดี ทอดเสียงท้ายประโยคอย่างนุ่มนวล ไม่เกร็ง ไม่เป็นหุ่นยนต์:\n\n"
)


def _synthesize_gemini_tts(
    chapters: List[Dict[str, Any]],
    wav_path: Path,
) -> tuple[bool, float, List[Dict[str, Any]]]:
    """Primary TTS: Gemini 2.5 Flash Preview TTS (Male TV news anchor, 2-batch chunked to prevent timeouts)."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not chapters:
        return False, 0.0, chapters

    import base64
    import io
    import time
    import wave

    valid_chapters = [ch for ch in chapters if (ch.get("text") or "").strip()]
    if not valid_chapters:
        return False, 0.0, chapters

    model = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts").strip() or "gemini-2.5-flash-preview-tts"
    primary_voice = os.getenv("GEMINI_TTS_VOICE", "Algenib").strip() or "Algenib"
    fallback_voice = os.getenv("GEMINI_TTS_FALLBACK_VOICE", "Orus").strip() or "Orus"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    # Split into 2 balanced batches (<= 4 chapters/batch, ~20-25s each) so long 3-min broadcasts never hit HTTP timeout
    batch_size = max(1, (len(valid_chapters) + 1) // 2)
    batches: List[List[Dict[str, Any]]] = [
        valid_chapters[i : i + batch_size] for i in range(0, len(valid_chapters), batch_size)
    ]

    sample_rate = 24000
    stitched_pcm = bytearray()
    timed: List[Dict[str, Any]] = []
    voice_used = primary_voice

    try:
        for b_idx, batch in enumerate(batches):
            batch_texts = [(ch.get("text") or "").strip() for ch in batch]
            batch_prompt = _MALE_ANCHOR_DIRECTOR_NOTES + "\n\n".join(batch_texts)
            batch_pcm: Optional[bytes] = None

            for attempt, candidate_voice in enumerate((voice_used, fallback_voice)):
                payload = {
                    "contents": [{"parts": [{"text": batch_prompt}]}],
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {
                            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": candidate_voice}}
                        },
                    },
                }
                try:
                    r = requests.post(url, json=payload, timeout=95)
                    if r.status_code == 429:
                        print(f"[WARN] Gemini TTS quota reached (HTTP 429): {r.text[:160]}")
                        return False, 0.0, chapters
                    if not r.ok:
                        print(
                            f"[WARN] Gemini TTS batch {b_idx + 1}/{len(batches)} HTTP {r.status_code} "
                            f"({candidate_voice}): {r.text[:160]}"
                        )
                        if attempt == 0 and candidate_voice != fallback_voice:
                            time.sleep(1.0)
                            continue
                        return False, 0.0, chapters

                    part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
                    raw_pcm = base64.b64decode(part["data"])
                    if len(raw_pcm) < 4800:
                        if attempt == 0 and candidate_voice != fallback_voice:
                            continue
                        return False, 0.0, chapters

                    mime = str(part.get("mimeType") or "")
                    m_rate = re.search(r"rate=(\d+)", mime)
                    if m_rate and b_idx == 0:
                        sample_rate = int(m_rate.group(1))

                    batch_pcm = raw_pcm
                    voice_used = candidate_voice
                    break
                except Exception as exc:
                    print(
                        f"[WARN] Gemini TTS batch {b_idx + 1}/{len(batches)} attempt {attempt + 1} "
                        f"({candidate_voice}) error: {exc}"
                    )
                    if attempt == 0:
                        time.sleep(1.0)
                        continue
                    return False, 0.0, chapters

            if not batch_pcm:
                return False, 0.0, chapters

            bytes_per_sec = float(sample_rate * 2)
            batch_start_sec = len(stitched_pcm) / bytes_per_sec
            batch_dur_sec = len(batch_pcm) / bytes_per_sec
            stitched_pcm.extend(batch_pcm)

            # Anchor chapter timestamps within this exact batch duration
            lens = [max(1, len((ch.get("text") or "").strip())) for ch in batch]
            total_chars = float(sum(lens))
            cur = batch_start_sec
            for ch, ln in zip(batch, lens):
                dur_ch = batch_dur_sec * (ln / total_chars)
                timed.append({**ch, "start_sec": round(cur, 2), "end_sec": round(cur + dur_ch, 2)})
                cur += dur_ch

            if b_idx < len(batches) - 1:
                # Insert exact 650ms studio breath pause (16-bit mono PCM silence) between batches
                pause_samples = int(sample_rate * 0.65)
                stitched_pcm.extend(b"\x00\x00" * pause_samples)
                time.sleep(0.6)

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(bytes(stitched_pcm))

        tmp = wav_path.with_suffix(".wav.tmp")
        tmp.write_bytes(buf.getvalue())
        tmp.replace(wav_path)
        total_sec = round(len(stitched_pcm) / float(sample_rate * 2), 1)
        print(
            f"[OK] Synthesized Gemini Male Anchor Broadcast: {wav_path} "
            f"({model}/{voice_used}, {total_sec}s, {len(timed)} chapters, {len(batches)} batches)"
        )
        return True, total_sec, timed
    except Exception as exc:
        print(f"[WARN] Gemini TTS failed (falling back to edge-tts NiwatNeural): {exc}")
        return False, 0.0, chapters


def synthesize_audio_chapters(
    chapters: List[Dict[str, Any]],
    out_path: Path,
) -> tuple[bool, float, List[Dict[str, Any]], str, str]:
    """Synthesize natural Thai male broadcast audio: Gemini Male Anchor -> edge-tts NiwatNeural fallback."""
    if not chapters:
        return False, 0.0, chapters, "briefing.mp3", "none"
    if os.getenv("GEMINI_TTS_ENABLED", "true").lower() in ("true", "1", "yes"):
        wav_path = out_path.with_suffix(".wav")
        ok_g, dur_g, timed_g = _synthesize_gemini_tts(chapters, wav_path)
        if ok_g:
            return True, dur_g, timed_g, wav_path.name, "gemini-tts"

    voice = os.getenv("TTS_VOICE", "th-TH-NiwatNeural").strip() or "th-TH-NiwatNeural"
    pause_frames = _SILENT_MP3_FRAME * 27  # 27 * 24ms = 648ms natural breath pause

    try:
        import edge_tts  # type: ignore

        async def _synth_all() -> tuple[bytearray, List[Dict[str, Any]]]:
            stitched = bytearray()
            timed: List[Dict[str, Any]] = []
            for idx, ch in enumerate(chapters):
                text = (ch.get("text") or "").strip()
                if not text:
                    continue
                seg_bytes = bytearray()
                for attempt in range(3):
                    try:
                        seg_bytes.clear()
                        rate_arg = "-2%" if attempt < 2 else "+0%"
                        comm = edge_tts.Communicate(text, voice=voice, rate=rate_arg)
                        async for chunk in comm.stream():
                            if chunk["type"] == "audio":
                                seg_bytes.extend(chunk["data"])
                        if len(seg_bytes) > 0:
                            break
                    except Exception as exc:
                        if attempt == 2:
                            raise exc
                        await asyncio.sleep(1.0 * (attempt + 1))

                start_sec = round(len(stitched) / _MP3_BYTES_PER_SEC, 2)
                stitched.extend(seg_bytes)
                end_sec = round(len(stitched) / _MP3_BYTES_PER_SEC, 2)
                timed.append({**ch, "start_sec": start_sec, "end_sec": end_sec})

                if idx < len(chapters) - 1:
                    stitched.extend(pause_frames)
            return stitched, timed

        async def _synth_main() -> tuple[bytearray, List[Dict[str, Any]]]:
            async with asyncio.timeout(90.0):
                return await _synth_all()

        audio_bytes, timed_chapters = asyncio.run(_synth_main())
        if len(audio_bytes) < 2048 or not timed_chapters:
            return False, 0.0, chapters, out_path.name, "none"

        tmp = out_path.with_suffix(".mp3.tmp")
        tmp.write_bytes(audio_bytes)
        tmp.replace(out_path)
        total_sec = round(len(audio_bytes) / _MP3_BYTES_PER_SEC, 1)
        print(f"[OK] Synthesized paced Male Neural Broadcast: {out_path} ({voice}, {total_sec}s, {len(timed_chapters)} chapters)")
        return True, total_sec, timed_chapters, out_path.name, "edge-tts"
    except Exception as exc:
        print(f"[WARN] edge-tts chapter synthesis failed (browser male TTS fallback ready): {exc}")
        return False, 0.0, chapters, out_path.name, "none"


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


def detect_edition(now_dt: datetime) -> Dict[str, str]:
    """Return time-of-day edition metadata (Morning 06:25 / Afternoon 14:00 / Evening Pre-US 19:45)."""
    override = os.getenv("BRIEFING_EDITION", "").strip().lower()
    h = now_dt.hour
    key = override if override in ("morning", "afternoon", "evening") else (
        "morning" if 5 <= h < 12 else ("afternoon" if 12 <= h < 17 else "evening")
    )
    editions = {
        "morning": {
            "key": "morning",
            "kicker": "OrbitPi • Morning Digest",
            "title": "สรุปข่าวและตลาดเช้านี้",
            "badge": "สรุปข่าวเช้า & เสียงอ่าน",
            "greeting": "สวัสดีตอนเช้าครับ",
            "emoji": "🌅",
            "label": "รอบเช้า",
        },
        "afternoon": {
            "key": "afternoon",
            "kicker": "OrbitPi • Afternoon Digest",
            "title": "สรุปข่าวบ่าย & ตลาดเอเชีย",
            "badge": "สรุปข่าวบ่าย & เสียงอ่าน",
            "greeting": "สวัสดีตอนบ่ายครับ",
            "emoji": "☀️",
            "label": "รอบบ่าย",
        },
        "evening": {
            "key": "evening",
            "kicker": "OrbitPi • Evening Pre-US Digest",
            "title": "สรุปข่าวค่ำ & Pre-US Market",
            "badge": "สรุปข่าวค่ำ & เสียงอ่าน",
            "greeting": "สวัสดีตอนค่ำครับ",
            "emoji": "🌆",
            "label": "รอบค่ำ Pre-US",
        },
    }
    return editions[key]


def send_telegram_briefing(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Push a Bloomberg / Financial Juice style HTML digest with Inline Keyboard to Telegram News topic."""
    import html as _html

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    topic_id = os.getenv("TELEGRAM_TOPIC_BRIEFING", "2").strip()
    web_url = os.getenv("BRIEFING_WEB_URL", "http://100.114.148.34:8090/").strip()
    if not token or not chat_id:
        return {"ok": False, "skipped": True, "reason": "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set"}

    ed = payload.get("edition") or detect_edition(datetime.now(BKK_TZ))
    summary = payload.get("summary") or {}
    indices = (payload.get("markets") or {}).get("indices") or []
    gen_at = _html.escape(str(payload.get("generated_at") or ""))
    headline = _html.escape(str(summary.get("headline") or ""))
    audio_sec = int(round(float(summary.get("audio_duration_sec") or 0)))

    # Monospaced aligned Market Tape (Bloomberg Terminal style)
    tape_rows: List[str] = []
    for m in indices[:5]:
        if m.get("ok"):
            lbl = str(m.get("label") or "")[:12].ljust(12)
            px = f"{float(m['price']):,.2f}".rjust(10)
            pct = float(m.get("change_pct") or 0.0)
            mark = "▲" if pct >= 0 else "▼"
            tape_rows.append(f"{lbl} {px}  {mark} {pct:+.2f}%")

    lines = [
        f"{ed['emoji']} <b>ORBITPI • {ed['label'].upper()}</b>",
        f"<i>{_html.escape(ed['title'])} • {gen_at}</i>",
        "",
        f"<blockquote><b>{headline}</b></blockquote>",
    ]
    if tape_rows:
        lines.extend([
            "",
            "<b>MARKET TAPE</b>",
            "<pre>" + _html.escape("\n".join(tape_rows)) + "</pre>",
        ])

    # Curated Top Takeaways (Investment-first priority)
    secs = summary.get("sections") or []
    priority_ids = ("us_semi", "economy", "gold_crypto", "thai_news", "world_news", "tech_ai")
    ordered_secs = sorted(
        secs,
        key=lambda s: priority_ids.index(s.get("id")) if s.get("id") in priority_ids else 99,
    )
    takeaways: List[str] = []
    for sec in ordered_secs[:5]:
        bullets = sec.get("bullets") or []
        if not bullets:
            continue
        cat_name = _html.escape(str(sec.get("category") or ""))
        b0 = _html.escape(str(bullets[0])[:175])
        takeaways.append(f"▪️ <b>{cat_name}</b> — {b0}")

    if takeaways:
        lines.extend(["", "<b>KEY TAKEAWAYS</b>", *takeaways])

    audio_tag = f"🎧 เสียงอ่านพร้อมฟัง ({audio_sec} วินาที)" if audio_sec > 0 else "📰 อ่านข่าวเต็มบน OrbitPi"
    lines.extend([
        "",
        f"<i>{audio_tag}</i>",
    ])

    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "🎧 ฟังเสียง & อ่านข่าวเต็ม ↗", "url": web_url},
                {"text": "🗺️ Finviz Map ↗", "url": "https://finviz.com/map.ashx?t=sec"},
            ]
        ]
    }

    body: Dict[str, Any] = {
        "chat_id": chat_id,
        "text": "\n".join(lines)[:3950],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": reply_markup,
    }
    if topic_id.isdigit():
        body["message_thread_id"] = int(topic_id)

    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json=body,
            timeout=10,
        )
        data = r.json()
        if data.get("ok"):
            print(f"[OK] Sent Telegram Briefing to chat={chat_id} topic={topic_id}")
        else:
            print(f"[WARN] Telegram Briefing API error: {data}")
        return data
    except Exception as exc:
        print(f"[WARN] Telegram Briefing push failed: {exc}")
        return {"ok": False, "error": str(exc)}


def main() -> None:
    cfg_path = Path(os.getenv("CONFIG_PATH", str(BASE_DIR / "config.yaml")))
    out_dir = Path(os.getenv("OUTPUT_DIR", str(BASE_DIR / "dist")))
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = load_config(cfg_path)
    now_dt = datetime.now(BKK_TZ)
    now_bkk = now_dt.strftime("%d/%m/%Y %H:%M น.")
    edition = detect_edition(now_dt)

    indices_items = load_tickers("indices", cfg, out_dir)
    watchlist_items = load_tickers("watchlist", cfg, out_dir)
    markets = {
        "indices": fetch_ticker_list(indices_items),
        "watchlist": fetch_ticker_list(watchlist_items),
    }
    categories = fetch_rss_categories(cfg.get("rss_categories", []))
    trends = fetch_trends(cfg.get("trends", {}))
    summary = generate_executive_summary(markets, categories, trends, edition=edition)
    has_audio, audio_dur, timed_chapters, audio_file, audio_provider = synthesize_audio_chapters(
        summary.get("voice_chapters", []), out_dir / "briefing.mp3"
    )
    summary["audio_file"] = audio_file
    summary["audio_provider"] = audio_provider
    summary["has_audio"] = has_audio
    summary["audio_duration_sec"] = audio_dur
    summary["voice_chapters"] = timed_chapters
    orbitpi_status = load_orbitpi_status()

    payload: Dict[str, Any] = {
        "generated_at": now_bkk,
        "edition": edition,
        "markets": markets,
        "categories": categories,
        "trends": trends,
        "summary": summary,
        "orbitpi_status": orbitpi_status,
        "watchlist_catalog": WATCHLIST_CATALOG,
    }

    (out_dir / "data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    render_html_from_data(payload, out_dir, BASE_DIR / "templates")
    print(f"[OK] Built {out_dir / 'index.html'} and {out_dir / 'data.json'} ({summary['model']}, {edition['key']})")
    send_telegram_briefing(payload)


if __name__ == "__main__":
    main()
