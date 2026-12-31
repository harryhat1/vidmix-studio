"""Kiểm thử luồng nền ExportWorker: tạm dừng ở ranh giới job, dừng giữa chừng, lỗi không chặn hàng đợi.

Cần FFmpeg/FFprobe (bỏ qua nếu chưa cài). Không mở cửa sổ (chỉ QCoreApplication).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_DATA_TMP = tempfile.mkdtemp(prefix="vidmix_worker_data_")
os.environ.setdefault("VIDMIX_DATA_DIR", _DATA_TMP)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, Slot  # noqa: E402

from vidmix import ffmpeg_tools as ft  # noqa: E402
from vidmix.planner import JobSpec, MixJob, Segment  # noqa: E402
from vidmix.workers import ExportWorker, is_under  # noqa: E402

APP = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
HAVE_FFMPEG = bool(ft.ffmpeg_path() and ft.ffprobe_path())


def run_worker(worker: ExportWorker, timeout_ms: int = 120000) -> dict:
    """Chạy worker trong vòng lặp sự kiện tới khi queue_finished (hoặc hết giờ)."""
    loop = QEventLoop()
    result = {"finished": False, "cancelled": None}
    timed_out = {"value": False}

    def on_done(cancelled: bool) -> None:
        result["finished"] = True
        result["cancelled"] = cancelled
        loop.quit()

    def on_timeout() -> None:
        timed_out["value"] = True
        loop.quit()

    worker.queue_finished.connect(on_done)
    QTimer.singleShot(timeout_ms, on_timeout)
    worker.start()
    loop.exec()
    worker.wait(8000)
    result["timed_out"] = timed_out["value"]
    return result


class TestIsUnder(unittest.TestCase):
    def test_is_under(self):
        self.assertFalse(is_under("C:/a/b.mp4", ""))
        self.assertTrue(is_under("C:/a/b.mp4", "C:/a"))
        self.assertTrue(is_under("C:/a/sub/b.mp4", "C:/a/"))
        self.assertFalse(is_under("C:/ab/b.mp4", "C:/a"))      # không nhầm theo tiền tố chuỗi
        self.assertFalse(is_under("D:/a/b.mp4", "C:/a"))


@unittest.skipUnless(HAVE_FFMPEG, "Chưa có FFmpeg/FFprobe trong bin/ hoặc PATH")
class TestExportWorker(unittest.TestCase):
    tmp: str = ""
    clip_info = None
    settings: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="vidmix_worker_")
        clip_path = os.path.join(cls.tmp, "clip.mp4")
        cmd = [ft.ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y",
               "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=1.5",
               "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", "-g", "30",
               clip_path]
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.decode("utf-8", "replace")[-500:])
        cls.clip_info = ft.probe_media(clip_path)
        cls.settings = {
            "resolution": "720p", "fps": "30", "aspect": "letterbox", "method": "cpu",
            "gpu_encoder": "auto", "keep_original_audio": False, "original_volume": 100,
            "music_volume": 100, "use_cache": True, "custom_short": "loop",
        }

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self) -> None:
        self.out = tempfile.mkdtemp(prefix="out_", dir=self.tmp)
        self.cache = Path(tempfile.mkdtemp(prefix="cache_", dir=self.tmp))

    def make_job(self, idx: int, n_segments: int = 4) -> MixJob:
        info = self.clip_info
        segs = [Segment(clip=info, duration=info.duration) for _ in range(n_segments)]
        dur = sum(s.duration for s in segs)
        spec = JobSpec(name=f"w{idx}", out_path=os.path.join(self.out, f"w{idx}.mp4"), duration=dur,
                       music_path=None, music_duration=0.0, loop_music=False)
        return MixJob(spec=spec, segments=segs, work_total=dur + 1.0)

    def test_pause_at_job_boundary_then_resume(self):
        jobs = [self.make_job(i, 3) for i in range(3)]
        worker = ExportWorker(jobs, dict(self.settings), cache_dir=self.cache)
        events: list[tuple] = []
        progress: list[tuple] = []

        class Harness(QObject):
            """Nhận tín hiệu trong luồng chính (giống trang Hàng đợi)."""

            def __init__(self) -> None:
                super().__init__()
                self.paused_when_checked = None

            @Slot(int)
            def on_started(self, i: int) -> None:
                events.append(("start", i))
                if i == 0:
                    # yêu cầu tạm dừng ngay khi job 0 bắt đầu -> job 1 không được khởi động sau khi job 0 xong
                    worker.pause()

            @Slot(int, bool, str, float)
            def on_finished(self, i: int, ok: bool, err: str, elapsed: float) -> None:
                events.append(("fin", i, ok, err))
                if i == 0:
                    QTimer.singleShot(700, self.check_during_pause)

            @Slot()
            def check_during_pause(self) -> None:
                self.paused_when_checked = worker.is_paused()
                events.append(("check_paused", sum(1 for e in events if e[0] == "start")))
                worker.resume()

        harness = Harness()
        worker.job_started.connect(harness.on_started)
        worker.job_finished.connect(harness.on_finished)
        worker.job_progress.connect(lambda i, frac, text: progress.append((i, frac, text)))
        res = run_worker(worker)
        self.assertFalse(res["timed_out"], "Worker chạy quá lâu")
        self.assertTrue(res["finished"])
        self.assertFalse(res["cancelled"])
        self.assertEqual([j.status for j in jobs], ["done", "done", "done"])
        # trong lúc tạm dừng chỉ có job 0 đã bắt đầu; job 1 chỉ chạy sau khi kiểm tra xong và resume
        self.assertIs(harness.paused_when_checked, True)
        pos_check = events.index(("check_paused", 1))
        pos_start1 = events.index(("start", 1))
        self.assertLess(pos_check, pos_start1, events)
        self.assertEqual([e[1] for e in events if e[0] == "start"], [0, 1, 2])
        self.assertTrue(all(e[2] for e in events if e[0] == "fin"))
        # mọi video đều tồn tại, có tiến độ 100% và không còn file tạm
        for j in jobs:
            self.assertTrue(os.path.isfile(j.out_path))
            self.assertEqual(j.method_used, "CPU x264")
            self.assertGreater(j.elapsed, 0.0)
            self.assertGreater(j.finished_at, 0.0)
        self.assertTrue(any(p[1] >= 0.999 for p in progress))
        self.assertEqual([f for f in os.listdir(self.out) if f.endswith(".part")], [])

    def test_stop_cancels_current_job_and_keeps_finished(self):
        jobs = [self.make_job(i, 3) for i in range(3)]
        worker = ExportWorker(jobs, dict(self.settings), cache_dir=self.cache)
        cancelled: list[int] = []
        started: list[int] = []

        class Harness(QObject):
            @Slot(int)
            def on_started(self, i: int) -> None:
                started.append(i)
                if i == 1:
                    # dừng ngay sau khi job 1 vừa bắt đầu
                    QTimer.singleShot(20, worker.stop)

            @Slot(int)
            def on_cancelled(self, i: int) -> None:
                cancelled.append(i)

        harness = Harness()
        worker.job_started.connect(harness.on_started)
        worker.job_cancelled.connect(harness.on_cancelled)
        res = run_worker(worker)
        self.assertFalse(res["timed_out"])
        self.assertTrue(res["finished"])
        self.assertTrue(res["cancelled"])
        self.assertEqual(started, [0, 1])
        self.assertEqual(cancelled, [1])
        self.assertEqual([j.status for j in jobs], ["done", "pending", "pending"])
        self.assertTrue(os.path.isfile(jobs[0].out_path))
        self.assertFalse(os.path.exists(jobs[1].out_path))
        self.assertFalse(os.path.exists(jobs[2].out_path))
        self.assertEqual([f for f in os.listdir(self.out) if f.endswith(".part")], [])

        # Chạy lại: chỉ làm tiếp các job chưa xong, giữ nguyên job đã hoàn tất
        worker2 = ExportWorker(jobs, dict(self.settings), cache_dir=self.cache)
        mtime0 = os.path.getmtime(jobs[0].out_path)
        res2 = run_worker(worker2)
        self.assertTrue(res2["finished"])
        self.assertFalse(res2["cancelled"])
        self.assertEqual([j.status for j in jobs], ["done", "done", "done"])
        self.assertTrue(os.path.isfile(jobs[1].out_path))
        self.assertTrue(os.path.isfile(jobs[2].out_path))
        self.assertAlmostEqual(os.path.getmtime(jobs[0].out_path), mtime0, places=2)

    def test_failed_job_does_not_block_queue(self):
        bad = MixJob(spec=JobSpec(name="bad", out_path=os.path.join(self.out, "bad.mp4"), duration=2.0,
                                  music_path=None, music_duration=0.0, loop_music=False),
                     segments=[], work_total=3.0)
        good = self.make_job(9, 2)
        worker = ExportWorker([bad, good], dict(self.settings), cache_dir=self.cache)
        finished: list[tuple] = []
        worker.job_finished.connect(lambda i, ok, err, el: finished.append((i, ok, err)))
        res = run_worker(worker)
        self.assertTrue(res["finished"])
        self.assertFalse(res["cancelled"])
        self.assertEqual(bad.status, "error")
        self.assertTrue(bad.error)
        self.assertEqual([f[1] for f in finished], [False, True])
        self.assertEqual(good.status, "done")
        self.assertTrue(os.path.isfile(good.out_path))
        self.assertFalse(os.path.exists(bad.out_path))

    def test_pause_does_not_start_when_stopped_while_paused(self):
        jobs = [self.make_job(i, 2) for i in range(2)]
        worker = ExportWorker(jobs, dict(self.settings), cache_dir=self.cache)
        started: list[int] = []
        worker.pause()           # tạm dừng ngay từ đầu
        worker.job_started.connect(lambda i: started.append(i))
        QTimer.singleShot(300, worker.stop)
        res = run_worker(worker)
        self.assertTrue(res["finished"])
        self.assertTrue(res["cancelled"])
        self.assertEqual(started, [])
        self.assertEqual([j.status for j in jobs], ["pending", "pending"])
        self.assertEqual([f for f in os.listdir(self.out)], [])


if __name__ == "__main__":
    unittest.main()
