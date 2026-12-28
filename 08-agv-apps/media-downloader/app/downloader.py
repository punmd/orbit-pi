import asyncio
import gc
import glob
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Any, List
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests
import yt_dlp

try:
    from curl_cffi import requests as curl_requests
except Exception:
    curl_requests = None

try:
    import yt_dlp.networking._curlcffi as _ytdlp_curlcffi
    _ytdlp_curlcffi.CurlCFFIRH._SUPPORTED_IMPERSONATE_TARGET_MAP = {}
except Exception:
    pass

from app.config import PLATFORM_DIRS, get_cookies_for_platform, FFMPEG_EXE
from app.scanner import (
    _build_origin_headers,
    _is_stream_manifest_url,
    _resolve_facebook_share_url,
    _resolve_instagram_share_url,
    extract_facebook_story_media,
    extract_generic_webpage_streams,
    extract_instagram_post_embed_media,
    is_facebook_story_url,
)
from app.utils import (
    detect_platform,
    format_bytes,
    is_direct_file_url,
    normalize_cloud_direct_url,
)

try:
    import mutagen as _mutagen  # noqa: F401
    _HAS_MUTAGEN = True
except Exception:
    _HAS_MUTAGEN = False

# In-memory store for download tasks and active workers
download_tasks: Dict[str, Dict[str, Any]] = {}
active_workers: Dict[str, "DownloadWorker"] = {}
_workers_lock = threading.Lock()

ACTIVE_TASK_STATUSES = ("queued", "fetching_info", "downloading", "processing")


class DownloadCancelledError(yt_dlp.utils.DownloadCancelled):
    """Raised when an active download task is cancelled by the user."""


def get_all_tasks() -> List[Dict[str, Any]]:
    # Auto-remove completed tasks whose downloaded files no longer exist in the folder
    to_remove = []
    for tid, t in download_tasks.items():
        if t.get("status") == "completed" and t.get("filepaths"):
            if not any(Path(fp).exists() for fp in t["filepaths"]):
                to_remove.append(tid)
    for tid in to_remove:
        del download_tasks[tid]

    # Return tasks sorted newest first
    return sorted(list(download_tasks.values()), key=lambda x: x["created_timestamp"], reverse=True)

def get_task(task_id: str) -> Dict[str, Any] | None:
    return download_tasks.get(task_id)

def clear_completed_tasks():
    global download_tasks
    to_delete = [
        tid for tid, t in download_tasks.items() 
        if t["status"] in ("completed", "error", "cancelled")
    ]
    for tid in to_delete:
        del download_tasks[tid]
    return len(to_delete)

def cancel_task(task_id: str) -> Dict[str, Any]:
    task = download_tasks.get(task_id)
    if not task:
        return {"success": False, "reason": "not_found"}

    status = task.get("status")
    if status not in ACTIVE_TASK_STATUSES:
        return {"success": False, "reason": "already_finished", "status": status}

    with _workers_lock:
        worker = active_workers.get(task_id)

    if worker:
        worker.cancel()
    else:
        task["status"] = "cancelled"
        task["speed"] = ""
        task["eta"] = "ยกเลิกโดยผู้ใช้"
        task["updated_at"] = datetime.now().strftime("%H:%M:%S")

    return {"success": True, "task_id": task_id, "status": "cancelled"}

def cancel_all_tasks() -> Dict[str, Any]:
    active_ids = [
        tid for tid, t in list(download_tasks.items())
        if t.get("status") in ACTIVE_TASK_STATUSES
    ]
    cancelled_count = 0
    for tid in active_ids:
        res = cancel_task(tid)
        if res.get("success"):
            cancelled_count += 1
    return {"success": True, "cancelled_count": cancelled_count}

def delete_task(task_id: str) -> bool:
    global download_tasks
    with _workers_lock:
        worker = active_workers.get(task_id)
    if worker:
        worker.cancel()
    if task_id in download_tasks:
        del download_tasks[task_id]
        return True
    return False

class DownloadWorker:
    def __init__(self, task_id: str):
        self.task_id = task_id
        self.task = download_tasks[task_id]
        self.cancel_event = threading.Event()
        self._process_lock = threading.Lock()
        self._active_process: subprocess.Popen | None = None
        self._active_response = None
        self._partial_paths: set[Path] = set()
        self._started_at = time.time()
        self._out_dir: Path | None = None

    def update_task(self, **kwargs):
        if self.cancel_event.is_set() and kwargs.get("status") != "cancelled":
            return
        for k, v in kwargs.items():
            self.task[k] = v
        self.task["updated_at"] = datetime.now().strftime("%H:%M:%S")

    def _check_cancelled(self):
        if self.cancel_event.is_set():
            raise DownloadCancelledError("ยกเลิกการดาวน์โหลดโดยผู้ใช้")

    def _register_partial_path(self, path_val: str | Path | None):
        if not path_val:
            return
        try:
            self._partial_paths.add(Path(path_val))
        except Exception:
            pass

    def _discard_partial_path(self, path_val: str | Path | None):
        if not path_val:
            return
        try:
            self._partial_paths.discard(Path(path_val))
        except Exception:
            pass

    def _cleanup_partial_files(self):
        # Remove tracked temporary/partial files created by this worker
        candidates: set[Path] = set()
        for p in list(self._partial_paths):
            candidates.add(p)
            candidates.add(Path(f"{p}.part"))
            candidates.add(Path(f"{p}.ytdl"))
            candidates.add(Path(f"{p}.temp"))
            candidates.add(Path(f"{p}.tmp"))
            if p.parent.exists():
                stem_base = p.stem.split(".f")[0] if ".f" in p.stem else p.stem
                if stem_base:
                    for sibling in p.parent.glob(f"{glob.escape(stem_base)}*"):
                        if sibling.is_file() and (
                            sibling.name.endswith((".part", ".ytdl", ".temp", ".tmp"))
                            or ".part-Frag" in sibling.name
                        ):
                            candidates.add(sibling)

        # If no other active worker shares this output directory, also clean orphaned .part/.ytdl created after start
        if self._out_dir and self._out_dir.exists():
            with _workers_lock:
                other_same_dir = any(
                    w is not self and w._out_dir == self._out_dir and not w.cancel_event.is_set()
                    for w in active_workers.values()
                )
            if not other_same_dir:
                for p in self._out_dir.iterdir():
                    try:
                        if p.is_file() and p.name.endswith((".part", ".ytdl", ".temp", ".tmp")) and p.stat().st_mtime >= self._started_at - 2:
                            candidates.add(p)
                    except Exception:
                        pass

        if candidates:
            gc.collect()
        for fp in candidates:
            for attempt in range(6):
                try:
                    if fp.exists() and fp.is_file():
                        fp.unlink(missing_ok=True)
                    break
                except PermissionError:
                    if attempt < 5:
                        time.sleep(0.15)
                        gc.collect()
                except Exception:
                    break

    def cancel(self):
        self.cancel_event.set()
        self.update_task(
            status="cancelled",
            speed="",
            eta="กำลังยกเลิก...",
        )
        with self._process_lock:
            proc = self._active_process
            resp = self._active_response
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _stream_to_file(self, requester, url: str, target_path: Path, headers: dict, timeout: int = 30):
        self._check_cancelled()
        self._register_partial_path(target_path)
        resp = None
        try:
            resp = requester.get(url, headers=headers, stream=True, timeout=timeout)
            with self._process_lock:
                self._active_response = resp
            self._check_cancelled()
            resp.raise_for_status()
            with open(target_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    self._check_cancelled()
                    if chunk:
                        f.write(chunk)
            self._discard_partial_path(target_path)
        except Exception:
            if self.cancel_event.is_set():
                try:
                    target_path.unlink(missing_ok=True)
                except Exception:
                    pass
                raise DownloadCancelledError("ยกเลิกการดาวน์โหลดโดยผู้ใช้")
            raise
        finally:
            with self._process_lock:
                if self._active_response is resp:
                    self._active_response = None
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass

    def _prepare_tiktok_url(self, url: str) -> tuple[str, bool, str | None]:
        """Resolve TikTok short URLs and normalize Story/Photo URLs."""
        resolved = url
        if any(h in url.lower() for h in ("vt.tiktok.com", "vm.tiktok.com", "tiktok.com/t/")):
            try:
                resp = requests.get(
                    url,
                    allow_redirects=True,
                    stream=True,
                    timeout=10,
                    headers={
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/128.0.0.0 Safari/537.36"
                        )
                    },
                )
                if resp.url:
                    resolved = resp.url
                resp.close()
            except Exception:
                pass

        # Match /@user/story or /@user/stories or /@user/story/<id>
        story_match = re.search(
            r"https?://(?:www\.|m\.)?tiktok\.com/@([\w.-]+)/stor(?:y|ies)(?:/(\d+))?",
            resolved,
            re.IGNORECASE,
        )
        if story_match:
            username = story_match.group(1)
            story_id = story_match.group(2)
            stories_url = f"https://www.tiktok.com/@{username}/stories"
            if story_id:
                # Try video endpoint for specific story ID, with stories_url fallback
                return f"https://www.tiktok.com/@{username}/video/{story_id}", False, stories_url
            return stories_url, True, stories_url

        # Match /@user/photo/<id> or /share/photo/<id>
        if re.search(r"tiktok\.com/(?:@[\w.-]+|share)/photo/\d+", resolved, re.IGNORECASE):
            return resolved, True, None

        return resolved, False, None

    def _run_ytdlp_with_anon_fallback(
        self,
        url: str,
        mode: str,
        out_dir: Path,
        cookies: Path | None,
        allow_anon: bool = True,
    ):
        self._check_cancelled()
        try:
            return self.download_with_ytdlp(url, mode, out_dir, cookies)
        except DownloadCancelledError:
            raise
        except Exception as first_err:
            self._check_cancelled()
            if allow_anon and cookies and cookies.exists():
                try:
                    return self.download_with_ytdlp(url, mode, out_dir, None)
                except DownloadCancelledError:
                    raise
                except Exception:
                    self._check_cancelled()
            raise first_err

    def _run_gdl_with_anon_fallback(
        self,
        url: str,
        out_dir: Path,
        cookies: Path | None,
        mode: str = "photo",
        allow_fallback: bool = True,
        allow_anon: bool = True,
    ):
        self._check_cancelled()
        has_active_cookies = bool(allow_anon and cookies and cookies.exists())
        try:
            # When active cookies exist, defer yt-dlp fallback until anonymous gallery-dl is tried first
            return self.download_with_gallery_dl(
                url,
                out_dir,
                cookies,
                mode=mode,
                allow_fallback=False if has_active_cookies else allow_fallback,
            )
        except DownloadCancelledError:
            raise
        except Exception as first_err:
            self._check_cancelled()
            if has_active_cookies:
                try:
                    return self.download_with_gallery_dl(
                        url,
                        out_dir,
                        None,
                        mode=mode,
                        allow_fallback=allow_fallback,
                    )
                except DownloadCancelledError:
                    raise
                except Exception:
                    self._check_cancelled()
            raise first_err

    def run(self):
        url = self.task["url"]
        mode = self.task["mode"]
        platform = self.task["platform"]
        out_dir = PLATFORM_DIRS.get(platform, PLATFORM_DIRS["other"])
        self._out_dir = out_dir

        cookies = get_cookies_for_platform(platform)
        cancelled = False

        try:
            self._check_cancelled()
            out_dir.mkdir(parents=True, exist_ok=True)
            if platform == "tiktok":
                url_path_lower = url.split("?", 1)[0].lower()
                is_direct_asset = (
                    any(url_path_lower.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm"))
                    or "mime_type=video_mp4" in url.lower()
                )
                if is_direct_asset:
                    self.download_direct_asset(url, out_dir)
                else:
                    resolved_url, prefer_gallery_dl, fallback_stories_url = self._prepare_tiktok_url(url)
                    self._check_cancelled()
                    if "/stor" in url_path_lower or fallback_stories_url:
                        if self._download_tiktok_stories_direct(url, resolved_url, fallback_stories_url, out_dir, cookies, mode):
                            pass
                        elif mode == "photo" or prefer_gallery_dl:
                            self._run_gdl_with_anon_fallback(resolved_url, out_dir, cookies, mode=mode, allow_fallback=True)
                        else:
                            self._run_ytdlp_with_anon_fallback(resolved_url, mode, out_dir, cookies)
                    elif mode == "photo" or prefer_gallery_dl:
                        self._run_gdl_with_anon_fallback(resolved_url, out_dir, cookies, mode=mode, allow_fallback=True)
                    else:
                        try:
                            self._run_ytdlp_with_anon_fallback(resolved_url, mode, out_dir, cookies)
                        except DownloadCancelledError:
                            raise
                        except Exception as yt_err:
                            self._check_cancelled()
                            # Fallback to gallery-dl for TikTok photo slides or restricted posts
                            self.update_task(eta="กำลังลองดึงสื่อ TikTok ผ่าน gallery-dl...")
                            try:
                                self._run_gdl_with_anon_fallback(resolved_url, out_dir, cookies, mode=mode, allow_fallback=False)
                            except DownloadCancelledError:
                                raise
                            except Exception as gdl_err:
                                self._check_cancelled()
                                raise RuntimeError(f"{gdl_err} (yt-dlp: {yt_err})")
            elif platform == "instagram":
                url = _resolve_instagram_share_url(url)
                has_cookies = bool(cookies and cookies.exists())
                url_path_lower = url.split("?", 1)[0].lower()
                has_slide_index = bool(re.search(r"[?&]img_index=\d+", url, re.IGNORECASE))
                is_direct_asset = any(
                    url_path_lower.endswith(ext)
                    for ext in (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm")
                )
                if is_direct_asset:
                    self.download_direct_asset(url, out_dir)
                elif has_slide_index:
                    # Download the exact slide chosen from an Instagram Carousel/Album post
                    self.download_instagram_via_embed(url, out_dir)
                elif mode == "photo" or "/stories/" in url_path_lower:
                    if has_cookies:
                        try:
                            self.download_with_gallery_dl(url, out_dir, cookies, mode=mode, allow_fallback=False)
                        except DownloadCancelledError:
                            raise
                        except Exception:
                            self._check_cancelled()
                            self.download_instagram_via_embed(url, out_dir)
                    else:
                        self.download_instagram_via_embed(url, out_dir)
                else:
                    try:
                        self.download_with_ytdlp(url, mode, out_dir, cookies)
                    except DownloadCancelledError:
                        raise
                    except Exception as yt_err:
                        self._check_cancelled()
                        # Fallback to Instagram public embed for photo/carousel posts or when cookies are not set
                        try:
                            self.download_instagram_via_embed(url, out_dir)
                        except DownloadCancelledError:
                            raise
                        except Exception:
                            self._check_cancelled()
                            if has_cookies:
                                self.download_with_gallery_dl(url, out_dir, cookies, mode=mode, allow_fallback=False)
                            else:
                                raise yt_err
            elif platform == "files":
                self.download_universal_file(url, out_dir, referer=self.task.get("referer"))
            elif platform == "x":
                try:
                    self._run_ytdlp_with_anon_fallback(url, mode, out_dir, cookies)
                except DownloadCancelledError:
                    raise
                except Exception as yt_err:
                    self._check_cancelled()
                    self.update_task(eta="กำลังลองดึงสื่อจาก X/Twitter ผ่าน gallery-dl...")
                    try:
                        self._run_gdl_with_anon_fallback(url, out_dir, cookies, mode=mode, allow_fallback=False)
                    except DownloadCancelledError:
                        raise
                    except Exception:
                        raise yt_err
            elif platform == "facebook":
                url = _resolve_facebook_share_url(url)
                if is_facebook_story_url(url):
                    self._download_facebook_story(url, out_dir, cookies, mode)
                elif mode == "photo":
                    self._run_gdl_with_anon_fallback(url, out_dir, cookies, mode=mode, allow_fallback=True)
                else:
                    self._run_ytdlp_with_anon_fallback(url, mode, out_dir, cookies)
            elif mode == "photo":
                url_path_lower = url.split("?", 1)[0].lower()
                if any(url_path_lower.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm")):
                    self.download_direct_asset(url, out_dir)
                else:
                    self._run_gdl_with_anon_fallback(url, out_dir, cookies, mode=mode, allow_fallback=True)
            elif platform == "other":
                self._download_other_with_fallbacks(url, mode, out_dir, cookies)
            else:
                self._run_ytdlp_with_anon_fallback(url, mode, out_dir, cookies)

            self._check_cancelled()
            if self.task["status"] not in ("error", "cancelled"):
                self.update_task(
                    status="completed",
                    progress=100.0,
                    speed="",
                    eta="สำเร็จ",
                    completed_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
        except DownloadCancelledError:
            cancelled = True
        except Exception as e:
            if self.cancel_event.is_set():
                cancelled = True
            else:
                err_msg = str(e)
                # Remove ANSI escape codes if present
                err_msg = re.sub(r'\x1b\[[0-9;]*m', '', err_msg)
                self.update_task(
                    status="error",
                    error_message=err_msg,
                    progress=0.0,
                    speed="",
                    eta="เกิดข้อผิดพลาด"
                )
        finally:
            with _workers_lock:
                if active_workers.get(self.task_id) is self:
                    active_workers.pop(self.task_id, None)

        if cancelled or self.cancel_event.is_set():
            gc.collect()
            self._cleanup_partial_files()
            self.update_task(
                status="cancelled",
                speed="",
                eta="ยกเลิกโดยผู้ใช้",
                error_message="",
            )

    def _download_story_media_file(
        self,
        media_url: str,
        target_path: Path,
        cookies_snapshot: list | None = None,
    ) -> bool:
        self._check_cancelled()
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.tiktok.com/",
        }
        sess = requests.Session()
        if cookies_snapshot:
            for c in cookies_snapshot:
                if c.get("name"):
                    sess.cookies.set(c["name"], c.get("value", ""), domain=c.get("domain", ""), path=c.get("path", "/"))
        self._stream_to_file(sess, media_url, target_path, headers, timeout=45)
        return target_path.exists() and target_path.stat().st_size > 0

    def _download_tiktok_story_spec(
        self,
        spec: dict,
        out_dir: Path,
        mode: str,
    ) -> list[Path]:
        author = spec.get("author") or "tiktok"
        sid = spec.get("id") or "story"
        raw_base = self.task.get("custom_name") or spec.get("title") or f"TikTok_Story_{author}_{sid}"
        safe_base = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", str(raw_base)).strip().rstrip(".")[:110].strip() or f"TikTok_Story_{sid}"
        snap = spec.get("cookies_snapshot") or []
        saved: list[Path] = []

        if mode == "audio" and spec.get("audio_url"):
            candidate = safe_base
            counter = 1
            while (out_dir / f"{candidate}.mp3").exists():
                candidate = f"{safe_base} ({counter})"
                counter += 1
            target = out_dir / f"{candidate}.mp3"
            if self._download_story_media_file(spec["audio_url"], target, snap):
                saved.append(target)
                return saved

        video_urls = spec.get("video_urls") or []
        image_urls = spec.get("image_urls") or []
        if video_urls:
            for cand_u in video_urls:
                candidate = safe_base
                counter = 1
                while (out_dir / f"{candidate}.mp4").exists():
                    candidate = f"{safe_base} ({counter})"
                    counter += 1
                target = out_dir / f"{candidate}.mp4"
                try:
                    if self._download_story_media_file(cand_u, target, snap):
                        saved.append(target)
                        return saved
                except DownloadCancelledError:
                    raise
                except Exception:
                    self._check_cancelled()
                    if target.exists():
                        target.unlink(missing_ok=True)
                    continue

        if image_urls:
            total = len(image_urls)
            for idx, img_u in enumerate(image_urls, 1):
                url_p = img_u.split("?", 1)[0].lower()
                ext = "webp" if url_p.endswith(".webp") else ("png" if url_p.endswith(".png") else "jpg")
                suffix = f"_{idx:02d}" if total > 1 else ""
                candidate = f"{safe_base}{suffix}"
                counter = 1
                while (out_dir / f"{candidate}.{ext}").exists():
                    candidate = f"{safe_base}{suffix} ({counter})"
                    counter += 1
                target = out_dir / f"{candidate}.{ext}"
                if self._download_story_media_file(img_u, target, snap):
                    saved.append(target)
        return saved

    def _download_tiktok_stories_direct(
        self,
        original_url: str,
        resolved_url: str,
        fallback_stories_url: str | None,
        out_dir: Path,
        cookies: Path | None,
        mode: str,
    ) -> bool:
        from app.scanner import extract_tiktok_stories, get_cached_tiktok_story

        self.update_task(
            status="downloading",
            eta="กำลังดึง TikTok Story...",
            progress=20.0,
        )
        m_st = re.search(r"tiktok\.com/@([\w.-]+)/stor(?:y|ies)(?:/(\d+))?", original_url, re.IGNORECASE)
        if not m_st:
            m_st = re.search(r"tiktok\.com/@([\w.-]+)/stor(?:y|ies)(?:/(\d+))?", resolved_url, re.IGNORECASE)
        if not m_st and fallback_stories_url:
            m_st = re.search(r"tiktok\.com/@([\w.-]+)/stor(?:y|ies)", fallback_stories_url, re.IGNORECASE)
        if not m_st:
            return False

        username = m_st.group(1)
        story_id = m_st.group(2) if m_st.lastindex and m_st.lastindex >= 2 else None

        specs: list[dict] = []
        if story_id:
            cached = get_cached_tiktok_story(original_url) or get_cached_tiktok_story(f"id:{story_id}")
            if cached:
                specs.append(cached)
            else:
                extract_tiktok_stories(username, cookies)
                cached = get_cached_tiktok_story(f"id:{story_id}")
                if cached:
                    specs.append(cached)
        else:
            fetched = extract_tiktok_stories(username, cookies)
            for it in fetched:
                c = get_cached_tiktok_story(it["url"]) or get_cached_tiktok_story(f"id:{it['id']}")
                if c:
                    specs.append(c)

        if not specs:
            if not story_id:
                raise RuntimeError(
                    f"ไม่พบ Story ที่กำลังแสดงอยู่ของ @{username} "
                    "(Story TikTok มีอายุ 24 ชม. หรืออาจเป็น Story เฉพาะเพื่อนที่ต้องใช้ Cookies TikTok)"
                )
            return False

        all_saved: list[Path] = []
        total_specs = len(specs)
        for idx, sp in enumerate(specs, 1):
            self._check_cancelled()
            self.update_task(
                progress=min(90.0, 20.0 + (idx / max(1, total_specs)) * 70.0),
                eta=f"กำลังดาวน์โหลด Story ({idx}/{total_specs})...",
            )
            all_saved.extend(self._download_tiktok_story_spec(sp, out_dir, mode))

        if not all_saved:
            return False

        total_bytes = sum(p.stat().st_size for p in all_saved if p.exists())
        for p in all_saved:
            resolved_fp = str(p.resolve())
            if resolved_fp not in self.task["filepaths"]:
                self.task["filepaths"].append(resolved_fp)
        last_file = all_saved[-1]
        self.task["title"] = specs[0].get("title") or last_file.stem
        self.task["filename"] = (
            f"{last_file.name} (+{len(all_saved) - 1} ไฟล์)" if len(all_saved) > 1 else last_file.name
        )
        if total_bytes > 0:
            self.task["filesize_formatted"] = format_bytes(total_bytes)
        self.update_task(progress=99.0, eta=f"บันทึก Story เรียบร้อย ({len(all_saved)} ไฟล์)")
        return True

    def _download_facebook_story(self, url: str, out_dir: Path, cookies: Path | None, mode: str):
        self._check_cancelled()
        self.update_task(
            status="fetching_info",
            eta="กำลังดึงข้อมูล Facebook Story...",
            progress=15.0,
        )
        spec = extract_facebook_story_media(url, cookies)
        self._check_cancelled()

        raw_base = self.task.get("custom_name") or f"{spec.get('title') or 'Facebook_Story'}_{spec.get('id') or ''}".strip("_")
        safe_base = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", str(raw_base)).strip().rstrip(".")[:110].strip() or "Facebook_Story"
        self.task["title"] = spec.get("title") or safe_base

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.facebook.com/",
        }
        sess = requests.Session()
        for c in spec.get("cookies_snapshot") or []:
            if c.get("name"):
                sess.cookies.set(c["name"], c.get("value", ""), domain=c.get("domain", ""), path=c.get("path", "/"))

        def _unique_path(base: str, ext: str) -> Path:
            cand = base
            counter = 1
            while (out_dir / f"{cand}.{ext}").exists():
                cand = f"{base} ({counter})"
                counter += 1
            return out_dir / f"{cand}.{ext}"

        saved_path: Path | None = None
        video_urls = spec.get("video_urls") or []
        dash_video = spec.get("dash_video_url") or ""
        dash_audio = spec.get("dash_audio_url") or ""
        image_urls = spec.get("image_urls") or []

        self.update_task(status="downloading", progress=35.0, eta="กำลังดาวน์โหลด Facebook Story...")

        if video_urls:
            for cand_u in video_urls:
                self._check_cancelled()
                temp_video = _unique_path(safe_base, "mp4")
                try:
                    self._stream_to_file(sess, cand_u, temp_video, headers, timeout=45)
                    if temp_video.exists() and temp_video.stat().st_size > 0:
                        if mode == "audio" and FFMPEG_EXE:
                            mp3_target = _unique_path(safe_base, "mp3")
                            self._register_partial_path(mp3_target)
                            self.update_task(status="processing", progress=85.0, eta="กำลังแปลงเสียง MP3...")
                            subprocess.run(
                                [FFMPEG_EXE, "-y", "-i", str(temp_video), "-vn", "-ab", "320k", str(mp3_target)],
                                check=True,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                            )
                            temp_video.unlink(missing_ok=True)
                            self._discard_partial_path(mp3_target)
                            saved_path = mp3_target
                        else:
                            saved_path = temp_video
                        break
                except DownloadCancelledError:
                    raise
                except Exception:
                    self._check_cancelled()
                    temp_video.unlink(missing_ok=True)
                    continue
        elif dash_video:
            if mode == "audio" and dash_audio:
                raw_audio = out_dir / f".fb_story_a_{uuid.uuid4().hex[:8]}.tmp"
                self._stream_to_file(sess, dash_audio, raw_audio, headers, timeout=45)
                if FFMPEG_EXE:
                    mp3_target = _unique_path(safe_base, "mp3")
                    self._register_partial_path(mp3_target)
                    self.update_task(status="processing", progress=85.0, eta="กำลังแปลงเสียง MP3...")
                    subprocess.run(
                        [FFMPEG_EXE, "-y", "-i", str(raw_audio), "-vn", "-ab", "320k", str(mp3_target)],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    raw_audio.unlink(missing_ok=True)
                    self._discard_partial_path(mp3_target)
                    saved_path = mp3_target
                else:
                    m4a_target = _unique_path(safe_base, "m4a")
                    raw_audio.replace(m4a_target)
                    saved_path = m4a_target
            else:
                tmp_v = out_dir / f".fb_story_v_{uuid.uuid4().hex[:8]}.tmp"
                self._stream_to_file(sess, dash_video, tmp_v, headers, timeout=45)
                if dash_audio and FFMPEG_EXE:
                    tmp_a = out_dir / f".fb_story_a_{uuid.uuid4().hex[:8]}.tmp"
                    try:
                        self._stream_to_file(sess, dash_audio, tmp_a, headers, timeout=45)
                        mp4_target = _unique_path(safe_base, "mp4")
                        self._register_partial_path(mp4_target)
                        self.update_task(status="processing", progress=85.0, eta="กำลังรวมภาพและเสียง (FFmpeg)...")
                        subprocess.run(
                            [FFMPEG_EXE, "-y", "-i", str(tmp_v), "-i", str(tmp_a), "-c", "copy", str(mp4_target)],
                            check=True,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        self._discard_partial_path(mp4_target)
                        saved_path = mp4_target
                    finally:
                        tmp_v.unlink(missing_ok=True)
                        tmp_a.unlink(missing_ok=True)
                else:
                    mp4_target = _unique_path(safe_base, "mp4")
                    tmp_v.replace(mp4_target)
                    saved_path = mp4_target
        elif image_urls:
            img_u = image_urls[0]
            url_p = img_u.split("?", 1)[0].lower()
            ext = "webp" if url_p.endswith(".webp") else ("png" if url_p.endswith(".png") else "jpg")
            img_target = _unique_path(safe_base, ext)
            self._stream_to_file(sess, img_u, img_target, headers, timeout=30)
            if img_target.exists() and img_target.stat().st_size > 0:
                saved_path = img_target

        if not saved_path or not saved_path.exists():
            raise RuntimeError("ไม่สามารถดาวน์โหลดไฟล์สื่อจาก Facebook Story นี้ได้ (ลิงก์ CDN อาจหมดอายุ กรุณาลองใหม่)")

        self.task["filename"] = saved_path.name
        self.task["filesize_formatted"] = format_bytes(saved_path.stat().st_size)
        resolved_fp = str(saved_path.resolve())
        if resolved_fp not in self.task["filepaths"]:
            self.task["filepaths"].append(resolved_fp)
        self.update_task(progress=99.0, eta="บันทึก Facebook Story เรียบร้อย")

    def download_direct_asset(self, url: str, out_dir: Path):
        self.update_task(
            status="downloading",
            eta="กำลังดาวน์โหลดรูปภาพ / รูปโปรไฟล์...",
            progress=25.0,
        )
        custom_name = self.task.get("custom_name")
        url_path = url.split("?", 1)[0].lower()
        ext = "jpg"
        for cand_ext in ("mp4", "mov", "webm", "png", "webp", "gif", "jpeg", "jpg"):
            if url_path.endswith(f".{cand_ext}"):
                ext = cand_ext
                break
        if "mime_type=video_mp4" in url.lower():
            ext = "mp4"
        plat = self.task.get("platform") or "media"
        plat_prefix = plat if plat in ("tiktok", "instagram", "facebook", "youtube") else "media"
        default_name = f"{plat_prefix}_media" if ext in ("mp4", "mov", "webm") else f"{plat_prefix}_profile"
        raw_base = (custom_name.strip() if custom_name and custom_name.strip() else default_name)
        safe_base = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", raw_base).strip().rstrip(".")[:120].strip() or default_name

        candidate = safe_base
        counter = 1
        while (out_dir / f"{candidate}.{ext}").exists():
            candidate = f"{safe_base} ({counter})"
            counter += 1
        target_path = out_dir / f"{candidate}.{ext}"

        referer = "https://www.tiktok.com/" if plat == "tiktok" else "https://www.instagram.com/"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": referer,
        }
        self._stream_to_file(requests, url, target_path, headers, timeout=30)

        if target_path.exists():
            self.task["title"] = candidate
            self.task["filename"] = target_path.name
            self.task["filesize_formatted"] = format_bytes(target_path.stat().st_size)
            self.task["filepaths"].append(str(target_path.resolve()))
            self.update_task(progress=99.0, eta="บันทึกไฟล์เรียบร้อย")

    def download_instagram_via_embed(self, url: str, out_dir: Path):
        self.update_task(
            status="downloading",
            eta="กำลังดึงรูปภาพ/คลิปจาก Instagram...",
            progress=20.0,
        )
        post_data = extract_instagram_post_embed_media(url)
        if not post_data or not post_data.get("entries"):
            raise RuntimeError("ไม่สามารถดึงสื่อจากโพสต์ Instagram นี้ได้ (อาจเป็นโพสต์ส่วนตัวที่ต้องใช้ cookies.txt)")

        entries = post_data["entries"]
        m_slide = re.search(r"[?&]img_index=(\d+)", url)
        selected_slide_idx = int(m_slide.group(1)) if m_slide else None
        if selected_slide_idx and 1 <= selected_slide_idx <= len(entries):
            target_pairs = [(selected_slide_idx, entries[selected_slide_idx - 1])]
        else:
            target_pairs = list(enumerate(entries, start=1))

        shortcode = post_data.get("shortcode") or "instagram"
        raw_title = self.task.get("custom_name") or post_data.get("title") or f"Instagram_{shortcode}"
        safe_base = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", str(raw_title)).strip().rstrip(".")[:120].strip()
        if not safe_base:
            safe_base = f"Instagram_{shortcode}"
        self.task["title"] = post_data.get("title") or safe_base

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.instagram.com/",
        }

        saved_files: List[Path] = []
        total_bytes = 0
        for step_num, (idx, ent) in enumerate(target_pairs, start=1):
            media_url = str(ent.get("url") or "")
            if not media_url.startswith("http"):
                continue
            ext = "mp4" if ent.get("type") == "video" else "jpg"
            suffix = f"_{idx}" if len(entries) > 1 else ""
            candidate = f"{safe_base}{suffix}"
            counter = 1
            while (out_dir / f"{candidate}.{ext}").exists():
                candidate = f"{safe_base}{suffix} ({counter})"
                counter += 1
            target_path = out_dir / f"{candidate}.{ext}"

            self._stream_to_file(requests, media_url, target_path, headers, timeout=30)

            if target_path.exists():
                saved_files.append(target_path)
                total_bytes += target_path.stat().st_size
                resolved_fp = str(target_path.resolve())
                if resolved_fp not in self.task["filepaths"]:
                    self.task["filepaths"].append(resolved_fp)
                self.update_task(
                    progress=min(95.0, 20.0 + (step_num / len(target_pairs)) * 75.0),
                    eta=f"บันทึกแล้ว {len(saved_files)}/{len(target_pairs)} ไฟล์...",
                )

        if not saved_files:
            raise RuntimeError("ไม่พบไฟล์สื่อที่สามารถดาวน์โหลดได้จากโพสต์ Instagram นี้")

        last_file = saved_files[-1]
        self.task["filename"] = (
            f"{last_file.name} (+{len(saved_files)-1} ไฟล์)"
            if len(saved_files) > 1
            else last_file.name
        )
        if total_bytes > 0:
            self.task["filesize_formatted"] = format_bytes(total_bytes)

    def _download_hls_via_curl_proxy(
        self,
        stream_url: str,
        mode: str,
        out_dir: Path,
        headers: dict,
        display_title: str | None = None,
    ):
        """Relay HLS/.m3u8 manifest & segments through curl_cffi (Chrome TLS impersonation) for yt-dlp/FFmpeg."""
        if curl_requests is None:
            raise RuntimeError("curl_cffi ไม่พร้อมใช้งาน")
        self._check_cancelled()

        worker = self
        token = uuid.uuid4().hex
        sess = curl_requests.Session(impersonate="chrome")
        srv_ref: list[ThreadingHTTPServer] = []

        def _rewrite_m3u8(body_text: str, base_u: str, port: int) -> bytes:
            out_lines: list[str] = []
            uri_attr_re = re.compile(r'(URI=)(["\'])([^"\']+)\2')

            def _repl_uri(m):
                abs_target = urljoin(base_u, m.group(3))
                proxied = f"http://127.0.0.1:{port}/p/{token}?u={quote(abs_target, safe='')}"
                return f"{m.group(1)}{m.group(2)}{proxied}{m.group(2)}"

            for line in body_text.splitlines():
                s = line.strip()
                if not s:
                    out_lines.append("")
                elif s.startswith("#"):
                    out_lines.append(uri_attr_re.sub(_repl_uri, line))
                else:
                    abs_target = urljoin(base_u, s)
                    out_lines.append(f"http://127.0.0.1:{port}/p/{token}?u={quote(abs_target, safe='')}")
            return ("\n".join(out_lines) + "\n").encode("utf-8")

        class _RelayHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                if worker.cancel_event.is_set():
                    self.send_error(503, "Cancelled")
                    return
                parsed = urlparse(self.path)
                if parsed.path != f"/p/{token}":
                    self.send_error(403, "Forbidden")
                    return
                qs = parse_qs(parsed.query)
                target = (qs.get("u") or [""])[0]
                if not target.startswith(("http://", "https://")):
                    self.send_error(400, "Invalid target")
                    return
                try:
                    resp = sess.get(target, headers=headers, timeout=25, allow_redirects=True)
                    ct = (resp.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
                    final_u = str(resp.url or target)
                    raw_bytes = resp.content or b""
                    is_playlist = (
                        "mpegurl" in ct.lower()
                        or ".m3u8" in final_u.lower()
                        or raw_bytes.lstrip().startswith(b"#EXTM3U")
                    )
                    if is_playlist and srv_ref:
                        payload = _rewrite_m3u8(raw_bytes.decode("utf-8", errors="replace"), final_u, srv_ref[0].server_address[1])
                        ct_out = "application/vnd.apple.mpegurl"
                    else:
                        payload = raw_bytes
                        ct_out = ct or "application/octet-stream"
                    self.send_response(resp.status_code)
                    self.send_header("Content-Type", ct_out)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except Exception:
                    if not worker.cancel_event.is_set():
                        try:
                            self.send_error(502, "Upstream error")
                        except Exception:
                            pass

            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), _RelayHandler)
        srv_ref.append(server)
        port = server.server_address[1]
        srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
        srv_thread.start()

        try:
            slug = urlparse(stream_url).path.rstrip("/").split("/")[-1]
            slug = re.sub(r"\.(?:m3u8|mpd)$", "", slug, flags=re.IGNORECASE) or "stream"
            title_hint = display_title or slug
            proxy_url = f"http://127.0.0.1:{port}/p/{token}?u={quote(stream_url, safe='')}"
            self.task["title"] = title_hint
            self.download_with_ytdlp(proxy_url, mode, out_dir, None, forced_title=title_hint)
        finally:
            server.shutdown()
            server.server_close()

    def download_universal_file(self, url: str, out_dir: Path, referer: str | None = None):
        """Universal streaming downloader for ANY direct file (ZIP, PDF, APK, ISO, MP4, MP3, JPG, Drive, Dropbox)."""
        self._check_cancelled()
        resolved_url = normalize_cloud_direct_url(url)
        self.update_task(status="fetching_info", progress=5.0, eta="กำลังเชื่อมต่อไฟล์ต้นทาง...")

        headers = _build_origin_headers(resolved_url, referer)
        headers["Accept"] = "*/*"
        # Plain browser navigation headers (without Origin:) for static file servers/WAFs that reject Origin on GET
        plain_headers = {
            "User-Agent": headers["User-Agent"],
            "Accept": "*/*",
        }
        if referer:
            plain_headers["Referer"] = headers["Referer"]

        resp = None
        try:
            attempts = []
            if curl_requests is not None:
                attempts.append(("curl", plain_headers))
                attempts.append(("curl", headers))
            attempts.append(("requests", plain_headers))
            attempts.append(("requests", headers))

            last_exc = None
            for engine, hdrs in attempts:
                self._check_cancelled()
                try:
                    if engine == "curl":
                        cand = curl_requests.get(
                            resolved_url,
                            headers=hdrs,
                            impersonate="chrome",
                            stream=True,
                            timeout=35,
                            allow_redirects=True,
                        )
                    else:
                        cand = requests.get(
                            resolved_url,
                            headers=hdrs,
                            stream=True,
                            timeout=35,
                            allow_redirects=True,
                        )
                    if cand.status_code < 400:
                        resp = cand
                        break
                    last_exc = RuntimeError(f"HTTP Error {cand.status_code}")
                    cand.close()
                except Exception as exc:
                    last_exc = exc
            if resp is None:
                raise last_exc or RuntimeError("ไม่สามารถเชื่อมต่อไฟล์ต้นทางได้")
            with self._process_lock:
                self._active_response = resp
            self._check_cancelled()

            ct = (resp.headers.get("content-type") or "").lower()
            cd = resp.headers.get("content-disposition") or ""
            total_bytes = 0
            try:
                total_bytes = int(resp.headers.get("content-length") or 0)
            except Exception:
                total_bytes = 0

            # Extract filename from Content-Disposition or URL path
            filename = ""
            m_star = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)", cd)
            if m_star:
                from urllib.parse import unquote
                filename = unquote(m_star.group(1).strip().strip('"'))
            if not filename:
                m_fn = re.search(r'filename\s*=\s*"?([^";\r\n]+)"?', cd)
                if m_fn:
                    filename = m_fn.group(1).strip().strip('"')
            if not filename:
                from urllib.parse import unquote
                final_path = urlparse(str(getattr(resp, "url", None) or resolved_url)).path
                filename = unquote(Path(final_path).name or "")

            custom_name = (self.task.get("custom_name") or "").strip()
            ext = Path(filename).suffix.lower() if filename else ""
            if not ext:
                mime_ext_map = {
                    "application/pdf": ".pdf",
                    "application/zip": ".zip",
                    "application/x-zip-compressed": ".zip",
                    "application/vnd.android.package-archive": ".apk",
                    "video/mp4": ".mp4",
                    "video/webm": ".webm",
                    "audio/mpeg": ".mp3",
                    "audio/mp4": ".m4a",
                    "audio/wav": ".wav",
                    "audio/flac": ".flac",
                    "image/jpeg": ".jpg",
                    "image/png": ".png",
                    "image/webp": ".webp",
                    "image/gif": ".gif",
                    "text/plain": ".txt",
                    "text/csv": ".csv",
                    "application/json": ".json",
                }
                base_ct = ct.split(";", 1)[0].strip()
                ext = mime_ext_map.get(base_ct, ".bin")

            raw_stem = custom_name or (Path(filename).stem if filename else "downloaded_file")
            safe_stem = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", raw_stem).strip().rstrip(".")[:140].strip() or "downloaded_file"
            candidate = safe_stem
            counter = 1
            while (out_dir / f"{candidate}{ext}").exists():
                candidate = f"{safe_stem} ({counter})"
                counter += 1
            target_path = out_dir / f"{candidate}{ext}"
            part_path = out_dir / f"{candidate}{ext}.part"
            self._register_partial_path(part_path)
            self._register_partial_path(target_path)

            self.task["title"] = f"{candidate}{ext}"
            self.task["filename"] = f"{candidate}{ext}"

            downloaded = 0
            start_t = time.time()
            last_ui_t = 0.0
            with open(part_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=131072):
                    self._check_cancelled()
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    now_t = time.time()
                    if now_t - last_ui_t >= 0.25:
                        elapsed = max(0.05, now_t - start_t)
                        bps = downloaded / elapsed
                        pct = round((downloaded / total_bytes) * 100.0, 1) if total_bytes > 0 else min(95.0, 10.0 + (downloaded / (1024 * 1024)))
                        eta_s = ""
                        if total_bytes > 0 and bps > 0:
                            rem = max(0, int((total_bytes - downloaded) / bps))
                            mm, ss = divmod(rem, 60)
                            eta_s = f"เหลือเวลา: {mm:02d}:{ss:02d}"
                        else:
                            eta_s = f"ดาวน์โหลดแล้ว {format_bytes(downloaded)}"
                        self.update_task(
                            status="downloading",
                            progress=min(99.0, pct),
                            speed=f"{format_bytes(bps)}/s",
                            eta=eta_s,
                            downloaded_bytes=downloaded,
                            total_bytes=total_bytes,
                        )
                        last_ui_t = now_t

            part_path.replace(target_path)
            self._discard_partial_path(part_path)
            self._discard_partial_path(target_path)

            if target_path.exists():
                self.task["filename"] = target_path.name
                self.task["filesize_formatted"] = format_bytes(target_path.stat().st_size)
                resolved_fp = str(target_path.resolve())
                if resolved_fp not in self.task["filepaths"]:
                    self.task["filepaths"].append(resolved_fp)
                self.update_task(progress=99.0, speed="", eta="บันทึกไฟล์เรียบร้อย")
        except DownloadCancelledError:
            raise
        except Exception:
            if self.cancel_event.is_set():
                raise DownloadCancelledError("ยกเลิกการดาวน์โหลดโดยผู้ใช้")
            raise
        finally:
            with self._process_lock:
                if self._active_response is resp:
                    self._active_response = None
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass

    def _download_other_with_fallbacks(self, url: str, mode: str, out_dir: Path, cookies: Path | None):
        self._check_cancelled()
        explicit_ref = (self.task.get("referer") or "").strip() or None
        explicit_headers = _build_origin_headers(url, explicit_ref) if explicit_ref else None
        is_manifest = _is_stream_manifest_url(url)

        if not is_manifest and is_direct_file_url(url):
            return self.download_universal_file(url, PLATFORM_DIRS.get("files", out_dir), referer=explicit_ref)

        try:
            return self.download_with_ytdlp(url, mode, out_dir, cookies, custom_headers=explicit_headers)
        except DownloadCancelledError:
            raise
        except Exception as first_err:
            self._check_cancelled()
            # 1) Retry yt-dlp with automatic Chrome User-Agent + Origin/Referer headers
            auto_headers = _build_origin_headers(url, explicit_ref)
            try:
                self.update_task(eta="กำลังลองเชื่อมต่อด้วย Browser Headers (Referer)...")
                return self.download_with_ytdlp(url, mode, out_dir, None, custom_headers=auto_headers)
            except DownloadCancelledError:
                raise
            except Exception as hdr_err:
                self._check_cancelled()

                # 2) If URL is a webpage (not direct .m3u8), scan HTML/JS/iframes for hidden .m3u8 streams
                if not is_manifest:
                    self.update_task(eta="กำลังค้นหาสตรีม .m3u8 ในหน้าเว็บและ iframe...")
                    web_res = extract_generic_webpage_streams(url, referer=explicit_ref)
                    items = web_res.get("items") or []
                    if items:
                        best = items[0]
                        stream_u = best["url"]
                        stream_ref = explicit_ref or best.get("referer") or url
                        stream_title = best.get("title") or web_res.get("source_title")
                        if stream_title:
                            self.task["title"] = stream_title
                        stream_headers = _build_origin_headers(stream_u, stream_ref)
                        try:
                            return self.download_with_ytdlp(
                                stream_u,
                                mode,
                                out_dir,
                                None,
                                custom_headers=stream_headers,
                                forced_title=stream_title,
                            )
                        except DownloadCancelledError:
                            raise
                        except Exception:
                            self._check_cancelled()
                            if _is_stream_manifest_url(stream_u) and curl_requests is not None:
                                self.update_task(eta="กำลังโหลดสตรีม .m3u8 ผ่าน Chrome TLS...")
                                return self._download_hls_via_curl_proxy(
                                    stream_u,
                                    mode,
                                    out_dir,
                                    stream_headers,
                                    display_title=stream_title,
                                )

                # 3) Direct .m3u8 blocked by Cloudflare/TLS check (403) -> try Chrome TLS proxy relay
                err_low = f"{first_err} {hdr_err}".lower()
                if is_manifest and ("403" in err_low or "forbidden" in err_low) and curl_requests is not None:
                    try:
                        self.update_task(eta="กำลังโหลดสตรีม .m3u8 ผ่าน Chrome TLS...")
                        return self._download_hls_via_curl_proxy(url, mode, out_dir, auto_headers)
                    except DownloadCancelledError:
                        raise
                    except Exception:
                        self._check_cancelled()

                # 4) Last resort for non-HTML binary links (e.g. CDN file without extension in URL)
                if not is_manifest:
                    try:
                        probe_req = curl_requests if curl_requests is not None else requests
                        p_hdrs = _build_origin_headers(url, explicit_ref)
                        if curl_requests is not None:
                            pr = probe_req.head(url, headers=p_hdrs, impersonate="chrome", timeout=10, allow_redirects=True)
                        else:
                            pr = probe_req.head(url, headers=p_hdrs, timeout=10, allow_redirects=True)
                        p_ct = (pr.headers.get("content-type") or "").lower()
                        p_cd = (pr.headers.get("content-disposition") or "").lower()
                        if pr.status_code < 400 and (
                            "attachment" in p_cd
                            or (p_ct and not any(k in p_ct for k in ("text/html", "application/xhtml", "text/xml", "mpegurl")))
                        ):
                            return self.download_universal_file(url, PLATFORM_DIRS.get("files", out_dir), referer=explicit_ref)
                    except DownloadCancelledError:
                        raise
                    except Exception:
                        self._check_cancelled()

                if "403" in err_low or "forbidden" in err_low:
                    raise RuntimeError(
                        f"เว็บ/CDN ต้นทางปฏิเสธการเข้าถึง (403 Forbidden) — หากคัดลอกลิงก์ .m3u8 มาจากหน้าเว็บ "
                        "แนะนำให้ใส่ลิงก์หน้าเว็บต้นทางในช่อง 'Referer' ใต้ตัวเลือกเพิ่มเติม หรือกดคัดลอกลิงก์ .m3u8 ใหม่จากหน้าเว็บครับ"
                    )
                raise first_err

    def download_with_ytdlp(
        self,
        url: str,
        mode: str,
        out_dir: Path,
        cookies: Path | None,
        custom_headers: dict | None = None,
        forced_title: str | None = None,
    ):
        self._check_cancelled()
        self.update_task(status="fetching_info", eta="กำลังตรวจสอบข้อมูลสื่อ...")

        def progress_hook(d):
            self._check_cancelled()
            self._register_partial_path(d.get("tmpfilename"))
            self._register_partial_path(d.get("filename"))
            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                pct = round((downloaded / total * 100), 1) if total > 0 else 0.0
                
                # Format speed and ETA cleanly
                speed = d.get("_speed_str", "").strip()
                eta = d.get("_eta_str", "").strip()
                
                self.update_task(
                    status="downloading",
                    progress=pct,
                    speed=speed,
                    eta=f"เหลือเวลา: {eta}" if eta else "กำลังดาวน์โหลด...",
                    downloaded_bytes=downloaded,
                    total_bytes=total,
                )
                filename = d.get("filename")
                if filename and not self.task.get("filename"):
                    self.task["filename"] = Path(filename).name

            elif status == "finished":
                self.update_task(
                    status="processing",
                    progress=99.0,
                    speed="",
                    eta="กำลังประมวลผล / รวมไฟล์ (FFmpeg)..."
                )

        def postprocessor_hook(d):
            self._check_cancelled()
            info = d.get("info_dict", {})
            fp = d.get("filepath") or info.get("_filename")
            if d.get("status") != "finished":
                self._register_partial_path(fp)
            else:
                if fp:
                    p = Path(fp)
                    self._discard_partial_path(p)
                    self.task["filename"] = p.name
                    if p.exists():
                        self.task["filesize_formatted"] = format_bytes(p.stat().st_size)
                        resolved_fp = str(p.resolve())
                        if resolved_fp not in self.task["filepaths"]:
                            self.task["filepaths"].append(resolved_fp)

        # Determine output filename template
        custom_name = self.task.get("custom_name")
        if custom_name and custom_name.strip():
            safe_name = re.sub(r'[\\/*?:"<>|]', "", custom_name.strip())
            outtmpl = str(out_dir / f"{safe_name}.%(ext)s")
        else:
            # ใช้ชื่อคลิป/ไฟล์จากต้นฉบับโดยตรง ไม่ใส่ [id] ต่อท้าย
            outtmpl = str(out_dir / "%(title)s.%(ext)s")

        ydl_opts: Dict[str, Any] = {
            "outtmpl": outtmpl,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            # Keep HLS/.m3u8 fragment downloads sequential so cancellation aborts immediately on next segment
            "concurrent_fragment_downloads": 1 if ".m3u8" in url.lower() else 5,
            "windowsfilenames": True,   # ปรับชื่อให้เข้ากับระบบไฟล์ Windows
            "restrictfilenames": False, # รองรับชื่อไฟล์ภาษาไทยและ Unicode เต็มรูปแบบ
            "trim_file_name": 180,      # ป้องกันชื่อไฟล์ยาวเกินขีดจำกัดของ Windows
        }

        # Provide FFmpeg location if detected
        if FFMPEG_EXE:
            ydl_opts["ffmpeg_location"] = str(Path(FFMPEG_EXE).parent)

        # Cookies configuration
        if cookies and cookies.exists():
            ydl_opts["cookiefile"] = str(cookies)

        if custom_headers:
            ydl_opts["http_headers"] = custom_headers
        elif self.task.get("referer"):
            ydl_opts["http_headers"] = _build_origin_headers(url, self.task.get("referer"))

        quality = (self.task.get("quality") or "best").strip().lower()
        if mode == "audio":
            # MP3 extraction at highest quality (+ embedded cover art when mutagen is available)
            audio_pps = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "320",
                },
                {"key": "FFmpegMetadata"},
            ]
            if _HAS_MUTAGEN:
                ydl_opts["writethumbnail"] = True
                audio_pps.append({"key": "EmbedThumbnail"})
            ydl_opts.update({
                "format": "bestaudio/best",
                "postprocessors": audio_pps,
            })
        else:
            # Video mode: honor selected quality cap (4K/Best, 1080p, 720p, 480p) merged to mp4
            fmt_by_quality = {
                "1080p": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
                "720p": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
                "480p": "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
            }
            ydl_opts.update({
                "format": fmt_by_quality.get(quality, "bestvideo+bestaudio/best"),
                "merge_output_format": "mp4",
                "postprocessors": [
                    {"key": "FFmpegMetadata"},
                ],
            })

        info = None
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            # First extract title
            try:
                info = ydl.extract_info(url, download=False)
                self._check_cancelled()
                if info:
                    self.task["title"] = info.get("title", "")
                    if "duration" in info and info["duration"]:
                        mins, secs = divmod(int(info["duration"]), 60)
                        self.task["duration"] = f"{mins}:{secs:02d}"
            except DownloadCancelledError:
                raise
            except Exception:
                self._check_cancelled()  # Abort immediately if cancelled during info fetch

        self._check_cancelled()
        # Prevent silent skips or name collisions if an identical filename already exists
        target_ext = "mp3" if mode == "audio" else "mp4"
        if custom_name and custom_name.strip():
            base_name = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", custom_name.strip()).strip().rstrip(".")
        elif forced_title and forced_title.strip():
            base_name = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", forced_title.strip()).strip().rstrip(".")
            if not self.task.get("title") or self.task.get("title") == self.task.get("url"):
                self.task["title"] = forced_title.strip()
        elif info and info.get("title"):
            base_name = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", info["title"]).strip().rstrip(".")
        else:
            base_name = None

        if base_name:
            base_name = base_name[:150].strip()
            candidate = base_name
            counter = 1
            while (out_dir / f"{candidate}.{target_ext}").exists():
                candidate = f"{base_name} ({counter})"
                counter += 1
            safe_tmpl_base = candidate.replace("%", "%%")
            ydl_opts["outtmpl"] = str(out_dir / f"{safe_tmpl_base}.%(ext)s")

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            # Start download
            try:
                ydl.download([url])
            except Exception:
                self._check_cancelled()
                raise
            self._check_cancelled()

            # Look up final file if filepaths not populated by postprocessor
            if not self.task.get("filepaths"):
                # Check most recent file in out_dir
                recent_files = sorted(
                    [f for f in out_dir.glob("*") if f.is_file() and not f.name.endswith((".part", ".ytdl", ".temp", ".tmp"))],
                    key=lambda f: f.stat().st_mtime,
                    reverse=True,
                )
                if recent_files:
                    latest = recent_files[0]
                    self.task["filename"] = latest.name
                    self.task["filesize_formatted"] = format_bytes(latest.stat().st_size)
                    resolved_fp = str(latest.resolve())
                    self.task["filepaths"].append(resolved_fp)

    def download_with_gallery_dl(
        self,
        url: str,
        out_dir: Path,
        cookies: Path | None,
        mode: str = "photo",
        allow_fallback: bool = True,
    ):
        self.update_task(
            status="downloading",
            eta="กำลังดึงสื่อ/Story ด้วย gallery-dl...",
            progress=15.0,
        )

        cmd = [
            sys.executable,
            "-m",
            "gallery_dl",
            "--dest",
            str(out_dir),
            "-o",
            "extractor.retries=4",
            "-o",
            "extractor.retry-codes=[403,429]",
            "-o",
            "extractor.sleep-retries=1.0",
        ]

        if mode == "audio" and "tiktok.com" in url.lower():
            cmd.extend([
                "-o", "extractor.tiktok.videos=false",
                "-o", "extractor.tiktok.photos=false",
                "-o", "extractor.tiktok.audio=true",
            ])

        custom_name = self.task.get("custom_name")
        if custom_name and custom_name.strip():
            safe_name = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", custom_name.strip()).strip().rstrip(".")
            if safe_name:
                cmd.extend(["-o", f"filename={safe_name}_{{num}}.{{extension}}"])

        if cookies and cookies.exists():
            cmd.extend(["--cookies", str(cookies)])

        cmd.append(url)

        self._check_cancelled()
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        with self._process_lock:
            self._active_process = process

        downloaded_files = []
        stderr_output = ""
        return_code = -1
        try:
            if self.cancel_event.is_set():
                if process.poll() is None:
                    process.terminate()
                raise DownloadCancelledError("ยกเลิกการดาวน์โหลดโดยผู้ใช้")

            for line in process.stdout:
                self._check_cancelled()
                line_str = line.strip()
                if not line_str:
                    continue
                if line_str.startswith("#"):
                    # gallery-dl prefixes skipped existing files with "# "
                    skipped_path = line_str[1:].strip()
                    if skipped_path and Path(skipped_path).is_file():
                        downloaded_files.append(skipped_path)
                    continue
                downloaded_files.append(line_str)
                self.update_task(
                    progress=min(90.0, 15.0 + len(downloaded_files) * 10),
                    eta=f"โหลดแล้ว {len(downloaded_files)} ไฟล์...",
                )

            self._check_cancelled()
            stderr_output = process.stderr.read()
            return_code = process.wait()
            self._check_cancelled()
        finally:
            with self._process_lock:
                if self._active_process is process:
                    self._active_process = None
            if self.cancel_event.is_set() and process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=3)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass

        if len(downloaded_files) == 0:
            self._check_cancelled()
            if allow_fallback and return_code != 0:
                self.update_task(eta="gallery-dl ไม่พบสื่อ กำลังลองดาวน์โหลดผ่าน yt-dlp...")
                try:
                    self.download_with_ytdlp(url, "video" if mode == "photo" else mode, out_dir, cookies)
                    return
                except DownloadCancelledError:
                    raise
                except Exception:
                    self._check_cancelled()

            err_lower = (stderr_output or "").lower()
            if any(k in err_lower for k in ("login", "authorizationerror", "cookies", "403", "captcha")):
                raise RuntimeError(
                    "ไม่สามารถเข้าถึง TikTok Story / โพสต์นี้ได้โดยตรง เนื่องจากติดระบบล็อกอินหรือป้องกันบอท — "
                    "แนะนำให้นำไฟล์ cookies.txt (หรือ cookies-tiktok.txt) จากเบราว์เซอร์ที่ล็อกอินไว้มาวางในโฟลเดอร์โปรเจกต์แล้วลองใหม่ครับ"
                )
            if return_code == 0:
                raise RuntimeError(
                    "ไม่พบ Story ที่กำลังแสดงอยู่ (Story อาจหมดอายุเกิน 24 ชม. หรือเป็น Story ส่วนตัวที่ต้องใช้ cookies.txt)"
                )
            raise RuntimeError(stderr_output.strip() or f"gallery-dl exited with code {return_code}")

        self.update_task(
            progress=99.0,
            eta=f"บันทึกเรียบร้อย ({len(downloaded_files)} ไฟล์)",
        )
        total_size = 0
        for df in downloaded_files:
            p = Path(df)
            if p.exists():
                total_size += p.stat().st_size
                resolved_fp = str(p.resolve())
                if resolved_fp not in self.task["filepaths"]:
                    self.task["filepaths"].append(resolved_fp)

        last_file = Path(downloaded_files[-1])
        self.task["filename"] = (
            f"{last_file.name} (+{len(downloaded_files)-1} ไฟล์)"
            if len(downloaded_files) > 1
            else last_file.name
        )
        if total_size > 0:
            self.task["filesize_formatted"] = format_bytes(total_size)

async def enqueue_download(
    url: str,
    mode: str,
    custom_name: str | None = None,
    referer: str | None = None,
    quality: str = "best",
) -> str:
    task_id = uuid.uuid4().hex[:8]
    platform = detect_platform(url)
    norm_quality = quality if quality in ("best", "1080p", "720p", "480p") else "best"

    task_record = {
        "id": task_id,
        "url": url,
        "platform": platform,
        "mode": mode,
        "quality": norm_quality,
        "custom_name": custom_name,
        "referer": referer.strip() if referer and referer.strip() else None,
        "status": "queued",
        "progress": 0.0,
        "speed": "",
        "eta": "รอคิวดาวน์โหลด...",
        "title": url,
        "filename": "",
        "filepaths": [],
        "duration": "",
        "filesize_formatted": "",
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "error_message": "",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "created_timestamp": datetime.now().timestamp(),
        "completed_at": None,
    }

    download_tasks[task_id] = task_record

    # Schedule download in background thread and register active worker immediately
    worker = DownloadWorker(task_id)
    with _workers_lock:
        active_workers[task_id] = worker
    asyncio.create_task(asyncio.to_thread(worker.run))

    return task_id
