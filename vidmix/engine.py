"""Engine xuất video: Fast Mix, render GPU/CPU có cache chuẩn hóa, ghép với nhạc."""
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zlib
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import config, effects
from .ffmpeg_tools import (
    MediaInfo,
    ProbeError,
    ffmpeg_path,
    mp4_extradata_hash,
    probe_media,
    working_gpu_encoders,
)
from .planner import MixJob

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

ENCODER_LABELS = {
    "cpu": "CPU x264",
    "nvenc": "GPU NVIDIA NVENC",
    "amf": "GPU AMD AMF",
    "qsv": "GPU Intel QSV",
}
ENCODER_NAMES = {"cpu": "libx264", "nvenc": "h264_nvenc", "amf": "h264_amf", "qsv": "h264_qsv"}


# Ảnh hiện lâu hơn mức này được dựng thành một vòng khép kín rồi lặp lại: nhanh, cache nhỏ, chuyển động đều.
IMAGE_LOOP_SECONDS = 24


def _motion_frames(seconds: float, fps: float) -> int:
    return max(2, int(math.ceil(max(seconds, 0.05) * fps)) + 1)


def motion_exprs(kind: str, seconds: float, fps: float) -> tuple[str, str, str]:
    """(độ phóng, vị trí ngang 0..1, vị trí dọc 0..1) theo số thứ tự khung 'on'; bản xuất và ô xem thử dùng chung."""
    p = f"on/{_motion_frames(seconds, fps) - 1}"
    if seconds >= IMAGE_LOOP_SECONDS:
        # chuyển động đi rồi về êm (cosin), khung cuối nối liền khung đầu
        p = f"(1-cos(2*PI*on/{int(round(IMAGE_LOOP_SECONDS * fps))}))/2"
    amount = 0.14
    # góc quay theo thời gian; mọi chu kỳ đều khép kín sau IMAGE_LOOP_SECONDS nên lặp lại không bị giật
    a = f"(2*PI*on/{int(round(IMAGE_LOOP_SECONDS * fps))})"
    mid = "0.5"
    return {
        "zoom_in": (f"1+{amount}*{p}", mid, mid),
        "zoom_out": (f"{1 + amount}-{amount}*{p}", mid, mid),
        "pan_right": (f"{1 + amount}", p, mid),
        "pan_left": (f"{1 + amount}", f"(1-{p})", mid),
        "pan_up": (f"{1 + amount}", mid, f"(1-{p})"),
        "pan_down": (f"{1 + amount}", mid, p),
        "diagonal": (f"{1 + amount}", p, p),
        "zoom_pan": (f"1.02+0.16*{p}", f"(0.15+0.7*{p})", f"(0.65-0.3*{p})"),
        "drift": ("1.12", f"(0.5+0.45*sin({a}))", f"(0.5+0.4*sin(2*{a}))"),
        "breath": (f"1+0.03*(1-cos(3*{a}))", mid, mid),
        "shake": ("1.05", f"(0.5+0.17*sin(11*{a})+0.11*sin(19*{a}+1)+0.05*sin(31*{a}+2))",
                  f"(0.5+0.2*sin(13*{a}+0.5)+0.12*sin(17*{a}+2)+0.05*sin(29*{a}))"),
    }[kind]


class ExportError(Exception):
    pass


class ExportCancelled(Exception):
    pass


@dataclass
class ExportOptions:
    width: int
    height: int
    fps: float
    aspect: str = "letterbox"
    keep_original_audio: bool = False
    original_volume: float = 1.0   # 0..2 (100% = 1.0)
    music_volume: float = 1.0      # 0..2
    method: str = "auto"
    gpu_encoder: str = "auto"
    use_cache: bool = True
    image_motion: str = "none"      # chuyển động ảnh tĩnh (config.IMAGE_MOTIONS)
    image_motion_set: tuple = ()    # các kiểu được bốc khi image_motion = random_set


def _to_float(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _even(n: int) -> int:
    n = int(n)
    return n - (n % 2) if n > 1 else 2


def options_from_settings(settings: dict, first_clip: MediaInfo | None = None) -> ExportOptions:
    """Tính kích thước/FPS mục tiêu từ cài đặt (preset hoặc Original theo clip đầu)."""
    size = config.frame_size(settings)
    fps_opt = str(settings.get("fps", "30"))
    if size is None:
        w = first_clip.width if first_clip else 1920
        h = first_clip.height if first_clip else 1080
        if w <= 0 or h <= 0:
            w, h = 1920, 1080
        if first_clip and first_clip.is_image and max(w, h) > config.IMAGE_MAX_SIDE:
            r = config.IMAGE_MAX_SIDE / max(w, h)
            w, h = int(round(w * r)), int(round(h * r))
    else:
        w, h = size
    if fps_opt == "original":
        fps = first_clip.fps if first_clip and first_clip.fps > 0 else 30.0
    else:
        fps = _to_float(fps_opt, 30.0)
    fps = min(240.0, max(1.0, fps))
    return ExportOptions(
        width=_even(w), height=_even(h), fps=round(fps, 3),
        aspect=settings.get("aspect", "letterbox") if settings.get("aspect") in config.ASPECTS else "letterbox",
        keep_original_audio=bool(settings.get("keep_original_audio", False)),
        original_volume=min(2.0, max(0.0, _to_float(settings.get("original_volume", 100), 100) / 100.0)),
        music_volume=min(2.0, max(0.0, _to_float(settings.get("music_volume", 100), 100) / 100.0)),
        method=settings.get("method", "auto") if settings.get("method") in config.METHODS else "auto",
        gpu_encoder=settings.get("gpu_encoder", "auto") if settings.get("gpu_encoder") in config.GPU_ENCODERS else "auto",
        use_cache=bool(settings.get("use_cache", True)),
        image_motion=str(settings.get("image_motion", "none")),
        image_motion_set=tuple(settings.get("image_motion_set") or ()),
    )


def _sha1(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]


def _quote_concat(path: str) -> str:
    p = str(Path(path).resolve()).replace("\\", "/")
    return p.replace("'", "'\\''")


def _write_concat_list(path: str, files: list[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for p in files:
            f.write(f"file '{_quote_concat(p)}'\n")


def _filter_errors(lines: list[str]) -> str:
    important = [ln.strip() for ln in lines if ln.strip() and not ln.startswith("frame=")]
    return " | ".join(important[-4:])[:800] if important else "FFmpeg báo lỗi không rõ nguyên nhân."


def _parse_progress_time(key: str, val: str) -> float | None:
    if key not in ("out_time_us", "out_time_ms", "out_time"):
        return None
    val = val.strip()
    if not val or val == "N/A":
        return None
    try:
        if key == "out_time":
            h, m, s = val.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
        return float(val) / 1_000_000.0
    except Exception:
        return None


class ExportEngine:
    """Chạy xuất từng video. Một engine dùng tuần tự trong một luồng worker."""

    def __init__(self, cache_dir: Path | None = None, log_cb: Callable[[str], None] | None = None):
        self.cache_dir = Path(cache_dir or config.CACHE_DIR)
        self.log_cb = log_cb
        self.ffmpeg = ffmpeg_path()
        self._extradata_cache: dict[tuple[str, int, int], str | None] = {}

    # ------------------------------------------------------------------ log
    def log(self, msg: str) -> None:
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        if self.log_cb:
            try:
                self.log_cb(line)
            except Exception:
                pass
        try:
            config.LOG_DIR.mkdir(parents=True, exist_ok=True)
            with open(config.LOG_DIR / "vidmix.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
        except OSError:
            pass

    # ----------------------------------------------------------- run ffmpeg
    def _run_ffmpeg(self, args: list[str], duration: float, on_time: Callable[[float], None],
                    cancel: threading.Event) -> None:
        """Chạy FFmpeg, đọc tiến độ out_time, hỗ trợ hủy. Ném ExportCancelled / ExportError."""
        if not self.ffmpeg:
            raise ExportError("Chưa có FFmpeg. Hãy chạy Setup-FFmpeg.bat trước.")
        if cancel.is_set():
            raise ExportCancelled()
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats",
               "-progress", "pipe:1", "-y"] + args
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as e:
            raise ExportError(f"Không chạy được FFmpeg: {e}")
        q: "queue.Queue[tuple[str, str | None]]" = queue.Queue()
        err_lines: list[str] = []

        def pump(stream, tag: str) -> None:
            try:
                for line in iter(stream.readline, ""):
                    q.put((tag, line))
            except Exception:
                pass
            finally:
                try:
                    stream.close()
                except Exception:
                    pass
                q.put((tag, None))

        t_out = threading.Thread(target=pump, args=(proc.stdout, "out"), daemon=True)
        t_err = threading.Thread(target=pump, args=(proc.stderr, "err"), daemon=True)
        t_out.start()
        t_err.start()
        open_streams = 2
        last_report = 0.0
        cancelled = False
        try:
            while open_streams > 0:
                if cancel.is_set():
                    cancelled = True
                    break
                try:
                    tag, line = q.get(timeout=0.1)
                except queue.Empty:
                    if proc.poll() is not None and not (t_out.is_alive() or t_err.is_alive()):
                        break
                    continue
                if line is None:
                    open_streams -= 1
                    continue
                if tag == "err":
                    err_lines.append(line.rstrip())
                    if len(err_lines) > 200:
                        del err_lines[:100]
                else:
                    line = line.strip()
                    if "=" in line:
                        k, v = line.split("=", 1)
                        t = _parse_progress_time(k, v)
                        if t is not None and duration > 0:
                            now = time.monotonic()
                            if now - last_report >= 0.05 or t >= duration:
                                last_report = now
                                try:
                                    on_time(max(0.0, min(t, duration)))
                                except Exception:
                                    pass
            if cancelled or cancel.is_set():
                self._kill(proc)
                raise ExportCancelled()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._kill(proc)
                raise ExportError("FFmpeg không kết thúc sau khi hoàn tất.")
            # Đọc nốt stderr còn lại
            deadline = time.monotonic() + 0.5
            while time.monotonic() < deadline and (t_out.is_alive() or t_err.is_alive()):
                try:
                    tag, line = q.get(timeout=0.05)
                    if tag == "err" and line:
                        err_lines.append(line.rstrip())
                except queue.Empty:
                    break
            if proc.returncode != 0:
                raise ExportError(_filter_errors(err_lines))
        finally:
            if proc.poll() is None:
                self._kill(proc)
            else:
                # Đảm bảo giải phóng pipe
                for s in (proc.stdout, proc.stderr):
                    try:
                        if s:
                            s.close()
                    except Exception:
                        pass

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass

    # -------------------------------------------------------- Fast Mix check
    def _extradata(self, clip: MediaInfo) -> str | None:
        try:
            st = os.stat(clip.path)
        except OSError:
            return None
        key = (os.path.normcase(clip.path), int(st.st_size), int(st.st_mtime_ns))
        if key not in self._extradata_cache:
            self._extradata_cache[key] = mp4_extradata_hash(clip.path)
        return self._extradata_cache[key]

    def fast_check(self, job: MixJob, options: ExportOptions) -> tuple[bool, str]:
        """Kiểm tra video có đủ điều kiện Fast Mix (ghép không mã hóa lại) không."""
        if options.keep_original_audio:
            return False, "Fast Mix cần tắt 'Giữ âm gốc của video'"
        if effects.has_effects(getattr(job, "effects", None)):
            return False, "đang bật hiệu ứng video (cần mã hóa lại)"
        allowed_ext = {".mp4", ".mov", ".m4v"}
        first_hash: str | None = None
        for i, seg in enumerate(job.segments, start=1):
            c = seg.clip
            if c.is_image:
                return False, f"clip #{i} là ảnh tĩnh (cần mã hóa lại)"
            if c.codec != "h264":
                return False, f"clip #{i} không phải H.264 ({c.codec or 'không rõ'})"
            if Path(c.path).suffix.lower() not in allowed_ext:
                return False, f"clip #{i} không phải MP4/MOV/M4V"
            if c.rotation not in (0, 360):
                return False, f"clip #{i} có metadata xoay"
            if c.width != options.width or c.height != options.height:
                return False, f"clip #{i} kích thước {c.width}x{c.height} khác khung {options.width}x{options.height}"
            if abs(c.fps - options.fps) > 0.02:
                return False, f"clip #{i} FPS {c.fps:.3f} khác {options.fps:g}"
            if not (c.pix_fmt.startswith("yuv420p") or c.pix_fmt.startswith("yuvj420p")):
                return False, f"clip #{i} pixel format {c.pix_fmt or '?'} không tương thích"
            h = self._extradata(c)
            if not h:
                return False, f"clip #{i} không đọc được extradata H.264 (không phải MP4 chuẩn hoặc file lỗi)"
            if first_hash is None:
                first_hash = h
            elif h != first_hash:
                return False, f"clip #{i} có SPS/PPS (extradata) khác clip đầu"
        return True, ""

    # -------------------------------------------------------- target / cache
    @staticmethod
    def _encoder_args(key: str, fps: float) -> list[str]:
        gop = max(12, int(round(fps)))
        if key == "nvenc":
            return ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "-cq", "21", "-b:v", "0",
                    "-g", str(gop), "-pix_fmt", "yuv420p"]
        if key == "amf":
            return ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", "20",
                    "-qp_p", "22", "-qp_b", "22", "-g", str(gop), "-pix_fmt", "yuv420p"]
        if key == "qsv":
            return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "21", "-look_ahead", "0",
                    "-g", str(gop), "-pix_fmt", "nv12"]
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-g", str(gop), "-pix_fmt", "yuv420p"]

    @staticmethod
    def _fit_graph(options: ExportOptions, w: int, h: int, src: str) -> str:
        """Đưa hình vào khung w×h theo tùy chọn tỷ lệ; kết quả còn mở (chưa có nhãn ra)."""
        if options.aspect == "crop":
            return (f"{src}scale={w}:{h}:force_original_aspect_ratio=increase:flags=bicubic,"
                    f"crop={w}:{h},setsar=1")
        if options.aspect == "blur":
            r = max(2, min(20, min(w, h) // 16))
            return (
                f"{src}split=2[bgsrc][fgsrc];"
                f"[bgsrc]scale={w}:{h}:force_original_aspect_ratio=increase:flags=bilinear,crop={w}:{h},"
                f"boxblur={r}:2[bgb];"
                f"[fgsrc]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=bicubic[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2:format=auto,setsar=1"
            )
        return (f"{src}scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=bicubic,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1")

    def _clip_graph(self, clip: MediaInfo, options: ExportOptions, enc_need: float, motion: str,
                    trans: list[str]) -> str:
        """Đồ thị filter chuẩn hóa một clip hoặc ảnh, từ [0:v:0] tới [vout]."""
        w, h, fps = options.width, options.height, f"{options.fps:g}"
        tail = "".join("," + t for t in trans) + ",format=yuv420p[vout]"
        if not clip.is_image:
            return self._fit_graph(options, w, h, "[0:v:0]") + f",fps={fps}" + tail
        # Ảnh: xử lý RGB; vùng trong suốt thành nền đen thay vì lộ màu ẩn phía sau.
        src = "[0:v:0]"
        if any(t in clip.pix_fmt for t in ("rgba", "bgra", "argb", "abgr", "gbrap", "yuva", "ya8", "ya16", "pal8")):
            src += "format=gbrap,premultiply=inplace=1,"
        src += "format=gbrp,"
        # HD dùng ma trận màu BT.709 như trình phát mặc định, tránh ảnh bị ngả màu.
        matrix = "bt709" if h >= 720 else "bt601"
        tail = f",scale=out_color_matrix={matrix}:out_range=tv" + tail
        if motion == "none":
            # chỉ co giãn ảnh một lần rồi lặp lại khung đó
            return (self._fit_graph(options, w, h, src)
                    + f",loop=loop=-1:size=1:start=0,setpts=N/({fps}*TB),fps={fps}" + tail)
        # zoompan làm tròn vị trí theo điểm ảnh nguồn: dựng khung lớn hơn 2–3 lần để chuyển động không bị giật.
        k = 3 if w <= 2560 and h <= 2560 else 2
        frames = _motion_frames(enc_need, options.fps)
        z, px, py = motion_exprs(motion, enc_need, options.fps)
        return (self._fit_graph(options, w * k, h * k, src)
                + f",zoompan=z='{z}':x='(iw-iw/zoom)*{px}':y='(ih-ih/zoom)*{py}':d={frames}:s={w}x{h}:fps={fps}" + tail)

    @staticmethod
    def _image_motion(clip: MediaInfo, options: ExportOptions, index: int) -> str:
        """Kiểu chuyển động thực tế của ảnh; kiểu ngẫu nhiên chọn cố định theo ảnh + vị trí để cache dùng lại được."""
        if not clip.is_image or options.image_motion not in config.IMAGE_MOTIONS:
            return "none"
        if options.image_motion in ("none", *config.IMAGE_MOTION_KINDS):
            return options.image_motion
        kinds = config.IMAGE_MOTION_KINDS
        if options.image_motion == "random_set":
            kinds = tuple(k for k in kinds if k in options.image_motion_set)
            if not kinds:
                return "none"
        return kinds[(zlib.crc32(clip.path.encode("utf-8", "replace")) + index) % len(kinds)]

    # -------------------------------------------------------------- lớp phủ
    @staticmethod
    def _overlay_source(fx, portrait: bool = False) -> tuple[str, bool] | None:
        """(đường dẫn lớp phủ, có kênh trong suốt) hoặc None. Ném ExportError nếu file không dùng được."""
        f = effects.normalize_effects(fx)
        if f["overlay"] == "none":
            return None
        if f["overlay"] != "custom":
            name = f["overlay"] + ("_doc" if portrait else "")   # bản dọc riêng để hạt không bị phóng to, mờ
            path = config.RESOURCE_DIR / "assets" / "overlays" / f"{name}.mp4"
            if not path.is_file():
                raise ExportError(f"Thiếu file lớp phủ có sẵn: {path}. Hãy cài lại ứng dụng.")
            return str(path), False
        path = f["overlay_file"]
        if not os.path.isfile(path):
            raise ExportError(f"Không tìm thấy file lớp phủ: {path}")
        try:
            info = probe_media(path)
        except ProbeError as e:
            raise ExportError(f"Không đọc được file lớp phủ {os.path.basename(path)}: {e}")
        if not info.has_video:
            raise ExportError(f"File lớp phủ không có hình: {path}")
        return path, any(t in info.pix_fmt for t in ("rgba", "bgra", "argb", "abgr", "gbrap", "yuva", "ya8", "ya16", "pal8"))

    @staticmethod
    def _overlay_args(path: str, start: float = 0.0) -> list[str]:
        if Path(path).suffix.lower() in config.IMAGE_EXTS:
            return ["-loop", "1", "-i", path]
        return ["-stream_loop", "-1"] + (["-ss", f"{start:g}"] if start else []) + ["-i", path]

    def render_preview(self, clip: MediaInfo, settings: dict, fx, width: int = 640) -> bytes:
        """Một khung hình PNG đã áp dụng hiệu ứng (bỏ fade và chuyển cảnh vì chỉ thấy khi chạy)."""
        self.ffmpeg = ffmpeg_path()
        if not self.ffmpeg:
            raise ExportError("Chưa có FFmpeg. Hãy chạy Setup-FFmpeg.bat trước.")
        options = options_from_settings(settings, clip)
        f = effects.normalize_effects(fx)
        f["fade_in"] = f["fade_out"] = 0.0
        ov = self._overlay_source(f, options.height > options.width)
        args = [] if clip.is_image else ["-ss", f"{min(clip.duration / 2, 10.0):.2f}"]
        args += ["-i", clip.path]
        if ov:
            args += self._overlay_args(ov[0], 0.0 if f["overlay"] == "custom" else 2.0)
        graph = self._clip_graph(clip, options, 1.0, "none", []) + ";" + effects.video_graph(
            f, options.width, options.height, 0.0, "[vout]", "[vfx]", 1 if ov else None, bool(ov and ov[1]), options.fps)
        graph += f";[vfx]scale={width}:-2:flags=bicubic[pv]"
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"] + args + [
            "-filter_complex", graph, "-map", "[pv]", "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "-"]
        try:
            p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                               timeout=60, creationflags=CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ExportError(f"Không tạo được ảnh xem thử: {e}")
        if p.returncode != 0 or not p.stdout:
            raise ExportError(_filter_errors(p.stderr.decode("utf-8", "replace").splitlines()))
        return p.stdout

    def _cache_key(self, clip: MediaInfo, enc_need: float, options: ExportOptions, enc_key: str,
                   motion: str = "none", trans: list[str] | None = None) -> str:
        try:
            st = os.stat(clip.path)
            size, mtime = int(st.st_size), int(st.st_mtime_ns)
        except OSError:
            size, mtime = 0, 0
        return _sha1({
            "v": 6, "path": os.path.normcase(os.path.abspath(clip.path)), "size": size, "mtime": mtime,
            "w": options.width, "h": options.height, "fps": options.fps, "aspect": options.aspect,
            "enc": enc_key, "keep_audio": bool(options.keep_original_audio), "dur": round(enc_need, 3),
            "img": bool(clip.is_image), "motion": motion, "trans": trans or [],
        })

    def _normalize_clip(self, clip: MediaInfo, enc_need: float, options: ExportOptions, enc_key: str,
                        tmp_dir: str, work_dir: str | None, on_time: Callable[[float], None],
                        cancel: threading.Event, index: int, trans: list[str] | None = None) -> str:
        """Chuẩn hóa 1 clip về khung/FPS/âm thanh thống nhất; trả về đường dẫn file trung gian."""
        trans = trans or []
        motion = self._image_motion(clip, options, index)
        key = self._cache_key(clip, enc_need, options, enc_key, motion, trans)
        if options.use_cache:
            cache_file = self.cache_dir / f"{key}.mp4"
            if cache_file.is_file() and cache_file.stat().st_size > 1024:
                return str(cache_file)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            final = cache_file
            out = self.cache_dir / f"{key}.{uuid.uuid4().hex[:8]}.tmp.mp4"
        else:
            work_dir = work_dir or tmp_dir
            final = Path(work_dir) / f"clip_{index}_{key}.mp4"
            out = final

        args: list[str] = ["-i", clip.path]
        silent_input = False
        if options.keep_original_audio and not clip.has_audio:
            args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            silent_input = True
        args += ["-filter_complex", self._clip_graph(clip, options, enc_need, motion, trans), "-map", "[vout]"]
        if options.keep_original_audio:
            args += ["-map", "1:a:0" if silent_input else "0:a:0", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
        else:
            args += ["-an"]
        args += ["-sn", "-dn", "-map_metadata", "-1"]
        args += self._encoder_args(enc_key, options.fps)
        # -t: giới hạn phần cần mã hóa (làm tròn lên giây để cache ổn định)
        args += ["-t", f"{enc_need:.3f}", "-f", "mp4", str(out)]
        try:
            self._run_ffmpeg(args, enc_need, on_time, cancel)
            if not out.is_file() or out.stat().st_size < 1024:
                raise ExportError("FFmpeg không tạo được file chuẩn hóa.")
            os.replace(out, final)
        except Exception:
            try:
                if out.exists() and out != final:
                    out.unlink()
            except OSError:
                pass
            raise
        return str(final)

    # ------------------------------------------------------------- assembly
    def _assemble(self, job: MixJob, options: ExportOptions, video_input: str, video_is_list: bool,
                  out_tmp: str, on_time: Callable[[float], None], cancel: threading.Event,
                  enc_key: str = "cpu") -> None:
        spec = job.spec
        dur = spec.duration
        music_on = bool(spec.music_path)
        keep_orig = options.keep_original_audio
        fx = effects.normalize_effects(getattr(job, "effects", None))
        fx_on = effects.needs_final_render(fx)
        overlay = self._overlay_source(fx, options.height > options.width) if fx_on else None

        args: list[str] = []
        if video_is_list:
            args += ["-f", "concat", "-safe", "0", "-i", video_input]
        else:
            args += ["-i", video_input]
        if music_on:
            if spec.loop_music:
                args += ["-stream_loop", "-1"]
            args += ["-i", spec.music_path]
        if overlay:
            args += self._overlay_args(overlay[0])

        vo = f"{options.original_volume:.4f}"
        vm = f"{options.music_volume:.4f}"
        if fx_on:
            # Có hiệu ứng: lọc hình ảnh (và âm thanh nếu cần) rồi mã hóa lại video ở bước ghép cuối.
            parts = [effects.video_graph(fx, options.width, options.height, dur, "[0:v:0]", "[vfx]",
                                         (2 if music_on else 1) if overlay else None,
                                         bool(overlay and overlay[1]), options.fps)]
            maps = ["-map", "[vfx]"]
            if keep_orig and music_on:
                parts.append(f"[0:a:0]volume={vo}[ao];[1:a:0]volume={vm}[am];"
                             f"[ao][am]amix=inputs=2:duration=first:normalize=0[aout]")
                maps += ["-map", "[aout]"]
            elif keep_orig:
                parts.append(f"[0:a:0]volume={vo}[aout]")
                maps += ["-map", "[aout]"]
            elif music_on:
                parts.append(f"[1:a:0]volume={vm}[aout]")
                maps += ["-map", "[aout]"]
            args += ["-filter_complex", ";".join(parts)] + maps
            if keep_orig or music_on:
                args += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
            else:
                args += ["-an"]
            args += self._encoder_args(enc_key, options.fps)
        elif keep_orig and music_on:
            fc = (f"[0:a:0]volume={vo}[ao];[1:a:0]volume={vm}[am];"
                  f"[ao][am]amix=inputs=2:duration=first:normalize=0[aout]")
            args += ["-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]"]
            args += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        elif keep_orig:
            args += ["-filter_complex", f"[0:a:0]volume={vo}[aout]", "-map", "0:v:0", "-map", "[aout]"]
            args += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        elif music_on:
            args += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy"]
            args += ["-af", f"volume={vm}", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        else:
            args += ["-map", "0:v:0", "-c:v", "copy", "-an"]
        args += ["-sn", "-dn", "-map_metadata", "-1", "-t", f"{dur:.3f}", "-movflags", "+faststart",
                 "-f", "mp4", out_tmp]
        self._run_ffmpeg(args, dur, on_time, cancel)
        if not os.path.isfile(out_tmp) or os.path.getsize(out_tmp) < 1024:
            raise ExportError("FFmpeg không tạo được file đầu ra.")
        os.replace(out_tmp, spec.out_path)

    def _out_tmp(self, job: MixJob) -> str:
        outdir = os.path.dirname(job.out_path)
        os.makedirs(outdir, exist_ok=True)
        return os.path.join(outdir, f".{job.name}.{uuid.uuid4().hex[:8]}.part")

    # ------------------------------------------------------------------ API
    def export_job(self, job: MixJob, options: ExportOptions,
                   on_progress: Callable[[float, str], None] | None = None,
                   on_method: Callable[[str], None] | None = None,
                   cancel: threading.Event | None = None) -> str:
        """Xuất 1 job; trả về nhãn phương thức thực tế. Ném ExportError / ExportCancelled."""
        if getattr(job, "motion", "") in config.IMAGE_MOTIONS:
            options = replace(options, image_motion=job.motion)   # video này chọn kiểu riêng
        cancel = cancel or threading.Event()
        self.ffmpeg = ffmpeg_path()

        def progress(frac: float, text: str) -> None:
            frac = max(0.0, min(0.999, frac))
            job.work_done = frac * job.work_total
            if on_progress:
                try:
                    on_progress(frac, text)
                except Exception:
                    pass

        def method(label: str) -> None:
            job.method_used = label
            if on_method:
                try:
                    on_method(label)
                except Exception:
                    pass

        method_label = options.method
        if method_label == "auto":
            # 1) Fast Mix?
            ok, reason = self.fast_check(job, options)
            if ok:
                try:
                    return self._try_fast(job, options, progress, method, cancel)
                except ExportCancelled:
                    raise
                except ExportError as e:
                    self.log(f"Fast Mix lỗi ({job.name}): {e}. Thử GPU/CPU.")
            else:
                self.log(f"Fast Mix không phù hợp ({job.name}): {reason}")
            # 2) GPU?
            gpu_key, gpu_err = self._pick_gpu(options.gpu_encoder)
            if gpu_key:
                try:
                    return self._try_render(job, options, gpu_key, progress, method, cancel)
                except ExportCancelled:
                    raise
                except ExportError as e:
                    self.log(f"{ENCODER_LABELS[gpu_key]} lỗi ({job.name}): {e}. Thử CPU.")
            elif gpu_err:
                self.log(f"GPU không dùng được ({job.name}): {gpu_err}")
            # 3) CPU
            return self._try_render(job, options, "cpu", progress, method, cancel)

        if method_label == "fast":
            ok, reason = self.fast_check(job, options)
            if not ok:
                raise ExportError(f"Fast Mix không phù hợp: {reason}.")
            try:
                return self._try_fast(job, options, progress, method, cancel)
            except ExportCancelled:
                raise
            except ExportError as e:
                self.log(f"Fast Mix lỗi ({job.name}): {e}. Thử CPU.")
                return self._try_render(job, options, "cpu", progress, method, cancel,
                                        method_suffix="CPU (Fast Mix lỗi)")

        if method_label == "gpu":
            gpu_key, gpu_err = self._pick_gpu(options.gpu_encoder)
            if not gpu_key:
                raise ExportError(gpu_err or "Không có bộ mã hóa GPU khả dụng. Hãy chọn Auto hoặc CPU Render.")
            return self._try_render(job, options, gpu_key, progress, method, cancel)

        return self._try_render(job, options, "cpu", progress, method, cancel)

    def _pick_gpu(self, requested: str) -> tuple[str | None, str | None]:
        working = working_gpu_encoders()
        if requested in ("nvenc", "amf", "qsv"):
            if requested in working:
                return requested, None
            return None, (f"{config.GPU_ENCODERS[requested]} không hoạt động trên máy này "
                          f"(hoặc FFmpeg không hỗ trợ). Hãy cập nhật driver hoặc chọn Auto / CPU Render.")
        if working:
            return working[0], None
        return None, "Không tìm thấy GPU encoder hoạt động (NVENC/AMF/QSV)."

    def _try_fast(self, job: MixJob, options: ExportOptions, progress, method, cancel) -> str:
        if cancel.is_set():
            raise ExportCancelled()
        method("Fast Mix")
        dur = job.spec.duration
        job.work_total = max(dur, 0.001)
        tmp_dir = tempfile.mkdtemp(prefix="vidmix_fast_", dir=str(config.DATA_DIR))
        out_tmp = self._out_tmp(job)
        try:
            list_file = os.path.join(tmp_dir, "concat.txt")
            _write_concat_list(list_file, [seg.clip.path for seg in job.segments])
            self._assemble(job, options, list_file, True, out_tmp,
                           lambda t: progress(t / dur if dur > 0 else 1.0, "Đang ghép (Fast Mix)…"), cancel)
            progress(0.999, "Hoàn tất")
            self.log(f"Fast Mix xong: {job.name} → {job.out_path}")
            return "Fast Mix"
        except Exception:
            self._remove_quiet(out_tmp)
            raise
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _try_render(self, job: MixJob, options: ExportOptions, enc_key: str, progress, method, cancel,
                    method_suffix: str | None = None) -> str:
        if cancel.is_set():
            raise ExportCancelled()
        label = method_suffix or ENCODER_LABELS[enc_key]
        method(label)
        fx = effects.normalize_effects(getattr(job, "effects", None))
        self._overlay_source(fx, options.height > options.width)   # báo lỗi sớm nếu thiếu file lớp phủ, trước khi tốn công chuẩn hóa clip
        fx_desc = effects.describe_effects(getattr(job, "effects", None))
        self.log(f"Render {job.name} bằng {label}: {options.width}x{options.height}@{options.fps:g}, "
                 f"{len(job.segments)} đoạn, {job.duration:.1f}s, aspect={options.aspect}, "
                 f"âm gốc={'có' if options.keep_original_audio else 'không'}"
                 + (f", hiệu ứng: {fx_desc}" if fx_desc else ""))
        # work = tổng thời lượng đoạn (chuẩn hóa) + 1 đơn vị cho bước ghép
        total_work = 0.0
        seg_weights: list[float] = []
        seg_keys: list[int] = []
        # enc_need làm tròn lên giây; các đoạn cùng clip dùng chung nếu còn đủ dài
        clip_need: dict[int, float] = {}
        for i, seg in enumerate(job.segments):
            need = max(seg.duration, 0.05)
            prev = clip_need.get(i)
            clip_need[i] = need
            seg_weights.append(seg.duration)
            total_work += seg.duration
        total_work += 1.0
        job.work_total = total_work

        tmp_dir = tempfile.mkdtemp(prefix="vidmix_render_", dir=str(config.DATA_DIR))
        work_dir = None if options.use_cache else tempfile.mkdtemp(prefix="vidmix_clips_", dir=tmp_dir)
        out_tmp = self._out_tmp(job)
        try:
            normalized: list[str] = []
            done_work = 0.0
            for i, seg in enumerate(job.segments):
                if cancel.is_set():
                    raise ExportCancelled()
                c = seg.clip
                need = max(seg.duration, 0.05)
                if c.is_image:
                    # ảnh tĩnh: thời lượng chuẩn hóa đúng bằng thời lượng đoạn cần dùng
                    enc_need = need
                elif need >= c.duration - 0.05:
                    enc_need = float(c.duration)
                else:
                    enc_need = min(float(c.duration), float(math.ceil(need + 0.05)))
                    enc_need = max(enc_need, need)
                trans = effects.transition_filters(fx["transition"], enc_need, i == 0, i == len(job.segments) - 1)
                repeat = 1
                if c.is_image and need > IMAGE_LOOP_SECONDS and not trans:
                    enc_need = float(IMAGE_LOOP_SECONDS)
                    repeat = int(math.ceil(need / IMAGE_LOOP_SECONDS))
                before = done_work
                weight = seg_weights[i]

                def on_time(t: float, _before=before, _weight=weight, _enc=enc_need) -> None:
                    frac = min(1.0, max(0.0, t / _enc)) if _enc > 0 else 1.0
                    progress((_before + _weight * frac) / total_work, "Đang chuẩn hóa clip…")

                path = self._normalize_clip(c, enc_need, options, enc_key, tmp_dir, work_dir,
                                            on_time, cancel, i, trans)
                normalized += [path] * repeat
                done_work += weight
                progress(done_work / total_work, "Đang chuẩn hóa clip…")

            if cancel.is_set():
                raise ExportCancelled()
            list_file = os.path.join(tmp_dir, "concat.txt")
            _write_concat_list(list_file, normalized)
            dur = job.spec.duration

            def on_asm(t: float) -> None:
                frac = min(1.0, max(0.0, t / dur)) if dur > 0 else 1.0
                progress((done_work + frac) / total_work,
                         "Đang ghép, hiệu ứng & trộn âm thanh…" if fx_desc else "Đang ghép & trộn âm thanh…")

            self._assemble(job, options, list_file, True, out_tmp, on_asm, cancel, enc_key=enc_key)
            progress(0.999, "Hoàn tất")
            self.log(f"Hoàn tất {job.name} bằng {label} → {job.out_path}")
            return label
        except Exception:
            self._remove_quiet(out_tmp)
            raise
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @staticmethod
    def _remove_quiet(path: str) -> None:
        try:
            if path and os.path.exists(path):
                os.remove(path)
        except OSError:
            pass


def clear_cache(cache_dir: Path | None = None) -> int:
    """Xóa toàn bộ cache chuẩn hóa; trả về số byte đã giải phóng."""
    d = Path(cache_dir or config.CACHE_DIR)
    freed = 0
    if not d.is_dir():
        return 0
    for entry in d.iterdir():
        try:
            if entry.is_file():
                freed += entry.stat().st_size
                entry.unlink()
            elif entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass
    return freed


def cache_size(cache_dir: Path | None = None) -> tuple[int, int]:
    """Trả về (số file, tổng byte) trong cache."""
    d = Path(cache_dir or config.CACHE_DIR)
    count = 0
    total = 0
    if not d.is_dir():
        return 0, 0
    for entry in d.iterdir():
        try:
            if entry.is_file():
                count += 1
                total += entry.stat().st_size
        except OSError:
            pass
    return count, total
