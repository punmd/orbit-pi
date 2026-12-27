import ctypes
import os
import re
import shutil
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
from datetime import datetime
from app.config import DOWNLOADS_DIR, PLATFORM_DIRS

DIRECT_FILE_EXTENSIONS = (
    ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".txt", ".epub",
    ".apk", ".ipa", ".dmg", ".exe", ".msi", ".deb", ".rpm", ".iso", ".bin",
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v", ".ts",
    ".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac",
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg", ".bmp", ".heic", ".ico",
)


def is_direct_file_url(url: str) -> bool:
    """Return True when URL points directly to a downloadable binary/document/media file or cloud direct link."""
    if not url or not url.startswith(("http://", "https://")):
        return False
    low = url.lower()
    path_low = low.split("?", 1)[0].split("#", 1)[0]
    if path_low.endswith((".m3u8", ".mpd")):
        return False
    if any(path_low.endswith(ext) for ext in DIRECT_FILE_EXTENSIONS):
        return True
    try:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        if "drive.google.com" in host and ("/file/d/" in parsed.path or "export=download" in low):
            return True
        if "dropbox.com" in host and ("/s/" in parsed.path or "/scl/fi/" in parsed.path):
            return True
        if host == "raw.githubusercontent.com":
            return True
        if host == "github.com" and "/releases/download/" in parsed.path:
            return True
    except Exception:
        pass
    return False


def normalize_cloud_direct_url(url: str) -> str:
    """Convert common cloud share links (Google Drive, Dropbox, GitHub blob) into direct download URLs."""
    try:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        # Google Drive: https://drive.google.com/file/d/<FILE_ID>/view -> direct download
        if "drive.google.com" in host:
            m = re.search(r"/file/d/([A-Za-z0-9_-]+)", parsed.path)
            if m:
                return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
            qs = parse_qs(parsed.query)
            if "id" in qs and qs["id"]:
                return f"https://drive.google.com/uc?export=download&id={qs['id'][0]}"
        # Dropbox: force dl=1
        if "dropbox.com" in host and ("/s/" in parsed.path or "/scl/fi/" in parsed.path):
            qs = parse_qs(parsed.query, keep_blank_values=True)
            qs["dl"] = ["1"]
            return urlunparse(parsed._replace(query=urlencode(qs, doseq=True)))
        # GitHub blob -> raw
        if host == "github.com" and "/blob/" in parsed.path:
            raw_path = parsed.path.replace("/blob/", "/", 1)
            return f"https://raw.githubusercontent.com{raw_path}"
    except Exception:
        pass
    return url


def detect_platform(url: str) -> str:
    url_lower = url.lower()
    try:
        parsed = urlparse(url)
        netloc = parsed.netloc.lower()
    except Exception:
        netloc = url_lower

    if any(k in netloc for k in ["youtube.com", "youtu.be"]):
        return "youtube"
    elif any(k in netloc for k in ["tiktok.com", "tiktokcdn", "tiktokv.com", "tikwm.com"]):
        return "tiktok"
    elif any(k in netloc for k in ["instagram.com", "instagr.am", "cdninstagram.com"]) or "instagram." in netloc:
        return "instagram"
    elif any(k in netloc for k in ["facebook.com", "fb.watch", "fb.com"]):
        return "facebook"
    elif any(k in netloc for k in ["x.com", "twitter.com", "fxtwitter.com", "vxtwitter.com", "twimg.com"]):
        return "x"

    # Check url string if domain wasn't clean
    if any(k in url_lower for k in ("tiktok.com", "tiktokcdn", "tiktokv.com", "tikwm.com")):
        return "tiktok"
    if "instagram.com" in url_lower or "cdninstagram.com" in url_lower:
        return "instagram"
    if "facebook.com" in url_lower or "fb.watch" in url_lower:
        return "facebook"
    if "youtube.com" in url_lower or "youtu.be" in url_lower:
        return "youtube"
    if any(k in url_lower for k in ("x.com/", "twitter.com/")):
        return "x"

    if is_direct_file_url(url):
        return "files"

    return "other"


def get_disk_usage_info() -> dict:
    try:
        usage = shutil.disk_usage(DOWNLOADS_DIR)
        return {
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "free_formatted": format_bytes(usage.free),
            "total_formatted": format_bytes(usage.total),
        }
    except Exception:
        return {"total_bytes": 0, "used_bytes": 0, "free_bytes": 0, "free_formatted": "", "total_formatted": ""}

def open_folder_in_explorer(folder_path: Path | str | None = None) -> bool:
    try:
        target = Path(folder_path) if folder_path else DOWNLOADS_DIR
        target.mkdir(parents=True, exist_ok=True)
        # Normalize Windows backslashes
        resolved_path = os.path.normpath(str(target.resolve()))
        
        if sys.platform == "win32":
            try:
                os.startfile(resolved_path)
            except Exception:
                subprocess.Popen(["explorer.exe", resolved_path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", resolved_path])
        else:
            subprocess.Popen(["xdg-open", resolved_path])
        return True
    except Exception as e:
        print(f"Error opening folder: {e}")
        return False

def format_bytes(size: int | float | None) -> str:
    if size is None or size <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    unit_idx = 0
    s = float(size)
    while s >= 1024 and unit_idx < len(units) - 1:
        s /= 1024
        unit_idx += 1
    return f"{s:.2f} {units[unit_idx]}"

def get_file_type(extension: str) -> str:
    ext = extension.lower().lstrip(".")
    if ext in ["mp4", "mkv", "webm", "mov", "avi", "flv", "ts", "wmv", "m4v", "3gp", "mpeg", "mpg"]:
        return "video"
    if ext in ["mp3", "m4a", "wav", "aac", "flac", "ogg", "opus", "wma"]:
        return "audio"
    if ext in ["jpg", "jpeg", "png", "webp", "gif", "avif", "bmp", "tiff", "tif", "heic", "heif", "ico", "svg"]:
        return "image"
    return "file"

def list_downloaded_files():
    files_list = []
    if not DOWNLOADS_DIR.exists():
        return files_list

    # Search through platform directories
    for platform, folder in PLATFORM_DIRS.items():
        if not folder.exists():
            continue
        for p in folder.rglob("*"):
            if p.is_file():
                # Ignore partial / temp files
                if p.name.endswith((".part", ".ytdl", ".temp", ".tmp")):
                    continue
                stat = p.stat()
                rel = p.relative_to(DOWNLOADS_DIR)
                files_list.append({
                    "name": p.name,
                    "platform": platform,
                    "size_bytes": stat.st_size,
                    "size_formatted": format_bytes(stat.st_size),
                    "created_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "timestamp": stat.st_mtime,
                    "relative_path": str(rel).replace("\\", "/"),
                    "type": get_file_type(p.suffix),
                    "ext": p.suffix.lower().lstrip("."),
                })

    # Sort descending by timestamp
    files_list.sort(key=lambda x: x["timestamp"], reverse=True)
    return files_list


def get_platform_counts(files_list: list | None = None) -> dict:
    """Count downloaded files per platform."""
    if files_list is None:
        files_list = list_downloaded_files()
    counts = {p: 0 for p in PLATFORM_DIRS}
    for f in files_list:
        plat = f.get("platform", "other")
        counts[plat] = counts.get(plat, 0) + 1
    return counts


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _move_to_recycle_bin(path: Path) -> bool:
    """Move a file to Windows Recycle Bin safely, or unlink on failure/non-Windows."""
    if sys.platform == "win32":
        try:
            op = _SHFILEOPSTRUCTW()
            op.wFunc = 3  # FO_DELETE
            op.pFrom = str(path.resolve()) + "\0\0"
            op.fFlags = 0x0040 | 0x0010 | 0x0004  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
            res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            if res == 0 and not path.exists():
                return True
        except Exception as e:
            print(f"Recycle bin fallback to unlink due to: {e}")

    try:
        path.unlink(missing_ok=True)
        return not path.exists()
    except Exception as e:
        print(f"Error unlinking file: {e}")
        return False


def _cleanup_empty_subfolders(start_dir: Path):
    """Remove empty nested folders inside platform dirs without removing root platform dirs."""
    protected = {p.resolve() for p in PLATFORM_DIRS.values()} | {DOWNLOADS_DIR.resolve()}
    curr = start_dir.resolve()
    while curr not in protected and DOWNLOADS_DIR.resolve() in curr.parents:
        try:
            if curr.is_dir() and not any(curr.iterdir()):
                curr.rmdir()
                curr = curr.parent
            else:
                break
        except Exception:
            break


def delete_downloaded_file(relative_path: str) -> tuple[bool, str]:
    """Delete a single downloaded file inside DOWNLOADS_DIR safely."""
    try:
        downloads_root = DOWNLOADS_DIR.resolve()
        target = (DOWNLOADS_DIR / relative_path).resolve()

        # Security check: ensure target is strictly inside DOWNLOADS_DIR
        if downloads_root not in target.parents:
            return False, "ไม่อนุญาตให้ลบไฟล์นอกโฟลเดอร์ downloads"

        if not target.exists() or not target.is_file():
            return False, "ไม่พบไฟล์ที่ต้องการลบในโฟลเดอร์"

        parent_dir = target.parent
        ok = _move_to_recycle_bin(target)
        if ok:
            _cleanup_empty_subfolders(parent_dir)
            return True, f"ลบไฟล์ {target.name} เรียบร้อยแล้ว (ย้ายลง Recycle Bin)"
        return False, "ไม่สามารถลบไฟล์ได้ (ไฟล์อาจกำลังถูกใช้งานอยู่)"
    except Exception as e:
        return False, f"เกิดข้อผิดพลาดในการลบไฟล์: {e}"


def delete_all_downloaded_files(platform: str | None = None) -> int:
    """Delete all downloaded files for a specific platform or all platforms."""
    if platform and platform != "all" and platform in PLATFORM_DIRS:
        target_folders = [PLATFORM_DIRS[platform]]
    else:
        target_folders = list(PLATFORM_DIRS.values())

    deleted_count = 0
    for folder in target_folders:
        if not folder.exists():
            continue
        files_to_remove = [
            p for p in folder.rglob("*")
            if p.is_file() and not p.name.endswith((".part", ".ytdl", ".temp", ".tmp"))
        ]
        for p in files_to_remove:
            parent_dir = p.parent
            if _move_to_recycle_bin(p):
                deleted_count += 1
                _cleanup_empty_subfolders(parent_dir)
    return deleted_count
