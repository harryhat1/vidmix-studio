"""Kiểm thử engine và FFmpeg (cần FFmpeg/FFprobe). Bỏ qua nếu chưa cài FFmpeg."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from vidmix import config
from vidmix import effects as fx
from vidmix import ffmpeg_tools as ft
from vidmix.engine import (
    ENCODER_LABELS, ENCODER_NAMES, ExportCancelled, ExportEngine, ExportError, ExportOptions,
    cache_size, clear_cache,
)
from vidmix.planner import JobSpec, MixJob, Segment

FFMPEG = ft.ffmpeg_path()
HAVE_FFMPEG = bool(FFMPEG and ft.ffprobe_path())


def run_ff(args: list[str]) -> None:
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y"] + args,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[-800:])


def make_video(path: str, w: int, h: int, fps: int, dur: float, source: str = "testsrc2",
               audio: bool = True, extra_v: list[str] | None = None) -> None:
    args = ["-f", "lavfi", "-i", f"{source}=size={w}x{h}:rate={fps}:duration={dur}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={dur}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", str(fps)]
    args += (extra_v or [])
    if audio:
        args += ["-c:a", "aac", "-b:a", "128k", "-ac", "2", "-shortest"]
    else:
        args += ["-an"]
    args += ["-movflags", "+faststart", path]
    run_ff(args)


def make_image(path: str, w: int, h: int, source: str = "testsrc2") -> None:
    """Tạo ảnh tĩnh 1 khung hình (đuôi file quyết định định dạng: .jpg/.png…)."""
    run_ff(["-f", "lavfi", "-i", f"{source}=size={w}x{h}:rate=1:duration=1",
            "-frames:v", "1", path])


def grab_rgb(path: str, t: float, w: int = 640, h: int = 360) -> bytes:
    """Đọc 1 khung hình tại thời điểm t dưới dạng RGB24 thô."""
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{t}", "-i", path,
                        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0 or len(p.stdout) < w * h * 3:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[-500:])
    return p.stdout


def pixel(buf: bytes, x: int, y: int, w: int = 640) -> tuple[int, int, int]:
    i = (y * w + x) * 3
    return buf[i], buf[i + 1], buf[i + 2]


def make_audio(path: str, dur: float, freq: int = 330) -> None:
    run_ff(["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
            "-ac", "2", "-c:a", "pcm_s16le", path])


def make_mp3(path: str, dur: float, freq: int = 330) -> None:
    run_ff(["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
            "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k", path])


@unittest.skipUnless(HAVE_FFMPEG, "Chưa có FFmpeg/FFprobe trong bin/ hoặc PATH")
class EngineTestBase(unittest.TestCase):
    tmp: str = ""
    clips: dict = {}
    infos: dict = {}
    music: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp(prefix="vidmix_test_")
        d = cls.tmp
        # 2 clip H.264 cùng thông số để test Fast Mix
        cls.clips["a"] = os.path.join(d, "fast_a.mp4")
        cls.clips["b"] = os.path.join(d, "fast_b.mp4")
        make_video(cls.clips["a"], 640, 360, 30, 2.0, "testsrc2", audio=True)
        # cùng nguồn/thiết lập màu (testsrc2) nhưng lật hình để nội dung khác -> SPS/PPS giống nhau
        make_video(cls.clips["b"], 640, 360, 30, 2.0, "testsrc2", audio=True, extra_v=["-vf", "hflip"])
        # clip khác thông số
        cls.clips["wide"] = os.path.join(d, "odd_wide.mp4")
        make_video(cls.clips["wide"], 720, 300, 25, 1.2, "testsrc2", audio=True)
        cls.clips["tall"] = os.path.join(d, "portrait.mp4")
        make_video(cls.clips["tall"], 360, 640, 30, 1.0, "rgbtestsrc", audio=False)
        cls.clips["silent"] = os.path.join(d, "silent.mp4")
        make_video(cls.clips["silent"], 640, 360, 30, 1.0, "testsrc2", audio=False)
        # cùng kích thước/FPS nhưng profile/level khác -> SPS/PPS khác
        cls.clips["diff"] = os.path.join(d, "diff_profile.mp4")
        make_video(cls.clips["diff"], 640, 360, 30, 1.0, "testsrc2", audio=False,
                   extra_v=["-profile:v", "main", "-level", "3.1", "-x264-params", "ref=1:bframes=0"])
        # nhạc
        music = {
            "wav3": os.path.join(d, "music3.wav"),
            "wav12": os.path.join(d, "short12.wav"),
            "mp3": os.path.join(d, "song.mp3"),
        }
        make_audio(music["wav3"], 3.0)
        make_audio(music["wav12"], 1.2, 520)
        make_mp3(music["mp3"], 2.5, 440)
        cls.music = music
        # ảnh tĩnh làm nguồn video
        cls.clips["img"] = os.path.join(d, "photo.jpg")
        cls.clips["img_tall"] = os.path.join(d, "portrait.png")
        make_image(cls.clips["img"], 1280, 720, "testsrc2")
        make_image(cls.clips["img_tall"], 360, 640, "rgbtestsrc")
        bad_dir = os.path.join(d, "bad")
        os.makedirs(bad_dir, exist_ok=True)
        cls.clips["bad_img"] = os.path.join(bad_dir, "broken.jpg")
        with open(cls.clips["bad_img"], "wb") as fh:
            fh.write(b"day khong phai anh")
        cls.infos = {key: ft.probe_media(path) for key, path in cls.clips.items() if key != "bad_img"}
        cls.music_infos = {key: ft.probe_media(path) for key, path in music.items()}

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self) -> None:
        self.out = tempfile.mkdtemp(prefix="vidmix_out_", dir=self.tmp)
        self.cache = tempfile.mkdtemp(prefix="vidmix_cache_", dir=self.tmp)
        self.engine = ExportEngine(cache_dir=self.cache)

    def info(self, key: str):
        return self.infos[key]

    def music_info(self, key: str):
        return self.music_infos[key]

    def make_job(self, name: str, duration: float, parts: list[tuple[str, float]],
                 music_key: str | None = None, loop_music: bool = False) -> MixJob:
        segs = [Segment(clip=self.info(k), duration=d) for k, d in parts]
        music_path = self.music[music_key] if music_key else None
        m_dur = self.music_info(music_key).duration if music_key else 0.0
        spec = JobSpec(name=name, out_path=os.path.join(self.out, name + ".mp4"), duration=duration,
                       music_path=music_path, music_duration=m_dur, loop_music=loop_music)
        return MixJob(spec=spec, segments=segs, work_total=duration + 1.0)

    def opts(self, **over) -> ExportOptions:
        base = dict(width=640, height=360, fps=30.0, aspect="letterbox", keep_original_audio=False,
                    original_volume=1.0, music_volume=1.0, method="cpu", gpu_encoder="auto", use_cache=True)
        base.update(over)
        return ExportOptions(**base)


class TestProbeAndFast(EngineTestBase):
    def test_probe_scan_cache(self):
        info = self.info("a")
        self.assertEqual((info.width, info.height), (640, 360))
        self.assertAlmostEqual(info.fps, 30.0, places=2)
        self.assertAlmostEqual(info.duration, 2.0, delta=0.15)
        self.assertEqual(info.codec, "h264")
        self.assertTrue(info.has_audio)
        self.assertAlmostEqual(self.music_info("wav3").duration, 3.0, delta=0.05)

        cache = ft.ProbeCache(Path(self.tmp) / "probe_test.json")
        clips = ft.scan_clips([os.path.join(self.tmp, "fast_a.mp4"), os.path.join(self.tmp, "fast_b.mp4")], cache=cache)
        self.assertEqual(len(clips), 2)
        clips2 = ft.scan_clips([self.tmp], cache=cache)
        self.assertGreaterEqual(len(clips2), 4)
        cache.save()
        self.assertTrue(os.path.isfile(cache.file))
        tracks, errs = ft.scan_audio([os.path.join(self.tmp, "music3.wav")], cache=cache)
        self.assertEqual(len(tracks), 1)
        self.assertEqual(errs, [])

    def test_extradata_hash(self):
        ha = ft.mp4_extradata_hash(self.clips["a"])
        hb = ft.mp4_extradata_hash(self.clips["b"])
        hw = ft.mp4_extradata_hash(self.clips["wide"])
        self.assertTrue(ha and len(ha) == 40)
        self.assertTrue(hb)
        self.assertTrue(hw)
        # cùng thông số encode -> cùng SPS/PPS; khác độ phân giải -> khác
        self.assertEqual(ha, hb)
        self.assertNotEqual(ha, hw)

    def test_fast_eligibility_and_video_only(self):
        job = self.make_job("fast1", 3.5, [("a", 2.0), ("b", 1.5)])
        options = self.opts(method="fast", fps=30.0)
        ok, reason = self.engine.fast_check(job, options)
        self.assertTrue(ok, reason)
        label = self.engine.export_job(job, options)
        self.assertEqual(label, "Fast Mix")
        self.assertTrue(os.path.isfile(job.spec.out_path))
        out = ft.probe_media(job.spec.out_path)
        self.assertEqual((out.width, out.height), (640, 360))
        self.assertAlmostEqual(out.duration, 3.5, delta=0.35)
        self.assertFalse(out.has_audio)
        # Không còn file tạm .part
        self.assertEqual([f for f in os.listdir(self.out) if f.endswith(".part")], [])

    def test_fast_with_music(self):
        job = self.make_job("fastmusic", 3.0, [("a", 2.0), ("b", 1.0)], music_key="wav3")
        options = self.opts(method="fast")
        label = self.engine.export_job(job, options)
        self.assertEqual(label, "Fast Mix")
        out = ft.probe_media(job.spec.out_path)
        self.assertTrue(out.has_audio)
        self.assertAlmostEqual(out.duration, 3.0, delta=0.3)

    def test_fast_rules(self):
        # khác kích thước -> không đủ điều kiện
        job = self.make_job("fastx", 2.0, [("a", 2.0)])
        ok, reason = self.engine.fast_check(job, self.opts(width=1280, height=720, method="fast"))
        self.assertFalse(ok)
        self.assertIn("kích thước", reason)
        # giữ âm gốc -> không đủ điều kiện
        ok, reason = self.engine.fast_check(job, self.opts(method="fast", keep_original_audio=True))
        self.assertFalse(ok)
        self.assertIn("âm gốc", reason)
        # cùng kích thước/FPS nhưng khác extradata (profile/level khác) -> không đủ điều kiện
        job2 = self.make_job("fasty", 2.0, [("a", 1.0), ("diff", 1.0)])
        ok, reason = self.engine.fast_check(job2, self.opts(method="fast"))
        self.assertFalse(ok)
        self.assertIn("extradata", reason)
        self.assertNotEqual(ft.mp4_extradata_hash(self.clips["a"]), ft.mp4_extradata_hash(self.clips["diff"]))
        # ép Fast Mix nhưng không đủ điều kiện -> lỗi rõ ràng
        job3 = self.make_job("fastz", 2.0, [("a", 2.0)])
        with self.assertRaises(ExportError) as ctx:
            self.engine.export_job(job3, self.opts(width=1280, height=720, method="fast"))
        self.assertIn("Fast Mix không phù hợp", str(ctx.exception))
        self.assertFalse(os.path.exists(job3.spec.out_path))

    def test_auto_picks_fast_when_eligible(self):
        job = self.make_job("auto1", 2.0, [("a", 2.0)])
        label = self.engine.export_job(job, self.opts(method="auto"))
        self.assertEqual(label, "Fast Mix")

    def test_auto_render_when_fast_not_eligible(self):
        # Fast Mix không phù hợp (khác kích thước): Auto dùng GPU nếu có, không thì CPU
        job = self.make_job("auto2", 2.0, [("a", 2.0)])
        label = self.engine.export_job(job, self.opts(method="auto", width=1280, height=720))
        gpu = ft.working_gpu_encoders()
        expected = ENCODER_LABELS[gpu[0]] if gpu else "CPU x264"
        self.assertEqual(label, expected)
        self.assertTrue(os.path.isfile(job.spec.out_path))
        out = ft.probe_media(job.spec.out_path)
        self.assertEqual((out.width, out.height), (1280, 720))
        self.assertAlmostEqual(out.duration, 2.0, delta=0.3)

    def test_explicit_gpu_encoder_if_available(self):
        gpu = ft.working_gpu_encoders()
        if not gpu:
            self.skipTest("Máy không có GPU encoder hoạt động")
        key = gpu[0]
        # 2 clip khác nguồn + âm gốc + nhạc ngắn lặp lại -> kiểm tra render GPU thật
        job = self.make_job("gpu_ok", 2.5, [("wide", 1.2), ("tall", 1.0), ("a", 0.3)],
                            music_key="wav12", loop_music=True)
        options = self.opts(method="gpu", gpu_encoder=key, keep_original_audio=True, aspect="letterbox")
        label = self.engine.export_job(job, options)
        self.assertEqual(label, ENCODER_LABELS[key])
        out = ft.probe_media(job.spec.out_path)
        self.assertEqual((out.width, out.height), (640, 360))
        self.assertTrue(out.has_audio)
        self.assertAlmostEqual(out.duration, 2.5, delta=0.3)

    def test_gpu_request_without_gpu_errors(self):
        # chỉ kiểm tra khi máy không có GPU encoder nào hoạt động
        if ft.working_gpu_encoders():
            self.skipTest("Máy có GPU encoder hoạt động")
        job = self.make_job("gpu1", 1.0, [("a", 1.0)])
        with self.assertRaises(ExportError):
            self.engine.export_job(job, self.opts(method="gpu"))


class TestRender(EngineTestBase):
    def test_cpu_aspects_with_mixed_sources_audio_and_loop_music(self):
        # tổng 1.2 + 1.0 + 2.0 = 4.2s; cắt ở 2.8s (clip fast_a bị cắt còn 0.6s)
        parts = [("wide", 1.2), ("tall", 1.0), ("a", 0.6)]
        for aspect in ("letterbox", "crop", "blur"):
            with self.subTest(aspect=aspect):
                job = self.make_job(f"mix_{aspect}", 2.8, parts, music_key="wav12", loop_music=True)
                options = self.opts(aspect=aspect, keep_original_audio=True, method="cpu",
                                    original_volume=0.8, music_volume=0.5)
                label = self.engine.export_job(job, options)
                self.assertEqual(label, "CPU x264")
                out = ft.probe_media(job.spec.out_path)
                self.assertEqual((out.width, out.height), (640, 360))
                self.assertAlmostEqual(out.duration, 2.8, delta=0.3)
                self.assertTrue(out.has_audio, "Phải có audio khi trộn âm gốc + nhạc")
                self.assertGreater(out.bit_rate, 0)
                self.assertEqual([f for f in os.listdir(self.out) if f.endswith(".part")], [])

    def test_music_only_no_original_audio(self):
        job = self.make_job("music0", 2.0, [("a", 2.0)], music_key="mp3")
        label = self.engine.export_job(job, self.opts(keep_original_audio=False))
        self.assertEqual(label, "CPU x264")
        out = ft.probe_media(job.spec.out_path)
        self.assertTrue(out.has_audio)
        self.assertAlmostEqual(out.duration, 2.0, delta=0.3)

    def test_keep_original_audio_with_silent_clip(self):
        # clip 'silent' không có tiếng -> phải chèn khoảng lặng để concat audio không lỗi
        job = self.make_job("keep_silent", 2.0, [("a", 1.0), ("silent", 1.0)])
        label = self.engine.export_job(job, self.opts(keep_original_audio=True))
        self.assertEqual(label, "CPU x264")
        out = ft.probe_media(job.spec.out_path)
        self.assertTrue(out.has_audio)
        self.assertAlmostEqual(out.duration, 2.0, delta=0.3)

    def test_custom_short_music_silence(self):
        job = self.make_job("short_silence", 2.6, [("a", 2.0), ("b", 0.6)], music_key="wav12", loop_music=False)
        label = self.engine.export_job(job, self.opts(keep_original_audio=False))
        self.assertEqual(label, "CPU x264")
        out = ft.probe_media(job.spec.out_path)
        self.assertAlmostEqual(out.duration, 2.6, delta=0.3)
        self.assertTrue(out.has_audio)

    def test_cache_reuse_and_clear(self):
        parts = [("wide", 1.2), ("tall", 1.0)]
        job1 = self.make_job("cache1", 2.2, parts)
        self.engine.export_job(job1, self.opts())
        n1, b1 = cache_size(self.cache)
        self.assertEqual(n1, 2)
        self.assertGreater(b1, 1000)
        # lần 2: mọi clip đã có cache, không sinh thêm file
        mtimes = {f: os.path.getmtime(os.path.join(self.cache, f)) for f in os.listdir(self.cache)}
        job2 = self.make_job("cache2", 2.2, parts)
        t0 = time.monotonic()
        self.engine.export_job(job2, self.opts())
        n2, b2 = cache_size(self.cache)
        self.assertEqual((n2, b2), (n1, b1))
        for f, mt in mtimes.items():
            self.assertAlmostEqual(os.path.getmtime(os.path.join(self.cache, f)), mt, places=3)
        self.assertTrue(os.path.isfile(job2.spec.out_path))

    def test_cache_disabled(self):
        job = self.make_job("nocache", 1.2, [("wide", 1.2)])
        self.engine.export_job(job, self.opts(use_cache=False))
        self.assertEqual(cache_size(self.cache), (0, 0))
        self.assertTrue(os.path.isfile(job.spec.out_path))

    def test_clear_cache(self):
        job = self.make_job("clearc", 1.2, [("wide", 1.2)])
        self.engine.export_job(job, self.opts())
        self.assertGreater(cache_size(self.cache)[0], 0)
        freed = clear_cache(self.cache)
        self.assertGreater(freed, 0)
        self.assertEqual(cache_size(self.cache), (0, 0))


class TestImagesAndEffects(EngineTestBase):
    def test_probe_image_and_scan(self):
        img = self.info("img")
        self.assertTrue(img.is_image)
        self.assertEqual(img.duration, 0.0)
        self.assertEqual((img.width, img.height), (1280, 720))
        self.assertTrue(img.has_video)
        self.assertFalse(img.has_audio)
        self.assertEqual(img.fps, 0.0)
        tall = self.info("img_tall")
        self.assertTrue(tall.is_image)
        self.assertEqual((tall.width, tall.height), (360, 640))
        # quét thư mục: nhận cả video và ảnh, bỏ qua ảnh hỏng + ghi lỗi
        cache = ft.ProbeCache(Path(self.tmp) / "probe_img.json")
        errs: list[tuple[str, str]] = []
        clips = ft.scan_clips([self.tmp], cache=cache, errors=errs)
        paths = {os.path.normpath(c.path) for c in clips}
        self.assertIn(os.path.normpath(self.clips["img"]), paths)
        self.assertIn(os.path.normpath(self.clips["img_tall"]), paths)
        self.assertIn(os.path.normpath(self.clips["a"]), paths)
        self.assertNotIn(os.path.normpath(self.clips["bad_img"]), paths)
        self.assertTrue(any(os.path.normpath(p) == os.path.normpath(self.clips["bad_img"]) for p, _ in errs))
        self.assertTrue(all((not c.is_image) or c.width > 0 and c.height > 0 for c in clips))
        # lần 2 dùng cache: vẫn nhận ảnh (không bị coi là clip hỏng vì duration = 0)
        errs2: list[tuple[str, str]] = []
        clips2 = ft.scan_clips([self.tmp], cache=cache, errors=errs2)
        self.assertEqual(len(clips2), len(clips))
        self.assertEqual({os.path.normpath(c.path) for c in clips2}, paths)
        self.assertEqual(len(errs2), len(errs))

    def test_image_export_cpu_and_fast_rejected(self):
        job = self.make_job("img_cpu", 4.0, [("img", 2.5), ("img_tall", 1.5)])
        ok, reason = self.engine.fast_check(job, self.opts(method="fast"))
        self.assertFalse(ok)
        self.assertIn("ảnh", reason)
        with self.assertRaises(ExportError) as ctx:
            self.engine.export_job(job, self.opts(method="fast"))
        self.assertIn("Fast Mix không phù hợp", str(ctx.exception))
        self.assertFalse(os.path.exists(job.spec.out_path))
        # CPU render bình thường
        label = self.engine.export_job(job, self.opts(method="cpu"))
        self.assertEqual(label, "CPU x264")
        out = ft.probe_media(job.spec.out_path)
        self.assertEqual((out.width, out.height), (640, 360))
        self.assertAlmostEqual(out.duration, 4.0, delta=0.35)
        self.assertFalse(out.has_audio)
        self.assertEqual([f for f in os.listdir(self.out) if f.endswith(".part")], [])
        # Auto: không dùng Fast Mix cho ảnh nhưng vẫn xuất xong
        job2 = self.make_job("img_auto", 2.5, [("img", 2.5)])
        label2 = self.engine.export_job(job2, self.opts(method="auto"))
        self.assertNotEqual(label2, "Fast Mix")
        self.assertTrue(os.path.isfile(job2.spec.out_path))

    def test_image_zoom_aspects_with_music_and_original_audio(self):
        # ảnh + video, bật Ken Burns, giữ âm gốc + nhạc lặp -> đủ 3 nhánh khung hình
        parts = [("img", 1.5), ("a", 1.0)]
        for aspect in ("letterbox", "crop", "blur"):
            with self.subTest(aspect=aspect):
                job = self.make_job(f"img_zoom_{aspect}", 2.5, parts, music_key="wav12", loop_music=True)
                options = self.opts(aspect=aspect, keep_original_audio=True, image_motion="zoom_in")
                label = self.engine.export_job(job, options)
                self.assertEqual(label, "CPU x264")
                out = ft.probe_media(job.spec.out_path)
                self.assertEqual((out.width, out.height), (640, 360))
                self.assertTrue(out.has_audio)
                self.assertAlmostEqual(out.duration, 2.5, delta=0.35)
        # ảnh đứng yên (không zoom) cũng chạy với blur + nhạc
        job = self.make_job("img_nozoom", 2.0, [("img", 2.0)], music_key="wav3")
        self.engine.export_job(job, self.opts(aspect="blur", image_motion="none"))
        out = ft.probe_media(job.spec.out_path)
        self.assertAlmostEqual(out.duration, 2.0, delta=0.3)
        self.assertTrue(out.has_audio)

    def test_effects_pixels_fade_and_fast_rejected(self):
        job = self.make_job("fx_pixels", 2.0, [("a", 2.0)])
        job.effects = fx.normalize_effects({"border": 20, "grayscale": True, "fade_in": 0.5, "fade_out": 0.5})
        ok, reason = self.engine.fast_check(job, self.opts(method="fast"))
        self.assertFalse(ok)
        self.assertIn("hiệu ứng", reason)
        with self.assertRaises(ExportError) as ctx:
            self.engine.export_job(job, self.opts(method="fast"))
        self.assertIn("Fast Mix không phù hợp", str(ctx.exception))
        self.assertFalse(os.path.exists(job.spec.out_path))
        # Auto không dùng Fast Mix khi có hiệu ứng, nhưng vẫn xuất xong
        label = self.engine.export_job(job, self.opts(method="auto"))
        self.assertNotEqual(label, "Fast Mix")
        out = ft.probe_media(job.spec.out_path)
        self.assertEqual((out.width, out.height), (640, 360))
        self.assertAlmostEqual(out.duration, 2.0, delta=0.3)
        self.assertFalse(out.has_audio)
        # viền trắng 20px: góc (5,5) gần như trắng
        mid = grab_rgb(job.spec.out_path, 1.0)
        corner = pixel(mid, 5, 5)
        self.assertTrue(all(c >= 235 for c in corner), f"góc không phải viền trắng: {corner}")
        # đen trắng: điểm giữa ảnh có 3 kênh gần bằng nhau
        center = pixel(mid, 320, 180)
        self.assertLessEqual(max(center) - min(center), 14, f"ảnh còn màu: {center}")
        # fade vào: khung đầu tối hơn hẳn khung giữa
        first = grab_rgb(job.spec.out_path, 0.02)
        mean_first = sum(first) / len(first)
        mean_mid = sum(mid) / len(mid)
        self.assertLess(mean_first, mean_mid * 0.5, (mean_first, mean_mid))

    def _mean(self, path: str, t: float) -> float:
        b = grab_rgb(path, t)
        return sum(b) / len(b)

    def test_all_image_motions(self):
        for motion in ("none", "random", *config.IMAGE_MOTION_KINDS):
            with self.subTest(motion=motion):
                job = self.make_job(f"motion_{motion}", 1.5, [("img", 1.5)])
                self.engine.export_job(job, self.opts(method="cpu", aspect="crop", image_motion=motion))
                self.assertAlmostEqual(ft.probe_media(job.spec.out_path).duration, 1.5, delta=0.1)
                a, b = grab_rgb(job.spec.out_path, 0.05), grab_rgb(job.spec.out_path, 1.3)
                diff = sum(abs(x - y) for x, y in zip(a[::97], b[::97])) / len(a[::97])
                (self.assertLess if motion == "none" else self.assertGreater)(diff, 0.5)

    def test_random_only_uses_picked_motions(self):
        img = self.info("img")
        o = self.opts(image_motion="random_set", image_motion_set=("breath", "drift"))
        self.assertEqual({self.engine._image_motion(img, o, i) for i in range(12)}, {"breath", "drift"})
        o = self.opts(image_motion="random")
        self.assertEqual({self.engine._image_motion(img, o, i) for i in range(30)}, set(config.IMAGE_MOTION_KINDS))
        self.assertEqual(self.engine._image_motion(img, self.opts(image_motion="random_set"), 0), "none")

    def test_video_motion_overrides_common(self):
        for motion, still in (("none", True), ("pan_right", False), ("", True)):
            job = self.make_job(f"own_{motion or 'common'}", 1.5, [("img", 1.5)])
            job.motion = motion
            common = "zoom_in" if motion == "none" else "none"
            self.engine.export_job(job, self.opts(method="cpu", aspect="crop", image_motion=common))
            a, b = grab_rgb(job.spec.out_path, 0.05), grab_rgb(job.spec.out_path, 1.3)
            diff = sum(abs(x - y) for x, y in zip(a[::97], b[::97])) / len(a[::97])
            (self.assertLess if still else self.assertGreater)(diff, 3.0, motion)

    def test_long_image_loops_seamlessly_with_small_cache(self):
        job = self.make_job("long_img", 50.0, [("img", 50.0)], music_key="wav3", loop_music=True)
        self.engine.export_job(job, self.opts(method="cpu", aspect="crop", image_motion="zoom_in"))
        self.assertAlmostEqual(ft.probe_media(job.spec.out_path).duration, 50.0, delta=0.25)   # chép nguyên gói video có thể dư vài khung hình

        def diff(a: float, b: float) -> float:
            x, y = grab_rgb(job.spec.out_path, a), grab_rgb(job.spec.out_path, b)
            return sum(abs(p - q) for p, q in zip(x[::97], y[::97])) / len(x[::97])
        self.assertLess(diff(23.95, 24.05), 3.0)      # chỗ nối vòng lặp không giật hình
        self.assertGreater(diff(24.0, 36.0), 4.0)     # vẫn có chuyển động

    def test_transparent_png_becomes_black(self):
        path = os.path.join(self.tmp, "alpha.png")
        # nửa trái đỏ nhưng trong suốt hoàn toàn, nửa phải xanh lá đặc
        run_ff(["-f", "lavfi", "-i", "color=red:s=640x360:d=1,format=rgba,"
                "geq=r='if(lt(X,320),255,0)':g='if(lt(X,320),0,200)':b=0:a='if(lt(X,320),0,255)'",
                "-frames:v", "1", path])
        job = self.make_job("alpha", 1.0, [("img", 1.0)])
        job.segments[0].clip = ft.probe_media(path)
        self.engine.export_job(job, self.opts(method="cpu"))
        buf = grab_rgb(job.spec.out_path, 0.3)
        self.assertLess(max(pixel(buf, 100, 180)), 20)
        self.assertGreater(pixel(buf, 500, 180)[1], 170)

    def test_transitions_dip_and_flash(self):
        for kind, cmp in (("black", self.assertLess), ("white", self.assertGreater)):
            with self.subTest(kind=kind):
                job = self.make_job(f"trans_{kind}", 4.0, [("a", 2.0), ("b", 2.0)])
                job.effects = fx.normalize_effects({"transition": kind})
                self.assertFalse(self.engine.fast_check(job, self.opts())[0])
                self.engine.export_job(job, self.opts(method="cpu"))
                mid = self._mean(job.spec.out_path, 1.0)
                cmp(self._mean(job.spec.out_path, 2.02), mid * 0.5 if kind == "black" else mid * 1.4)
                self.assertAlmostEqual(self._mean(job.spec.out_path, 0.02), mid, delta=mid * 0.15)

    def test_overlays_builtin_custom_and_missing(self):
        base = self.make_job("ov_none", 1.0, [("a", 1.0)], music_key="wav3")
        self.engine.export_job(base, self.opts(method="cpu"))
        ref = grab_rgb(base.spec.out_path, 0.5)
        for name in ("snow", "dust", "light"):
            with self.subTest(name=name):
                job = self.make_job(f"ov_{name}", 1.0, [("a", 1.0)], music_key="wav3")
                job.effects = fx.normalize_effects({"overlay": name})
                self.engine.export_job(job, self.opts(method="cpu"))
                out = ft.probe_media(job.spec.out_path)
                self.assertTrue(out.has_audio)
                self.assertAlmostEqual(out.duration, 1.0, delta=0.1)
                # đếm điểm ảnh sáng lên rõ: không phụ thuộc cách làm tròn màu của từng bản FFmpeg
                got = grab_rgb(job.spec.out_path, 0.5)
                self.assertGreater(sum(1 for x, y in zip(got[::7], ref[::7]) if x - y > 25), len(ref[::7]) * 0.0005)
        # MOV trong suốt: nửa trái phủ trắng, nửa phải trong suốt; ngắn hơn video nên phải tự lặp
        mov = os.path.join(self.tmp, "lớp phủ.mov")
        run_ff(["-f", "lavfi", "-i", "color=white:s=320x180:r=30:d=0.4,format=rgba,"
                "geq=r=255:g=255:b=255:a='if(lt(X,160),255,0)'", "-c:v", "qtrle", mov])
        job = self.make_job("ov_custom", 1.5, [("a", 1.5)])
        job.effects = fx.normalize_effects({"overlay": "custom", "overlay_file": mov})
        self.engine.export_job(job, self.opts(method="cpu"))
        buf, clean = grab_rgb(job.spec.out_path, 1.2), grab_rgb(self.clips["a"], 1.2)
        self.assertGreater(min(pixel(buf, 100, 180)), 235)
        self.assertLess(max(abs(p - q) for p, q in zip(pixel(buf, 560, 40), pixel(clean, 560, 40))), 30)
        # file đã bị xóa: báo lỗi rõ, không để lại file tạm
        job.effects = fx.normalize_effects({"overlay": "custom", "overlay_file": mov + ".mất"})
        with self.assertRaises(ExportError) as ctx:
            self.engine.export_job(job, self.opts(method="cpu"))
        self.assertIn("lớp phủ", str(ctx.exception))
        self.assertEqual([f for f in os.listdir(self.out) if f.endswith(".part")], [])

    def test_portrait_square_and_custom_frames(self):
        from vidmix.engine import options_from_settings
        for ratio, extra, want in (("9:16", {}, (720, 1280)), ("1:1", {}, (720, 720)),
                                   ("custom", {"custom_width": 500, "custom_height": 888}, (500, 888))):
            for aspect in ("crop", "blur"):
                with self.subTest(ratio=ratio, aspect=aspect):
                    s = {"frame_ratio": ratio, "resolution": "720p", "aspect": aspect, "method": "cpu",
                         "image_motion": "zoom_in", **extra}
                    job = self.make_job(f"frame_{ratio.replace(':', 'x')}_{aspect}", 1.5, [("img", 0.8), ("a", 0.7)])
                    job.effects = fx.normalize_effects({"overlay": "snow", "border": 8})
                    self.engine.export_job(job, options_from_settings(s, job.segments[0].clip))
                    out = ft.probe_media(job.spec.out_path)
                    self.assertEqual((out.width, out.height), want)
                    self.assertAlmostEqual(out.duration, 1.5, delta=0.15)

    def test_preview_frame(self):
        for key in ("a", "img_tall"):
            for f in ({}, {"overlay": "light", "look": "vintage", "border": 10, "transition": "black", "fade_in": 2}):
                png = self.engine.render_preview(self.info(key), {"resolution": "720p", "aspect": "blur"}, f)
                self.assertTrue(png.startswith(b"\x89PNG"), (key, f))

    def test_effects_cache_independent_from_clip_normalization(self):
        # Cùng clip gốc, 2 bộ hiệu ứng khác nhau -> chỉ chuẩn hóa clip 1 lần duy nhất
        job1 = self.make_job("fx_cache1", 1.2, [("wide", 1.2)])
        job1.effects = fx.normalize_effects({"grayscale": True, "border": 8})
        self.engine.export_job(job1, self.opts(method="cpu"))
        n1, b1 = cache_size(self.cache)
        self.assertEqual(n1, 1)
        job2 = self.make_job("fx_cache2", 1.2, [("wide", 1.2)])
        job2.effects = fx.normalize_effects({"mirror": True, "vignette": True, "sharpen": True, "grain": True,
                                             "brightness": 10, "contrast": -10, "saturation": 30})
        label = self.engine.export_job(job2, self.opts(method="cpu"))
        self.assertEqual(label, "CPU x264")
        self.assertEqual(cache_size(self.cache), (n1, b1))
        out = ft.probe_media(job2.spec.out_path)
        self.assertEqual((out.width, out.height), (640, 360))
        self.assertAlmostEqual(out.duration, 1.2, delta=0.3)
        # không có hiệu ứng cũng dùng lại đúng cache đó
        job3 = self.make_job("fx_cache3", 1.2, [("wide", 1.2)])
        self.engine.export_job(job3, self.opts(method="cpu"))
        self.assertEqual(cache_size(self.cache), (n1, b1))

    def test_effects_with_audio_branches(self):
        # 3 nhánh âm thanh khi bật hiệu ứng: giữ âm gốc + nhạc, chỉ âm gốc, chỉ nhạc
        cases = [
            ("fx_av", "wav12", True, {"sepia": True, "brightness": 10}),
            ("fx_orig", None, True, {"grain": True, "contrast": 15}),
            ("fx_music", "wav12", False, {"mirror": True, "vignette": True, "sharpen": True}),
        ]
        for name, music_key, keep_orig, fxd in cases:
            with self.subTest(case=name):
                job = self.make_job(name, 2.5, [("a", 2.0), ("b", 0.5)], music_key=music_key,
                                    loop_music=bool(music_key))
                job.effects = fx.normalize_effects(fxd)
                options = self.opts(method="cpu", keep_original_audio=keep_orig,
                                    original_volume=0.7, music_volume=0.5)
                label = self.engine.export_job(job, options)
                self.assertEqual(label, "CPU x264")
                out = ft.probe_media(job.spec.out_path)
                self.assertEqual((out.width, out.height), (640, 360))
                self.assertTrue(out.has_audio)
                self.assertAlmostEqual(out.duration, 2.5, delta=0.35)

    def test_effects_gpu_assembly_if_available(self):
        gpu = ft.working_gpu_encoders()
        if not gpu:
            self.skipTest("Máy không có GPU encoder hoạt động")
        key = gpu[0]
        job = self.make_job("fx_gpu", 2.0, [("a", 1.0), ("b", 1.0)], music_key="wav3")
        job.effects = fx.normalize_effects({"grayscale": True, "fade_in": 0.3, "border": 6})
        label = self.engine.export_job(job, self.opts(method="gpu", gpu_encoder=key))
        self.assertEqual(label, ENCODER_LABELS[key])
        out = ft.probe_media(job.spec.out_path)
        self.assertEqual((out.width, out.height), (640, 360))
        self.assertTrue(out.has_audio)
        self.assertAlmostEqual(out.duration, 2.0, delta=0.35)

    def test_image_export_without_cache_and_gpu(self):
        # không cache: file trung gian phải được dọn sạch
        job = self.make_job("img_nocache", 1.5, [("img", 1.5)])
        self.engine.export_job(job, self.opts(method="cpu", use_cache=False, image_motion="zoom_in"))
        self.assertEqual(cache_size(self.cache), (0, 0))
        self.assertTrue(os.path.isfile(job.spec.out_path))
        self.assertEqual([f for f in os.listdir(self.out) if f.endswith(".part")], [])


class TestCancel(EngineTestBase):
    def test_cancel_during_export_cleans_temp(self):
        # Nhiều đoạn lặp để chắc chắn còn đang xử lý khi hủy
        parts = [("b", 2.0)] * 6
        job = self.make_job("cancelme", 12.0, parts)
        cancel = threading.Event()
        progressed = []
        result = {}

        def on_prog(frac: float, text: str) -> None:
            progressed.append(frac)

        def target() -> None:
            try:
                result["label"] = self.engine.export_job(
                    job, self.opts(width=1280, height=720, method="cpu"), on_progress=on_prog, cancel=cancel)
            except BaseException as e:  # noqa: BLE001
                result["error"] = e

        th = threading.Thread(target=target, daemon=True)
        th.start()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not progressed:
            time.sleep(0.02)
        # đợi tiến độ nhích lên chút để chắc chắn FFmpeg đang chạy
        while time.monotonic() < deadline and progressed and max(progressed) < 0.03:
            time.sleep(0.02)
        cancel.set()
        th.join(30)
        self.assertFalse(th.is_alive(), "Engine không dừng sau khi hủy")
        self.assertIn("error", result, result)
        self.assertIsInstance(result["error"], ExportCancelled)
        self.assertFalse(os.path.exists(job.spec.out_path))
        leftovers = [f for f in os.listdir(self.out)]
        self.assertEqual(leftovers, [], f"Còn file tạm: {leftovers}")

    def test_cancel_before_start(self):
        job = self.make_job("cancel0", 1.0, [("a", 1.0)])
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(ExportCancelled):
            self.engine.export_job(job, self.opts(), cancel=cancel)
        self.assertFalse(os.path.exists(job.spec.out_path))


if __name__ == "__main__":
    unittest.main()
