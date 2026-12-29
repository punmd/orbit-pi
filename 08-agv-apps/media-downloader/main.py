import asyncio
import mimetypes
import os
import re
import tempfile
import uuid
import zipfile
from http.cookiejar import MozillaCookieJar
from pathlib import Path
from typing import List, Optional

import aiofiles
import requests
import yt_dlp
from fastapi import FastAPI, HTTPException, Body, UploadFile, File, Form, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from app.config import (
    BASE_DIR,
    DOWNLOADS_DIR,
    TEMP_UPLOAD_DIR,
    PLATFORM_DIRS,
    COOKIES_FILE,
    COOKIES_IG,
    COOKIES_FB,
    COOKIES_TT,
    COOKIES_X,
    FFMPEG_EXE,
    NODE_EXE,
    IS_HEADLESS_SERVER,
)
from app.downloader import (
    enqueue_download,
    get_all_tasks,
    get_task,
    clear_completed_tasks,
    delete_task,
    cancel_task,
    cancel_all_tasks,
)
from app.converter import enqueue_conversion, validate_conversion
from app.cropper import inspect_media_black_bars, enqueue_crop, cleanup_stale_temp_uploads
from app.scanner import scan_profile_or_playlist, get_media_preview, get_preview_asset
from app.utils import (
    list_downloaded_files,
    open_folder_in_explorer,
    get_platform_counts,
    delete_downloaded_file,
    delete_all_downloaded_files,
    get_disk_usage_info,
)

app = FastAPI(
    title="Personal Media Downloader",
    description="High-resolution downloader for YouTube, TikTok, Facebook, and Instagram",
    version="1.0.0"
)

# Enable CORS safely without wildcard credential exposure
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRAME_ANCESTORS_CSP = (
    "frame-ancestors 'self' http://100.114.148.34:8090 http://127.0.0.1:8090 "
    "http://localhost:8090 http://orbitpi:8090 https://*.ts.net"
)


@app.middleware("http")
async def disable_static_cache(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Content-Security-Policy", FRAME_ANCESTORS_CSP)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response

# Static and Downloads mounts
STATIC_DIR = BASE_DIR / "app" / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/downloads", StaticFiles(directory=str(DOWNLOADS_DIR)), name="downloads")

class DownloadRequest(BaseModel):
    urls: str
    mode: str = "video"  # "video", "audio", "photo"
    quality: str = "best"  # "best", "1080p", "720p", "480p"
    custom_title: Optional[str] = None
    referer: Optional[str] = None

class ZipDownloadRequest(BaseModel):
    relative_paths: List[str]

class OpenFolderRequest(BaseModel):
    platform: Optional[str] = None

class DeleteFileRequest(BaseModel):
    relative_path: str

class ClearFilesRequest(BaseModel):
    platform: Optional[str] = "all"

class ConvertLocalRequest(BaseModel):
    relative_path: str
    target_format: str
    quality: str = "high"

class CropDetectLocalRequest(BaseModel):
    relative_path: str

class CropLocalRequest(BaseModel):
    relative_path: str
    auto_crop: bool = False
    x: Optional[int] = None
    y: Optional[int] = None
    w: Optional[int] = None
    h: Optional[int] = None

class ScanRequest(BaseModel):
    url: str
    limit: int = 30
    offset: int = 0
    section: str = "all"
    referer: Optional[str] = None

class PreviewRequest(BaseModel):
    url: str

class CookieDeleteRequest(BaseModel):
    platform: str = "global"

COOKIE_FILE_MAP = {
    "global": COOKIES_FILE,
    "instagram": COOKIES_IG,
    "facebook": COOKIES_FB,
    "tiktok": COOKIES_TT,
    "x": COOKIES_X,
}

@app.get("/")
async def root():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"message": "Personal Media Downloader API is running"}

@app.get("/api/system-status")
async def get_system_status():
    counts = {}
    total_size = 0
    for platform, folder in PLATFORM_DIRS.items():
        files = [f for f in folder.rglob("*") if f.is_file() and not f.name.endswith((".part", ".tmp", ".ytdl"))]
        counts[platform] = len(files)
        total_size += sum(f.stat().st_size for f in files)

    disk = get_disk_usage_info()
    try:
        import gallery_dl as _gdl
        gdl_ver = getattr(_gdl, "__version__", "")
    except Exception:
        gdl_ver = ""

    return {
        "ffmpeg": {
            "installed": FFMPEG_EXE is not None,
            "path": FFMPEG_EXE or "Not found",
        },
        "nodejs": {
            "installed": NODE_EXE is not None,
            "path": NODE_EXE or "Not found",
        },
        "engines": {
            "yt_dlp": getattr(yt_dlp.version, "__version__", ""),
            "gallery_dl": gdl_ver,
        },
        "is_headless_server": IS_HEADLESS_SERVER,
        "disk": disk,
        "cookies": {
            "global_cookies": COOKIES_FILE.exists(),
            "instagram_cookies": COOKIES_IG.exists(),
            "facebook_cookies": COOKIES_FB.exists(),
            "tiktok_cookies": COOKIES_TT.exists(),
            "x_cookies": COOKIES_X.exists(),
            "cookies_detected": (
                COOKIES_FILE.exists()
                or COOKIES_IG.exists()
                or COOKIES_FB.exists()
                or COOKIES_TT.exists()
                or COOKIES_X.exists()
            ),
        },
        "downloads_dir": str(DOWNLOADS_DIR.resolve()),
        "counts": counts,
        "total_files": sum(counts.values()),
        "total_size_bytes": total_size,
    }

@app.post("/api/cookies/save")
async def save_cookies(
    platform: str = Form("global"),
    content: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
):
    key = (platform or "global").strip().lower()
    target_path = COOKIE_FILE_MAP.get(key)
    if not target_path:
        raise HTTPException(status_code=400, detail="แพลตฟอร์มคุกกี้ไม่ถูกต้อง (รองรับ global, instagram, facebook, tiktok)")

    raw_text = ""
    if file and file.filename:
        raw_bytes = await file.read()
        raw_text = raw_bytes.decode("utf-8", errors="replace")
    elif content:
        raw_text = content

    raw_text = raw_text.strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="กรุณาเลือกไฟล์ cookies.txt หรือวางข้อมูลคุกกี้ก่อนกดบันทึก")

    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    data_lines = [ln for ln in lines if not ln.startswith("#") and ("\t" in ln or len(ln.split()) >= 6)]
    if not data_lines:
        raise HTTPException(
            status_code=400,
            detail="รูปแบบข้อมูลไม่ใช่ Netscape HTTP Cookie File (ต้อง Export จากส่วนขยาย Get cookies.txt LOCALLY ในรูปแบบ Netscape)",
        )

    if not raw_text.startswith("# Netscape HTTP Cookie File") and not raw_text.startswith("# HTTP Cookie File"):
        raw_text = "# Netscape HTTP Cookie File\n" + raw_text

    async with aiofiles.open(target_path, "w", encoding="utf-8", newline="\n") as f:
        await f.write(raw_text + "\n")
    try:
        os.chmod(target_path, 0o600)
    except Exception:
        pass

    return {
        "success": True,
        "platform": key,
        "filename": target_path.name,
        "cookie_entries": len(data_lines),
        "message": f"บันทึกไฟล์ {target_path.name} เรียบร้อยแล้ว ({len(data_lines)} รายการคุกกี้)",
    }

@app.post("/api/cookies/delete")
async def delete_cookies(req: CookieDeleteRequest = Body(default=CookieDeleteRequest())):
    key = (req.platform or "global").strip().lower()
    target_path = COOKIE_FILE_MAP.get(key)
    if not target_path:
        raise HTTPException(status_code=400, detail="แพลตฟอร์มคุกกี้ไม่ถูกต้อง")
    existed = target_path.exists()
    if existed:
        try:
            target_path.unlink()
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"ไม่สามารถลบไฟล์ {target_path.name}: {e}")
    return {
        "success": True,
        "platform": key,
        "deleted": existed,
        "message": f"ลบไฟล์ {target_path.name} แล้ว" if existed else f"ไม่พบไฟล์ {target_path.name}",
    }

@app.post("/api/scan")
async def scan_url(req: ScanRequest):
    raw_url = req.url.strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="กรุณาระบุ URL ของโปรไฟล์ ช่อง เพลย์ลิสต์ หรือคลิปที่ต้องการค้นหา")

    valid_urls = [
        u.strip()
        for u in re.split(r'[\r\n,]+', raw_url)
        if u.strip().startswith(("http://", "https://"))
    ]

    if not valid_urls:
        raise HTTPException(status_code=400, detail="ไม่พบ URL ที่ถูกต้อง (ต้องขึ้นต้นด้วย http:// หรือ https://)")

    # Single URL (profile, playlist, or individual video/post)
    if len(valid_urls) == 1:
        try:
            res = await asyncio.to_thread(
                scan_profile_or_playlist,
                valid_urls[0],
                req.limit,
                req.offset,
                req.section,
                req.referer,
            )
            return {"success": True, **res}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    # Multi-URL batch preview (when user pastes several links)
    if req.offset > 0:
        return {
            "success": True,
            "platform": "mixed",
            "source_title": f"ลิงก์ที่วาง ({len(valid_urls)} ลิงก์)",
            "count": 0,
            "offset": req.offset,
            "has_more": False,
            "items": [],
        }

    sem = asyncio.Semaphore(3)
    target_urls = valid_urls[:25]

    async def _scan_one(u: str):
        async with sem:
            return await asyncio.to_thread(scan_profile_or_playlist, u, 1, 0)

    results = await asyncio.gather(*[_scan_one(u) for u in target_urls], return_exceptions=True)
    combined_items = []
    seen_urls = set()
    first_error = None

    for r in results:
        if isinstance(r, Exception):
            if first_error is None:
                first_error = str(r)
            continue
        for item in r.get("items") or []:
            if item["url"] not in seen_urls:
                seen_urls.add(item["url"])
                combined_items.append(item)

    if not combined_items:
        raise HTTPException(status_code=400, detail=first_error or "ไม่สามารถดึงข้อมูลจากลิงก์ที่ระบุได้")

    return {
        "success": True,
        "platform": "mixed",
        "source_title": f"ลิงก์ที่วาง ({len(target_urls)} ลิงก์)",
        "count": len(combined_items),
        "offset": 0,
        "has_more": False,
        "items": combined_items,
    }


@app.post("/api/preview")
async def preview_media(req: PreviewRequest):
    clean_url = req.url.strip()
    if not clean_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="ไม่พบ URL ที่ถูกต้อง (ต้องขึ้นต้นด้วย http:// หรือ https://)")

    try:
        res = await asyncio.to_thread(get_media_preview, clean_url)
        return {"success": True, **res}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


def _open_preview_upstream(asset: dict, range_header: Optional[str]):
    headers = {
        k: v for k, v in (asset.get("headers") or {}).items()
        if k.lower() not in ("host", "content-length")
    }
    if "User-Agent" not in headers and "user-agent" not in headers:
        headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )

    platform = (asset.get("platform") or "").lower()
    if "Referer" not in headers and "referer" not in headers:
        if platform == "tiktok":
            headers["Referer"] = "https://www.tiktok.com/"
        elif platform == "instagram":
            headers["Referer"] = "https://www.instagram.com/"
        elif platform == "facebook":
            headers["Referer"] = "https://www.facebook.com/"

    if range_header:
        headers["Range"] = range_header

    jar = requests.cookies.RequestsCookieJar()
    cookies_path = asset.get("cookies_file")
    if cookies_path and Path(cookies_path).exists():
        try:
            mjar = MozillaCookieJar(cookies_path)
            mjar.load(ignore_discard=True, ignore_expires=True)
            jar.update(mjar)
        except Exception:
            pass

    for c in asset.get("cookies_snapshot") or []:
        if c.get("name"):
            jar.set(
                c["name"],
                c.get("value", ""),
                domain=c.get("domain") or None,
                path=c.get("path") or "/",
            )

    resp = requests.get(
        asset["url"],
        headers=headers,
        cookies=jar,
        stream=True,
        timeout=25,
        allow_redirects=True,
    )
    return resp


@app.get("/api/preview-stream/{token}")
async def stream_preview_asset(token: str, request: Request):
    asset = get_preview_asset(token)
    if not asset:
        raise HTTPException(status_code=404, detail="ลิงก์พรีวิวหมดอายุหรือไม่พบ กรุณากดพรีวิวใหม่อีกครั้ง")

    range_header = request.headers.get("range")
    try:
        resp = await asyncio.to_thread(_open_preview_upstream, asset, range_header)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ไม่สามารถดึงตัวอย่างสื่อได้: {e}")

    if resp.status_code >= 400:
        status = resp.status_code
        resp.close()
        raise HTTPException(status_code=502, detail=f"ต้นทางปฏิเสธการพรีวิว (HTTP {status})")

    pass_headers = {}
    for hdr in ("Content-Length", "Content-Range", "Accept-Ranges", "Cache-Control"):
        val = resp.headers.get(hdr)
        if val:
            pass_headers[hdr] = val
    if "Accept-Ranges" not in pass_headers:
        pass_headers["Accept-Ranges"] = "bytes"

    media_type = resp.headers.get("Content-Type", "application/octet-stream")

    def iter_chunks():
        try:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    yield chunk
        finally:
            resp.close()

    return StreamingResponse(
        iter_chunks(),
        status_code=resp.status_code,
        media_type=media_type,
        headers=pass_headers,
    )

@app.post("/api/download")
async def start_download(req: DownloadRequest):
    raw_urls = req.urls.strip()
    if not raw_urls:
        raise HTTPException(status_code=400, detail="กรุณาระบุ URL ที่ต้องการดาวน์โหลด")

    # Split by newline, comma, or spaces
    url_candidates = re.split(r'[\r\n,]+', raw_urls)
    cleaned_urls = []
    for candidate in url_candidates:
        u = candidate.strip()
        if u.startswith(("http://", "https://")):
            cleaned_urls.append(u)

    if not cleaned_urls:
        raise HTTPException(status_code=400, detail="ไม่พบ URL ที่ถูกต้อง (ต้องขึ้นต้นด้วย http:// หรือ https://)")

    mode = req.mode if req.mode in ("video", "audio", "photo") else "video"
    quality = req.quality if req.quality in ("best", "1080p", "720p", "480p") else "best"
    custom_title = req.custom_title.strip() if req.custom_title else None
    referer = req.referer.strip() if req.referer and req.referer.strip() else None

    task_ids = []
    for idx, url in enumerate(cleaned_urls):
        item_name = None
        if custom_title:
            item_name = custom_title if len(cleaned_urls) == 1 else f"{custom_title}_{idx+1}"
        task_id = await enqueue_download(url=url, mode=mode, custom_name=item_name, referer=referer, quality=quality)
        task_ids.append(task_id)

    return {
        "success": True,
        "count": len(task_ids),
        "task_ids": task_ids,
        "message": f"เพิ่มคิวดาวน์โหลดเรียบร้อยแล้ว {len(task_ids)} รายการ"
    }

@app.get("/api/tasks")
async def list_tasks():
    return {
        "tasks": get_all_tasks()
    }

@app.get("/api/tasks/{task_id}")
async def retrieve_task(task_id: str):
    task = get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="ไม่พบรหัสงานนี้")
    return task

@app.post("/api/tasks/clear")
async def clear_tasks():
    cleared = clear_completed_tasks()
    return {"success": True, "cleared_count": cleared}

@app.post("/api/tasks/cancel-all")
async def cancel_all_active_tasks():
    return cancel_all_tasks()

@app.post("/api/tasks/{task_id}/cancel")
async def cancel_single_task(task_id: str):
    res = cancel_task(task_id)
    if not res.get("success") and res.get("reason") == "not_found":
        raise HTTPException(status_code=404, detail="ไม่พบรหัสงานนี้")
    return res

@app.delete("/api/tasks/{task_id}")
@app.post("/api/tasks/{task_id}/delete")
async def delete_single_task(task_id: str):
    success = delete_task(task_id)
    return {"success": success}

@app.get("/api/files")
async def list_files():
    files = list_downloaded_files()
    counts = get_platform_counts(files)
    return {
        "count": len(files),
        "counts": counts,
        "files": files
    }


@app.get("/api/files/download")
async def download_single_file(path: str = Query(..., min_length=1)):
    """Serve a downloaded file with real MIME type and Content-Disposition: attachment for desktop & mobile browsers."""
    downloads_root = DOWNLOADS_DIR.resolve()
    target = (DOWNLOADS_DIR / path).resolve()
    if downloads_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="ไม่พบไฟล์ที่ต้องการดาวน์โหลด")
    guessed_mime, _ = mimetypes.guess_type(target.name)
    return FileResponse(
        path=target,
        filename=target.name,
        media_type=guessed_mime or "application/octet-stream",
        content_disposition_type="attachment",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/files/zip")
async def download_files_zip(req: ZipDownloadRequest):
    """Bundle multiple selected files into a temporary ZIP on /tmp (tmpfs) and stream directly to user's device."""
    if not req.relative_paths:
        raise HTTPException(status_code=400, detail="กรุณาเลือกไฟล์อย่างน้อย 1 ไฟล์")
    downloads_root = DOWNLOADS_DIR.resolve()
    valid_targets: List[Path] = []
    for rp in req.relative_paths[:100]:
        cand = (DOWNLOADS_DIR / rp).resolve()
        if downloads_root in cand.parents and cand.is_file():
            valid_targets.append(cand)
    if not valid_targets:
        raise HTTPException(status_code=404, detail="ไม่พบไฟล์ที่เลือก")

    tmp_fd, tmp_zip_path = tempfile.mkstemp(prefix="orbit_bundle_", suffix=".zip", dir="/tmp" if Path("/tmp").exists() else None)
    os.close(tmp_fd)

    def _build_zip():
        seen_names: set[str] = set()
        with zipfile.ZipFile(tmp_zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for p in valid_targets:
                arcname = p.name
                idx = 1
                while arcname in seen_names:
                    arcname = f"{p.stem} ({idx}){p.suffix}"
                    idx += 1
                seen_names.add(arcname)
                zf.write(p, arcname=arcname)

    await asyncio.to_thread(_build_zip)

    def _cleanup():
        try:
            Path(tmp_zip_path).unlink(missing_ok=True)
        except Exception:
            pass

    return FileResponse(
        path=tmp_zip_path,
        filename=f"OrbitPi_Media_{len(valid_targets)}_files.zip",
        media_type="application/zip",
        content_disposition_type="attachment",
        background=BackgroundTask(_cleanup),
    )

@app.post("/api/files/delete")
async def delete_file(req: DeleteFileRequest):
    success, message = delete_downloaded_file(req.relative_path)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}

@app.post("/api/files/clear")
async def clear_files(req: ClearFilesRequest = Body(default=ClearFilesRequest())):
    deleted_count = delete_all_downloaded_files(req.platform)
    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": f"ลบไฟล์เรียบร้อยแล้ว {deleted_count} ไฟล์ (ย้ายลง Recycle Bin)"
    }

@app.post("/api/convert")
async def convert_uploaded_files(
    files: List[UploadFile] = File(...),
    target_format: str = Form(...),
    quality: str = Form("high"),
):
    if not files:
        raise HTTPException(status_code=400, detail="กรุณาเลือกไฟล์อย่างน้อย 1 ไฟล์")

    tgt = target_format.lower().lstrip(".")
    preset = quality if quality in ("high", "balanced", "compact") else "high"

    # Validate extensions before writing temp files
    for f in files:
        orig_name = f.filename or "file"
        ext = Path(orig_name).suffix.lower().lstrip(".")
        ok, err_msg = validate_conversion(ext, tgt)
        if not ok:
            raise HTTPException(status_code=400, detail=f"{orig_name}: {err_msg}")

    TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    task_ids = []

    for f in files:
        orig_name = Path(f.filename or "upload").name
        ext = Path(orig_name).suffix
        temp_path = TEMP_UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"

        async with aiofiles.open(temp_path, "wb") as out_f:
            while chunk := await f.read(1024 * 1024):
                await out_f.write(chunk)
        await f.close()

        task_id = await enqueue_conversion(
            source_path=temp_path,
            original_name=orig_name,
            target_format=tgt,
            quality_preset=preset,
            cleanup_source=True,
        )
        task_ids.append(task_id)

    return {
        "success": True,
        "count": len(task_ids),
        "task_ids": task_ids,
        "message": f"ส่งเข้าคิวแปลงไฟล์เป็น .{tgt.upper()} เรียบร้อยแล้ว {len(task_ids)} ไฟล์",
    }

@app.post("/api/convert-local")
async def convert_local_file(req: ConvertLocalRequest):
    downloads_root = DOWNLOADS_DIR.resolve()
    target = (DOWNLOADS_DIR / req.relative_path).resolve()

    if downloads_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=400, detail="ไม่พบไฟล์ต้นฉบับในโฟลเดอร์ downloads")

    tgt = req.target_format.lower().lstrip(".")
    preset = req.quality if req.quality in ("high", "balanced", "compact") else "high"
    ext = target.suffix.lower().lstrip(".")

    ok, err_msg = validate_conversion(ext, tgt)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)

    task_id = await enqueue_conversion(
        source_path=target,
        original_name=target.name,
        target_format=tgt,
        quality_preset=preset,
        cleanup_source=False,
    )

    return {
        "success": True,
        "task_id": task_id,
        "message": f"เริ่มแปลงไฟล์ {target.name} เป็น .{tgt.upper()} แล้ว",
    }

@app.post("/api/crop/detect-local")
async def crop_detect_local(req: CropDetectLocalRequest):
    downloads_root = DOWNLOADS_DIR.resolve()
    target = (DOWNLOADS_DIR / req.relative_path).resolve()

    if downloads_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=400, detail="ไม่พบไฟล์ในโฟลเดอร์ downloads")

    try:
        info = await asyncio.to_thread(inspect_media_black_bars, target)
        return {"success": True, **info}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/crop/detect-upload")
async def crop_detect_upload(file: UploadFile = File(...)):
    cleanup_stale_temp_uploads()
    orig_name = Path(file.filename or "upload.mp4").name
    ext = Path(orig_name).suffix.lower()
    if not ext:
        raise HTTPException(status_code=400, detail="ไม่ทราบนามสกุลไฟล์")

    TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    temp_token = f"{uuid.uuid4().hex}{ext}"
    temp_path = TEMP_UPLOAD_DIR / temp_token

    async with aiofiles.open(temp_path, "wb") as out_f:
        while chunk := await file.read(1024 * 1024):
            await out_f.write(chunk)
    await file.close()

    try:
        info = await asyncio.to_thread(inspect_media_black_bars, temp_path)
        return {
            "success": True,
            "temp_token": temp_token,
            "original_name": orig_name,
            **info,
        }
    except Exception as e:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/crop/local")
async def crop_local_file(req: CropLocalRequest):
    downloads_root = DOWNLOADS_DIR.resolve()
    target = (DOWNLOADS_DIR / req.relative_path).resolve()

    if downloads_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=400, detail="ไม่พบไฟล์ในโฟลเดอร์ downloads")

    crop_box = None
    if not req.auto_crop and None not in (req.x, req.y, req.w, req.h):
        crop_box = {"x": req.x, "y": req.y, "w": req.w, "h": req.h}

    if not req.auto_crop and not crop_box:
        raise HTTPException(status_code=400, detail="กรุณาระบุตำแหน่งกรอบครอบ หรือเลือกโหมด Auto-Crop")

    task_id = await enqueue_crop(
        source_path=target,
        original_name=target.name,
        auto_crop=req.auto_crop,
        crop_box=crop_box,
        cleanup_source=False,
    )

    return {
        "success": True,
        "task_id": task_id,
        "message": f"เริ่มครอบไฟล์ {target.name} แล้ว",
    }

@app.post("/api/crop/upload")
async def crop_uploaded_file(
    file: Optional[UploadFile] = File(default=None),
    temp_token: Optional[str] = Form(default=None),
    original_name: Optional[str] = Form(default=None),
    auto_crop: bool = Form(default=False),
    x: Optional[int] = Form(default=None),
    y: Optional[int] = Form(default=None),
    w: Optional[int] = Form(default=None),
    h: Optional[int] = Form(default=None),
):
    cleanup_stale_temp_uploads()
    temp_path: Optional[Path] = None
    final_orig_name = original_name or "cropped_media"

    # Reuse cached temp upload from inspect-upload if provided and valid
    if temp_token:
        safe_token = Path(temp_token).name
        candidate = (TEMP_UPLOAD_DIR / safe_token).resolve()
        if TEMP_UPLOAD_DIR.resolve() in candidate.parents and candidate.is_file():
            temp_path = candidate

    if temp_path is None:
        if file is None:
            raise HTTPException(status_code=400, detail="กรุณาเลือกไฟล์ที่ต้องการครอบ")
        final_orig_name = Path(file.filename or "upload.mp4").name
        ext = Path(final_orig_name).suffix
        TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        temp_path = TEMP_UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
        async with aiofiles.open(temp_path, "wb") as out_f:
            while chunk := await file.read(1024 * 1024):
                await out_f.write(chunk)
        await file.close()

    crop_box = None
    if not auto_crop and None not in (x, y, w, h):
        crop_box = {"x": x, "y": y, "w": w, "h": h}

    if not auto_crop and not crop_box:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="กรุณาระบุตำแหน่งกรอบครอบ หรือเลือกโหมด Auto-Crop")

    task_id = await enqueue_crop(
        source_path=temp_path,
        original_name=final_orig_name,
        auto_crop=auto_crop,
        crop_box=crop_box,
        cleanup_source=True,
    )

    return {
        "success": True,
        "task_id": task_id,
        "message": f"ส่งไฟล์ {final_orig_name} เข้าคิวครอบเรียบร้อยแล้ว",
    }

@app.post("/api/open-folder")
async def open_folder(req: OpenFolderRequest = Body(default=OpenFolderRequest())):
    target_dir = DOWNLOADS_DIR
    if req.platform and req.platform in PLATFORM_DIRS:
        target_dir = PLATFORM_DIRS[req.platform]
        
    success = open_folder_in_explorer(target_dir)
    return {
        "success": success, 
        "path": str(target_dir.resolve()),
        "message": "เปิดโฟลเดอร์ใน Windows Explorer แล้ว" if success else "ไม่สามารถเปิดโฟลเดอร์ได้"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
