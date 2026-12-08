import asyncio
import re
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, Any

from PIL import Image, ImageOps
try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

from app.config import PLATFORM_DIRS, FFMPEG_EXE, FFPROBE_EXE
from app.downloader import download_tasks
from app.utils import format_bytes

VIDEO_INPUT_EXTS = {"mp4", "mkv", "mov", "webm", "avi", "flv", "ts", "wmv", "m4v", "3gp", "mpeg", "mpg"}
AUDIO_INPUT_EXTS = {"mp3", "wav", "m4a", "flac", "ogg", "aac", "wma", "opus"}
IMAGE_INPUT_EXTS = {"jpg", "jpeg", "png", "webp", "heic", "heif", "avif", "bmp", "tiff", "tif", "gif", "ico"}

VIDEO_TARGET_FMTS = {"mp4", "mkv", "mov", "webm", "gif"}
AUDIO_TARGET_FMTS = {"mp3", "wav", "m4a", "flac", "ogg"}
IMAGE_TARGET_FMTS = {"jpg", "png", "webp", "pdf", "ico", "bmp", "tiff"}

ALL_TARGET_FMTS = VIDEO_TARGET_FMTS | AUDIO_TARGET_FMTS | IMAGE_TARGET_FMTS


def get_unique_output_path(out_dir: Path, base_name: str, target_ext: str) -> Path:
    """Create a Windows-safe unique output path inside out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_base = re.sub(r'[\\/*?:"<>|\r\n\t]', " ", base_name).strip().rstrip(".")
    if not clean_base:
        clean_base = "converted_file"
    clean_base = clean_base[:150].strip()

    candidate = out_dir / f"{clean_base}.{target_ext}"
    counter = 1
    while candidate.exists():
        candidate = out_dir / f"{clean_base} ({counter}).{target_ext}"
        counter += 1
    return candidate


def get_media_duration(input_path: Path) -> float:
    """Retrieve media duration in seconds using ffprobe."""
    if not FFPROBE_EXE:
        return 0.0
    try:
        out = subprocess.check_output(
            [
                FFPROBE_EXE,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(input_path),
            ],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return max(0.0, float(out))
    except Exception:
        return 0.0


def validate_conversion(source_ext: str, target_fmt: str) -> tuple[bool, str]:
    """Validate whether source_ext can be converted to target_fmt."""
    src = source_ext.lower().lstrip(".")
    tgt = target_fmt.lower().lstrip(".")

    if tgt not in ALL_TARGET_FMTS:
        return False, f"ไม่รองรับไฟล์ปลายทางรูปแบบ .{tgt}"

    is_video = src in VIDEO_INPUT_EXTS
    is_audio = src in AUDIO_INPUT_EXTS
    is_image = src in IMAGE_INPUT_EXTS

    if not (is_video or is_audio or is_image):
        return False, f"ไม่รองรับไฟล์ต้นฉบับนามสกุล .{src}"

    # GIF can convert to both video formats (via FFmpeg) or image formats (via Pillow)
    if src == "gif":
        if tgt in VIDEO_TARGET_FMTS or tgt in IMAGE_TARGET_FMTS:
            return True, ""
        return False, f"ไม่สามารถแปลงไฟล์ .gif เป็น .{tgt} ได้"

    if is_image and tgt not in IMAGE_TARGET_FMTS:
        return False, f"ไฟล์รูปภาพ (.{src}) สามารถแปลงเป็น JPG, PNG, WEBP, PDF, ICO, BMP, TIFF เท่านั้น"

    if is_audio and tgt not in AUDIO_TARGET_FMTS:
        return False, f"ไฟล์เสียง (.{src}) สามารถแปลงเป็น MP3, M4A, WAV, FLAC, OGG เท่านั้น"

    if is_video and tgt not in (VIDEO_TARGET_FMTS | AUDIO_TARGET_FMTS):
        return False, f"ไฟล์วิดีโอ (.{src}) สามารถแปลงเป็นรูปแบบวิดีโอหรือสกัดเป็นไฟล์เสียงเท่านั้น"

    return True, ""


class ConversionWorker:
    def __init__(
        self,
        task_id: str,
        source_path: Path,
        original_name: str,
        target_fmt: str,
        quality_preset: str,
        cleanup_source: bool = True,
    ):
        self.task_id = task_id
        self.task = download_tasks[task_id]
        self.source_path = source_path
        self.original_name = original_name
        self.target_fmt = target_fmt.lower().lstrip(".")
        self.quality_preset = quality_preset
        self.cleanup_source = cleanup_source

    def update_task(self, **kwargs):
        for k, v in kwargs.items():
            self.task[k] = v
        self.task["updated_at"] = datetime.now().strftime("%H:%M:%S")

    def run(self):
        out_dir = PLATFORM_DIRS["converted"]
        stem = Path(self.original_name).stem
        output_path = get_unique_output_path(out_dir, stem, self.target_fmt)

        try:
            src_ext = self.source_path.suffix.lower().lstrip(".")
            is_image_job = (
                src_ext in IMAGE_INPUT_EXTS
                and self.target_fmt in IMAGE_TARGET_FMTS
            )

            if is_image_job:
                self._convert_image(output_path)
            else:
                self._convert_ffmpeg(output_path)

            if output_path.exists():
                self.update_task(
                    status="completed",
                    progress=100.0,
                    speed="",
                    eta="แปลงไฟล์สำเร็จ",
                    filename=output_path.name,
                    filesize_formatted=format_bytes(output_path.stat().st_size),
                    filepaths=[str(output_path.resolve())],
                    completed_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
            else:
                raise RuntimeError("ไม่พบไฟล์ผลลัพธ์หลังแปลงเสร็จ")

        except Exception as e:
            err_msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
            if output_path.exists():
                output_path.unlink(missing_ok=True)
            self.update_task(
                status="error",
                error_message=err_msg,
                progress=0.0,
                speed="",
                eta="เกิดข้อผิดพลาด",
            )
        finally:
            if self.cleanup_source and self.source_path.exists():
                try:
                    self.source_path.unlink(missing_ok=True)
                except Exception:
                    pass

    def _convert_image(self, output_path: Path):
        self.update_task(
            status="processing",
            progress=35.0,
            eta=f"กำลังแปลงรูปภาพเป็น .{self.target_fmt.upper()}...",
        )

        with Image.open(self.source_path) as img:
            # Respect mobile EXIF orientation
            img = ImageOps.exif_transpose(img)

            # Optional resize based on preset
            if self.quality_preset == "balanced":
                img.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
                jpeg_quality = 85
            elif self.quality_preset == "compact":
                img.thumbnail((1080, 1080), Image.Resampling.LANCZOS)
                jpeg_quality = 78
            else:
                jpeg_quality = 95

            fmt = self.target_fmt
            if fmt in ("jpg", "jpeg", "bmp", "pdf"):
                # Flatten alpha channel onto white background cleanly
                if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                    rgba = img.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    img = bg
                elif img.mode != "RGB":
                    img = img.convert("RGB")

            if fmt in ("jpg", "jpeg"):
                img.save(output_path, format="JPEG", quality=jpeg_quality, optimize=True)
            elif fmt == "png":
                img.save(output_path, format="PNG", optimize=True)
            elif fmt == "webp":
                img.save(output_path, format="WEBP", quality=jpeg_quality, method=4)
            elif fmt == "pdf":
                img.save(output_path, format="PDF", resolution=150.0)
            elif fmt == "ico":
                if img.mode != "RGBA":
                    img = img.convert("RGBA")
                img.save(
                    output_path,
                    format="ICO",
                    sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
                )
            elif fmt == "bmp":
                img.save(output_path, format="BMP")
            elif fmt == "tiff":
                img.save(output_path, format="TIFF")
            else:
                img.save(output_path)

    def _convert_ffmpeg(self, output_path: Path):
        if not FFMPEG_EXE:
            raise RuntimeError("ไม่พบ FFmpeg ในระบบ")

        duration = get_media_duration(self.source_path)
        self.update_task(
            status="processing",
            progress=5.0,
            eta=f"กำลังแปลงไฟล์เป็น .{self.target_fmt.upper()}...",
        )

        cmd = [FFMPEG_EXE, "-y", "-nostdin", "-i", str(self.source_path)]
        tgt = self.target_fmt

        # Quality parameters
        if self.quality_preset == "compact":
            crf = "28"
            audio_bitrate = "128k"
        elif self.quality_preset == "balanced":
            crf = "23"
            audio_bitrate = "192k"
        else:  # high
            crf = "18"
            audio_bitrate = "320k"

        if tgt in AUDIO_TARGET_FMTS:
            cmd.extend(["-vn"])
            if tgt == "mp3":
                cmd.extend(["-c:a", "libmp3lame", "-b:a", audio_bitrate])
            elif tgt == "wav":
                cmd.extend(["-c:a", "pcm_s16le"])
            elif tgt == "m4a":
                cmd.extend(["-c:a", "aac", "-b:a", "256k" if self.quality_preset == "high" else audio_bitrate])
            elif tgt == "flac":
                cmd.extend(["-c:a", "flac"])
            elif tgt == "ogg":
                cmd.extend(["-c:a", "libopus", "-b:a", "192k" if self.quality_preset == "high" else audio_bitrate])

        elif tgt == "gif":
            fps = "15" if self.quality_preset != "compact" else "10"
            width = "720" if self.quality_preset != "compact" else "480"
            cmd.extend([
                "-vf",
                f"fps={fps},scale='min(iw,{width})':-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse",
                "-loop", "0",
            ])

        elif tgt == "webm":
            vf = "scale=-2:'min(ih,720)',pad=ceil(iw/2)*2:ceil(ih/2)*2" if self.quality_preset == "compact" else "pad=ceil(iw/2)*2:ceil(ih/2)*2"
            cmd.extend([
                "-vf", vf,
                "-c:v", "libvpx-vp9",
                "-crf", "30" if self.quality_preset == "balanced" else ("35" if self.quality_preset == "compact" else "24"),
                "-b:v", "0",
                "-row-mt", "1",
                "-c:a", "libopus",
                "-b:a", "160k",
            ])

        else:
            # mp4, mkv, mov
            vf = "scale=-2:'min(ih,720)',pad=ceil(iw/2)*2:ceil(ih/2)*2" if self.quality_preset == "compact" else "pad=ceil(iw/2)*2:ceil(ih/2)*2"
            cmd.extend([
                "-vf", vf,
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-preset", "fast" if self.quality_preset == "compact" else "medium",
                "-crf", crf,
                "-c:a", "aac",
                "-b:a", "192k" if self.quality_preset == "high" else audio_bitrate,
            ])
            if tgt == "mp4":
                cmd.extend(["-movflags", "+faststart"])

        cmd.extend(["-progress", "pipe:1", "-nostats", str(output_path)])

        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stderr_file:
            process = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr_file,
                text=True,
                encoding="utf-8",
                errors="replace",
            )

            for line in process.stdout:
                line = line.strip()
                if line.startswith("out_time_us=") and duration > 0:
                    try:
                        us = int(line.split("=", 1)[1])
                        secs = us / 1_000_000.0
                        pct = round(min(99.0, max(5.0, (secs / duration) * 100.0)), 1)
                        self.update_task(
                            progress=pct,
                            eta=f"กำลังแปลงไฟล์ ({pct:.0f}%)...",
                        )
                    except ValueError:
                        pass

            ret = process.wait()
            stderr_file.seek(0)
            stderr_out = stderr_file.read()

        if ret != 0:
            # Grab last few useful error lines from ffmpeg stderr
            tail = "\n".join(stderr_out.strip().splitlines()[-4:])
            raise RuntimeError(tail or f"FFmpeg error code {ret}")


async def enqueue_conversion(
    source_path: Path,
    original_name: str,
    target_format: str,
    quality_preset: str = "high",
    cleanup_source: bool = True,
) -> str:
    task_id = uuid.uuid4().hex[:8]
    fmt = target_format.lower().lstrip(".")

    task_record: Dict[str, Any] = {
        "id": task_id,
        "url": original_name,
        "platform": "converted",
        "mode": f"→ {fmt.upper()}",
        "custom_name": None,
        "status": "queued",
        "progress": 0.0,
        "speed": "",
        "eta": "รอคิวแปลงไฟล์...",
        "title": f"แปลงไฟล์: {original_name}",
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
    worker = ConversionWorker(
        task_id=task_id,
        source_path=source_path,
        original_name=original_name,
        target_fmt=fmt,
        quality_preset=quality_preset,
        cleanup_source=cleanup_source,
    )
    asyncio.create_task(asyncio.to_thread(worker.run))
    return task_id
