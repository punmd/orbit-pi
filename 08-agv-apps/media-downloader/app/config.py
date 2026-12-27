import os
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = Path(os.getenv("DOWNLOADS_DIR", str(BASE_DIR / "downloads")))
TEMP_UPLOAD_DIR = Path(os.getenv("TEMP_UPLOAD_DIR", str(BASE_DIR / "temp_uploads")))
COOKIES_DIR = Path(os.getenv("COOKIES_DIR", str(BASE_DIR)))
TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
COOKIES_DIR.mkdir(parents=True, exist_ok=True)

# Ensure platform download folders exist
PLATFORM_DIRS = {
    "youtube": DOWNLOADS_DIR / "youtube",
    "tiktok": DOWNLOADS_DIR / "tiktok",
    "facebook": DOWNLOADS_DIR / "facebook",
    "instagram": DOWNLOADS_DIR / "instagram",
    "x": DOWNLOADS_DIR / "x",
    "files": DOWNLOADS_DIR / "files",
    "converted": DOWNLOADS_DIR / "converted",
    "other": DOWNLOADS_DIR / "other",
}

for folder in PLATFORM_DIRS.values():
    folder.mkdir(parents=True, exist_ok=True)

# Cookie files detection
COOKIES_FILE = COOKIES_DIR / "cookies.txt"
COOKIES_IG = COOKIES_DIR / "cookies-instagram.txt"
COOKIES_FB = COOKIES_DIR / "cookies-facebook.txt"
COOKIES_TT = COOKIES_DIR / "cookies-tiktok.txt"
COOKIES_X = COOKIES_DIR / "cookies-x.txt"

_PLATFORM_COOKIE_DOMAINS = {
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.com"),
    "tiktok": ("tiktok.com",),
    "youtube": ("youtube.com", "google.com"),
    "x": ("x.com", "twitter.com"),
}


def _cookie_file_has_domain(path: Path, domains: tuple[str, ...]) -> bool:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                host = s.split("\t", 1)[0].split()[0].lower()
                if any(d in host for d in domains):
                    return True
    except Exception:
        return True
    return False


def get_cookies_for_platform(platform: str) -> Path | None:
    if platform == "instagram" and COOKIES_IG.exists():
        return COOKIES_IG
    if platform == "facebook" and COOKIES_FB.exists():
        return COOKIES_FB
    if platform == "tiktok" and COOKIES_TT.exists():
        return COOKIES_TT
    if platform == "x" and COOKIES_X.exists():
        return COOKIES_X
    if COOKIES_FILE.exists():
        domains = _PLATFORM_COOKIE_DOMAINS.get(platform)
        if not domains or _cookie_file_has_domain(COOKIES_FILE, domains):
            return COOKIES_FILE
    return None

def find_ffmpeg_binary() -> str | None:
    # First check standard PATH
    path_ffmpeg = shutil.which("ffmpeg")
    if path_ffmpeg:
        return path_ffmpeg
    
    # Check winget / local AppData locations
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    user_profile = os.environ.get("USERPROFILE", "")
    candidates = [
        Path(local_app_data) / "Microsoft" / "WinGet" / "Packages",
        Path(user_profile) / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links",
    ]
    for candidate in candidates:
        if candidate.exists():
            for f in candidate.rglob("ffmpeg.exe"):
                return str(f)
    return None

# Add ffmpeg directory to PATH if discovered
FFMPEG_EXE = find_ffmpeg_binary()
FFPROBE_EXE = None
if FFMPEG_EXE:
    ffmpeg_dir = str(Path(FFMPEG_EXE).parent)
    if ffmpeg_dir not in os.environ.get("PATH", ""):
        os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")
    probe_candidate = Path(FFMPEG_EXE).parent / ("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
    if probe_candidate.exists():
        FFPROBE_EXE = str(probe_candidate)
if not FFPROBE_EXE:
    FFPROBE_EXE = shutil.which("ffprobe")

NODE_EXE = shutil.which("node") or shutil.which("nodejs") or shutil.which("deno")
IS_HEADLESS_SERVER = sys.platform != "win32" and not os.environ.get("DISPLAY")
