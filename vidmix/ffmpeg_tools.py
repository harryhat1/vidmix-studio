"""Làm việc với FFmpeg/FFprobe: dò file, đọc thông tin media, kiểm tra bộ mã hóa."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Callable, Iterable

from . import config
from .util import read_json, write_json

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def find_tool(name: str) -> str | None:
    exe = name + (".exe" if os.name == "nt" else "")
    local = config.BIN_DIR / exe
    if local.is_file():
        return str(local)
    return shutil.which(name)


def ffmpeg_path() -> str | None:
    return find_tool("ffmpeg")


def ffprobe_path() -> str | None:
    return find_tool("ffprobe")


def tools_available() -> bool:
    return bool(ffmpeg_path() and ffprobe_path())


def run_capture(cmd: list[str], timeout: float = 30) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return -1, "", "Hết thời gian chờ"
    except FileNotFoundError as e:
        return -1, "", f"Không tìm thấy file thực thi: {e}"
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    return p.returncode, out, err


def _parse_rate(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        if "/" in value:
            a, b = value.split("/", 1)
            b = float(b)
            return float(a) / b if b else 0.0
        return float(value)
    except Exception:
        return 0.0


@dataclass
class MediaInfo:
    path: str
    duration: float = 0.0
    has_video: bool = False
    has_audio: bool = False
    width: int = 0
    height: int = 0
    fps: float = 0.0
    codec: str = ""
    profile: str = ""
    level: int = 0
    pix_fmt: str = ""
    audio_codec: str = ""
    rotation: int = 0
    container: str = ""
    bit_rate: int = 0
    is_image: bool = False       # ảnh tĩnh (JPG/PNG/WEBP…): duration = 0, planner tự gán thời lượng hiển thị

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MediaInfo":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})


class ProbeError(Exception):
    pass


def _image_is_sideways(ffprobe: str, path: str) -> bool:
    """Ảnh điện thoại chụp dọc: điểm ảnh lưu ngang, hướng thật nằm trong EXIF của khung hình."""
    if Path(path).suffix.lower() not in (".jpg", ".jpeg", ".jfif", ".webp", ".tif", ".tiff", ".png"):
        return False
    code, out, _err = run_capture([ffprobe, "-v", "error", "-print_format", "json", "-show_frames",
                                   "-read_intervals", "%+#1", path], timeout=45)
    try:
        frame = (json.loads(out or "{}").get("frames") or [{}])[0]
        for sd in frame.get("side_data_list") or []:
            if "rotation" in sd:
                return abs(int(round(float(sd["rotation"])))) % 180 == 90
        return str((frame.get("tags") or {}).get("Orientation", "")).strip() in ("5", "6", "7", "8")
    except (ValueError, TypeError, json.JSONDecodeError):
        return False


def probe_media(path: str, ffprobe: str | None = None) -> MediaInfo:
    """Đọc thông tin media bằng ffprobe. Ném ProbeError nếu không đọc được."""
    ffprobe = ffprobe or ffprobe_path()
    if not ffprobe:
        raise ProbeError("Chưa có ffprobe (chạy Setup-FFmpeg).")
    cmd = [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    code, out, err = run_capture(cmd, timeout=45)
    if code != 0 and not out.strip():
        raise ProbeError((err.strip().splitlines() or ["ffprobe lỗi"])[-1][:300])
    try:
        data = json.loads(out or "{}")
    except json.JSONDecodeError as e:
        raise ProbeError(f"ffprobe trả về dữ liệu không hợp lệ: {e}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v = next((s for s in streams if s.get("codec_type") == "video"
              and s.get("disposition", {}).get("attached_pic", 0) != 1), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    is_image = Path(path).suffix.lower() in config.IMAGE_EXTS
    info = MediaInfo(path=str(path))
    info.has_video = v is not None
    info.has_audio = a is not None
    if v:
        info.width = int(v.get("width") or 0)
        info.height = int(v.get("height") or 0)
        info.fps = _parse_rate(v.get("avg_frame_rate")) or _parse_rate(v.get("r_frame_rate"))
        info.codec = str(v.get("codec_name") or "")
        info.profile = str(v.get("profile") or "")
        try:
            info.level = int(v.get("level") or 0)
        except (TypeError, ValueError):
            info.level = 0
        info.pix_fmt = str(v.get("pix_fmt") or "")
        # rotation
        rot = 0
        for sd in v.get("side_data_list") or []:
            if "rotation" in sd:
                try:
                    rot = int(round(float(sd["rotation"])))
                    break
                except (TypeError, ValueError):
                    pass
        if not rot:
            try:
                rot = int(round(float((v.get("tags") or {}).get("rotate", 0))))
            except (TypeError, ValueError):
                rot = 0
        rot = ((rot % 360) + 360) % 360
        if rot in (90, 270):
            info.width, info.height = info.height, info.width
        info.rotation = rot if rot != 360 else 0
    if a:
        info.audio_codec = str(a.get("codec_name") or "")
    if is_image:
        if v is not None and _image_is_sideways(ffprobe, str(path)):
            info.width, info.height = info.height, info.width
        # Ảnh tĩnh: ffprobe không có thời lượng; chỉ cần kích thước hợp lệ.
        if v is None or info.width <= 0 or info.height <= 0:
            raise ProbeError("Không đọc được kích thước ảnh.")
        info.is_image = True
        info.has_audio = False
        info.audio_codec = ""
        info.duration = 0.0
        info.fps = 0.0
        info.container = Path(path).suffix.lower()
        return info
    # duration
    dur = 0.0
    for cand in (fmt.get("duration"), v.get("duration") if v else None, a.get("duration") if a else None):
        try:
            val = float(cand)
            if val > dur:
                dur = val
        except (TypeError, ValueError):
            pass
    if dur <= 0:
        raise ProbeError("Không đọc được thời lượng (file hỏng hoặc không phải media).")
    info.duration = dur
    try:
        info.bit_rate = int(fmt.get("bit_rate") or 0)
    except (TypeError, ValueError):
        info.bit_rate = 0
    info.container = Path(path).suffix.lower()
    return info


# ----------------------------------------------------------------------------
# Quét nguồn video / nhạc, có cache theo kích thước + thời gian sửa file
# ----------------------------------------------------------------------------
class ProbeCache:
    """Nhớ kết quả probe theo đường dẫn + size + mtime để lần quét sau nhanh hơn."""

    def __init__(self, file: Path | None = None):
        self.file = file or config.PROBE_CACHE_FILE
        self.entries: dict[str, dict] = {}
        self.dirty = False
        self._lock = threading.RLock()   # luồng đọc ảnh và luồng đọc nhạc dùng chung bộ nhớ này
        raw = read_json(self.file, {})
        if isinstance(raw, dict) and isinstance(raw.get("entries"), dict):
            self.entries = raw["entries"]

    @staticmethod
    def _stat(path: str) -> tuple[int, int] | None:
        try:
            st = os.stat(path)
            return int(st.st_size), int(st.st_mtime_ns)
        except OSError:
            return None

    def get(self, path: str) -> MediaInfo | None:
        st = self._stat(path)
        if not st:
            return None
        ent = self.entries.get(os.path.normcase(os.path.abspath(path)))
        if not ent or ent.get("size") != st[0] or ent.get("mtime") != st[1]:
            return None
        try:
            return MediaInfo.from_dict(ent.get("info") or {})
        except Exception:
            return None

    def put(self, path: str, info: MediaInfo) -> None:
        st = self._stat(path)
        if not st:
            return
        key = os.path.normcase(os.path.abspath(path))
        new = {"size": st[0], "mtime": st[1], "info": info.to_dict()}
        with self._lock:
            if self.entries.get(key) != new:
                self.entries[key] = new
                self.dirty = True

    def prune(self, valid_keys: set[str]) -> None:
        with self._lock:
            old = len(self.entries)
            self.entries = {k: v for k, v in self.entries.items() if k in valid_keys}
            if len(self.entries) != old:
                self.dirty = True

    def save(self) -> None:
        """Ghi bộ nhớ tạm; ghi không được thì lần sau đọc lại file, không làm hỏng kết quả vừa quét."""
        with self._lock:
            if not self.dirty:
                return
            try:
                write_json(self.file, {"entries": self.entries})
                self.dirty = False
            except OSError:
                pass


def expand_media_paths(paths: Iterable[str], exts: set[str], recursive: bool) -> list[str]:
    """Mở rộng danh sách file/thư mục thành danh sách file media duy nhất (giữ thứ tự)."""
    result: list[str] = []
    seen: set[str] = set()

    def add(p: str) -> None:
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            result.append(os.path.abspath(p))

    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            try:
                it = p.rglob("*") if recursive else p.iterdir()
                for f in it:
                    try:
                        if f.is_file() and f.suffix.lower() in exts:
                            add(str(f))
                    except OSError:
                        continue
            except OSError:
                continue
        elif p.is_file() and p.suffix.lower() in exts:
            add(str(p))
    return result


def _clip_valid(info: MediaInfo) -> bool:
    """Clip nguồn hợp lệ: video có thời lượng > 0, hoặc ảnh tĩnh có kích thước."""
    if not info.has_video or info.width <= 0 or info.height <= 0:
        return False
    return bool(info.is_image) or info.duration > 0


def scan_clips(
    paths: Iterable[str],
    recursive: bool = True,
    cache: ProbeCache | None = None,
    progress: Callable[[int, int, str, bool], None] | None = None,
    errors: list[tuple[str, str]] | None = None,
    max_workers: int | None = None,
) -> list[MediaInfo]:
    """Quét các đường dẫn video và ảnh; trả về danh sách MediaInfo hợp lệ (theo thứ tự file)."""
    ffprobe = ffprobe_path()
    if not ffprobe:
        raise ProbeError("Chưa có ffprobe. Hãy chạy Setup-FFmpeg.bat trước.")
    files = expand_media_paths(paths, config.VIDEO_EXTS | config.IMAGE_EXTS, recursive)
    total = len(files)
    if progress:
        progress(0, total, "", True)
    results: dict[str, MediaInfo] = {}
    errors = errors if errors is not None else []
    todo: list[str] = []
    hits = 0
    for f in files:
        info = cache.get(f) if cache else None
        if info is not None:
            hits += 1
            if _clip_valid(info):
                results[f] = info
            else:
                errors.append((f, "File không có video hợp lệ"))
        else:
            todo.append(f)

    done = hits
    processed_todo = 0
    if todo:
        workers = max_workers or min(8, max(2, os.cpu_count() or 4))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(probe_media, f, ffprobe): f for f in todo}
            for fut in as_completed(futs):
                f = futs[fut]
                try:
                    info: MediaInfo = fut.result()
                    if cache:
                        cache.put(f, info)
                    if _clip_valid(info):
                        results[f] = info
                    else:
                        errors.append((f, "Không có dòng video" if not info.is_image else "Ảnh không hợp lệ"))
                except Exception as e:  # noqa: BLE001
                    errors.append((f, str(e)))
                processed_todo += 1
                if progress:
                    progress(hits + processed_todo, total, f, False)
    # Sắp xếp theo thứ tự file ban đầu
    ordered = [results[f] for f in files if f in results]
    if progress:
        progress(total, total, "", False)
    return ordered


def scan_audio(
    paths: Iterable[str],
    recursive: bool = True,
    cache: ProbeCache | None = None,
) -> tuple[list[MediaInfo], list[tuple[str, str]]]:
    """Quét file nhạc; trả về (danh sách MediaInfo có audio + thời lượng, lỗi)."""
    ffprobe = ffprobe_path()
    if not ffprobe:
        raise ProbeError("Chưa có ffprobe. Hãy chạy Setup-FFmpeg.bat trước.")
    files = expand_media_paths(paths, config.AUDIO_EXTS, recursive)
    results: dict[str, MediaInfo] = {}
    errors: list[tuple[str, str]] = []
    todo: list[str] = []
    for f in files:
        info = cache.get(f) if cache else None
        if info is not None:
            if info.has_audio and info.duration > 0:
                results[f] = info
            else:
                errors.append((f, "File không có âm thanh hợp lệ"))
        else:
            todo.append(f)
    if todo:
        workers = min(8, max(2, os.cpu_count() or 4))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(probe_media, f, ffprobe): f for f in todo}
            for fut in as_completed(futs):
                f = futs[fut]
                try:
                    info = fut.result()
                    if cache:
                        cache.put(f, info)
                    if info.has_audio and info.duration > 0:
                        results[f] = info
                    else:
                        errors.append((f, "Không có dòng âm thanh"))
                except Exception as e:  # noqa: BLE001
                    errors.append((f, str(e)))
    ordered = [results[f] for f in files if f in results]
    return ordered, errors


# ----------------------------------------------------------------------------
# Kiểm tra FFmpeg, bộ mã hóa và GPU
# ----------------------------------------------------------------------------
_encoder_cache: dict[str, tuple[bool, str]] = {}


def ffmpeg_version() -> str:
    exe = ffmpeg_path()
    if not exe:
        return ""
    code, out, _ = run_capture([exe, "-version"], timeout=15)
    if code == 0 and out:
        return out.splitlines()[0].strip()
    return ""


def list_encoders() -> set[str]:
    exe = ffmpeg_path()
    if not exe:
        return set()
    code, out, _ = run_capture([exe, "-hide_banner", "-encoders"], timeout=15)
    names: set[str] = set()
    if code == 0:
        for line in out.splitlines():
            m = re.match(r"^\s*[A-Z.]{6}\s+(\S+)", line)
            if m:
                names.add(m.group(1))
    return names


def test_encoder(name: str, force: bool = False) -> tuple[bool, str]:
    """Kiểm tra bộ mã hóa có hoạt động thật trên máy này không (encode thử 20 khung hình)."""
    if not force and name in _encoder_cache:
        return _encoder_cache[name]
    exe = ffmpeg_path()
    if not exe:
        res = (False, "Chưa có FFmpeg")
        _encoder_cache[name] = res
        return res
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=1",
           "-frames:v", "20"]
    if name == "h264_nvenc":
        cmd += ["-c:v", "h264_nvenc", "-preset", "p4", "-pix_fmt", "yuv420p"]
    elif name == "h264_amf":
        cmd += ["-c:v", "h264_amf", "-quality", "speed", "-pix_fmt", "yuv420p"]
    elif name == "h264_qsv":
        cmd += ["-c:v", "h264_qsv", "-pix_fmt", "nv12"]
    else:
        cmd += ["-c:v", name, "-pix_fmt", "yuv420p"]
    cmd += ["-f", "null", "-"]
    code, _out, err = run_capture(cmd, timeout=45)
    ok = code == 0
    msg = "Hoạt động" if ok else ((err.strip().splitlines() or ["Không hoạt động"])[-1][:240])
    res = (ok, msg)
    _encoder_cache[name] = res
    return res


def clear_encoder_cache() -> None:
    _encoder_cache.clear()


def working_gpu_encoders(force: bool = False) -> list[str]:
    """Danh sách bộ mã hóa GPU ('nvenc','amf','qsv') hoạt động thật, theo thứ tự ưu tiên."""
    encs = list_encoders()
    working: list[str] = []
    for key in ("nvenc", "amf", "qsv"):
        name = config.GPU_ENCODER_NAMES[key]
        if name in encs and test_encoder(name, force=force)[0]:
            working.append(key)
    return working


def full_report(force: bool = False) -> dict:
    """Báo cáo cho tab Giới thiệu: phiên bản, encoder có/hoạt động."""
    exe = ffmpeg_path()
    probe = ffprobe_path()
    rep: dict = {
        "ffmpeg_found": bool(exe),
        "ffprobe_found": bool(probe),
        "ffmpeg_path": exe or "",
        "ffprobe_path": probe or "",
        "ffmpeg_version": ffmpeg_version(),
        "encoders_listed": [],
        "encoders_tested": {},
        "working_gpu": [],
        "cpu_ok": False,
    }
    if not exe:
        return rep
    encs = list_encoders()
    for name in ("libx264", "h264_nvenc", "h264_amf", "h264_qsv"):
        if name in encs:
            rep["encoders_listed"].append(name)
    for name in ("libx264", "h264_nvenc", "h264_amf", "h264_qsv"):
        if name in encs:
            ok, msg = test_encoder(name, force=force)
            rep["encoders_tested"][name] = {"ok": ok, "message": msg}
    rep["cpu_ok"] = bool(rep["encoders_tested"].get("libx264", {}).get("ok"))
    for key in ("nvenc", "amf", "qsv"):
        if rep["encoders_tested"].get(config.GPU_ENCODER_NAMES[key], {}).get("ok"):
            rep["working_gpu"].append(key)
    return rep


# ----------------------------------------------------------------------------
# Đọc extradata H.264 trong MP4/MOV để kiểm tra Fast Mix
# ----------------------------------------------------------------------------
def mp4_extradata_hash(path: str) -> str | None:
    """Trả về SHA1 của avcC (SPS/PPS) trong MP4/MOV, hoặc None nếu không đọc được."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            fsize = f.tell()

            def boxes(start: int, end: int) -> list[tuple[bytes, int, int]]:
                out: list[tuple[bytes, int, int]] = []
                pos = start
                while pos + 8 <= end:
                    f.seek(pos)
                    hdr = f.read(8)
                    if len(hdr) < 8:
                        break
                    size = int.from_bytes(hdr[:4], "big")
                    typ = hdr[4:8]
                    hlen = 8
                    if size == 1:
                        ext = f.read(8)
                        if len(ext) < 8:
                            break
                        size = int.from_bytes(ext, "big")
                        hlen = 16
                    elif size == 0:
                        size = end - pos
                    if size < hlen or pos + size > end:
                        break
                    out.append((typ, pos + hlen, pos + size))
                    pos += size
                return out

            top = boxes(0, fsize)
            moov = next((b for b in top if b[0] == b"moov"), None)
            if not moov:
                return None
            for trak in [b for b in boxes(moov[1], moov[2]) if b[0] == b"trak"]:
                mdia = next((b for b in boxes(trak[1], trak[2]) if b[0] == b"mdia"), None)
                if not mdia:
                    continue
                hdlr = next((b for b in boxes(mdia[1], mdia[2]) if b[0] == b"hdlr"), None)
                if not hdlr:
                    continue
                f.seek(hdlr[1] + 8)
                if f.read(4) != b"vide":
                    continue
                minf = next((b for b in boxes(mdia[1], mdia[2]) if b[0] == b"minf"), None)
                if not minf:
                    continue
                stbl = next((b for b in boxes(minf[1], minf[2]) if b[0] == b"stbl"), None)
                if not stbl:
                    continue
                stsd = next((b for b in boxes(stbl[1], stbl[2]) if b[0] == b"stsd"), None)
                if not stsd:
                    continue
                f.seek(stsd[1] + 4)
                count_raw = f.read(4)
                count = int.from_bytes(count_raw, "big") if len(count_raw) == 4 else 0
                pos = stsd[1] + 8
                for _ in range(min(count, 8)):
                    if pos + 8 > stsd[2]:
                        break
                    f.seek(pos)
                    eh = f.read(8)
                    esize = int.from_bytes(eh[:4], "big")
                    etype = eh[4:8]
                    if esize < 16 or pos + esize > stsd[2]:
                        break
                    if etype in (b"avc1", b"avc3"):
                        for ct, cs, ce in boxes(pos + 86, pos + esize):
                            if ct == b"avcC":
                                f.seek(cs)
                                payload = f.read(min(ce - cs, 8192))
                                if payload:
                                    return hashlib.sha1(payload).hexdigest()
                    pos += esize
            return None
    except Exception:
        return None
