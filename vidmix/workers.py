"""Luồng nền: quét media, xuất hàng đợi, kiểm tra FFmpeg/GPU."""
from __future__ import annotations

import os
import threading
import time

from PySide6.QtCore import QThread, Signal

from . import engine as engine_mod
from . import ffmpeg_tools
from .engine import ExportCancelled, ExportEngine, ExportError, ExportOptions, options_from_settings
from .ffmpeg_tools import MediaInfo, ProbeCache, ProbeError, scan_audio, scan_clips
from .planner import MixJob


def is_under(path: str, folder: str) -> bool:
    """True nếu path nằm trong thư mục folder."""
    if not folder:
        return False
    try:
        p = os.path.normcase(os.path.abspath(path))
        d = os.path.normcase(os.path.abspath(folder))
        return os.path.commonpath([p, d]) == d
    except (ValueError, OSError):
        return False


class ScanWorker(QThread):
    """Quét file video hoặc nhạc ở luồng nền."""

    progress = Signal(int, int, str, bool)   # done, total, path, from_cache
    finished_ok = Signal(str, list, list)    # kind, [MediaInfo], [(path, error)]
    failed = Signal(str)

    def __init__(self, kind: str, paths: list[str], recursive: bool, cache: ProbeCache,
                 exclude_dir: str = "", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.paths = list(paths)
        self.recursive = recursive
        self.cache = cache
        self.exclude_dir = exclude_dir
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    def run(self) -> None:  # noqa: D401
        try:
            if self.kind == "video":
                errors: list[tuple[str, str]] = []

                def on_prog(done: int, total: int, path: str, cached: bool) -> None:
                    self.progress.emit(done, total, path, cached)

                clips = scan_clips(self.paths, self.recursive, self.cache, progress=on_prog, errors=errors)
                if self.exclude_dir:
                    clips = [c for c in clips if not is_under(c.path, self.exclude_dir)]
                self.cache.save()
                if self.cancelled:
                    self.finished_ok.emit(self.kind, [], errors)
                    return
                self.finished_ok.emit(self.kind, clips, errors)
            else:
                tracks, errors2 = scan_audio(self.paths, self.recursive, self.cache)
                if self.exclude_dir:
                    tracks = [t for t in tracks if not is_under(t.path, self.exclude_dir)]
                self.cache.save()
                if self.cancelled:
                    self.finished_ok.emit(self.kind, [], errors2)
                    return
                self.finished_ok.emit(self.kind, tracks, errors2)
        except ProbeError as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"Lỗi khi quét: {e}")


class ExportWorker(QThread):
    """Chạy hàng đợi tuần tự 1 video/lần."""

    job_started = Signal(int)
    job_progress = Signal(int, float, str)
    job_method = Signal(int, str)
    job_status = Signal(int, str)
    job_finished = Signal(int, bool, str, float)   # index, ok, error, elapsed
    job_cancelled = Signal(int)
    log = Signal(str)
    queue_finished = Signal(bool)                   # bị dừng hay không

    def __init__(self, jobs: list[MixJob], settings: dict, cache_dir=None, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.settings = dict(settings)
        self.pause_event = threading.Event()
        self.cancel_event = threading.Event()
        self.engine = ExportEngine(cache_dir=cache_dir, log_cb=self._on_log)
        self.was_cancelled = False

    def _on_log(self, line: str) -> None:
        self.log.emit(line)

    def pause(self) -> None:
        self.pause_event.set()

    def resume(self) -> None:
        self.pause_event.clear()

    def is_paused(self) -> bool:
        return self.pause_event.is_set()

    def stop(self) -> None:
        self.cancel_event.set()
        self.pause_event.clear()

    def run(self) -> None:  # noqa: D401
        # Cập nhật encoder GPU một lần trước khi chạy (an toàn trong luồng này)
        try:
            ffmpeg_tools.clear_encoder_cache()
        except Exception:
            pass
        for i, job in enumerate(self.jobs):
            if job.status == "done":
                continue
            while self.pause_event.is_set() and not self.cancel_event.is_set():
                time.sleep(0.1)
            if self.cancel_event.is_set():
                break
            job.status = "running"
            job.started_at = time.monotonic()
            job.finished_at = 0.0
            job.error = ""
            job.work_done = 0.0
            job.work_total = max(job.duration + 1.0, 1.0)
            self.job_started.emit(i)
            self.job_status.emit(i, "Đang chạy…")
            try:
                opts: ExportOptions = options_from_settings(self.settings, job.segments[0].clip)
            except Exception as e:  # noqa: BLE001
                job.status = "error"
                job.error = str(e)
                job.elapsed = 0.0
                self.job_status.emit(i, f"Lỗi: {e}")
                self.job_finished.emit(i, False, str(e), 0.0)
                continue

            def on_progress(frac: float, text: str, _i: int = i) -> None:
                self.job_progress.emit(_i, frac, text)

            def on_method(label: str, _i: int = i) -> None:
                self.job_method.emit(_i, label)

            try:
                label = self.engine.export_job(job, opts, on_progress, on_method, self.cancel_event)
                elapsed = time.monotonic() - job.started_at
                job.elapsed = elapsed
                job.status = "done"
                job.method_used = label
                job.finished_at = time.time()
                job.work_done = job.work_total
                self.job_progress.emit(i, 1.0, "Hoàn tất")
                self.job_finished.emit(i, True, "", elapsed)
            except ExportCancelled:
                elapsed = time.monotonic() - job.started_at
                job.elapsed = elapsed
                job.status = "pending"
                job.work_done = 0.0
                self.job_status.emit(i, "Đã dừng — chưa xong")
                self.job_cancelled.emit(i)
                self._on_log(f"Đã hủy job đang chạy: {job.name}")
                break
            except ExportError as e:
                elapsed = time.monotonic() - job.started_at
                job.elapsed = elapsed
                job.status = "error"
                job.error = str(e)
                job.finished_at = time.time()
                self.job_status.emit(i, f"Lỗi: {e}")
                self.job_finished.emit(i, False, str(e), elapsed)
                self._on_log(f"Lỗi ({job.name}): {e}")
            except Exception as e:  # noqa: BLE001
                elapsed = time.monotonic() - job.started_at
                job.elapsed = elapsed
                job.status = "error"
                job.error = f"Lỗi không mong đợi: {e}"
                job.finished_at = time.time()
                self.job_status.emit(i, f"Lỗi không mong đợi: {e}")
                self.job_finished.emit(i, False, f"Lỗi không mong đợi: {e}", elapsed)
                self._on_log(f"Lỗi không mong đợi ({job.name}): {e}")
        self.was_cancelled = self.cancel_event.is_set()
        self.queue_finished.emit(self.was_cancelled)


class ReportWorker(QThread):
    """Kiểm tra FFmpeg/GPU thật (encode thử)."""

    report_ready = Signal(dict)

    def run(self) -> None:  # noqa: D401
        try:
            ffmpeg_tools.clear_encoder_cache()
            rep = ffmpeg_tools.full_report(force=True)
            self.report_ready.emit(rep)
        except Exception as e:  # noqa: BLE001
            self.report_ready.emit({"error": str(e)})
