import asyncio
import json
import re
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional

from PIL import Image, ImageChops, ImageOps
try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

from app.config import PLATFORM_DIRS, FFMPEG_EXE, FFPROBE_EXE, TEMP_UPLOAD_DIR
from app.converter import IMAGE_INPUT_EXTS, VIDEO_INPUT_EXTS, get_unique_output_path
from app.downloader import download_tasks
from app.utils import format_bytes


def cleanup_stale_temp_uploads(max_age_seconds: int = 7200):
    """Remove abandoned temporary upload files older than max_age_seconds."""
    if not TEMP_UPLOAD_DIR.exists():
        return
    now = datetime.now().timestamp()
    for p in TEMP_UPLOAD_DIR.iterdir():
        if p.is_file():
            try:
                if now - p.stat().st_mtime > max_age_seconds:
                    p.unlink(missing_ok=True)
            except Exception:
                pass


def get_video_info(input_path: Path) -> tuple[int, int, float]:
    """Return actual displayed (width, height, duration) for a video file."""
    duration = 0.0
    if FFPROBE_EXE:
        try:
            out = subprocess.check_output(
                [
                    FFPROBE_EXE,
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "json",
                    str(input_path),
                ],
                stderr=subprocess.DEVNULL,
                text=True,
            )
            info = json.loads(out)
            duration = float(info.get("format", {}).get("duration", 0) or 0)
        except Exception:
            duration = 0.0

    # Extract 1 frame using ffmpeg (which automatically applies rotation metadata)
    # so reported width/height always match browser <video> display dimensions.
    if FFMPEG_EXE:
        TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        probe_img = TEMP_UPLOAD_DIR / f"_probe_{uuid.uuid4().hex}.jpg"
        try:
            seek = min(1.0, duration * 0.1) if duration > 0 else 0.0
            subprocess.run(
                [
                    FFMPEG_EXE, "-y",
                    "-ss", f"{seek:.2f}",
                    "-i", str(input_path),
                    "-frames:v", "1",
                    "-q:v", "5",
                    str(probe_img),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            if probe_img.exists():
                with Image.open(probe_img) as im:
                    return im.width, im.height, duration
        except Exception:
            pass
        finally:
            probe_img.unlink(missing_ok=True)

    # Fallback to ffprobe stream dimensions
    if FFPROBE_EXE:
        try:
            out = subprocess.check_output(
                [
                    FFPROBE_EXE,
                    "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "stream=width,height",
                    "-of", "json",
                    str(input_path),
                ],
                stderr=subprocess.DEVNULL,
                text=True,
            )
            streams = json.loads(out).get("streams", [])
            if streams:
                return int(streams[0]["width"]), int(streams[0]["height"]), duration
        except Exception:
            pass

    raise RuntimeError("ไม่สามารถอ่านขนาดของไฟล์วิดีโอได้")


def detect_video_black_bars(input_path: Path) -> Dict[str, Any]:
    """Sample frames across a video and detect black borders using FFmpeg cropdetect."""
    if not FFMPEG_EXE:
        raise RuntimeError("ไม่พบ FFmpeg ในระบบ")

    width, height, duration = get_video_info(input_path)

    # Sample up to 4 timestamps across the video so dark intros don't over-crop bright scenes
    if duration > 4.0:
        sample_times = [duration * p for p in (0.15, 0.38, 0.62, 0.85)]
    elif duration > 0.5:
        sample_times = [duration * 0.25, duration * 0.65]
    else:
        sample_times = [0.0]

    detected_boxes = []
    crop_re = re.compile(r"crop=(\d+):(\d+):(\d+):(\d+)")

    for t in sample_times:
        try:
            proc = subprocess.run(
                [
                    FFMPEG_EXE,
                    "-ss", f"{t:.2f}",
                    "-i", str(input_path),
                    "-t", "0.6",
                    "-vf", "cropdetect=limit=24:round=2:reset=0",
                    "-f", "null",
                    "-",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            matches = crop_re.findall(proc.stderr or "")
            for m in matches:
                cw, ch, cx, cy = int(m[0]), int(m[1]), int(m[2]), int(m[3])
                if cw > 16 and ch > 16:
                    detected_boxes.append((cx, cy, cx + cw, cy + ch))
        except Exception:
            continue

    if not detected_boxes:
        return {
            "media_width": width,
            "media_height": height,
            "x": 0,
            "y": 0,
            "w": width,
            "h": height,
            "found_black_bars": False,
        }

    # Compute bounding union across samples to avoid cutting real content in darker frames
    min_x = max(0, min(b[0] for b in detected_boxes))
    min_y = max(0, min(b[1] for b in detected_boxes))
    max_x = min(width, max(b[2] for b in detected_boxes))
    max_y = min(height, max(b[3] for b in detected_boxes))

    # Align to even pixels for H.264 compatibility
    cw = max(16, (max_x - min_x) & ~1)
    ch = max(16, (max_y - min_y) & ~1)
    cx = min(min_x & ~1, max(0, width - cw))
    cy = min(min_y & ~1, max(0, height - ch))

    # Consider black bars significant only if at least ~2% or 8px was trimmed
    trimmed = (width - cw) >= 8 or (height - ch) >= 8
    if not trimmed:
        return {
            "media_width": width,
            "media_height": height,
            "x": 0,
            "y": 0,
            "w": width,
            "h": height,
            "found_black_bars": False,
        }

    return {
        "media_width": width,
        "media_height": height,
        "x": cx,
        "y": cy,
        "w": cw,
        "h": ch,
        "found_black_bars": True,
    }


def detect_image_black_bars(input_path: Path) -> Dict[str, Any]:
    """Detect solid black/near-black borders around an image."""
    with Image.open(input_path) as img:
        img = ImageOps.exif_transpose(img)
        w, h = img.size
        rgb = img.convert("RGB")
        # Threshold out near-black pixels (RGB <= 20)
        bg = Image.new("RGB", (w, h), (0, 0, 0))
        diff = ImageChops.difference(rgb, bg)
        # Convert to grayscale and zero out pixels <= 22
        gray = diff.convert("L").point(lambda p: 255 if p > 22 else 0)
        bbox = gray.getbbox()

        if not bbox:
            return {
                "media_width": w,
                "media_height": h,
                "x": 0,
                "y": 0,
                "w": w,
                "h": h,
                "found_black_bars": False,
            }

        x1, y1, x2, y2 = bbox
        cw, ch = x2 - x1, y2 - y1
        trimmed = (w - cw) >= 6 or (h - ch) >= 6
        if not trimmed or cw < 16 or ch < 16:
            return {
                "media_width": w,
                "media_height": h,
                "x": 0,
                "y": 0,
                "w": w,
                "h": h,
                "found_black_bars": False,
            }

        return {
            "media_width": w,
            "media_height": h,
            "x": x1,
            "y": y1,
            "w": cw,
            "h": ch,
            "found_black_bars": True,
        }


def inspect_media_black_bars(input_path: Path) -> Dict[str, Any]:
    """Inspect a video or image file and return dimensions + detected crop box."""
    ext = input_path.suffix.lower().lstrip(".")
    if ext in IMAGE_INPUT_EXTS:
        res = detect_image_black_bars(input_path)
        res["media_type"] = "image"
        return res
    if ext in VIDEO_INPUT_EXTS:
        res = detect_video_black_bars(input_path)
        res["media_type"] = "video"
        return res
    raise RuntimeError(f"ไม่รองรับการครอบไฟล์นามสกุล .{ext}")


class CropWorker:
    def __init__(
        self,
        task_id: str,
        source_path: Path,
        original_name: str,
        auto_crop: bool,
        crop_box: Optional[Dict[str, int]],
        cleanup_source: bool = False,
    ):
        self.task_id = task_id
        self.task = download_tasks[task_id]
        self.source_path = source_path
        self.original_name = original_name
        self.auto_crop = auto_crop
        self.crop_box = crop_box
        self.cleanup_source = cleanup_source

    def update_task(self, **kwargs):
        for k, v in kwargs.items():
            self.task[k] = v
        self.task["updated_at"] = datetime.now().strftime("%H:%M:%S")

    def run(self):
        out_dir = PLATFORM_DIRS["converted"]
        src_ext = self.source_path.suffix.lower().lstrip(".")
        is_image = src_ext in IMAGE_INPUT_EXTS and src_ext != "gif"
        target_ext = src_ext if is_image else "mp4"
        if target_ext in ("heic", "heif", "avif"):
            target_ext = "jpg"

        stem = f"{Path(self.original_name).stem}_cropped"
        output_path = get_unique_output_path(out_dir, stem, target_ext)

        try:
            if is_image:
                self._crop_image(output_path, target_ext)
            else:
                self._crop_video(output_path)

            if output_path.exists():
                self.update_task(
                    status="completed",
                    progress=100.0,
                    speed="",
                    eta="ครอบไฟล์สำเร็จ",
                    filename=output_path.name,
                    filesize_formatted=format_bytes(output_path.stat().st_size),
                    filepaths=[str(output_path.resolve())],
                    completed_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
            else:
                raise RuntimeError("ไม่พบไฟล์ผลลัพธ์หลังครอบเสร็จ")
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

    def _crop_image(self, output_path: Path, target_ext: str):
        self.update_task(status="processing", progress=25.0, eta="กำลังครอบรูปภาพ...")

        if self.auto_crop or not self.crop_box:
            detected = detect_image_black_bars(self.source_path)
            if self.auto_crop and not detected["found_black_bars"]:
                raise RuntimeError("ไม่พบขอบดำเกินในรูปภาพนี้")
            x, y, w, h = detected["x"], detected["y"], detected["w"], detected["h"]
        else:
            x = max(0, int(self.crop_box["x"]))
            y = max(0, int(self.crop_box["y"]))
            w = max(8, int(self.crop_box["w"]))
            h = max(8, int(self.crop_box["h"]))

        with Image.open(self.source_path) as img:
            img = ImageOps.exif_transpose(img)
            img_w, img_h = img.size
            x = min(x, max(0, img_w - 8))
            y = min(y, max(0, img_h - 8))
            x2 = min(img_w, x + w)
            y2 = min(img_h, y + h)
            cropped = img.crop((x, y, x2, y2))

            if target_ext in ("jpg", "jpeg", "bmp"):
                if cropped.mode in ("RGBA", "LA") or (cropped.mode == "P" and "transparency" in cropped.info):
                    rgba = cropped.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    cropped = bg
                elif cropped.mode != "RGB":
                    cropped = cropped.convert("RGB")

            if target_ext in ("jpg", "jpeg"):
                cropped.save(output_path, format="JPEG", quality=95, optimize=True)
            elif target_ext == "png":
                cropped.save(output_path, format="PNG", optimize=True)
            elif target_ext == "webp":
                cropped.save(output_path, format="WEBP", quality=95, method=4)
            else:
                cropped.save(output_path)

    def _crop_video(self, output_path: Path):
        if not FFMPEG_EXE:
            raise RuntimeError("ไม่พบ FFmpeg ในระบบ")

        self.update_task(status="processing", progress=5.0, eta="กำลังวิเคราะห์ขอบดำและขนาดวิดีโอ...")
        vid_w, vid_h, duration = get_video_info(self.source_path)

        if self.auto_crop or not self.crop_box:
            detected = detect_video_black_bars(self.source_path)
            if self.auto_crop and not detected["found_black_bars"]:
                raise RuntimeError("ไม่พบขอบดำเกินในคลิปนี้ (ภาพเต็มเฟรมอยู่แล้ว)")
            x, y, w, h = detected["x"], detected["y"], detected["w"], detected["h"]
        else:
            x = max(0, int(self.crop_box["x"]))
            y = max(0, int(self.crop_box["y"]))
            w = max(16, int(self.crop_box["w"]))
            h = max(16, int(self.crop_box["h"]))

            # Align to even dimensions for libx264 yuv420p
            w = w & ~1
            h = h & ~1
            x = min(x & ~1, max(0, vid_w - w))
            y = min(y & ~1, max(0, vid_h - h))
            w = min(w, (vid_w - x) & ~1)
            h = min(h, (vid_h - y) & ~1)
            if w < 16 or h < 16:
                raise RuntimeError("ขนาดพื้นที่ที่เลือกครอบเล็กเกินไป")

        self.update_task(
            status="processing",
            progress=10.0,
            eta=f"กำลังครอบวิดีโอเป็น {w}×{h} px...",
        )

        # Copy audio directly when source is already mp4/mov/m4v for speed and zero audio loss
        src_ext = self.source_path.suffix.lower().lstrip(".")
        audio_codec = ["-c:a", "copy"] if src_ext in ("mp4", "mov", "m4v") else ["-c:a", "aac", "-b:a", "192k"]

        cmd = [
            FFMPEG_EXE, "-y", "-nostdin",
            "-i", str(self.source_path),
            "-vf", f"crop={w}:{h}:{x}:{y}",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-preset", "medium",
            "-crf", "18",
            *audio_codec,
            "-movflags", "+faststart",
            "-progress", "pipe:1",
            "-nostats",
            str(output_path),
        ]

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
                        pct = round(min(99.0, max(10.0, (secs / duration) * 100.0)), 1)
                        self.update_task(
                            progress=pct,
                            eta=f"กำลังครอบวิดีโอ {w}×{h} ({pct:.0f}%)...",
                        )
                    except ValueError:
                        pass

            ret = process.wait()
            stderr_file.seek(0)
            stderr_out = stderr_file.read()

        if ret != 0:
            # Retry with AAC audio re-encode in case audio stream wasn't MP4 copy-compatible
            if audio_codec == ["-c:a", "copy"]:
                cmd_retry = [
                    FFMPEG_EXE, "-y", "-nostdin",
                    "-i", str(self.source_path),
                    "-vf", f"crop={w}:{h}:{x}:{y}",
                    "-c:v", "libx264",
                    "-pix_fmt", "yuv420p",
                    "-preset", "medium",
                    "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(output_path),
                ]
                retry_proc = subprocess.run(
                    cmd_retry,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if retry_proc.returncode == 0:
                    return
                stderr_out = retry_proc.stderr
            tail = "\n".join((stderr_out or "").strip().splitlines()[-4:])
            raise RuntimeError(tail or f"FFmpeg crop error code {ret}")


async def enqueue_crop(
    source_path: Path,
    original_name: str,
    auto_crop: bool = False,
    crop_box: Optional[Dict[str, int]] = None,
    cleanup_source: bool = False,
) -> str:
    task_id = uuid.uuid4().hex[:8]
    mode_label = "✂️ AUTO-CROP" if auto_crop else "✂️ CROP"

    task_record: Dict[str, Any] = {
        "id": task_id,
        "url": original_name,
        "platform": "converted",
        "mode": mode_label,
        "custom_name": None,
        "status": "queued",
        "progress": 0.0,
        "speed": "",
        "eta": "รอคิวครอบไฟล์...",
        "title": f"ครอบไฟล์: {original_name}",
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
    worker = CropWorker(
        task_id=task_id,
        source_path=source_path,
        original_name=original_name,
        auto_crop=auto_crop,
        crop_box=crop_box,
        cleanup_source=cleanup_source,
    )
    asyncio.create_task(asyncio.to_thread(worker.run))
    return task_id
