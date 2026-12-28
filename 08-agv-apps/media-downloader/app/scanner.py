import base64
import html
import json
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urljoin, urlparse, urlsplit, urlunsplit

import requests
import yt_dlp

try:
    from curl_cffi import requests as curl_requests
except Exception:
    curl_requests = None

# Prevent yt-dlp from auto-switching TikTok to CurlCFFIRH (which triggers TikTok 403 Forbidden)
try:
    import yt_dlp.networking._curlcffi as _ytdlp_curlcffi
    _ytdlp_curlcffi.CurlCFFIRH._SUPPORTED_IMPERSONATE_TARGET_MAP = {}
except Exception:
    pass

from app.config import get_cookies_for_platform
from app.utils import detect_platform, is_direct_file_url, normalize_cloud_direct_url

# Server-side short-lived cache mapping UUID tokens -> extracted media stream/image URLs
# Used exclusively by /api/preview-stream/{token} to prevent arbitrary URL proxying (no SSRF)
_PREVIEW_CACHE_LOCK = threading.Lock()
_PREVIEW_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_PREVIEW_TTL_SECONDS = 20 * 60
_PREVIEW_MAX_ITEMS = 400

_TIKTOK_STORY_LOCK = threading.Lock()
_TIKTOK_STORY_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_TIKTOK_STORY_MAX_ITEMS = 120


def _cache_tiktok_story(keys: List[str], spec: Dict[str, Any]) -> None:
    with _TIKTOK_STORY_LOCK:
        for k in keys:
            if not k:
                continue
            _TIKTOK_STORY_CACHE[k] = {"created_at": time.time(), "spec": spec}
            _TIKTOK_STORY_CACHE.move_to_end(k)
        while len(_TIKTOK_STORY_CACHE) > _TIKTOK_STORY_MAX_ITEMS:
            _TIKTOK_STORY_CACHE.popitem(last=False)


def get_cached_tiktok_story(url_or_key: str) -> Optional[Dict[str, Any]]:
    now = time.time()
    with _TIKTOK_STORY_LOCK:
        entry = _TIKTOK_STORY_CACHE.get(url_or_key)
        if not entry:
            m = re.search(r"/stor(?:y|ies)/(\d+)", url_or_key, re.IGNORECASE) or re.search(r"/(?:video|photo)/(\d+)", url_or_key, re.IGNORECASE)
            if m:
                entry = _TIKTOK_STORY_CACHE.get(f"id:{m.group(1)}")
        if not entry:
            return None
        if now - entry["created_at"] > _PREVIEW_TTL_SECONDS:
            return None
        return entry["spec"]


def _snapshot_cookiejar(cookiejar: Any) -> List[Dict[str, Any]]:
    """Capture cookies from a yt-dlp CookieJar into plain dicts for thread-safe proxy reuse."""
    snapshot: List[Dict[str, Any]] = []
    if not cookiejar:
        return snapshot
    try:
        for c in cookiejar:
            snapshot.append({
                "name": getattr(c, "name", ""),
                "value": getattr(c, "value", ""),
                "domain": getattr(c, "domain", ""),
                "path": getattr(c, "path", "/"),
            })
    except Exception:
        pass
    return snapshot


def register_preview_asset(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    cookies_file: Optional[Path] = None,
    cookies_snapshot: Optional[List[Dict[str, Any]]] = None,
    platform: str = "",
) -> str:
    """Register a server-extracted CDN media URL and return a short-lived stream token."""
    token = uuid.uuid4().hex
    now = time.time()
    entry = {
        "url": url,
        "headers": dict(headers or {}),
        "cookies_file": str(cookies_file) if cookies_file and cookies_file.exists() else None,
        "cookies_snapshot": list(cookies_snapshot or []),
        "platform": platform,
        "created_at": now,
    }
    with _PREVIEW_CACHE_LOCK:
        stale_keys = [k for k, v in _PREVIEW_CACHE.items() if now - v["created_at"] > _PREVIEW_TTL_SECONDS]
        for k in stale_keys:
            _PREVIEW_CACHE.pop(k, None)
        _PREVIEW_CACHE[token] = entry
        while len(_PREVIEW_CACHE) > _PREVIEW_MAX_ITEMS:
            _PREVIEW_CACHE.popitem(last=False)
    return token


def get_preview_asset(token: str) -> Optional[Dict[str, Any]]:
    """Retrieve a cached preview asset by token if valid and unexpired."""
    now = time.time()
    with _PREVIEW_CACHE_LOCK:
        entry = _PREVIEW_CACHE.get(token)
        if not entry:
            return None
        if now - entry["created_at"] > _PREVIEW_TTL_SECONDS:
            _PREVIEW_CACHE.pop(token, None)
            return None
        return entry


def _format_duration(seconds: Any) -> str:
    if not seconds:
        return ""
    try:
        total = int(float(seconds))
        if total <= 0:
            return ""
        mins, secs = divmod(total, 60)
        hours, mins = divmod(mins, 60)
        if hours > 0:
            return f"{hours}:{mins:02d}:{secs:02d}"
        return f"{mins}:{secs:02d}"
    except Exception:
        return ""


def _format_bytes(num_bytes: Any) -> str:
    if not num_bytes:
        return ""
    try:
        size = float(num_bytes)
        if size <= 0:
            return ""
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024:
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
            size /= 1024
        return f"{size:.1f} TB"
    except Exception:
        return ""


def _format_upload_date(raw_date: Any) -> str:
    if not raw_date:
        return ""
    s = str(raw_date).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def _pick_thumbnail(entry: Dict[str, Any]) -> str:
    if entry.get("thumbnail"):
        return str(entry["thumbnail"])
    thumbs = entry.get("thumbnails")
    if isinstance(thumbs, list) and thumbs:
        for t in reversed(thumbs):
            if isinstance(t, dict) and t.get("url"):
                return str(t["url"])
    return ""


def _normalize_tiktok_profile_url(url: str) -> str:
    return re.sub(
        r"(https?://(?:www\.|m\.)?tiktok\.com/@[\w.-]+)/story/?(?=[?#]|$)",
        r"\1/stories",
        url,
        flags=re.IGNORECASE,
    )


def _normalize_ytdlp_entry(entry: Dict[str, Any], platform: str, default_type: str = "video") -> Dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    entry_url = entry.get("webpage_url") or entry.get("url") or ""
    if not entry_url:
        vid_id = entry.get("id")
        if vid_id and platform == "youtube":
            entry_url = f"https://www.youtube.com/watch?v={vid_id}"
        else:
            return None

    if platform == "youtube" and not entry_url.startswith("http"):
        entry_url = f"https://www.youtube.com/watch?v={entry_url}"

    thumb = _pick_thumbnail(entry)
    media_type = default_type
    if "/shorts/" in entry_url.lower():
        media_type = "short"
    elif platform == "facebook" and "/reel/" in entry_url.lower():
        media_type = "reel"
    elif platform == "tiktok" and ("/photo/" in entry_url.lower() or "photomode" in thumb.lower()):
        media_type = "photo"
        entry_url = re.sub(r"/video/(\d+)", r"/photo/\1", entry_url)

    dur_val = entry.get("duration")
    try:
        dur_sec = max(0, int(float(dur_val))) if dur_val else 0
    except Exception:
        dur_sec = 0

    # Derive quality/resolution label when available (4K / 2K / 1080p / 720p)
    max_h = 0
    try:
        max_h = int(entry.get("height") or 0)
    except Exception:
        max_h = 0
    if not max_h and isinstance(entry.get("formats"), list):
        for fmt in entry["formats"]:
            if isinstance(fmt, dict) and fmt.get("vcodec") not in (None, "none"):
                try:
                    fh = int(fmt.get("height") or 0)
                    if fh > max_h:
                        max_h = fh
                except Exception:
                    pass
    res_label = ""
    if max_h >= 2160:
        res_label = "4K"
    elif max_h >= 1440:
        res_label = "2K"
    elif max_h >= 1080:
        res_label = "1080p"
    elif max_h >= 720:
        res_label = "720p"
    elif max_h > 0:
        res_label = f"{max_h}p"

    title = entry.get("title") or entry.get("fulltitle") or entry.get("id") or entry_url
    return {
        "id": str(entry.get("id") or entry_url),
        "title": str(title).strip(),
        "url": entry_url,
        "thumbnail": thumb,
        "duration_str": _format_duration(dur_val),
        "duration_sec": dur_sec,
        "resolution": res_label,
        "media_type": media_type,
        "platform": platform,
    }


def _interleave_tabs(tab_lists: List[List[Dict[str, Any]]], max_count: int) -> List[Dict[str, Any]]:
    """Deterministically interleave entries across channel tabs while deduplicating URLs."""
    items: List[Dict[str, Any]] = []
    seen_urls = set()
    pointers = [0] * len(tab_lists)

    while len(items) < max_count:
        progressed = False
        for i, tab_items in enumerate(tab_lists):
            while pointers[i] < len(tab_items):
                cand = tab_items[pointers[i]]
                pointers[i] += 1
                progressed = True
                if cand["url"] not in seen_urls:
                    seen_urls.add(cand["url"])
                    items.append(cand)
                    break
            if len(items) >= max_count:
                break
        if not progressed:
            break
    return items


_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class _YtdlpErrorLogger:
    """Capture yt-dlp error messages even when ignoreerrors=True."""

    def __init__(self):
        self.errors: List[str] = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        clean = re.sub(r"\x1b\[[0-9;]*m", "", str(msg or "")).strip()
        if clean:
            self.errors.append(clean)


def _is_stream_manifest_url(url: str) -> bool:
    low = (url or "").lower()
    path_low = low.split("?", 1)[0].split("#", 1)[0]
    return path_low.endswith((".m3u8", ".mpd")) or ".m3u8" in low or ".mpd" in low


def _safe_ascii_url(raw_url: str) -> str:
    """Ensure non-ASCII characters (e.g. Thai in path/query) are percent-encoded for HTTP headers."""
    try:
        raw_url.encode("ascii")
        return raw_url
    except UnicodeEncodeError:
        parts = urlsplit(raw_url)
        netloc = parts.netloc
        try:
            netloc.encode("ascii")
        except UnicodeEncodeError:
            if parts.hostname:
                ascii_host = parts.hostname.encode("idna").decode("ascii")
                netloc = f"{ascii_host}:{parts.port}" if parts.port else ascii_host
        path = quote(parts.path, safe="/:@!$&'()*+,;=-._~%")
        query = quote(parts.query, safe="=&/:?@!$'()*+,;.-_~%")
        frag = quote(parts.fragment, safe="=&/:?@!$'()*+,;.-_~%")
        return urlunsplit((parts.scheme, netloc, path, query, frag))


def _build_origin_headers(url: str, referer: Optional[str] = None) -> Dict[str, str]:
    eff_ref = (referer or "").strip()
    if not eff_ref.startswith(("http://", "https://")):
        parsed = urlparse(url)
        eff_ref = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else url
    eff_ref = _safe_ascii_url(eff_ref)
    ref_parsed = urlparse(eff_ref)
    origin = f"{ref_parsed.scheme}://{ref_parsed.netloc}" if ref_parsed.scheme and ref_parsed.netloc else ""
    hdrs: Dict[str, str] = {
        "User-Agent": _BROWSER_UA,
        "Referer": eff_ref,
        "Accept": "*/*",
    }
    if origin:
        hdrs["Origin"] = origin
    return hdrs


def _probe_http_with_browser(url: str, referer: Optional[str] = None, timeout: int = 12) -> tuple[int, str, str, str]:
    safe_url = _safe_ascii_url(url)
    headers = _build_origin_headers(safe_url, referer)
    if curl_requests is not None:
        try:
            resp = curl_requests.get(safe_url, headers=headers, impersonate="chrome", timeout=timeout, allow_redirects=True)
            ct = (resp.headers.get("content-type") or "").lower()
            return resp.status_code, ct, resp.text or "", str(resp.url or safe_url)
        except Exception:
            pass
    try:
        resp = requests.get(safe_url, headers=headers, timeout=timeout, allow_redirects=True)
        ct = (resp.headers.get("content-type") or "").lower()
        return resp.status_code, ct, resp.text or "", str(resp.url or safe_url)
    except Exception:
        return 0, "", "", safe_url


def _base_n_encode(num: int, radix: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if num == 0:
        return "0"
    out: List[str] = []
    n = num
    while n > 0:
        out.append(chars[n % radix])
        n //= radix
    return "".join(reversed(out))


def _unpack_js_packed(body: str) -> str:
    """Unpack Dean Edwards eval(function(p,a,c,k,e,d)...) blocks used by many streaming embed players."""
    if not body or "eval(function(p,a,c,k,e," not in body:
        return ""
    unpacked_chunks: List[str] = []
    pat = re.compile(
        r"eval\(function\(p,a,c,k,e,[dr]\)\{.*?\}\('((?:\\.|[^'\\])*)'\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*'((?:\\.|[^'\\])*)'\.split\('\|'\)",
        re.DOTALL,
    )
    for m in pat.finditer(body):
        try:
            payload = m.group(1).replace("\\'", "'").replace("\\\\", "\\")
            radix = max(2, min(62, int(m.group(2))))
            count = int(m.group(3))
            symtab = m.group(4).split("|")
            lookup: Dict[str, str] = {}
            for idx in range(min(count, len(symtab))):
                word = symtab[idx]
                if word:
                    lookup[_base_n_encode(idx, radix)] = word
            decoded = re.sub(r"\b[0-9a-zA-Z]+\b", lambda tok: lookup.get(tok.group(0), tok.group(0)), payload)
            unpacked_chunks.append(decoded)
        except Exception:
            continue
    return "\n".join(unpacked_chunks)


def _decode_atob_urls(body: str) -> str:
    """Decode base64 strings inside atob('...') calls that often hide .m3u8/.mp4 URLs."""
    if not body or "atob(" not in body:
        return ""
    decoded_parts: List[str] = []
    for m in re.finditer(r"""atob\(\s*["']([A-Za-z0-9+/=_-]{16,800})["']\s*\)""", body):
        raw_b64 = m.group(1)
        pad = "=" * ((4 - len(raw_b64) % 4) % 4)
        try:
            txt = base64.b64decode(raw_b64 + pad).decode("utf-8", errors="ignore")
            if "http" in txt or ".m3u8" in txt or ".mp4" in txt or ".mpd" in txt:
                decoded_parts.append(txt)
        except Exception:
            continue
    return "\n".join(decoded_parts)


def _extract_stream_urls_from_text(body: str, base_url: str) -> List[str]:
    if not body:
        return []
    extra = "\n".join(p for p in (_unpack_js_packed(body), _decode_atob_urls(body)) if p)
    combined = f"{body}\n{extra}" if extra else body
    unescaped = (
        combined.replace("\\/", "/")
        .replace("\\u002F", "/")
        .replace("\\u002f", "/")
        .replace("\\u0026", "&")
        .replace("&amp;", "&")
    )
    found: List[str] = []
    seen: set[str] = set()
    # Match absolute and protocol-relative/relative .m3u8, .mpd, and direct .mp4/.webm URLs in HTML/JS
    patterns = [
        r"""(?:https?:)?//[^\s"'`<>\\)]+\.(?:m3u8|mpd)(?:\?[^\s"'`<>\\)]*)?""",
        r"""["']([^"'`<>\s]+\.(?:m3u8|mpd)(?:\?[^"'`<>\s]*)?)["']""",
        r"""<(?:video|source)[^>]+src=["']([^"']+\.(?:m3u8|mpd|mp4|webm)(?:\?[^"']*)?)["']""",
        r"""<meta[^>]+property=["']og:video(?::secure_url|:url)?["'][^>]+content=["']([^"']+)["']""",
        r"""["']?(?:file|source|src|contentUrl|hlsUrl|video_url|stream_url)["']?\s*[:=]\s*["'](https?://[^"'`<>\s]+\.(?:m3u8|mpd|mp4|webm)(?:\?[^"'`<>\s]*)?)["']""",
    ]
    for pat in patterns:
        for m in re.finditer(pat, unescaped, re.IGNORECASE):
            raw = m.group(1) if m.lastindex else m.group(0)
            raw = (raw or "").strip().rstrip(";,)")
            if not raw or raw.startswith(("data:", "blob:")):
                continue
            abs_u = urljoin(base_url, raw)
            if abs_u.startswith(("http://", "https://")) and abs_u not in seen:
                seen.add(abs_u)
                found.append(abs_u)

    # Detect embedded JWPlayer / vdohls config objects (e.g. window.PLAYER_CONFIG = {"vdoId":"...","node":{"playlist":"vdohls.com"}})
    for m_cfg in re.finditer(r"PLAYER_CONFIG\s*=\s*(\{.*?\})\s*[;\n<]", body, re.DOTALL):
        try:
            cfg = json.loads(m_cfg.group(1))
        except Exception:
            continue
        if isinstance(cfg, dict):
            vdo_id = str(cfg.get("vdoId") or "").strip()
            node = cfg.get("node") if isinstance(cfg.get("node"), dict) else {}
            pl_host = str(node.get("playlist") or node.get("static") or "").strip()
            if vdo_id and pl_host:
                scheme = urlparse(base_url).scheme or "https"
                host_part = pl_host if pl_host.startswith(("http://", "https://")) else f"{scheme}://{pl_host}"
                pl_url = f"{host_part.rstrip('/')}/{quote(vdo_id, safe='')}/playlist.m3u8"
                if pl_url not in seen:
                    seen.add(pl_url)
                    found.append(pl_url)

    return found


def _resolve_bananaloves_react_player(player_url: str) -> Optional[Dict[str, str]]:
    """Resolve React SPA embed players (/videoPageNew/<uuid>/...) via /viewVideoNew/<uuid> JSON endpoint."""
    parsed = urlparse(player_url)
    m = re.search(r"/(?:videoPageNew2?|VideoPageNew2?)/([A-Za-z0-9-]+)", parsed.path or "", re.IGNORECASE)
    if not m or not parsed.scheme or not parsed.netloc:
        return None
    vid_id = m.group(1)
    origin = f"{parsed.scheme}://{parsed.netloc}/"
    api_url = f"{origin}viewVideoNew/{vid_id}"
    st, _, body, _ = _probe_http_with_browser(api_url, referer=origin, timeout=12)
    if st != 200 or not body:
        return None
    try:
        data = json.loads(body)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    raw_path = str(data.get("path") or "").strip()
    if not raw_path.startswith(("http://", "https://")):
        return None
    safe_stream = _safe_ascii_url(raw_path)
    thumb_proxy = ""
    raw_thumb = str(data.get("thumbnailPath") or "").strip()
    if raw_thumb.startswith(("http://", "https://")):
        tok = register_preview_asset(_safe_ascii_url(raw_thumb), headers={"Referer": origin}, platform="other")
        thumb_proxy = f"/api/preview-stream/{tok}"
    return {
        "url": safe_stream,
        "referer": origin,
        "thumbnail": thumb_proxy,
    }


def extract_generic_webpage_streams(url: str, referer: Optional[str] = None) -> Dict[str, Any]:
    """Probe a general webpage (or its embedded player iframes) for .m3u8/.mp4 streams using Chrome TLS impersonation."""
    status, ct, body, final_url = _probe_http_with_browser(url, referer=referer)
    if status == 0:
        return {"source_title": url, "items": [], "has_more": False, "http_status": 0}
    if status in (401, 403):
        return {"source_title": url, "items": [], "has_more": False, "http_status": status}

    is_hls_playlist = "mpegurl" in ct or body.lstrip().startswith("#EXTM3U")
    if is_hls_playlist:
        slug = urlparse(final_url).path.rstrip("/").split("/")[-1] or "stream"
        eff_ref = (referer or "").strip() or f"{urlparse(final_url).scheme}://{urlparse(final_url).netloc}/"
        return {
            "source_title": slug,
            "http_status": status,
            "items": [{
                "id": uuid.uuid4().hex[:8],
                "title": slug,
                "url": final_url,
                "thumbnail": "",
                "duration_str": "",
                "duration_sec": 0,
                "media_type": "video",
                "platform": "other",
                "referer": eff_ref,
            }],
            "has_more": False,
        }

    m_title = re.search(r"<title[^>]*>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
    page_title = html.unescape(re.sub(r"\s+", " ", m_title.group(1)).strip()) if m_title else urlparse(final_url).netloc

    candidates: List[tuple[str, str, str]] = []
    seen_streams: set[str] = set()

    # Handle direct React player URLs (e.g. bananaloves.com/videoPageNew/<uuid>/...)
    direct_react = _resolve_bananaloves_react_player(final_url)
    if direct_react and direct_react["url"] not in seen_streams:
        seen_streams.add(direct_react["url"])
        candidates.append((direct_react["url"], direct_react["referer"], direct_react["thumbnail"]))

    for su in _extract_stream_urls_from_text(body, final_url):
        if su not in seen_streams:
            seen_streams.add(su)
            candidates.append((su, final_url, ""))

    # Inspect up to 5 embedded iframe player pages (and nested level-2 player iframes)
    if not candidates:
        iframe_urls: List[str] = []
        for m in re.finditer(r"""<iframe[^>]+(?:src|data-src)=["']([^"']+)["']""", body, re.IGNORECASE):
            src = html.unescape(m.group(1).strip())
            if not src or src.startswith(("about:", "javascript:", "data:")):
                continue
            abs_iframe = _safe_ascii_url(urljoin(final_url, src))
            if abs_iframe.startswith(("http://", "https://")) and abs_iframe not in iframe_urls:
                iframe_urls.append(abs_iframe)
            if len(iframe_urls) >= 5:
                break

        nested_iframes: List[tuple[str, str]] = []
        for ifr in iframe_urls:
            react_res = _resolve_bananaloves_react_player(ifr)
            if react_res and react_res["url"] not in seen_streams:
                seen_streams.add(react_res["url"])
                candidates.append((react_res["url"], react_res["referer"], react_res["thumbnail"]))
                continue

            i_status, i_ct, i_body, i_final = _probe_http_with_browser(ifr, referer=final_url, timeout=10)
            if i_status == 200 and ("mpegurl" in i_ct or i_body.lstrip().startswith("#EXTM3U")):
                if i_final not in seen_streams:
                    seen_streams.add(i_final)
                    candidates.append((i_final, final_url, ""))
            elif i_status == 200 and i_body:
                found_here = _extract_stream_urls_from_text(i_body, i_final)
                for su in found_here:
                    if su not in seen_streams:
                        seen_streams.add(su)
                        candidates.append((su, i_final, ""))
                if not found_here:
                    for m2 in re.finditer(r"""<iframe[^>]+(?:src|data-src)=["']([^"']+)["']""", i_body, re.IGNORECASE):
                        src2 = html.unescape(m2.group(1).strip())
                        if not src2 or src2.startswith(("about:", "javascript:", "data:")):
                            continue
                        abs2 = _safe_ascii_url(urljoin(i_final, src2))
                        if abs2.startswith(("http://", "https://")) and abs2 not in iframe_urls:
                            nested_iframes.append((abs2, i_final))
                        if len(nested_iframes) >= 3:
                            break

        if not candidates and nested_iframes:
            for n_ifr, n_ref in nested_iframes[:3]:
                react_res = _resolve_bananaloves_react_player(n_ifr)
                if react_res and react_res["url"] not in seen_streams:
                    seen_streams.add(react_res["url"])
                    candidates.append((react_res["url"], react_res["referer"], react_res["thumbnail"]))
                    continue
                n_status, n_ct, n_body, n_final = _probe_http_with_browser(n_ifr, referer=n_ref, timeout=10)
                if n_status == 200 and n_body:
                    for su in _extract_stream_urls_from_text(n_body, n_final):
                        if su not in seen_streams:
                            seen_streams.add(su)
                            candidates.append((su, n_final, ""))

    items: List[Dict[str, Any]] = []
    # Prefer master/index playlists over chunk/sub-track URLs
    candidates.sort(
        key=lambda tup: (
            0 if ".m3u8" in tup[0].lower() else 1,
            0 if any(k in tup[0].lower() for k in ("master", "index", "playlist")) else 1,
        )
    )
    for idx, (stream_u, ref_u, thumb_u) in enumerate(candidates[:15], 1):
        label = page_title if len(candidates) == 1 else f"{page_title} (สตรีม #{idx})"
        items.append({
            "id": uuid.uuid4().hex[:8],
            "title": label,
            "url": stream_u,
            "thumbnail": thumb_u,
            "duration_str": "",
            "duration_sec": 0,
            "media_type": "video",
            "platform": "other",
            "referer": ref_u,
        })

    return {
        "source_title": page_title or url,
        "http_status": status,
        "items": items,
        "has_more": False,
    }


def _scan_with_ytdlp(
    url: str,
    platform: str,
    cookies: Path | None,
    limit: int,
    offset: int = 0,
    referer: Optional[str] = None,
    auto_headers: bool = False,
) -> Dict[str, Any]:
    probe_end = min(1001, offset + limit + 1)
    err_logger = _YtdlpErrorLogger()
    ydl_opts: Dict[str, Any] = {
        "extract_flat": "in_playlist",
        "playlistend": probe_end,
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "logger": err_logger,
    }
    if referer or auto_headers:
        ydl_opts["http_headers"] = _build_origin_headers(url, referer)
    if cookies and cookies.exists():
        ydl_opts["cookiefile"] = str(cookies)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        if err_logger.errors:
            raise RuntimeError(err_logger.errors[-1])
        return {"source_title": "", "items": [], "has_more": False}

    source_title = info.get("title") or info.get("uploader") or url
    raw_entries = list(info.get("entries") or [])

    if not raw_entries and info.get("_type") != "playlist":
        if offset > 0:
            return {"source_title": source_title, "items": [], "has_more": False}
        single = _normalize_ytdlp_entry(info, platform)
        return {
            "source_title": source_title,
            "items": [single] if single else [],
            "has_more": False,
        }

    items: List[Dict[str, Any]] = []
    seen_urls = set()

    nested_playlists = [e for e in raw_entries if isinstance(e, dict) and e.get("_type") == "playlist"]
    direct_entries = [e for e in raw_entries if isinstance(e, dict) and e.get("_type") != "playlist"]

    for e in direct_entries:
        item = _normalize_ytdlp_entry(e, platform)
        if item and item["url"] not in seen_urls:
            seen_urls.add(item["url"])
            items.append(item)

    if nested_playlists and len(items) < probe_end:
        ordered_tabs = sorted(
            nested_playlists,
            key=lambda t: (
                0 if "/videos" in (t.get("url") or "").lower()
                else 1 if "/shorts" in (t.get("url") or "").lower()
                else 2
            ),
        )[:2]

        remaining_needed = probe_end - len(items)
        initial_per_tab = max(12, (remaining_needed // len(ordered_tabs)) + 6)

        tab_results: List[List[Dict[str, Any]]] = []
        tab_urls: List[str] = []
        tab_types: List[str] = []
        tab_exhausted: List[bool] = []

        for tab in ordered_tabs:
            tab_url = tab.get("url") or tab.get("webpage_url") or ""
            tab_type = "short" if "/shorts" in tab_url.lower() else "video"
            tab_urls.append(tab_url)
            tab_types.append(tab_type)
            if not tab_url:
                tab_results.append([])
                tab_exhausted.append(True)
                continue

            collected: List[Dict[str, Any]] = []
            try:
                tab_opts = {**ydl_opts, "playlistend": initial_per_tab}
                with yt_dlp.YoutubeDL(tab_opts) as ydl_tab:
                    tab_info = ydl_tab.extract_info(tab_url, download=False)
                raw_tab_entries = list((tab_info or {}).get("entries") or [])
                for te in raw_tab_entries:
                    item = _normalize_ytdlp_entry(te, platform, default_type=tab_type)
                    if item:
                        collected.append(item)
                tab_exhausted.append(len(raw_tab_entries) < initial_per_tab)
            except Exception:
                tab_exhausted.append(True)
            tab_results.append(collected)

        interleaved = _interleave_tabs(tab_results, remaining_needed)

        # If one tab had fewer items than initial_per_tab, top up non-exhausted tabs up to remaining_needed
        if len(interleaved) < remaining_needed and any(not ex for ex in tab_exhausted):
            for i, exhausted in enumerate(tab_exhausted):
                if exhausted or not tab_urls[i]:
                    continue
                try:
                    topup_opts = {**ydl_opts, "playlistend": remaining_needed}
                    with yt_dlp.YoutubeDL(topup_opts) as ydl_tab:
                        tab_info = ydl_tab.extract_info(tab_urls[i], download=False)
                    refreshed = []
                    for te in (tab_info or {}).get("entries") or []:
                        item = _normalize_ytdlp_entry(te, platform, default_type=tab_types[i])
                        if item:
                            refreshed.append(item)
                    tab_results[i] = refreshed
                except Exception:
                    continue
            interleaved = _interleave_tabs(tab_results, remaining_needed)

        for it in interleaved:
            if it["url"] not in seen_urls:
                seen_urls.add(it["url"])
                items.append(it)

    has_more = len(items) > (offset + limit)
    page_items = items[offset : offset + limit]
    return {"source_title": source_title, "items": page_items, "has_more": has_more}


def _scan_with_gallery_dl(
    url: str,
    platform: str,
    cookies: Path | None,
    limit: int,
    offset: int = 0,
    include_avatar: bool = False,
) -> Dict[str, Any]:
    needed_posts = offset + limit + 1
    range_max = min(2000, max(needed_posts * 3, 45))
    timeout_sec = max(25, min(60, 20 + range_max // 12))
    has_cookies = bool(cookies and cookies.exists())
    allow_avatar = include_avatar or ("/avatar" in url.lower())

    def _run_gdl_dump(target_url: str) -> subprocess.CompletedProcess:
        cmd = [
            sys.executable,
            "-m",
            "gallery_dl",
            "--dump-json",
            "--range",
            f"1-{range_max}",
        ]
        if platform != "instagram":
            cmd.extend([
                "-o",
                "extractor.retries=4",
                "-o",
                "extractor.retry-codes=[403,429]",
                "-o",
                "extractor.sleep-retries=1.0",
            ])
        if (
            platform == "tiktok"
            and "/stor" not in target_url.lower()
            and "/photo/" not in target_url.lower()
            and "/video/" not in target_url.lower()
        ):
            cmd.extend(["-o", "extractor.tiktok.include=posts"])
        elif platform == "instagram":
            cmd.extend(["-o", "extractor.instagram.videos=merged"])
        if has_cookies:
            cmd.extend(["--cookies", str(cookies)])
        cmd.append(target_url)
        return subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )

    proc = _run_gdl_dump(url)
    stdout_text = (proc.stdout or "").strip()
    stderr_text = (proc.stderr or "").strip()

    def _auth_err_msg() -> str:
        plat_label = platform.capitalize() if platform != "other" else "แพลตฟอร์มนี้"
        if has_cookies:
            return f"ไฟล์ cookies.txt ของ {plat_label} อาจหมดอายุหรือไม่มีสิทธิ์เข้าถึงบัญชีนี้ กรุณา Export คุกกี้ใหม่แล้วอัปโหลดอีกครั้ง"
        return f"บัญชีหรือโปรไฟล์ {plat_label} นี้ต้องใช้ไฟล์ cookies.txt ที่ล็อกอินไว้ จึงจะสแกนดูรายการได้ (กดปุ่ม 'ตั้งค่า Cookies' เพื่ออัปโหลดหรือวางคุกกี้ได้เลย)"

    if not stdout_text:
        err_lower = stderr_text.lower()
        if any(k in err_lower for k in ("login", "authorizationerror", "cookies", "403", "redirect", "private")):
            raise RuntimeError(_auth_err_msg())
        raise RuntimeError(stderr_text or "ไม่สามารถสแกนรายการจากลิงก์นี้ได้")

    try:
        messages = json.loads(stdout_text)
    except json.JSONDecodeError:
        raise RuntimeError(stderr_text or "ไม่สามารถอ่านข้อมูลรายการจากโปรไฟล์นี้ได้")

    # If gallery-dl returned only Message.Queue (6) sub-extractor URLs (e.g. instagram user -> /posts/), follow once
    has_direct_url = any(isinstance(m, list) and len(m) >= 3 and m[0] == 3 for m in messages)
    if not has_direct_url:
        queue_urls = [
            str(m[1])
            for m in messages
            if isinstance(m, list)
            and len(m) >= 2
            and m[0] == 6
            and str(m[1]).startswith(("http://", "https://"))
            and "/avatar" not in str(m[1]).lower()
        ]
        if queue_urls and platform == "instagram":
            proc2 = _run_gdl_dump(queue_urls[0])
            out2 = (proc2.stdout or "").strip()
            err2 = (proc2.stderr or "").strip()
            if out2:
                try:
                    messages = json.loads(out2)
                    stderr_text = err2 or stderr_text
                except json.JSONDecodeError:
                    pass
            elif err2:
                stderr_text = err2

    items: List[Dict[str, Any]] = []
    seen_keys = set()
    source_title = ""
    errors_found = []

    for msg in messages:
        if not isinstance(msg, list) or len(msg) < 2:
            continue

        msg_type = msg[0]
        if msg_type == -1 and isinstance(msg[1], dict):
            err_msg = msg[1].get("message") or msg[1].get("error") or ""
            if err_msg:
                errors_found.append(err_msg)
            continue

        # Only accept Message.Url (3), skip Message.Queue (6) sub-extractor pointers
        if msg_type != 3 or len(msg) < 3:
            continue

        media_url = str(msg[1])
        meta = msg[2] if isinstance(msg[2], dict) else {}
        subcat = str(meta.get("subcategory") or "").lower()
        is_avatar = subcat == "avatar" or "/avatar" in url.lower()
        if (subcat == "avatar" or "/avatar" in media_url.lower()) and not allow_avatar:
            continue

        if not source_title:
            author = meta.get("author")
            source_title = (
                meta.get("username")
                or meta.get("user")
                or (author.get("uniqueId") if isinstance(author, dict) else "")
                or ""
            )

        post_url = meta.get("post_url") or meta.get("webpage_url") or ""
        if not post_url:
            if is_avatar and media_url.startswith("http"):
                post_url = media_url
            elif platform == "instagram" and meta.get("shortcode"):
                kind = "reel" if (subcat == "reels" or meta.get("type") == "video") else "p"
                post_url = f"https://www.instagram.com/{kind}/{meta['shortcode']}/"
            elif platform == "tiktok" and media_url.startswith("http") and "/video/" in media_url:
                post_url = media_url
            elif platform == "tiktok" and meta.get("id") and source_title:
                post_url = f"https://www.tiktok.com/@{source_title}/video/{meta['id']}"
            else:
                post_url = media_url

        is_highlight = subcat in ("highlights", "highlights-covers") or "/highlights" in url.lower()
        is_story = subcat == "stories" or ("/stor" in url.lower() and not is_highlight)
        is_reel = subcat == "reels" or "/reel/" in post_url.lower() or "/reels" in url.lower()

        if is_story or is_highlight:
            dedupe_key = meta.get("media_id") or meta.get("id") or post_url or media_url
        else:
            dedupe_key = meta.get("post_id") or meta.get("shortcode") or post_url

        ext = (meta.get("extension") or "").lower()
        slide_is_video = ext in ("mp4", "mov", "webm") or meta.get("type") == "video"
        slide_preview_video = ""
        slide_preview_image = ""
        if media_url.startswith(("http://", "https://")):
            m_tok = register_preview_asset(media_url, cookies_file=cookies, platform=platform)
            prox_media = f"/api/preview-stream/{m_tok}"
            if slide_is_video:
                slide_preview_video = prox_media
            elif ext in ("jpg", "jpeg", "png", "webp", "gif"):
                slide_preview_image = prox_media

        if dedupe_key in seen_keys:
            for existing in items:
                if existing.get("_dedupe_key") == dedupe_key:
                    existing["_count"] = existing.get("_count", 1) + 1
                    existing["media_type"] = f"album ({existing['_count']})"
                    if slide_preview_image:
                        existing.setdefault("preview_images", []).append(slide_preview_image)
                    if slide_preview_video and not existing.get("preview_video_url"):
                        existing["preview_video_url"] = slide_preview_video
                    break
            continue

        seen_keys.add(dedupe_key)

        if is_avatar:
            mtype = "avatar"
        elif is_highlight:
            mtype = "highlight"
        elif is_story:
            mtype = "story"
        elif is_reel:
            mtype = "reel"
        elif slide_is_video or "/video/" in post_url:
            mtype = "video"
        else:
            mtype = "photo"

        hl_prefix = f"[{meta['highlight_title']}] " if is_highlight and meta.get("highlight_title") else ""
        title = (
            meta.get("title")
            or meta.get("description")
            or meta.get("caption")
            or meta.get("desc")
            or ("รูปโปรไฟล์ (Avatar)" if is_avatar else f"{platform.capitalize()} {mtype} #{meta.get('media_id') or meta.get('id') or meta.get('shortcode') or len(items)+1}")
        )
        title = re.sub(r"\s+", " ", f"{hl_prefix}{title}").strip()
        if len(title) > 100:
            title = title[:97] + "..."

        thumb = ""
        video_meta = meta.get("video") if isinstance(meta.get("video"), dict) else {}
        if meta.get("display_url"):
            thumb = str(meta["display_url"])
        elif meta.get("thumbnail"):
            thumb = str(meta["thumbnail"])
        elif meta.get("cover"):
            thumb = str(meta["cover"])
        elif video_meta.get("cover"):
            thumb = str(video_meta["cover"])
        elif ext in ("jpg", "jpeg", "png", "webp") and media_url.startswith("http"):
            thumb = media_url

        if platform == "instagram" and thumb.startswith("http"):
            t_tok = register_preview_asset(thumb, cookies_file=cookies, platform="instagram")
            thumb = f"/api/preview-stream/{t_tok}"

        # Build specific URLs for stories/highlights/avatars so single-item download & preview work
        item_url = post_url
        if is_avatar and media_url.startswith("http"):
            item_url = media_url
        elif is_story and platform == "instagram" and meta.get("media_id") and source_title:
            item_url = f"https://www.instagram.com/stories/{source_title}/{meta['media_id']}/"
        elif is_highlight and media_url.startswith("http"):
            # Individual highlight slide CDN URL allows preview & single-slide download directly
            item_url = media_url
        elif (is_story or is_highlight) and (not item_url.startswith("http")) and media_url.startswith("http"):
            item_url = media_url

        dur_val = meta.get("duration") or video_meta.get("duration")
        try:
            dur_sec = max(0, int(float(dur_val))) if dur_val else 0
        except Exception:
            dur_sec = 0

        item_preview_images = [slide_preview_image] if slide_preview_image else ([thumb] if thumb else [])
        items.append({
            "id": str(meta.get("media_id") or meta.get("id") or meta.get("shortcode") or len(items) + 1),
            "title": title,
            "url": item_url,
            "thumbnail": thumb,
            "duration_str": _format_duration(dur_val),
            "duration_sec": dur_sec,
            "media_type": mtype,
            "platform": platform,
            "section": subcat or mtype,
            "uploader": str(source_title or ""),
            "preview_kind": "video" if slide_preview_video else "images",
            "preview_video_url": slide_preview_video,
            "preview_audio_url": "",
            "preview_images": item_preview_images,
            "_dedupe_key": dedupe_key,
            "_count": 1,
        })

        if len(items) >= needed_posts:
            break

    for it in items:
        it.pop("_dedupe_key", None)
        it.pop("_count", None)

    if not items and errors_found:
        joined = " | ".join(errors_found)
        if any(
            k in joined.lower()
            for k in ("login", "authorization", "cookies", "redirect", "private", "could not be found")
        ):
            raise RuntimeError(_auth_err_msg())
        raise RuntimeError(joined)

    has_more = len(items) > (offset + limit)
    page_items = items[offset : offset + limit]
    return {"source_title": source_title or url, "items": page_items, "has_more": has_more}


def _decode_instagram_context_json(html_text: str) -> Optional[Dict[str, Any]]:
    """Extract and parse contextJSON from an Instagram /embed/ HTML page."""
    needle = 'contextJSON":"'
    idx = html_text.find(needle)
    if idx < 0:
        return None
    start_quote = idx + len(needle) - 1
    try:
        dec = json.JSONDecoder()
        raw_str, _ = dec.raw_decode(html_text[start_quote:])
        if isinstance(raw_str, str):
            return json.loads(raw_str)
    except Exception:
        pass
    return None


def _resolve_facebook_share_url(url: str) -> str:
    """Resolve Facebook mobile /share/r/, /share/v/, /share/p/, or fb.watch links to canonical URLs."""
    if not re.search(r"(?:facebook\.com/share/|fb\.watch/)", url, re.IGNORECASE):
        return url
    if curl_requests:
        try:
            r = curl_requests.get(url, impersonate="chrome", allow_redirects=True, timeout=10)
            if r.url and "facebook.com" in r.url.lower() and "/share/" not in r.url.lower():
                return r.url.split("#", 1)[0]
        except Exception:
            pass
    try:
        r = requests.get(url, headers={"User-Agent": _BROWSER_UA}, allow_redirects=True, timeout=10)
        if r.url and "facebook.com" in r.url.lower() and "/share/" not in r.url.lower():
            return r.url.split("#", 1)[0]
    except Exception:
        pass
    return url


def is_facebook_story_url(url: str) -> bool:
    """Return True when URL is a Facebook Story link (/stories/...)."""
    if not url:
        return False
    return bool(re.search(r"https?://(?:www\.|m\.|mbasic\.|web\.)?facebook\.com/stories/[^/?#]+", url, re.IGNORECASE))


def _parse_facebook_story_url(url: str) -> Optional[Dict[str, str]]:
    """Parse Facebook Stories URL into bucket_id, raw story_token, and decoded numeric story ID."""
    m = re.search(
        r"https?://(?:www\.|m\.|mbasic\.|web\.)?facebook\.com/stories/([^/?#]+)(?:/([^/?#]+))?",
        url,
        re.IGNORECASE,
    )
    if not m:
        return None
    bucket_id = m.group(1)
    story_token = (m.group(2) or "").strip()
    numeric_id = ""
    if story_token:
        if story_token.isdigit():
            numeric_id = story_token
        else:
            try:
                padded = story_token + "=" * (-len(story_token) % 4)
                decoded = base64.b64decode(padded).decode("utf-8", errors="ignore")
                m_num = re.search(r"(\d{8,})", decoded)
                if m_num:
                    numeric_id = m_num.group(1)
            except Exception:
                pass
    return {
        "bucket_id": bucket_id,
        "story_token": story_token,
        "story_numeric_id": numeric_id,
    }


def _load_netscape_cookies_list(cookies_path: Optional[Path], domains: tuple[str, ...] = ("facebook.com",)) -> List[Dict[str, Any]]:
    """Load cookies matching domains from a Netscape cookies.txt file into plain dicts."""
    if not cookies_path or not cookies_path.exists():
        return []
    result: List[Dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    try:
        from http.cookiejar import MozillaCookieJar
        jar = MozillaCookieJar(str(cookies_path))
        jar.load(ignore_discard=True, ignore_expires=True)
        for c in jar:
            dom = (c.domain or "").lower()
            if domains and not any(d in dom for d in domains):
                continue
            key = (c.name, dom, c.path or "/")
            if key not in seen:
                seen.add(key)
                result.append({
                    "name": c.name,
                    "value": c.value or "",
                    "domain": c.domain or "",
                    "path": c.path or "/",
                })
    except Exception:
        pass

    if not result:
        try:
            with open(cookies_path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s or (s.startswith("#") and not s.startswith("#HttpOnly_")):
                        continue
                    if s.startswith("#HttpOnly_"):
                        s = s[len("#HttpOnly_"):]
                    parts = s.split("\t")
                    if len(parts) < 7:
                        continue
                    dom, _flag, path, _sec, _exp, name, value = parts[:7]
                    if domains and not any(d in dom.lower() for d in domains):
                        continue
                    key = (name, dom.lower(), path or "/")
                    if key not in seen:
                        seen.add(key)
                        result.append({
                            "name": name,
                            "value": value,
                            "domain": dom,
                            "path": path or "/",
                        })
        except Exception:
            pass
    return result


def _parse_fb_dash_urls(dash_xml: str) -> tuple[str, str]:
    """Extract highest-bandwidth video and audio BaseURLs from a Facebook DASH MPD XML string."""
    if not dash_xml or "<BaseURL>" not in dash_xml:
        return "", ""
    unescaped = html.unescape(dash_xml)
    best_video = ("", -1)
    best_audio = ("", -1)
    for rep_m in re.finditer(r"<Representation\b([^>]*)>(.*?)</Representation>", unescaped, re.DOTALL | re.IGNORECASE):
        attrs = rep_m.group(1) or ""
        body = rep_m.group(2) or ""
        url_m = re.search(r"<BaseURL>([^<]+)</BaseURL>", body, re.IGNORECASE)
        if not url_m:
            continue
        base_u = html.unescape(url_m.group(1).strip())
        if not base_u.startswith("http"):
            continue
        bw_m = re.search(r'bandwidth="(\d+)"', attrs)
        bw = int(bw_m.group(1)) if bw_m else 0
        attrs_low = attrs.lower()
        is_audio = (
            'mimeType="audio/' in attrs
            or "audio/" in attrs_low
            or "mp4a" in attrs_low
            or "dash_ln_heaac" in attrs_low
        )
        if is_audio:
            if bw > best_audio[1]:
                best_audio = (base_u, bw)
        else:
            if bw > best_video[1]:
                best_video = (base_u, bw)
    return best_video[0], best_audio[0]


def _collect_fb_media_from_node(node: Any) -> Dict[str, Any]:
    """Recursively collect progressive video URLs, DASH video/audio URLs, and image URLs from a JSON subtree."""
    hd_videos: List[str] = []
    sd_videos: List[str] = []
    dash_video = ""
    dash_audio = ""
    images: List[tuple[int, str]] = []
    thumbnails: List[str] = []
    author = ""
    duration_sec = 0

    def _add_unique(lst: List[str], u: Any):
        if isinstance(u, str):
            cu = u.replace("\\/", "/").strip()
            if cu.startswith("http") and cu not in lst:
                lst.append(cu)

    def _walk(obj: Any, depth: int = 0):
        nonlocal dash_video, dash_audio, author, duration_sec
        if depth > 24 or obj is None:
            return
        if isinstance(obj, list):
            for item in obj:
                _walk(item, depth + 1)
            return
        if not isinstance(obj, dict):
            return

        if not author:
            owner = obj.get("story_bucket_owner") or obj.get("owner") or obj.get("actor")
            if isinstance(owner, dict) and isinstance(owner.get("name"), str) and owner["name"].strip():
                author = owner["name"].strip()

        if not duration_sec:
            if isinstance(obj.get("playable_duration_in_ms"), (int, float)) and obj["playable_duration_in_ms"] > 0:
                duration_sec = int(obj["playable_duration_in_ms"] / 1000)
            elif isinstance(obj.get("length_in_second"), (int, float)) and obj["length_in_second"] > 0:
                duration_sec = int(obj["length_in_second"])

        # Legacy progressive video fields
        for k in ("browser_native_hd_url", "playable_url_quality_hd"):
            _add_unique(hd_videos, obj.get(k))
        for k in ("browser_native_sd_url", "playable_url"):
            _add_unique(sd_videos, obj.get(k))

        # Modern videoDeliveryResponseFragment / videoDeliveryLegacyFields
        prog_list = obj.get("progressive_urls")
        if isinstance(prog_list, list):
            for p in prog_list:
                if not isinstance(p, dict):
                    continue
                pu = p.get("progressive_url") or p.get("url")
                meta = p.get("metadata") if isinstance(p.get("metadata"), dict) else {}
                qual = str(meta.get("quality") or "").upper()
                if qual == "HD":
                    _add_unique(hd_videos, pu)
                else:
                    _add_unique(sd_videos, pu)

        # DASH manifest XML
        if not dash_video:
            for dk in ("dash_manifest", "dash_manifest_xml_string"):
                dxml = obj.get(dk)
                if isinstance(dxml, str) and "<BaseURL>" in dxml:
                    dv, da = _parse_fb_dash_urls(dxml)
                    if dv:
                        dash_video = dv
                    if da and not dash_audio:
                        dash_audio = da

        # DASH representations list (modern Relay format)
        reps = obj.get("representations")
        if isinstance(reps, list) and not dash_video:
            best_v = ("", -1)
            best_a = ("", -1)
            for rep in reps:
                if not isinstance(rep, dict):
                    continue
                bu = rep.get("base_url")
                if not isinstance(bu, str) or not bu.startswith("http"):
                    continue
                bw = int(rep.get("bandwidth") or 0)
                mt = str(rep.get("mime_type") or "").lower()
                if "audio" in mt:
                    if bw > best_a[1]:
                        best_a = (bu, bw)
                elif "video" in mt or not mt:
                    if bw > best_v[1]:
                        best_v = (bu, bw)
            if best_v[0]:
                dash_video = best_v[0]
            if best_a[0] and not dash_audio:
                dash_audio = best_a[0]

        # Story photo / preview image
        typename = str(obj.get("__typename") or "")
        for ik in ("image", "photo_image", "preferred_thumbnail", "previewImage"):
            img_obj = obj.get(ik)
            if isinstance(img_obj, dict):
                uri = img_obj.get("uri")
                if isinstance(uri, str) and uri.startswith("http") and "scontent" in uri.lower():
                    w = int(img_obj.get("width") or 0)
                    h = int(img_obj.get("height") or 0)
                    area = w * h
                    if (w and w < 200) or (h and h < 200):
                        continue
                    if ik in ("preferred_thumbnail", "previewImage"):
                        _add_unique(thumbnails, uri)
                    elif typename in ("Photo", "Image", "") or ik == "photo_image":
                        images.append((area, uri))

        for v in obj.values():
            if isinstance(v, (dict, list)):
                _walk(v, depth + 1)

    _walk(node)
    images.sort(key=lambda x: x[0], reverse=True)
    unique_images: List[str] = []
    for _, u in images:
        if u not in unique_images:
            unique_images.append(u)

    video_urls = hd_videos + [u for u in sd_videos if u not in hd_videos]
    thumb = thumbnails[0] if thumbnails else (unique_images[0] if unique_images else "")
    return {
        "video_urls": video_urls,
        "dash_video_url": dash_video,
        "dash_audio_url": dash_audio,
        "image_urls": unique_images,
        "thumbnail": thumb,
        "author": author,
        "duration_sec": duration_sec,
    }


def _extract_facebook_story_media_from_html(
    html_text: str,
    story_token: str = "",
    story_numeric_id: str = "",
) -> Optional[Dict[str, Any]]:
    """Parse Facebook Stories HTML (Relay data-sjs JSON scripts + regex fallback) for video/photo media."""
    if not html_text:
        return None

    target_ids = {x for x in (story_token, story_numeric_id) if x}
    matched_nodes: List[Dict[str, Any]] = []
    all_story_nodes: List[Dict[str, Any]] = []
    page_author = ""

    def _find_story_nodes(obj: Any, depth: int = 0):
        nonlocal page_author
        if depth > 28 or obj is None:
            return
        if isinstance(obj, list):
            for it in obj:
                _find_story_nodes(it, depth + 1)
            return
        if not isinstance(obj, dict):
            return

        if not page_author:
            owner = obj.get("story_bucket_owner") or obj.get("bucket_owner")
            if isinstance(owner, dict) and isinstance(owner.get("name"), str) and owner["name"].strip():
                page_author = owner["name"].strip()

        node_id = str(obj.get("id") or "")
        story_id = str(obj.get("story_id") or "")
        if target_ids and (node_id in target_ids or story_id in target_ids):
            if "attachments" in obj or "story_card_seen_state" in obj or "unified_stories" not in obj:
                matched_nodes.append(obj)

        if isinstance(obj.get("attachments"), list) and (
            obj.get("__typename") == "Story"
            or "story_card_seen_state" in obj
            or "story_bucket_owner" in obj
            or node_id.startswith("Uzpf")
        ):
            all_story_nodes.append(obj)

        for v in obj.values():
            if isinstance(v, (dict, list)):
                _find_story_nodes(v, depth + 1)

    for m in re.finditer(r'<script[^>]+type="application/json"[^>]*>(.*?)</script>', html_text, re.DOTALL | re.IGNORECASE):
        raw_json = (m.group(1) or "").strip()
        if not raw_json or len(raw_json) < 20:
            continue
        if not any(k in raw_json for k in ("attachments", "playable_url", "browser_native_", "progressive_urls", "dash_manifest", "unified_stories")):
            continue
        try:
            parsed = json.loads(raw_json)
            _find_story_nodes(parsed)
        except Exception:
            continue

    candidates = matched_nodes or all_story_nodes
    for cand in candidates:
        media = _collect_fb_media_from_node(cand)
        if media["video_urls"] or media["dash_video_url"] or media["image_urls"]:
            if not media["author"] and page_author:
                media["author"] = page_author
            return media

    # Regex fallback across raw HTML when JSON script structure differs
    hd_urls: List[str] = []
    sd_urls: List[str] = []
    for pat, dest in (
        (r'"browser_native_hd_url"\s*:\s*"((?:\\.|[^"\\])+)"', hd_urls),
        (r'"playable_url_quality_hd"\s*:\s*"((?:\\.|[^"\\])+)"', hd_urls),
        (r'"progressive_url"\s*:\s*"((?:\\.|[^"\\])+)"', hd_urls),
        (r'"browser_native_sd_url"\s*:\s*"((?:\\.|[^"\\])+)"', sd_urls),
        (r'"playable_url"\s*:\s*"((?:\\.|[^"\\])+)"', sd_urls),
    ):
        for m_u in re.finditer(pat, html_text):
            try:
                u = json.loads(f'"{m_u.group(1)}"').replace("\\/", "/")
                if u.startswith("http") and u not in dest:
                    dest.append(u)
            except Exception:
                pass
    video_urls = hd_urls + [u for u in sd_urls if u not in hd_urls]
    if video_urls:
        return {
            "video_urls": video_urls,
            "dash_video_url": "",
            "dash_audio_url": "",
            "image_urls": [],
            "thumbnail": "",
            "author": page_author,
            "duration_sec": 0,
        }
    return None


def extract_facebook_story_media(url: str, cookies: Optional[Path] = None) -> Dict[str, Any]:
    """Extract video or photo media from a Facebook Story URL using authenticated Facebook cookies."""
    parsed_story = _parse_facebook_story_url(url)
    if not parsed_story:
        raise RuntimeError("รูปแบบลิงก์ Facebook Story ไม่ถูกต้อง")

    cookies_list = _load_netscape_cookies_list(cookies, domains=("facebook.com", "fb.com"))
    cookie_names = {c["name"] for c in cookies_list}
    if not cookies_list or not ({"c_user", "xs"} & cookie_names):
        raise RuntimeError(
            "Facebook Stories บังคับให้ล็อกอินก่อนเข้าชม (yt-dlp ไม่รองรับลิงก์ /stories/) — "
            "กรุณากดปุ่ม 'Cookies' มุมขวาบน -> แท็บ Facebook แล้ววางไฟล์ cookies-facebook.txt "
            "ที่ Export จากเบราว์เซอร์ขณะล็อกอิน Facebook แล้วลองใหม่อีกครั้งครับ"
        )

    headers = {
        "User-Agent": _BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }

    final_url = url
    html_text = ""
    if curl_requests is not None:
        sess = curl_requests.Session(impersonate="chrome")
        for c in cookies_list:
            sess.cookies.set(c["name"], c["value"], domain=c["domain"] or ".facebook.com", path=c["path"] or "/")
        resp = sess.get(url, headers=headers, allow_redirects=True, timeout=25)
        final_url = str(resp.url or url)
        html_text = resp.text or ""
    else:
        sess = requests.Session()
        for c in cookies_list:
            sess.cookies.set(c["name"], c["value"], domain=c["domain"] or ".facebook.com", path=c["path"] or "/")
        resp = sess.get(url, headers=headers, allow_redirects=True, timeout=25)
        final_url = str(resp.url or url)
        html_text = resp.text or ""

    if "/login" in final_url.lower() or "checkpoint" in final_url.lower():
        raise RuntimeError(
            "Facebook ปฏิเสธสิทธิ์การเข้าถึง Story นี้ (ระบบพาไปหน้า Login/Checkpoint) — "
            "ไฟล์ cookies-facebook.txt อาจหมดอายุแล้ว กรุณา Export คุกกี้ Facebook ใหม่แล้วอัปเดตในเมนู 'Cookies' ครับ"
        )

    media = _extract_facebook_story_media_from_html(
        html_text,
        story_token=parsed_story["story_token"],
        story_numeric_id=parsed_story["story_numeric_id"],
    )
    if not media:
        if "login_form" in html_text or "<title>Log in to Facebook</title>" in html_text:
            raise RuntimeError(
                "Facebook แสดงหน้าล็อกอินแทนหน้า Story — ไฟล์ cookies-facebook.txt อาจหมดอายุแล้ว กรุณา Export คุกกี้ใหม่ครับ"
            )
        raise RuntimeError(
            "ไม่พบสื่อใน Facebook Story นี้ (Story อาจหมดอายุเกิน 24 ชม. ถูกลบ หรือบัญชีใน cookies-facebook.txt ไม่มีสิทธิ์เข้าดู Story นี้)"
        )

    author = media.get("author") or parsed_story["bucket_id"]
    sid = parsed_story["story_numeric_id"] or parsed_story["story_token"] or parsed_story["bucket_id"]
    is_video = bool(media.get("video_urls") or media.get("dash_video_url"))
    media.update({
        "id": sid,
        "bucket_id": parsed_story["bucket_id"],
        "story_token": parsed_story["story_token"],
        "title": f"Facebook Story - {author}",
        "media_type": "video" if is_video else "photo",
        "cookies_snapshot": cookies_list,
    })
    return media


def _resolve_instagram_share_url(url: str) -> str:
    """Resolve Instagram mobile /share/p/... or /share/reel/... URLs to canonical post/reel URLs."""
    if not re.search(r"instagram\.com/share/", url, re.IGNORECASE):
        return url
    if curl_requests:
        try:
            r = curl_requests.get(url, impersonate="chrome", allow_redirects=True, timeout=10)
            if r.url and "instagram.com" in r.url.lower() and "/share/" not in r.url.lower():
                return r.url.split("#", 1)[0]
        except Exception:
            pass
    try:
        r = requests.get(url, headers={"User-Agent": _BROWSER_UA}, allow_redirects=True, timeout=10)
        if r.url and "instagram.com" in r.url.lower() and "/share/" not in r.url.lower():
            return r.url.split("#", 1)[0]
    except Exception:
        pass
    return url


def extract_instagram_post_embed_media(url: str) -> Optional[Dict[str, Any]]:
    """Extract Instagram single post/reel/igtv/photo/carousel via public /embed/captioned/ without cookies."""
    if not curl_requests:
        return None
    url = _resolve_instagram_share_url(url)
    m = re.search(r"instagram\.com/(?:[^/]+/)?(p|reel|reels|tv)/([A-Za-z0-9_-]+)", url, re.IGNORECASE)
    if not m:
        return None
    kind_seg = m.group(1).lower()
    shortcode = m.group(2)
    embed_url = f"https://www.instagram.com/p/{shortcode}/embed/captioned/"
    try:
        resp = curl_requests.get(embed_url, impersonate="chrome", timeout=20)
        if resp.status_code != 200 or not resp.text:
            return None
    except Exception:
        return None

    html_text = resp.text
    ctx = _decode_instagram_context_json(html_text) or {}
    sm = (ctx.get("gql_data") or {}).get("shortcode_media") or {}

    media_entries: List[Dict[str, Any]] = []
    username = ""
    caption = ""
    duration_val = None

    if sm:
        username = str((sm.get("owner") or {}).get("username") or "")
        cap_edges = (sm.get("edge_media_to_caption") or {}).get("edges") or []
        if cap_edges and isinstance(cap_edges[0], dict):
            caption = str((cap_edges[0].get("node") or {}).get("text") or "")
        duration_val = sm.get("video_duration")

        sidecar_edges = (sm.get("edge_sidecar_to_children") or {}).get("edges") or []
        if sidecar_edges:
            for edge in sidecar_edges:
                node = edge.get("node") if isinstance(edge, dict) else {}
                if not isinstance(node, dict):
                    continue
                is_vid = bool(node.get("is_video"))
                v_url = str(node.get("video_url") or "")
                d_url = str(node.get("display_url") or "")
                if is_vid and v_url.startswith("http"):
                    media_entries.append({"type": "video", "url": v_url, "thumbnail": d_url})
                elif d_url.startswith("http"):
                    media_entries.append({"type": "image", "url": d_url, "thumbnail": d_url})
        else:
            is_vid = bool(sm.get("is_video"))
            v_url = str(sm.get("video_url") or "")
            d_url = str(sm.get("display_url") or "")
            if is_vid and v_url.startswith("http"):
                media_entries.append({"type": "video", "url": v_url, "thumbnail": d_url})
            elif d_url.startswith("http"):
                media_entries.append({"type": "image", "url": d_url, "thumbnail": d_url})

    # HTML fallback for single GraphImage posts where Instagram renders <img class="EmbeddedMediaImage">
    if not media_entries:
        m_img = re.search(
            r'class=["\']EmbeddedMediaImage["\'][^>]+src=["\']([^"\']+)["\']',
            html_text,
            re.IGNORECASE,
        )
        if m_img:
            img_url = html.unescape(m_img.group(1))
            if img_url.startswith("http"):
                media_entries.append({"type": "image", "url": img_url, "thumbnail": img_url})

    if not username:
        m_user = re.search(r'class=["\']UsernameText["\'][^>]*>([^<]+)<', html_text)
        if m_user:
            username = html.unescape(m_user.group(1)).strip()

    if not caption:
        m_cap = re.search(r'class=["\']Caption["\'][^>]*>(.*?)</div>', html_text, re.DOTALL)
        if m_cap:
            raw_cap = re.sub(r"<[^>]+>", " ", m_cap.group(1))
            caption = html.unescape(raw_cap).strip()

    if not media_entries:
        return None

    clean_title = re.sub(r"\s+", " ", caption).strip() if caption else f"Instagram #{shortcode}"
    if len(clean_title) > 120:
        clean_title = clean_title[:117] + "..."

    dims = sm.get("dimensions") if isinstance(sm.get("dimensions"), dict) else {}
    res_str = ""
    if dims.get("width") and dims.get("height"):
        res_str = f"{dims['width']}x{dims['height']}"

    return {
        "shortcode": shortcode,
        "kind": "igtv" if kind_seg == "tv" else ("reel" if kind_seg in ("reel", "reels") else "p"),
        "username": username,
        "title": clean_title,
        "description": re.sub(r"\s+", " ", caption).strip()[:380] if caption else clean_title,
        "duration": duration_val,
        "resolution": res_str,
        "entries": media_entries,
    }


def _scan_instagram_public_embed(url: str, limit: int = 30, offset: int = 0) -> Optional[Dict[str, Any]]:
    """Scan an Instagram public profile or single post/reel/igtv/carousel without cookies.txt."""
    if not curl_requests:
        return None
    url = _resolve_instagram_share_url(url)

    # 1) Single post / reel / tv URL
    if re.search(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv)/[A-Za-z0-9_-]+", url, re.IGNORECASE):
        post_data = extract_instagram_post_embed_media(url)
        if post_data and post_data.get("entries"):
            entries = post_data["entries"]
            shortcode = post_data["shortcode"]
            kind = post_data.get("kind") or "p"
            dur_val = post_data.get("duration")
            res_str = post_data.get("resolution") or ""
            try:
                dur_sec = max(0, int(float(dur_val))) if dur_val else 0
            except Exception:
                dur_sec = 0

            # If multi-slide album (GraphSidecar), expose every slide as a selectable item!
            if len(entries) > 1:
                slide_items: List[Dict[str, Any]] = []
                for idx, ent in enumerate(entries, start=1):
                    s_thumb = ent.get("thumbnail") or ent.get("url") or ""
                    s_proxy = ""
                    if s_thumb.startswith("http"):
                        tok = register_preview_asset(s_thumb, platform="instagram")
                        s_proxy = f"/api/preview-stream/{tok}"
                    s_type = "video" if ent.get("type") == "video" else "photo"
                    slide_items.append({
                        "id": f"{shortcode}_{idx}",
                        "title": f"[แผ่นที่ {idx}/{len(entries)}] {post_data['title']}",
                        "url": f"https://www.instagram.com/p/{shortcode}/?img_index={idx}",
                        "thumbnail": s_proxy or s_thumb,
                        "duration_str": _format_duration(dur_val) if s_type == "video" else "",
                        "duration_sec": dur_sec if s_type == "video" else 0,
                        "resolution": res_str,
                        "media_type": s_type,
                        "platform": "instagram",
                    })
                return {
                    "source_title": f"{post_data.get('username') or 'Instagram'} — {post_data['title']}",
                    "items": slide_items[offset : offset + limit],
                    "has_more": len(slide_items) > (offset + limit),
                }

            first_thumb = entries[0].get("thumbnail") or entries[0].get("url") or ""
            thumb_proxy = ""
            if first_thumb.startswith("http"):
                tok = register_preview_asset(first_thumb, platform="instagram")
                thumb_proxy = f"/api/preview-stream/{tok}"
            if entries[0].get("type") == "video":
                mtype = "igtv" if kind == "igtv" else ("reel" if kind == "reel" else "video")
            else:
                mtype = "photo"
            item_path = "tv" if kind == "igtv" else ("reel" if kind == "reel" else "p")
            item = {
                "id": shortcode,
                "title": post_data["title"],
                "url": f"https://www.instagram.com/{item_path}/{shortcode}/",
                "thumbnail": thumb_proxy or first_thumb,
                "duration_str": _format_duration(dur_val),
                "duration_sec": dur_sec,
                "resolution": res_str,
                "media_type": mtype,
                "platform": "instagram",
            }
            return {
                "source_title": post_data.get("username") or post_data["title"],
                "items": [item] if offset == 0 else [],
                "has_more": False,
            }
        return None

    # 2) Public profile URL: https://www.instagram.com/<username>/
    m_prof = re.search(r"instagram\.com/([A-Za-z0-9._]+)", url, re.IGNORECASE)
    if not m_prof:
        return None
    username = m_prof.group(1)
    if username.lower() in ("p", "reel", "reels", "stories", "tv", "explore", "accounts"):
        return None

    embed_url = f"https://www.instagram.com/{username}/embed/"
    try:
        resp = curl_requests.get(embed_url, impersonate="chrome", timeout=20)
        if resp.status_code != 200 or not resp.text:
            return None
    except Exception:
        return None

    ctx = _decode_instagram_context_json(resp.text) or {}
    context_obj = ctx.get("context") or {}
    graphql_media = context_obj.get("graphql_media") or []
    if not graphql_media:
        return None

    items: List[Dict[str, Any]] = []
    for entry in graphql_media:
        sm = entry.get("shortcode_media") if isinstance(entry, dict) else {}
        if not isinstance(sm, dict):
            continue
        shortcode = str(sm.get("shortcode") or "")
        if not shortcode:
            continue
        typename = str(sm.get("__typename") or "")
        is_video = bool(sm.get("is_video"))
        if typename == "GraphSidecar":
            mtype = "album"
        elif is_video or typename == "GraphVideo":
            prod_type = str(sm.get("product_type") or "").lower()
            mtype = "igtv" if prod_type == "igtv" else "reel"
        else:
            mtype = "photo"

        cap_edges = (sm.get("edge_media_to_caption") or {}).get("edges") or []
        caption = ""
        if cap_edges and isinstance(cap_edges[0], dict):
            caption = str((cap_edges[0].get("node") or {}).get("text") or "")
        title = re.sub(r"\s+", " ", caption).strip() if caption else f"Instagram {mtype} #{shortcode}"
        if len(title) > 100:
            title = title[:97] + "..."

        raw_thumb = str(sm.get("display_url") or "")
        thumb_proxy = ""
        if raw_thumb.startswith("http"):
            tok = register_preview_asset(raw_thumb, platform="instagram")
            thumb_proxy = f"/api/preview-stream/{tok}"

        kind_path = "reel" if is_video else "p"
        items.append({
            "id": shortcode,
            "title": title,
            "url": f"https://www.instagram.com/{kind_path}/{shortcode}/",
            "thumbnail": thumb_proxy or raw_thumb,
            "duration_str": "",
            "duration_sec": 0,
            "media_type": mtype,
            "platform": "instagram",
        })

    if not items:
        return None

    source_title = str(context_obj.get("full_name") or context_obj.get("username") or username)
    has_more = len(items) > (offset + limit)
    page_items = items[offset : offset + limit]
    return {"source_title": source_title, "items": page_items, "has_more": has_more}


def _scan_tiktok_public_embed(url: str, limit: int = 30, offset: int = 0) -> Optional[Dict[str, Any]]:
    """Fallback scanner for TikTok creator profiles using https://www.tiktok.com/embed/@<user>."""
    if not curl_requests:
        return None
    m = re.search(r"tiktok\.com/@([\w.-]+)", url, re.IGNORECASE)
    if not m or "/video/" in url.lower() or "/photo/" in url.lower():
        return None
    username = m.group(1)
    try:
        resp = curl_requests.get(f"https://www.tiktok.com/embed/@{username}", impersonate="chrome", timeout=20)
        if resp.status_code != 200 or not resp.text:
            return None
        m_state = re.search(
            r'<script[^>]+id=["\']__FRONTITY_CONNECT_STATE__["\'][^>]*>(.*?)</script>',
            resp.text,
            re.DOTALL,
        )
        if not m_state:
            return None
        data = json.loads(m_state.group(1))
        src_data = (data.get("source") or {}).get("data") or {}
        if not src_data:
            return None
        first_key = next(iter(src_data.keys()))
        entry = src_data.get(first_key) or {}
        vlist = entry.get("videoList") or []
        uinfo = entry.get("userInfo") or {}
        if not vlist:
            return None
        items: List[Dict[str, Any]] = []
        for v in vlist:
            vid = str(v.get("id") or "")
            if not vid:
                continue
            author = str(v.get("authorUniqueId") or uinfo.get("uniqueId") or username)
            desc = re.sub(r"\s+", " ", str(v.get("desc") or f"TikTok #{vid}")).strip()
            if len(desc) > 100:
                desc = desc[:97] + "..."
            thumb = str(v.get("coverUrl") or v.get("originCoverUrl") or "")
            is_photo = "photomode" in thumb.lower() or not v.get("playAddr")
            item_url = (
                f"https://www.tiktok.com/@{author}/photo/{vid}"
                if "photomode" in thumb.lower()
                else f"https://www.tiktok.com/@{author}/video/{vid}"
            )
            play_addr = str(v.get("playAddr") or "")
            preview_video_url = ""
            if play_addr.startswith("http"):
                tok = register_preview_asset(play_addr, platform="tiktok")
                preview_video_url = f"/api/preview-stream/{tok}"
            items.append({
                "id": vid,
                "title": desc,
                "url": item_url,
                "thumbnail": thumb,
                "duration_str": "",
                "duration_sec": 0,
                "media_type": "photo" if "photomode" in thumb.lower() else "video",
                "platform": "tiktok",
                "uploader": author,
                "preview_kind": "video" if preview_video_url else "images",
                "preview_video_url": preview_video_url,
                "preview_audio_url": "",
            })
        has_more = len(items) > (offset + limit)
        return {
            "source_title": str(uinfo.get("nickname") or uinfo.get("uniqueId") or username),
            "items": items[offset : offset + limit],
            "has_more": has_more,
        }
    except Exception:
        return None


def _parse_instagram_profile_url(url: str) -> Optional[tuple[str, str]]:
    """If URL points to an Instagram user profile (or profile sub-tab), return (username, url_section)."""
    # Exclude single post / reel / tv / share / explore / accounts URLs
    if re.search(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels|tv|share)/[A-Za-z0-9_-]+", url, re.IGNORECASE):
        return None
    if re.search(r"instagram\.com/(?:explore|accounts|direct|s)/", url, re.IGNORECASE):
        return None
    m_st = re.search(r"instagram\.com/stories/(?!highlights/)([A-Za-z0-9._]+)/?(?:\?|$)", url, re.IGNORECASE)
    if m_st:
        return (m_st.group(1), "stories")
    m_prof = re.search(
        r"instagram\.com/([A-Za-z0-9._]+)(?:/(posts|reels|stories|highlights|avatar))?/?(?:\?|#|$)",
        url,
        re.IGNORECASE,
    )
    if not m_prof:
        return None
    username = m_prof.group(1)
    if username.lower() in ("p", "reel", "reels", "stories", "tv", "explore", "accounts", "share", "s"):
        return None
    return (username, (m_prof.group(2) or "").lower())


def _extract_instagram_profile_header(username: str, cookies: Path | None = None) -> Optional[Dict[str, Any]]:
    """Fetch public or cookie-authenticated Instagram profile header (name, stats, avatar)."""
    if not curl_requests:
        return None
    profile_url = f"https://www.instagram.com/{username}/"
    try:
        resp = curl_requests.get(profile_url, impersonate="chrome", timeout=20)
        if resp.status_code != 200 or not resp.text:
            return None
    except Exception:
        return None

    text = resp.text
    og_title = ""
    og_desc = ""
    og_img = ""

    m_t = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', text, re.IGNORECASE)
    if m_t:
        og_title = html.unescape(m_t.group(1)).strip()
    m_d = re.search(r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']', text, re.IGNORECASE)
    if m_d:
        og_desc = html.unescape(m_d.group(1)).strip()
    m_i = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', text, re.IGNORECASE)
    if m_i:
        og_img = html.unescape(m_i.group(1)).strip()

    full_name = username
    m_name = re.match(r"^(.*?)\s*\(@([^)]+)\)", og_title)
    if m_name and m_name.group(1).strip():
        full_name = m_name.group(1).strip()

    stats_summary = ""
    if og_desc and " - " in og_desc:
        stats_summary = og_desc.split(" - ", 1)[0].strip()

    # Also check embed endpoint for verified / full_name / hd profile pic if available
    avatar_url = og_img
    try:
        r_emb = curl_requests.get(f"https://www.instagram.com/{username}/embed/", impersonate="chrome", timeout=12)
        if r_emb.status_code == 200 and r_emb.text:
            ctx = _decode_instagram_context_json(r_emb.text) or {}
            cobj = ctx.get("context") or {}
            if cobj.get("full_name"):
                full_name = str(cobj["full_name"])
            if cobj.get("profile_pic_url"):
                avatar_url = str(cobj["profile_pic_url"])
    except Exception:
        pass

    avatar_preview_url = ""
    if avatar_url.startswith("http"):
        tok = register_preview_asset(avatar_url, cookies_file=cookies, platform="instagram")
        avatar_preview_url = f"/api/preview-stream/{tok}"

    display_title = f"{full_name} (@{username})" if full_name and full_name.lower() != username.lower() else f"@{username}"
    return {
        "username": username,
        "full_name": full_name or username,
        "display_title": display_title,
        "stats": stats_summary,
        "avatar_url": avatar_url,
        "avatar_preview_url": avatar_preview_url,
        "profile_url": profile_url,
    }


def _build_ig_avatar_item(profile_info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    av_url = str(profile_info.get("avatar_url") or "")
    av_prev = str(profile_info.get("avatar_preview_url") or av_url)
    if not av_url.startswith("http"):
        return None
    return {
        "id": f"avatar_{profile_info['username']}",
        "title": f"รูปโปรไฟล์ของ {profile_info.get('display_title') or profile_info['username']}",
        "url": av_url,
        "thumbnail": av_prev,
        "duration_str": "",
        "duration_sec": 0,
        "media_type": "avatar",
        "platform": "instagram",
        "section": "avatar",
    }


def _scan_instagram_profile(
    url: str,
    cookies: Path | None,
    limit: int = 30,
    offset: int = 0,
    section: str = "all",
) -> Dict[str, Any]:
    """Unified Instagram profile scanner returning Profile Header + Posts, Reels, Stories, Highlights & Avatar."""
    parsed = _parse_instagram_profile_url(url)
    assert parsed is not None
    username, url_section = parsed
    req_section = (section or url_section or "all").strip().lower()
    if req_section not in ("all", "posts", "reels", "stories", "highlights", "avatar"):
        req_section = "all"

    has_cookies = bool(cookies and cookies.exists())
    profile_info = _extract_instagram_profile_header(username, cookies) or {
        "username": username,
        "full_name": username,
        "display_title": f"@{username}",
        "stats": "",
        "avatar_url": "",
        "avatar_preview_url": "",
        "profile_url": f"https://www.instagram.com/{username}/",
    }

    avatar_item: Optional[Dict[str, Any]] = None
    if has_cookies and req_section in ("avatar", "all"):
        try:
            av_res = _scan_with_gallery_dl(
                f"https://www.instagram.com/{username}/avatar/",
                "instagram",
                cookies,
                limit=1,
                offset=0,
                include_avatar=True,
            )
            av_items = av_res.get("items") or []
            if av_items:
                avatar_item = av_items[0]
                avatar_item["media_type"] = "avatar"
                avatar_item["title"] = f"รูปโปรไฟล์ HD ของ {profile_info['display_title']}"
                if profile_info.get("avatar_preview_url"):
                    # Keep the scontent/embed avatar preview URL (fbcdn.net often rejects proxy requests with 403)
                    avatar_item["thumbnail"] = profile_info["avatar_preview_url"]
                elif avatar_item.get("thumbnail"):
                    profile_info["avatar_preview_url"] = avatar_item["thumbnail"]
                if avatar_item.get("url") and not profile_info.get("avatar_url"):
                    profile_info["avatar_url"] = avatar_item["url"]
        except Exception:
            pass

    if not avatar_item:
        avatar_item = _build_ig_avatar_item(profile_info)

    if req_section == "avatar":
        return {
            "platform": "instagram",
            "source_title": profile_info["display_title"],
            "profile_info": profile_info,
            "section": "avatar",
            "requires_cookies": False,
            "notice": "" if has_cookies else "ดึงรูปโปรไฟล์และชื่อโปรไฟล์เรียบร้อย (หากต้องการความละเอียดสูงสุด HD และดึง Story/Highlights/โพสต์ทั้งหมด กรุณาใส่ Cookies Instagram)",
            "count": 1 if avatar_item else 0,
            "offset": 0,
            "has_more": False,
            "items": [avatar_item] if avatar_item else [],
        }

    items: List[Dict[str, Any]] = []
    has_more = False
    requires_cookies = False
    notice = ""

    if has_cookies:
        section_urls = {
            "posts": f"https://www.instagram.com/{username}/posts/",
            "reels": f"https://www.instagram.com/{username}/reels/",
            "stories": f"https://www.instagram.com/stories/{username}/",
            "highlights": f"https://www.instagram.com/{username}/highlights/",
        }
        if req_section == "all":
            if offset == 0 and avatar_item:
                items.append(avatar_item)
            # Fetch Posts, Reels, Stories, Highlights in parallel (~3x faster than sequential)
            from concurrent.futures import ThreadPoolExecutor

            per_sec_limit = max(6, min(20, limit // 2))
            seen_u = {it["url"] for it in items}
            cookie_failed_notice = ""
            sec_keys = ("posts", "reels", "stories", "highlights")

            def _fetch_ig_sec(sk: str):
                return sk, _scan_with_gallery_dl(
                    section_urls[sk],
                    "instagram",
                    cookies,
                    limit=per_sec_limit,
                    offset=0,
                )

            with ThreadPoolExecutor(max_workers=4) as pool:
                futs = [pool.submit(_fetch_ig_sec, sk) for sk in sec_keys]
                for fut in futs:
                    try:
                        _, sec_res = fut.result()
                        if sec_res.get("has_more"):
                            has_more = True
                        for it in sec_res.get("items") or []:
                            if it["url"] not in seen_u:
                                seen_u.add(it["url"])
                                items.append(it)
                    except Exception as sec_err:
                        err_s = str(sec_err)
                        if any(k in err_s.lower() for k in ("cookies", "หมดอายุ", "login", "authorization")):
                            cookie_failed_notice = err_s
            if cookie_failed_notice and len(items) <= (1 if avatar_item else 0):
                requires_cookies = True
                ig_embed = _scan_instagram_public_embed(f"https://www.instagram.com/{username}/", limit=limit, offset=offset)
                if ig_embed and ig_embed.get("items"):
                    for it in ig_embed["items"]:
                        if it["url"] not in seen_u:
                            seen_u.add(it["url"])
                            items.append(it)
                    notice = "ไฟล์ Cookies Instagram อาจหมดอายุ (แสดงรายการสาธารณะเบื้องต้นให้แทน — หากต้องการทั้งหมดกรุณาอัปเดต Cookies ใหม่)"
                else:
                    notice = cookie_failed_notice
        else:
            try:
                sec_res = _scan_with_gallery_dl(
                    section_urls[req_section],
                    "instagram",
                    cookies,
                    limit=limit,
                    offset=offset,
                )
                items.extend(sec_res.get("items") or [])
                has_more = bool(sec_res.get("has_more", False))
            except Exception as sec_err:
                notice = str(sec_err)
                if any(k in notice.lower() for k in ("cookies", "หมดอายุ", "login", "authorization")):
                    requires_cookies = True
                if req_section in ("posts", "reels") and not items:
                    ig_embed = _scan_instagram_public_embed(f"https://www.instagram.com/{username}/", limit=limit, offset=offset)
                    if ig_embed and ig_embed.get("items"):
                        for it in ig_embed["items"]:
                            if req_section == "reels" and it.get("media_type") != "video":
                                continue
                            items.append(it)
                        if items:
                            notice = "ไฟล์ Cookies Instagram อาจหมดอายุ (แสดงรายการสาธารณะเบื้องต้นให้แทน — หากต้องการทั้งหมดกรุณาอัปเดต Cookies ใหม่)"
    else:
        # Anonymous public mode: try Instagram /embed/ for public posts & reels
        if req_section in ("all", "posts", "reels"):
            if offset == 0 and avatar_item:
                items.append(avatar_item)
            ig_embed = _scan_instagram_public_embed(f"https://www.instagram.com/{username}/", limit=limit, offset=offset)
            if ig_embed and ig_embed.get("items"):
                for it in ig_embed["items"]:
                    if req_section == "reels" and it.get("media_type") != "video":
                        continue
                    items.append(it)
                requires_cookies = True
                notice = "แสดงข้อมูลโปรไฟล์ + รายการสาธารณะเบื้องต้นได้แล้ว หากต้องการดึง โพสต์ทั้งหมด, Reels, Story และ Highlights ของบัญชีนี้ กรุณาใส่ Cookies Instagram"
            else:
                requires_cookies = True
                notice = (
                    f"ดึงข้อมูลโปรไฟล์ {profile_info['display_title']} และรูปโปรไฟล์เรียบร้อยแล้ว! "
                    f"แต่บัญชีนี้จำกัดการดึง โพสต์ / Reels / Story / Highlights แบบไม่ล็อกอิน "
                    f"กรุณากดปุ่ม 'ตั้งค่า Cookies Instagram' ด้านล่าง (Export จาก Chrome แค่ 30 วินาที) หรือวางลิงก์โพสต์/Reels เดี่ยวโดยตรง"
                )
        else:
            if offset == 0 and avatar_item:
                items.append(avatar_item)
            requires_cookies = True
            sec_thai = "Story" if req_section == "stories" else "Highlights"
            notice = (
                f"การดึง {sec_thai} ของ Instagram บังคับต้องใช้ Cookies ที่ล็อกอินไว้ "
                f"(กดปุ่ม 'ตั้งค่า Cookies Instagram' ด้านล่างเพื่อวางคุกกี้ แล้วกดแท็บ {sec_thai} อีกครั้งได้เลยครับ)"
            )

    return {
        "platform": "instagram",
        "source_title": profile_info["display_title"],
        "profile_info": profile_info,
        "section": req_section,
        "requires_cookies": requires_cookies,
        "notice": notice,
        "count": len(items),
        "offset": offset,
        "has_more": has_more,
        "items": items,
    }


def _format_count_compact(val: Any) -> str:
    try:
        num = int(val)
    except Exception:
        return ""
    if num >= 1_000_000:
        return f"{num / 1_000_000:.1f}M"
    if num >= 1_000:
        return f"{num / 1_000:.1f}K"
    return str(num)


def _resolve_tiktok_short_url(url: str) -> str:
    if not any(h in url.lower() for h in ("vt.tiktok.com", "vm.tiktok.com", "tiktok.com/t/")):
        return url
    if curl_requests:
        try:
            r = curl_requests.get(url, impersonate="chrome", allow_redirects=True, timeout=10)
            if r.url and "tiktok.com" in r.url.lower():
                return r.url.split("?", 1)[0]
        except Exception:
            pass
    return url


def _parse_tiktok_profile_url(url: str) -> Optional[tuple[str, str]]:
    """If URL points to a TikTok user profile (or profile tab such as /stories), return (username, url_section)."""
    if re.search(r"tiktok\.com/(?:@[\w.-]+|share)/(?:video|photo)/\d+", url, re.IGNORECASE):
        return None
    if re.search(r"tiktok\.com/@[\w.-]+/stor(?:y|ies)/\d+", url, re.IGNORECASE):
        return None
    m = re.search(
        r"tiktok\.com/@([\w.-]+)(?:/(posts|videos|photos|stories|story|avatar))?/?(?:\?|#|$)",
        url,
        re.IGNORECASE,
    )
    if not m:
        return None
    sec = (m.group(2) or "").lower()
    if sec == "story":
        sec = "stories"
    return (m.group(1), sec)


def _init_tiktok_gdl_extractor(extractor_cls: Any, target_url: str, cookies: Path | None) -> Any:
    """Create and initialize a gallery-dl TikTok extractor with short fail-fast timeouts."""
    import gallery_dl.config as gdl_cfg
    import gallery_dl.output as gdl_out

    gdl_cfg.clear()
    gdl_cfg.set(("extractor",), "retries", 0)
    gdl_cfg.set(("extractor",), "timeout", 8)
    if cookies and cookies.exists():
        gdl_cfg.set(("extractor",), "cookies", str(cookies))

    ex = extractor_cls.from_url(target_url)
    if not ex:
        return None
    if not hasattr(ex.log, "traceback"):
        dummy = type("_Dummy", (), {"_logger_extra": {"job": None}})()
        ex.log = gdl_out.LoggerAdapter(ex.log, dummy)
    ex._retries = 0
    ex._timeout = 3
    ex.initialize()
    return ex


def _extract_tiktok_profile_info(
    username: str,
    cookies: Path | None = None,
) -> tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Fetch TikTok creator profile metadata, HD avatar, stats, and author ID."""
    import gallery_dl.extractor.tiktok as tt_ex

    profile_url = f"https://www.tiktok.com/@{username}"
    user_obj: Dict[str, Any] = {}
    stats_obj: Dict[str, Any] = {}
    jar_snapshot: List[Dict[str, Any]] = []

    cookie_attempts = [cookies, None] if (cookies and cookies.exists()) else [None]
    for ck in cookie_attempts:
        try:
            ex = _init_tiktok_gdl_extractor(tt_ex.TiktokAvatarExtractor, f"{profile_url}/avatar", ck)
            if not ex:
                continue
            ud = ex._extract_rehydration_data_user(profile_url, ("userInfo",)) or {}
            if isinstance(ud, dict) and ud.get("user"):
                user_obj = ud.get("user") or {}
                stats_obj = ud.get("stats") or ud.get("statsV2") or {}
                jar_snapshot = _snapshot_cookiejar(getattr(ex, "cookies", None))
                break
        except Exception:
            continue

    # Fallback: TikTok /embed/@<user> metadata
    if not user_obj and curl_requests:
        try:
            r_emb = curl_requests.get(f"https://www.tiktok.com/embed/@{username}", impersonate="chrome", timeout=15)
            if r_emb.status_code == 200 and r_emb.text:
                m_state = re.search(
                    r'<script[^>]+id=["\']__FRONTITY_CONNECT_STATE__["\'][^>]*>(.*?)</script>',
                    r_emb.text,
                    re.DOTALL,
                )
                if m_state:
                    data = json.loads(m_state.group(1))
                    src_data = (data.get("source") or {}).get("data") or {}
                    if src_data:
                        first_entry = next(iter(src_data.values())) or {}
                        uinfo = first_entry.get("userInfo") or {}
                        if uinfo:
                            user_obj = uinfo
        except Exception:
            pass

    uid_clean = str(user_obj.get("uniqueId") or username)
    nickname = str(user_obj.get("nickname") or uid_clean).strip()
    avatar_url = str(
        user_obj.get("avatarLarger")
        or user_obj.get("avatarMedium")
        or user_obj.get("avatarThumb")
        or user_obj.get("avatarUri")
        or ""
    )
    avatar_preview_url = ""
    if avatar_url.startswith("http"):
        tok = register_preview_asset(avatar_url, cookies_snapshot=jar_snapshot or None, platform="tiktok")
        avatar_preview_url = f"/api/preview-stream/{tok}"

    parts: List[str] = []
    followers_str = _format_count_compact(stats_obj.get("followerCount"))
    videos_str = _format_count_compact(stats_obj.get("videoCount"))
    if followers_str:
        parts.append(f"ผู้ติดตาม {followers_str}")
    if videos_str:
        parts.append(f"{videos_str} โพสต์")
    story_status = int(user_obj.get("UserStoryStatus") or 0) if str(user_obj.get("UserStoryStatus") or "").isdigit() else 0
    if story_status > 0:
        parts.append("มีสตอรี่ที่กำลังแสดง")

    display_title = f"{nickname} (@{uid_clean})" if nickname and nickname.lower() != uid_clean.lower() else f"@{uid_clean}"
    profile_info = {
        "username": uid_clean,
        "full_name": nickname or uid_clean,
        "display_title": display_title,
        "stats": " • ".join(parts) if parts else "โปรไฟล์ TikTok",
        "avatar_url": avatar_url,
        "avatar_preview_url": avatar_preview_url,
        "profile_url": f"https://www.tiktok.com/@{uid_clean}",
        "platform": "tiktok",
        "author_id": str(user_obj.get("id") or ""),
        "user_story_status": story_status,
    }
    avatar_item = None
    if avatar_url.startswith("http"):
        avatar_item = {
            "id": f"avatar_{uid_clean}",
            "title": f"รูปโปรไฟล์ HD ของ {display_title}",
            "url": avatar_url,
            "thumbnail": avatar_preview_url or avatar_url,
            "duration_str": "",
            "duration_sec": 0,
            "media_type": "avatar",
            "platform": "tiktok",
            "section": "avatar",
            "preview_kind": "images",
            "preview_images": [avatar_preview_url or avatar_url],
        }
    return profile_info, avatar_item


def extract_tiktok_stories(
    username: str,
    cookies: Path | None = None,
    author_id: str = "",
) -> List[Dict[str, Any]]:
    """Fetch active 24h TikTok Stories directly via /api/story/item_list/ (avoids gallery-dl 120s cursor bug)."""
    import gallery_dl.extractor.tiktok as tt_ex

    profile_url = f"https://www.tiktok.com/@{username}"
    cookie_attempts = [cookies, None] if (cookies and cookies.exists()) else [None]

    for ck in cookie_attempts:
        try:
            ex = _init_tiktok_gdl_extractor(tt_ex.TiktokStoriesExtractor, f"{profile_url}/stories", ck)
            if not ex:
                continue
            aid = author_id or ex._extract_author_id(profile_url, username)
            if not aid:
                continue

            cursor_val = "0"
            seen_ids = set()
            raw_stories: List[Dict[str, Any]] = []
            jar_snapshot = _snapshot_cookiejar(getattr(ex, "cookies", None))

            for _ in range(5):
                req_helper = tt_ex.TiktokStoryItemListRequest()
                query_params = {
                    "cursor": cursor_val,
                    "authorId": aid,
                    "loadBackward": "false",
                    "count": "15",
                }
                api_url, _ = req_helper._build_api_request_url(None, query_params)
                resp = ex.request(api_url, headers=tt_ex.generate_headers())
                data = resp.json() if resp.text else {}
                item_list = data.get("itemList")
                if not isinstance(item_list, list) or not item_list:
                    break
                for st_item in item_list:
                    sid = str(st_item.get("id") or "")
                    if sid and sid not in seen_ids:
                        seen_ids.add(sid)
                        raw_stories.append(st_item)
                has_more_after = bool(data.get("HasMoreAfter"))
                next_cur = str(data.get("MaxCursor") or "0")
                if not has_more_after or next_cur in ("", "0", cursor_val):
                    break
                cursor_val = next_cur

            # Re-capture jar snapshot in case request updated cookies
            jar_snapshot = _snapshot_cookiejar(getattr(ex, "cookies", None)) or jar_snapshot

            out_items: List[Dict[str, Any]] = []
            for idx, post in enumerate(raw_stories, 1):
                sid = str(post.get("id") or f"story_{idx}")
                author_info = post.get("author") if isinstance(post.get("author"), dict) else {}
                author_uid = str(author_info.get("uniqueId") or username)
                story_url = f"https://www.tiktok.com/@{author_uid}/story/{sid}"
                video_url_fallback = f"https://www.tiktok.com/@{author_uid}/video/{sid}"
                desc = re.sub(r"\s+", " ", str(post.get("desc") or "")).strip()
                title = desc or f"TikTok Story #{idx} (@{author_uid})"
                if len(title) > 100:
                    title = title[:97] + "..."

                image_post = post.get("imagePost") if isinstance(post.get("imagePost"), dict) else None
                video_obj = post.get("video") if isinstance(post.get("video"), dict) else {}
                music_obj = post.get("music") if isinstance(post.get("music"), dict) else {}

                raw_video_urls: List[str] = []
                if not image_post and video_obj:
                    try:
                        raw_video_urls = [u for u in ex._extract_video_urls(video_obj) if isinstance(u, str) and u.startswith("http")]
                    except Exception:
                        pa = str(video_obj.get("playAddr") or "")
                        if pa.startswith("http"):
                            raw_video_urls = [pa]

                raw_image_urls: List[str] = []
                if image_post:
                    for im in (image_post.get("images") or []):
                        u_list = ((im or {}).get("imageURL") or {}).get("urlList") or []
                        if u_list and str(u_list[0]).startswith("http"):
                            raw_image_urls.append(str(u_list[0]))

                raw_audio_url = str(music_obj.get("playUrl") or "") if music_obj.get("playUrl") else ""

                raw_thumb = str(
                    video_obj.get("cover")
                    or video_obj.get("originCover")
                    or video_obj.get("dynamicCover")
                    or (raw_image_urls[0] if raw_image_urls else "")
                )
                thumb_prox = ""
                if raw_thumb.startswith("http"):
                    t_tok = register_preview_asset(raw_thumb, cookies_snapshot=jar_snapshot or None, platform="tiktok")
                    thumb_prox = f"/api/preview-stream/{t_tok}"

                prev_vid = ""
                if raw_video_urls:
                    v_tok = register_preview_asset(raw_video_urls[0], cookies_snapshot=jar_snapshot or None, platform="tiktok")
                    prev_vid = f"/api/preview-stream/{v_tok}"

                prev_aud = ""
                if raw_audio_url.startswith("http"):
                    a_tok = register_preview_asset(raw_audio_url, cookies_snapshot=jar_snapshot or None, platform="tiktok")
                    prev_aud = f"/api/preview-stream/{a_tok}"

                prev_imgs: List[str] = []
                for img_u in raw_image_urls:
                    i_tok = register_preview_asset(img_u, cookies_snapshot=jar_snapshot or None, platform="tiktok")
                    prev_imgs.append(f"/api/preview-stream/{i_tok}")

                dur_val = video_obj.get("duration") or music_obj.get("duration") or 0
                try:
                    dur_sec = max(0, int(float(dur_val))) if dur_val else 0
                except Exception:
                    dur_sec = 0

                kind = "images" if (prev_imgs and not prev_vid) else "video"
                width = video_obj.get("width") or ""
                height = video_obj.get("height") or ""
                res_str = f"{width}x{height}" if (width and height) else ""
                preview_payload = {
                    "url": story_url,
                    "platform": "tiktok",
                    "media_type": "story",
                    "preview_kind": kind,
                    "title": title,
                    "uploader": author_uid,
                    "duration_str": _format_duration(dur_sec) if dur_sec else "",
                    "upload_date": "",
                    "view_count": None,
                    "resolution": res_str,
                    "max_quality_label": "TikTok Story",
                    "filesize_str": "",
                    "description": desc or title,
                    "thumbnail_url": thumb_prox,
                    "preview_video_url": prev_vid,
                    "preview_audio_url": prev_aud if kind == "images" else "",
                    "embed_url": "",
                    "preview_images": prev_imgs,
                }
                _cache_tiktok_story(
                    [story_url, video_url_fallback, f"id:{sid}"],
                    {
                        "id": sid,
                        "author": author_uid,
                        "title": title,
                        "video_urls": raw_video_urls,
                        "image_urls": raw_image_urls,
                        "audio_url": raw_audio_url,
                        "cookies_snapshot": jar_snapshot,
                        "preview_payload": preview_payload,
                    },
                )

                out_items.append({
                    "id": sid,
                    "title": title,
                    "url": story_url,
                    "thumbnail": thumb_prox or raw_thumb,
                    "duration_str": _format_duration(dur_sec) if dur_sec else "",
                    "duration_sec": dur_sec,
                    "media_type": "story",
                    "platform": "tiktok",
                    "section": "stories",
                    "preview_kind": kind,
                    "preview_video_url": prev_vid,
                    "preview_audio_url": prev_aud if kind == "images" else "",
                    "preview_images": prev_imgs if prev_imgs else ([thumb_prox] if thumb_prox else []),
                })
            return out_items
        except Exception:
            continue

    return []


def _scan_tiktok_posts_raw(
    clean_url: str,
    cookies: Path | None,
    limit: int,
    offset: int,
) -> Dict[str, Any]:
    """Scan TikTok regular posts (videos + photo carousels) using yt-dlp -> embed -> gallery-dl with anon fallback."""
    has_cookies = bool(cookies and cookies.exists())
    result: Dict[str, Any] = {"source_title": clean_url, "items": [], "has_more": False}
    yt_error = None
    try:
        result = _scan_with_ytdlp(clean_url, "tiktok", cookies, limit, offset)
    except Exception as e:
        yt_error = e

    if not result.get("items"):
        tt_embed = _scan_tiktok_public_embed(clean_url, limit, offset)
        if tt_embed and tt_embed.get("items"):
            result = tt_embed

    if not result.get("items"):
        try:
            result = _scan_with_gallery_dl(clean_url, "tiktok", cookies, limit, offset)
        except Exception:
            pass

    if not result.get("items") and has_cookies:
        try:
            anon_yt = _scan_with_ytdlp(clean_url, "tiktok", None, limit, offset)
            if anon_yt and anon_yt.get("items"):
                result = anon_yt
        except Exception:
            pass
        if not result.get("items"):
            try:
                anon_gdl = _scan_with_gallery_dl(clean_url, "tiktok", None, limit, offset)
                if anon_gdl and anon_gdl.get("items"):
                    result = anon_gdl
            except Exception:
                pass

    if not result.get("items") and yt_error and offset == 0:
        # Return empty safely if caller handles fallback/notice cleanly
        pass
    return result


def _scan_tiktok_profile(
    url: str,
    cookies: Path | None,
    limit: int = 30,
    offset: int = 0,
    section: str = "all",
) -> Dict[str, Any]:
    """Unified TikTok profile scanner returning Profile Card + All, Posts, Videos, Photos, Stories & Avatar."""
    parsed = _parse_tiktok_profile_url(url)
    assert parsed is not None
    username, url_section = parsed
    raw_sec = (section or "all").strip().lower()
    req_section = url_section if (raw_sec == "all" and url_section) else (raw_sec or url_section or "all")
    if req_section == "story":
        req_section = "stories"
    if req_section not in ("all", "posts", "videos", "photos", "stories", "avatar"):
        req_section = "all"

    has_cookies = bool(cookies and cookies.exists())
    profile_info, avatar_item = _extract_tiktok_profile_info(username, cookies)
    uid = profile_info["username"]
    author_id = str(profile_info.get("author_id") or "")
    base_profile_url = f"https://www.tiktok.com/@{uid}"

    if req_section == "avatar":
        return {
            "platform": "tiktok",
            "source_title": profile_info["display_title"],
            "profile_info": profile_info,
            "section": "avatar",
            "requires_cookies": False,
            "notice": "" if avatar_item else f"ไม่พบรูปโปรไฟล์ของ @{uid}",
            "count": 1 if avatar_item else 0,
            "offset": 0,
            "has_more": False,
            "items": [avatar_item] if avatar_item else [],
        }

    items: List[Dict[str, Any]] = []
    has_more = False
    requires_cookies = False
    notice = ""

    if req_section == "stories":
        stories = extract_tiktok_stories(uid, cookies, author_id=author_id)
        items.extend(stories)
        if not items:
            if not has_cookies:
                requires_cookies = True
                notice = (
                    f"ไม่พบสตอรี่สาธารณะที่กำลังแสดงอยู่ของ @{uid} ในขณะนี้ "
                    f"(สตอรี่ TikTok มีอายุ 24 ชม. หรืออาจจำกัดเฉพาะผู้ติดตาม หากต้องการดึงสตอรี่ที่ต้องล็อกอิน กรุณาใส่ Cookies TikTok)"
                )
            else:
                notice = (
                    f"ไม่พบสตอรี่ที่กำลังแสดงอยู่ของ @{uid} ในขณะนี้ "
                    f"(สตอรี่ TikTok มีอายุ 24 ชม. หรือหากเป็นสตอรี่เฉพาะเพื่อน กรุณาอัปเดต Cookies TikTok ให้เป็นปัจจุบัน)"
                )
    else:
        story_items: List[Dict[str, Any]] = []
        if req_section == "all" and offset == 0:
            story_items = extract_tiktok_stories(uid, cookies, author_id=author_id)

        posts_res = _scan_tiktok_posts_raw(base_profile_url, cookies, limit=limit, offset=offset)
        post_items = posts_res.get("items") or []
        has_more = bool(posts_res.get("has_more", False))

        if req_section == "videos":
            post_items = [it for it in post_items if str(it.get("media_type") or "").lower() == "video"]
        elif req_section == "photos":
            post_items = [
                it for it in post_items
                if str(it.get("media_type") or "").lower() == "photo"
                or str(it.get("media_type") or "").lower().startswith("album")
            ]

        seen_u = set()
        for it in story_items + post_items:
            u = it.get("url")
            if u and u not in seen_u:
                seen_u.add(u)
                items.append(it)

        if not items and offset == 0:
            if not has_cookies:
                requires_cookies = True
                notice = f"ไม่พบโพสต์หรือวิดีโอสาธารณะในโปรไฟล์ @{uid} (บัญชีนี้อาจตั้งเป็นส่วนตัว ต้องใส่ Cookies TikTok)"
            else:
                notice = f"ไม่พบรายการโพสต์ในโปรไฟล์ @{uid} (อาจเป็นบัญชีส่วนตัวที่ Cookies หมดอายุ)"

    return {
        "platform": "tiktok",
        "source_title": profile_info["display_title"],
        "profile_info": profile_info,
        "section": req_section,
        "requires_cookies": requires_cookies,
        "notice": notice,
        "count": len(items),
        "offset": offset,
        "has_more": has_more,
        "items": items,
    }


def scan_profile_or_playlist(
    url: str,
    limit: int = 30,
    offset: int = 0,
    section: str = "all",
    referer: Optional[str] = None,
) -> Dict[str, Any]:
    """Scan a profile, channel, playlist, or single media URL and return selectable items."""
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        raise ValueError("กรุณาระบุ URL ที่ถูกต้อง (ขึ้นต้นด้วย http:// หรือ https://)")

    limit = max(1, min(200, int(limit)))
    offset = max(0, min(1000, int(offset)))
    platform = detect_platform(clean_url)
    cookies = get_cookies_for_platform(platform)
    clean_referer = referer.strip() if referer and referer.strip().startswith(("http://", "https://")) else None
    is_manifest_url = _is_stream_manifest_url(clean_url)

    if platform == "facebook":
        clean_url = _resolve_facebook_share_url(clean_url)
        if is_facebook_story_url(clean_url):
            fb_story = extract_facebook_story_media(clean_url, cookies)
            thumb = ""
            if fb_story.get("thumbnail"):
                t_tok = register_preview_asset(
                    fb_story["thumbnail"],
                    headers={"Referer": "https://www.facebook.com/"},
                    cookies_file=cookies,
                    cookies_snapshot=fb_story.get("cookies_snapshot"),
                    platform="facebook",
                )
                thumb = f"/api/preview-stream/{t_tok}"
            dur_s = int(fb_story.get("duration_sec") or 0)
            dur_str = f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s > 0 else ""
            return {
                "platform": "facebook",
                "source_title": fb_story["title"],
                "count": 1,
                "offset": 0,
                "has_more": False,
                "items": [{
                    "id": fb_story["id"],
                    "title": fb_story["title"],
                    "url": clean_url,
                    "thumbnail": thumb,
                    "duration_str": dur_str,
                    "duration_sec": dur_s,
                    "resolution": "Story Video" if fb_story["media_type"] == "video" else "Story Photo",
                    "media_type": fb_story["media_type"],
                    "platform": "facebook",
                }],
            }

    if platform == "instagram":
        clean_url = _resolve_instagram_share_url(clean_url)
        if _parse_instagram_profile_url(clean_url):
            return _scan_instagram_profile(clean_url, cookies, limit=limit, offset=offset, section=section)
        if re.search(r"instagram\.com/(?:stories/highlights/|s/)", clean_url, re.IGNORECASE) and not (cookies and cookies.exists()):
            raise RuntimeError(
                "ลิงก์ Instagram Highlights / Stories แบบเจาะจงต้องใช้ไฟล์ cookies.txt ที่ล็อกอินไว้ "
                "(กดปุ่ม 'Cookies' มุมขวาบน -> แท็บ Instagram เพื่อวางคุกกี้แล้วลองใหม่อีกครั้งครับ)"
            )
        # Expand public single Carousel / Photo / IGTV / Reel posts per-slide cleanly like FastDl
        if re.search(r"instagram\.com/(?:[^/]+/)?(?:p|tv)/[A-Za-z0-9_-]+/?(?:\?|$)", clean_url, re.IGNORECASE):
            ig_single = _scan_instagram_public_embed(clean_url, limit, offset)
            if ig_single and ig_single.get("items"):
                return {
                    "platform": "instagram",
                    "source_title": ig_single.get("source_title") or clean_url,
                    "count": len(ig_single["items"]),
                    "offset": offset,
                    "has_more": bool(ig_single.get("has_more", False)),
                    "items": ig_single["items"],
                }

    if platform == "tiktok":
        clean_url = _normalize_tiktok_profile_url(_resolve_tiktok_short_url(clean_url))
        if _parse_tiktok_profile_url(clean_url):
            return _scan_tiktok_profile(clean_url, cookies, limit=limit, offset=offset, section=section)
        m_single_story = re.search(r"tiktok\.com/@([\w.-]+)/stor(?:y|ies)/(\d+)", clean_url, re.IGNORECASE)
        if m_single_story:
            s_user, s_id = m_single_story.group(1), m_single_story.group(2)
            stories = extract_tiktok_stories(s_user, cookies)
            matched = [it for it in stories if str(it.get("id")) == s_id]
            if matched:
                return {
                    "platform": "tiktok",
                    "source_title": f"TikTok Story @{s_user}",
                    "count": len(matched),
                    "offset": 0,
                    "has_more": False,
                    "items": matched,
                }
            # Fallback to single video/post URL for that story ID
            clean_url = f"https://www.tiktok.com/@{s_user}/video/{s_id}"

    if platform == "files":
        resolved_u = normalize_cloud_direct_url(clean_url)
        fname = Path(urlparse(resolved_u).path).name or urlparse(resolved_u).netloc or "Direct File"
        ext = Path(fname).suffix.lower()
        mtype = "photo" if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg", ".avif") else (
            "video" if ext in (".mp4", ".mkv", ".webm", ".mov") else "file"
        )
        return {
            "platform": "files",
            "source_title": fname,
            "count": 1,
            "offset": 0,
            "has_more": False,
            "items": [{
                "id": uuid.uuid4().hex[:8],
                "title": fname,
                "url": clean_url,
                "thumbnail": "",
                "duration_str": "",
                "duration_sec": 0,
                "resolution": ext.lstrip(".").upper() if ext else "FILE",
                "media_type": mtype,
                "platform": "files",
            }],
        }

    use_gallery_dl_first = (
        (platform == "instagram" and bool(cookies and cookies.exists()))
        or (platform == "tiktok" and ("/stories" in clean_url.lower() or "/photo/" in clean_url.lower()))
    )

    result: Dict[str, Any] = {"source_title": clean_url, "items": [], "has_more": False}

    has_cookies = bool(cookies and cookies.exists())
    if platform == "instagram" and not has_cookies:
        # Try Instagram public embed first (works without cookies.txt for posts, albums & reels!)
        ig_embed_res = _scan_instagram_public_embed(clean_url, limit, offset)
        if ig_embed_res and ig_embed_res.get("items"):
            result = ig_embed_res
        else:
            try:
                result = _scan_with_ytdlp(clean_url, platform, cookies, limit, offset)
                for it in result.get("items") or []:
                    th = str(it.get("thumbnail") or "")
                    if th.startswith("http"):
                        tok = register_preview_asset(th, platform="instagram")
                        it["thumbnail"] = f"/api/preview-stream/{tok}"
            except Exception:
                pass
    elif use_gallery_dl_first:
        try:
            result = _scan_with_gallery_dl(clean_url, platform, cookies, limit, offset)
        except Exception:
            pass

        if not result.get("items") and platform == "tiktok":
            tt_embed_res = _scan_tiktok_public_embed(clean_url, limit, offset)
            if tt_embed_res and tt_embed_res.get("items"):
                result = tt_embed_res

        if not result.get("items") and has_cookies and platform != "instagram":
            try:
                anon_res = _scan_with_gallery_dl(clean_url, platform, None, limit, offset)
                if anon_res and anon_res.get("items"):
                    result = anon_res
            except Exception:
                pass

        if not result.get("items") and platform == "instagram":
            ig_embed_res = _scan_instagram_public_embed(clean_url, limit, offset)
            if ig_embed_res and ig_embed_res.get("items"):
                result = ig_embed_res
    else:
        yt_error = None
        try:
            result = _scan_with_ytdlp(clean_url, platform, cookies, limit, offset, referer=clean_referer)
        except Exception as e:
            yt_error = e

        if not result.get("items") and platform == "tiktok":
            tt_embed_res = _scan_tiktok_public_embed(clean_url, limit, offset)
            if tt_embed_res and tt_embed_res.get("items"):
                result = tt_embed_res

        # Retry with browser Referer/Origin headers for general websites or .m3u8 streams that return 403
        if not result.get("items") and (platform == "other" or is_manifest_url):
            try:
                hdr_res = _scan_with_ytdlp(
                    clean_url,
                    platform,
                    None,
                    limit,
                    offset,
                    referer=clean_referer,
                    auto_headers=True,
                )
                if hdr_res and hdr_res.get("items"):
                    result = hdr_res
            except Exception as e2:
                if not yt_error:
                    yt_error = e2

            # Fallback using Chrome TLS impersonation (curl_cffi) to detect .m3u8 directly or embedded inside webpage HTML/iframes
            if not result.get("items"):
                web_res = extract_generic_webpage_streams(clean_url, referer=clean_referer)
                if web_res.get("items"):
                    result = web_res
                elif is_manifest_url and web_res.get("http_status") in (401, 403):
                    raise RuntimeError(
                        f"เว็บ/CDN ต้นทางปฏิเสธการเข้าถึง (HTTP {web_res['http_status']} Forbidden) — "
                        "ลิงก์สตรีม .m3u8 นี้มักล็อก Referer (หน้าเว็บต้นทาง) หรือโทเค็นหมดอายุ "
                        "แนะนำให้ใส่ 'ลิงก์หน้าเว็บต้นทาง (Referer)' ในตัวเลือกเพิ่มเติม หรือคัดลอกลิงก์ .m3u8 ใหม่จากหน้าเว็บครับ"
                    )

        gdl_err = None
        if not result.get("items") and not is_manifest_url:
            try:
                result = _scan_with_gallery_dl(clean_url, platform, cookies, limit, offset)
            except Exception as e:
                gdl_err = e

        # If cookies.txt is present but stale/rejected for a public URL, retry anonymously
        if not result.get("items") and has_cookies and platform != "instagram":
            try:
                anon_yt = _scan_with_ytdlp(clean_url, platform, None, limit, offset, referer=clean_referer)
                if anon_yt and anon_yt.get("items"):
                    result = anon_yt
            except Exception:
                pass
            if not result.get("items") and not is_manifest_url:
                try:
                    anon_gdl = _scan_with_gallery_dl(clean_url, platform, None, limit, offset)
                    if anon_gdl and anon_gdl.get("items"):
                        result = anon_gdl
                except Exception:
                    pass

        if not result.get("items"):
            if yt_error:
                yt_msg = str(yt_error)
                if platform in ("tiktok", "instagram", "facebook") and any(
                    k in yt_msg.lower()
                    for k in ("secondary user id", "login", "cookies", "private", "not available", "sign in")
                ):
                    plat_label = platform.capitalize()
                    if has_cookies:
                        raise RuntimeError(
                            f"ไม่สามารถดึงรายการโปรไฟล์ {plat_label} ได้ (ไฟล์ cookies.txt อาจหมดอายุ กรุณาอัปเดตคุกกี้ใหม่ หรือวางลิงก์คลิปโดยตรง)"
                        )
                    raise RuntimeError(
                        f"โปรไฟล์ {plat_label} นี้จำกัดการเข้าถึงแบบไม่ล็อกอิน ต้องใช้ไฟล์ cookies.txt จึงจะสแกนทั้งโปรไฟล์ได้ (กดปุ่ม 'ตั้งค่า Cookies' เพื่ออัปโหลด/วางคุกกี้ หรือวางลิงก์คลิปเดี่ยวแทน)"
                    )
                if "403" in yt_msg or "forbidden" in yt_msg.lower():
                    raise RuntimeError(
                        f"ไม่สามารถเข้าถึงลิงก์นี้ได้ ({yt_msg}) — หากเป็นเว็บสตรีมหรือ .m3u8 ที่ล็อกหน้าเว็บ แนะนำให้ใส่ลิงก์หน้าเว็บต้นทางในช่อง 'Referer' ใต้ตัวเลือกเพิ่มเติม หรือเปิดลิงก์จากหน้าเว็บต้นทางแล้วคัดลอก .m3u8 มาวางใหม่ครับ"
                    )
                if gdl_err and "unsupported url" not in str(gdl_err).lower():
                    raise RuntimeError(yt_msg)
                if platform == "other" or is_manifest_url:
                    raise RuntimeError(yt_msg)
            if gdl_err:
                if platform == "other" and "unsupported url" in str(gdl_err).lower():
                    raise RuntimeError(
                        "ไม่พบวิดีโอหรือสตรีม .m3u8 ที่ดึงได้อัตโนมัติจากหน้าเว็บนี้ — "
                        "แนะนำให้เปิดหน้านั้นกด F12 -> Network -> กรองคำว่า .m3u8 แล้วคัดลอกลิงก์ .m3u8 มาวางและกดปุ่ม 'โหลดตรง (.m3u8)' ครับ"
                    )
                raise RuntimeError(f"{gdl_err}")

    if not result.get("items") and offset == 0:
        if platform in ("instagram", "facebook", "tiktok"):
            plat_label = platform.capitalize()
            if has_cookies:
                raise RuntimeError(
                    f"ไม่พบรายการคลิปในโปรไฟล์ {plat_label} นี้ หรือไฟล์ cookies.txt อาจหมดอายุแล้ว"
                )
            raise RuntimeError(
                f"บัญชีหรือโปรไฟล์ {plat_label} นี้เป็นแบบส่วนตัวหรือจำกัดการเข้าถึง ต้องใช้ไฟล์ cookies.txt ที่ล็อกอินไว้ จึงจะสแกนดูรายการได้ (กดปุ่ม 'ตั้งค่า Cookies' เพื่ออัปโหลดหรือวางคุกกี้ได้เลย)"
            )
        raise RuntimeError("ไม่พบรายการคลิปหรือสื่อในลิงก์นี้")

    items = result.get("items") or []
    return {
        "platform": platform,
        "source_title": result.get("source_title") or clean_url,
        "count": len(items),
        "offset": offset,
        "has_more": bool(result.get("has_more", False)),
        "items": items,
    }


def _codec_browser_score(vcodec: str) -> int:
    """Score video codec by Chromium/Edge HTML5 <video> compatibility."""
    vc = (vcodec or "").lower()
    if any(k in vc for k in ("h264", "avc1", "avc3", "vp9", "vp09", "vp8")):
        return 3
    if any(k in vc for k in ("av01", "av1")):
        return 2
    if any(k in vc for k in ("h265", "hevc", "hev1", "hvc1", "bytevc")):
        return 0
    return 1


def _extract_ytdlp_preview(url: str, platform: str, cookies: Path | None) -> Optional[Dict[str, Any]]:
    ydl_opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
    }
    if platform == "youtube":
        # Preserve full HD metadata via default client while also enabling progressive MP4 (H.264+AAC)
        ydl_opts["extractor_args"] = {"youtube": {"player_client": ["default", "android"]}}
    if cookies and cookies.exists():
        ydl_opts["cookiefile"] = str(cookies)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        jar_snapshot = _snapshot_cookiejar(getattr(ydl, "cookiejar", None))

    if not info:
        return None

    # Handle single-item playlist wrapper if returned
    if info.get("_type") == "playlist":
        entries = list(info.get("entries") or [])
        if not entries:
            return None
        info = entries[0]

    formats = [f for f in (info.get("formats") or []) if isinstance(f, dict)]
    max_height = 0
    max_res = ""
    for f in formats:
        h = f.get("height") or 0
        w = f.get("width") or 0
        if f.get("vcodec") not in (None, "none") and h > max_height:
            max_height = h
            if w and h:
                max_res = f"{w}x{h}"

    if not max_height and info.get("height"):
        max_height = info.get("height") or 0
        if info.get("width"):
            max_res = f"{info.get('width')}x{max_height}"

    max_quality_label = ""
    if max_height >= 2160:
        max_quality_label = f"4K ({max_height}p)"
    elif max_height >= 1440:
        max_quality_label = f"2K ({max_height}p)"
    elif max_height > 0:
        max_quality_label = f"{max_height}p"

    # 1) Pick best browser-playable progressive MP4/WebM with BOTH video & audio
    progressive = []
    for f in formats:
        f_url = f.get("url") or ""
        proto = (f.get("protocol") or "").lower()
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        ext = (f.get("ext") or "").lower()
        if (
            f_url.startswith(("http://", "https://"))
            and proto in ("https", "http", "")
            and vcodec != "none"
            and acodec != "none"
            and ext in ("mp4", "webm", "mov")
        ):
            progressive.append(f)

    # Prefer browser-safe H.264/VP9 formats over HEVC/bytevc1, and <= 1080p for fast load
    safe_prog = [f for f in progressive if _codec_browser_score(f.get("vcodec") or "") >= 2]
    prog_pool = safe_prog or progressive
    under_1080 = [f for f in prog_pool if (f.get("height") or 0) <= 1080]
    pool = under_1080 or prog_pool
    chosen_fmt = None
    if pool:
        chosen_fmt = max(
            pool,
            key=lambda f: (
                _codec_browser_score(f.get("vcodec") or ""),
                1 if (f.get("ext") or "").lower() == "mp4" else 0,
                f.get("height") or 0,
                f.get("tbr") or 0,
            ),
        )

    preview_video_url = ""
    preview_audio_url = ""
    chosen_headers = dict(info.get("http_headers") or {})
    if chosen_fmt and chosen_fmt.get("url"):
        fmt_headers = dict(chosen_fmt.get("http_headers") or chosen_headers)
        tok = register_preview_asset(
            chosen_fmt["url"],
            headers=fmt_headers,
            cookies_file=cookies,
            cookies_snapshot=jar_snapshot,
            platform=platform,
        )
        preview_video_url = f"/api/preview-stream/{tok}"
    elif (
        (info.get("url") or "").startswith(("http://", "https://"))
        and (info.get("ext") or "").lower() in ("mp4", "webm", "mov")
        and (info.get("vcodec") or "none") != "none"
        and (info.get("acodec") or "none") != "none"
    ):
        tok = register_preview_asset(
            info["url"],
            headers=chosen_headers,
            cookies_file=cookies,
            cookies_snapshot=jar_snapshot,
            platform=platform,
        )
        preview_video_url = f"/api/preview-stream/{tok}"
    else:
        # 2) Fallback for DASH-only platforms (e.g., Instagram/Facebook): pair video-only + audio-only
        video_only = []
        audio_only = []
        for f in formats:
            f_url = f.get("url") or ""
            proto = (f.get("protocol") or "").lower()
            vcodec = f.get("vcodec") or "none"
            acodec = f.get("acodec") or "none"
            ext = (f.get("ext") or "").lower()
            if not f_url.startswith(("http://", "https://")) or proto not in ("https", "http", ""):
                continue
            if vcodec != "none" and ext in ("mp4", "webm", "mov"):
                video_only.append(f)
            elif acodec != "none" and vcodec == "none" and ext in ("m4a", "mp4", "mp3", "aac", "webm", "ogg"):
                audio_only.append(f)

        safe_v = [f for f in video_only if _codec_browser_score(f.get("vcodec") or "") >= 2] or video_only
        v_under = [f for f in safe_v if (f.get("height") or 0) <= 1080] or safe_v
        if v_under:
            v_best = max(
                v_under,
                key=lambda f: (
                    _codec_browser_score(f.get("vcodec") or ""),
                    1 if (f.get("ext") or "").lower() == "mp4" else 0,
                    f.get("height") or 0,
                    f.get("tbr") or 0,
                ),
            )
            v_headers = dict(v_best.get("http_headers") or chosen_headers)
            v_tok = register_preview_asset(
                v_best["url"],
                headers=v_headers,
                cookies_file=cookies,
                cookies_snapshot=jar_snapshot,
                platform=platform,
            )
            preview_video_url = f"/api/preview-stream/{v_tok}"
            chosen_fmt = v_best

            if audio_only:
                a_best = max(
                    audio_only,
                    key=lambda f: (
                        1 if (f.get("ext") or "").lower() in ("m4a", "mp4", "mp3", "aac") else 0,
                        f.get("abr") or f.get("tbr") or 0,
                    ),
                )
                a_headers = dict(a_best.get("http_headers") or chosen_headers)
                a_tok = register_preview_asset(
                    a_best["url"],
                    headers=a_headers,
                    cookies_file=cookies,
                    cookies_snapshot=jar_snapshot,
                    platform=platform,
                )
                preview_audio_url = f"/api/preview-stream/{a_tok}"

    raw_thumb = _pick_thumbnail(info)
    thumbnail_proxy = ""
    if raw_thumb.startswith(("http://", "https://")):
        t_tok = register_preview_asset(
            raw_thumb,
            headers=chosen_headers,
            cookies_file=cookies,
            cookies_snapshot=jar_snapshot,
            platform=platform,
        )
        thumbnail_proxy = f"/api/preview-stream/{t_tok}"

    vid_id = str(info.get("id") or "")
    embed_url = ""
    if platform == "youtube" and vid_id:
        embed_url = f"https://www.youtube.com/embed/{vid_id}?rel=0"

    filesize_approx = (
        info.get("filesize")
        or info.get("filesize_approx")
        or (chosen_fmt.get("filesize") or chosen_fmt.get("filesize_approx") if chosen_fmt else None)
    )
    desc = re.sub(r"\s+", " ", str(info.get("description") or "")).strip()
    if len(desc) > 340:
        desc = desc[:337] + "..."

    media_type = "short" if "/shorts/" in url.lower() else "video"
    if not preview_video_url and not embed_url and thumbnail_proxy:
        media_type = "photo"
        if platform == "tiktok":
            note = "หมายเหตุ: คลิปนี้ติดสิทธิ์ปักตะกร้า/จำกัดสิทธิ์จาก TikTok จึงแสดงได้เฉพาะภาพปกและเสียง MP3 (หากต้องการพรีวิว/โหลดวิดีโอเต็ม ต้องใส่ cookies-tiktok.txt)"
            desc = f"{desc} | {note}" if desc else note

    return {
        "url": info.get("webpage_url") or url,
        "platform": platform,
        "media_type": media_type,
        "preview_kind": "video" if preview_video_url else ("embed" if embed_url else "image"),
        "title": str(info.get("title") or info.get("fulltitle") or url).strip(),
        "uploader": str(info.get("uploader") or info.get("channel") or ""),
        "duration_str": _format_duration(info.get("duration")),
        "upload_date": _format_upload_date(info.get("upload_date")),
        "view_count": info.get("view_count"),
        "resolution": max_res,
        "max_quality_label": max_quality_label,
        "filesize_str": _format_bytes(filesize_approx),
        "description": desc,
        "thumbnail_url": thumbnail_proxy or raw_thumb,
        "preview_video_url": preview_video_url,
        "preview_audio_url": preview_audio_url,
        "embed_url": embed_url,
        "preview_images": [thumbnail_proxy] if thumbnail_proxy else [],
    }


_GDL_PREVIEW_SUBPROC_CODE = """
import json, sys
import gallery_dl.config as cfg
import gallery_dl.extractor as ex
import gallery_dl.output as out

url, platform, cookie_file = sys.argv[1], sys.argv[2], sys.argv[3]
cfg.clear()
cfg.set(("extractor",), "range", "1-40")
cfg.set(("extractor",), "retries", 4)
cfg.set(("extractor",), "retry-codes", [403, 429])
cfg.set(("extractor",), "sleep-retries", 1.0)
if platform == "instagram":
    cfg.set(("extractor", "instagram"), "videos", "merged")
if cookie_file:
    cfg.set(("extractor",), "cookies", cookie_file)

extractor = ex.find(url)
if not extractor:
    print(json.dumps({"urls": [], "cookies": []}))
    sys.exit(0)

if not hasattr(extractor.log, "traceback"):
    dummy = type("_Dummy", (), {"_logger_extra": {"job": None}})()
    extractor.log = out.LoggerAdapter(extractor.log, dummy)

extractor.initialize()
urls = []
for msg in extractor:
    if isinstance(msg, tuple) and msg[0] == 3 and len(msg) >= 3:
        meta = dict(msg[2]) if isinstance(msg[2], dict) else {}
        slim = {
            "extension": meta.get("extension"),
            "type": meta.get("type"),
            "title": meta.get("title"),
            "description": meta.get("description"),
            "caption": meta.get("caption"),
            "desc": meta.get("desc"),
            "username": meta.get("username"),
            "user": meta.get("user"),
            "author": meta.get("author"),
            "duration": meta.get("duration"),
            "width": meta.get("width"),
            "height": meta.get("height"),
            "display_url": meta.get("display_url"),
            "thumbnail": meta.get("thumbnail"),
            "video": meta.get("video"),
        }
        urls.append([str(msg[1]), slim])
        if len(urls) >= 40:
            break

ck = []
for c in (getattr(extractor, "cookies", None) or []):
    ck.append({
        "name": getattr(c, "name", ""),
        "value": getattr(c, "value", ""),
        "domain": getattr(c, "domain", ""),
        "path": getattr(c, "path", "/"),
    })

print(json.dumps({"urls": urls, "cookies": ck}, default=str))
"""


def _extract_gallery_dl_preview(url: str, platform: str, cookies: Path | None) -> Optional[Dict[str, Any]]:
    images: List[str] = []
    videos: List[str] = []
    meta_first: Dict[str, Any] = {}
    jar_snapshot: List[Dict[str, Any]] = []
    collected_urls: List[tuple[str, Dict[str, Any]]] = []

    cookie_arg = str(cookies) if (cookies and cookies.exists()) else ""
    if cookie_arg:
        cookie_schedule = [cookie_arg, "", ""] if platform == "tiktok" else [cookie_arg, ""]
    else:
        cookie_schedule = [""] * (3 if platform == "tiktok" else 2)

    for attempt, active_cookie in enumerate(cookie_schedule):
        proc = subprocess.run(
            [sys.executable, "-c", _GDL_PREVIEW_SUBPROC_CODE, url, platform, active_cookie],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
        raw_out = (proc.stdout or "").strip()
        if raw_out:
            last_line = raw_out.splitlines()[-1].strip()
            try:
                parsed = json.loads(last_line)
                collected_urls = [
                    (str(item[0]), item[1] if isinstance(item[1], dict) else {})
                    for item in (parsed.get("urls") or [])
                    if isinstance(item, list) and len(item) >= 2
                ]
                jar_snapshot = parsed.get("cookies") or []
            except json.JSONDecodeError:
                pass
        if collected_urls:
            break
        if attempt + 1 < len(cookie_schedule) and platform == "tiktok":
            time.sleep(0.8 * (attempt + 1))

    for media_url, meta in collected_urls:
        if not meta_first:
            meta_first = meta
        url_path = media_url.split("?", 1)[0].lower()
        last_seg = url_path.rsplit("/", 1)[-1]
        url_ext = last_seg.rsplit(".", 1)[-1] if "." in last_seg else ""
        meta_ext = (meta.get("extension") or "").lower()
        ext = url_ext if url_ext in ("mp4", "mov", "webm", "jpg", "jpeg", "png", "webp", "gif", "mp3", "m4a") else meta_ext
        if media_url.startswith(("http://", "https://")):
            if ext in ("jpg", "jpeg", "png", "webp", "gif") or "photomode-image" in url_path:
                tok = register_preview_asset(
                    media_url,
                    cookies_file=cookies,
                    cookies_snapshot=jar_snapshot,
                    platform=platform,
                )
                images.append(f"/api/preview-stream/{tok}")
            elif ext in ("mp4", "mov", "webm") or (meta.get("type") == "video" and ext not in ("mp3", "m4a", "aac")):
                tok = register_preview_asset(
                    media_url,
                    cookies_file=cookies,
                    cookies_snapshot=jar_snapshot,
                    platform=platform,
                )
                videos.append(f"/api/preview-stream/{tok}")

    if not images and not videos:
        return None

    thumb_fallback = str(
        meta_first.get("display_url")
        or meta_first.get("thumbnail")
        or (meta_first.get("video") or {}).get("cover")
        or ""
    )
    if not images and thumb_fallback.startswith("http"):
        t_tok = register_preview_asset(
            thumb_fallback,
            cookies_file=cookies,
            cookies_snapshot=jar_snapshot,
            platform=platform,
        )
        images.append(f"/api/preview-stream/{t_tok}")

    title = (
        meta_first.get("title")
        or meta_first.get("description")
        or meta_first.get("caption")
        or meta_first.get("desc")
        or url
    )
    title = re.sub(r"\s+", " ", str(title)).strip()
    if len(title) > 160:
        title = title[:157] + "..."

    author = meta_first.get("author")
    uploader = (
        meta_first.get("username")
        or meta_first.get("user")
        or (author.get("uniqueId") if isinstance(author, dict) else "")
        or ""
    )

    is_album = len(images) > 1 and not videos
    mtype = "album" if len(images) > 1 else ("video" if videos else "photo")
    res_str = ""
    if meta_first.get("width") and meta_first.get("height"):
        res_str = f"{meta_first['width']}x{meta_first['height']}"

    return {
        "url": url,
        "platform": platform,
        "media_type": mtype,
        "preview_kind": "video" if videos and not is_album else "images",
        "title": title,
        "uploader": str(uploader),
        "duration_str": _format_duration(meta_first.get("duration")),
        "upload_date": "",
        "view_count": None,
        "resolution": res_str,
        "max_quality_label": "",
        "filesize_str": "",
        "description": title,
        "thumbnail_url": images[0] if images else "",
        "preview_video_url": videos[0] if videos else "",
        "preview_audio_url": "",
        "embed_url": "",
        "preview_images": images,
    }


def _extract_instagram_embed_preview(url: str, cookies: Path | None) -> Optional[Dict[str, Any]]:
    post_data = extract_instagram_post_embed_media(url)
    if not post_data or not post_data.get("entries"):
        return None
    all_entries = post_data["entries"]
    m_slide = re.search(r"[?&]img_index=(\d+)", url)
    slide_idx = int(m_slide.group(1)) if m_slide else None
    if slide_idx and 1 <= slide_idx <= len(all_entries):
        entries = [all_entries[slide_idx - 1]]
        title_prefix = f"[แผ่นที่ {slide_idx}/{len(all_entries)}] "
    else:
        entries = all_entries
        title_prefix = ""

    images: List[str] = []
    videos: List[str] = []
    for ent in entries:
        u = str(ent.get("url") or "")
        th = str(ent.get("thumbnail") or "")
        if ent.get("type") == "video" and u.startswith("http"):
            v_tok = register_preview_asset(u, cookies_file=cookies, platform="instagram")
            videos.append(f"/api/preview-stream/{v_tok}")
            if th.startswith("http"):
                t_tok = register_preview_asset(th, cookies_file=cookies, platform="instagram")
                images.append(f"/api/preview-stream/{t_tok}")
        elif u.startswith("http"):
            i_tok = register_preview_asset(u, cookies_file=cookies, platform="instagram")
            images.append(f"/api/preview-stream/{i_tok}")

    if not images and not videos:
        return None

    is_album = len(entries) > 1
    mtype = f"album ({len(entries)})" if is_album else ("video" if videos else "photo")
    return {
        "url": url if slide_idx else f"https://www.instagram.com/p/{post_data['shortcode']}/",
        "platform": "instagram",
        "media_type": mtype,
        "preview_kind": "video" if videos and not is_album else "images",
        "title": f"{title_prefix}{post_data.get('title') or url}",
        "uploader": post_data.get("username") or "",
        "duration_str": _format_duration(post_data.get("duration")),
        "upload_date": "",
        "view_count": None,
        "resolution": "1080p",
        "max_quality_label": "Original HD",
        "filesize_str": "",
        "description": post_data.get("description") or post_data.get("title") or "",
        "thumbnail_url": images[0] if images else "",
        "preview_video_url": videos[0] if videos else "",
        "preview_audio_url": "",
        "embed_url": "",
        "preview_images": images,
    }


def get_media_preview(url: str) -> Dict[str, Any]:
    """Extract rich metadata and browser-playable preview stream/images for a single URL."""
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        raise ValueError("URL ไม่ถูกต้อง")

    platform = detect_platform(clean_url)
    cookies = get_cookies_for_platform(platform)
    has_cookies = bool(cookies and cookies.exists())

    # Direct media CDN URL (e.g. Instagram highlight MP4, avatar, or direct .jpg/.png/.webp asset)
    path_no_qs = clean_url.split("?", 1)[0].lower()
    if any(path_no_qs.endswith(ext) for ext in (".mp4", ".mov", ".webm")):
        tok = register_preview_asset(clean_url, cookies_file=cookies, platform=platform)
        prox = f"/api/preview-stream/{tok}"
        return {
            "url": clean_url,
            "platform": platform,
            "media_type": "video",
            "preview_kind": "video",
            "title": "ตัวอย่างวิดีโอต้นฉบับ",
            "uploader": "",
            "duration_str": "",
            "upload_date": "",
            "view_count": None,
            "resolution": "",
            "max_quality_label": "Original MP4",
            "filesize_str": "",
            "description": "",
            "thumbnail_url": "",
            "preview_video_url": prox,
            "preview_audio_url": "",
            "embed_url": "",
            "preview_images": [],
        }

    if any(path_no_qs.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif")):
        tok = register_preview_asset(clean_url, cookies_file=cookies, platform=platform)
        prox = f"/api/preview-stream/{tok}"
        return {
            "url": clean_url,
            "platform": platform,
            "media_type": "photo",
            "preview_kind": "images",
            "title": "ตัวอย่างรูปภาพต้นฉบับ",
            "uploader": "",
            "duration_str": "",
            "upload_date": "",
            "view_count": None,
            "resolution": "",
            "max_quality_label": "Original Image",
            "filesize_str": "",
            "description": clean_url,
            "thumbnail_url": prox,
            "preview_video_url": "",
            "preview_audio_url": "",
            "embed_url": "",
            "preview_images": [prox],
        }

    if platform == "facebook":
        clean_url = _resolve_facebook_share_url(clean_url)
        if is_facebook_story_url(clean_url):
            fb_story = extract_facebook_story_media(clean_url, cookies)
            fb_headers = {"Referer": "https://www.facebook.com/"}
            snap = fb_story.get("cookies_snapshot")
            thumb_prox = ""
            if fb_story.get("thumbnail"):
                t_tok = register_preview_asset(
                    fb_story["thumbnail"],
                    headers=fb_headers,
                    cookies_file=cookies,
                    cookies_snapshot=snap,
                    platform="facebook",
                )
                thumb_prox = f"/api/preview-stream/{t_tok}"

            dur_s = int(fb_story.get("duration_sec") or 0)
            dur_str = f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s > 0 else ""

            if fb_story["media_type"] == "video":
                vid_url = (fb_story.get("video_urls") or [""])[0] or fb_story.get("dash_video_url") or ""
                v_tok = register_preview_asset(
                    vid_url,
                    headers=fb_headers,
                    cookies_file=cookies,
                    cookies_snapshot=snap,
                    platform="facebook",
                )
                a_prox = ""
                if not fb_story.get("video_urls") and fb_story.get("dash_audio_url"):
                    a_tok = register_preview_asset(
                        fb_story["dash_audio_url"],
                        headers=fb_headers,
                        cookies_file=cookies,
                        cookies_snapshot=snap,
                        platform="facebook",
                    )
                    a_prox = f"/api/preview-stream/{a_tok}"
                return {
                    "platform": "facebook",
                    "preview_kind": "video",
                    "title": fb_story["title"],
                    "uploader": fb_story.get("author") or "",
                    "duration_str": dur_str,
                    "max_quality_label": "Story Video",
                    "filesize_str": "",
                    "description": clean_url,
                    "thumbnail_url": thumb_prox,
                    "preview_video_url": f"/api/preview-stream/{v_tok}",
                    "preview_audio_url": a_prox,
                    "embed_url": "",
                    "preview_images": [thumb_prox] if thumb_prox else [],
                }

            img_prox_list = []
            for img_u in fb_story.get("image_urls") or []:
                i_tok = register_preview_asset(
                    img_u,
                    headers=fb_headers,
                    cookies_file=cookies,
                    cookies_snapshot=snap,
                    platform="facebook",
                )
                img_prox_list.append(f"/api/preview-stream/{i_tok}")
            return {
                "platform": "facebook",
                "preview_kind": "images",
                "title": fb_story["title"],
                "uploader": fb_story.get("author") or "",
                "duration_str": "",
                "max_quality_label": "Story Photo",
                "filesize_str": "",
                "description": clean_url,
                "thumbnail_url": img_prox_list[0] if img_prox_list else thumb_prox,
                "preview_video_url": "",
                "preview_audio_url": "",
                "embed_url": "",
                "preview_images": img_prox_list,
            }

    if platform == "tiktok":
        clean_url = _normalize_tiktok_profile_url(_resolve_tiktok_short_url(clean_url))
        cached_story = get_cached_tiktok_story(clean_url)
        if cached_story and isinstance(cached_story.get("preview_payload"), dict):
            return cached_story["preview_payload"]
        m_single_story = re.search(r"tiktok\.com/@([\w.-]+)/stor(?:y|ies)/(\d+)", clean_url, re.IGNORECASE)
        if m_single_story:
            s_user, s_id = m_single_story.group(1), m_single_story.group(2)
            extract_tiktok_stories(s_user, cookies)
            cached_story = get_cached_tiktok_story(f"id:{s_id}")
            if cached_story and isinstance(cached_story.get("preview_payload"), dict):
                return cached_story["preview_payload"]
            clean_url = f"https://www.tiktok.com/@{s_user}/video/{s_id}"

    if platform == "instagram":
        clean_url = _resolve_instagram_share_url(clean_url)
        # For Reels/Videos, yt-dlp gives full progressive/DASH video+audio; for Photos/Albums, embed gives all slides!
        if "/reel/" not in clean_url.lower() and "/reels/" not in clean_url.lower():
            ig_prev = _extract_instagram_embed_preview(clean_url, cookies)
            if ig_prev and (ig_prev.get("preview_kind") == "images" or ig_prev.get("preview_video_url")):
                return ig_prev

    prefer_gallery = (
        (platform == "instagram" and has_cookies)
        or (platform == "tiktok" and "/photo/" in clean_url.lower())
    )

    if prefer_gallery:
        try:
            gdl_res = _extract_gallery_dl_preview(clean_url, platform, cookies)
            if gdl_res:
                return gdl_res
        except Exception:
            pass

    yt_target_url = (
        re.sub(r"/photo/(\d+)", r"/video/\1", clean_url)
        if platform == "tiktok" and "/photo/" in clean_url.lower()
        else clean_url
    )
    yt_err = None
    try:
        yt_res = _extract_ytdlp_preview(yt_target_url, platform, cookies)
        if yt_res:
            return yt_res
    except Exception as e:
        yt_err = e

    if has_cookies and platform != "instagram":
        try:
            yt_anon = _extract_ytdlp_preview(yt_target_url, platform, None)
            if yt_anon:
                return yt_anon
        except Exception:
            pass

    if platform == "instagram":
        ig_prev = _extract_instagram_embed_preview(clean_url, cookies)
        if ig_prev:
            return ig_prev

    # Fallback to gallery-dl (e.g., photos, carousels, IG/TikTok fallback)
    if platform != "instagram" or has_cookies:
        try:
            gdl_res = _extract_gallery_dl_preview(clean_url, platform, cookies)
            if gdl_res:
                return gdl_res
        except Exception:
            pass

    raise RuntimeError(str(yt_err) if yt_err else "ไม่สามารถดึงตัวอย่างสื่อของลิงก์นี้ได้")
