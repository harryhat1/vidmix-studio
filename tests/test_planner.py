"""Kiểm thử đơn vị cho planner (không cần FFmpeg)."""
from __future__ import annotations

import os
import random
import tempfile
import unittest

from vidmix import config
from vidmix.ffmpeg_tools import MediaInfo
from vidmix.planner import (
    PlanError, _SequencePlanner, build_job_specs, existing_stems, parse_name_list, plan_batch,
)
from vidmix.util import sanitize_filename, unique_in_set


def clip(name: str, duration: float = 10.0, width: int = 1920, height: int = 1080) -> MediaInfo:
    return MediaInfo(path=f"C:/clips/{name}.mp4", duration=duration, has_video=True, has_audio=False,
                     width=width, height=height, fps=30.0, codec="h264", pix_fmt="yuv420p", container=".mp4")


def image(name: str, width: int = 1920, height: int = 1080) -> MediaInfo:
    return MediaInfo(path=f"C:/clips/{name}.jpg", duration=0.0, has_video=True, has_audio=False,
                     width=width, height=height, fps=0.0, codec="mjpeg", pix_fmt="yuvj420p",
                     container=".jpg", is_image=True)


def track(name: str, duration: float = 30.0) -> MediaInfo:
    return MediaInfo(path=f"C:/music/{name}.mp3", duration=duration, has_audio=True, audio_codec="mp3", container=".mp3")


def base_settings(**over) -> dict:
    s = dict(config.DEFAULT_SETTINGS)
    s.update(output_dir=tempfile.gettempdir())
    s.update(over)
    return s


class TestNames(unittest.TestCase):
    def test_sanitize(self):
        self.assertEqual(sanitize_filename('a<b>:c"d/e\\f|g?h*i'), "a_b__c_d_e_f_g_h_i")
        self.assertEqual(sanitize_filename("  ...  "), "Video")
        self.assertEqual(sanitize_filename("CON"), "_CON")
        self.assertEqual(sanitize_filename("tên bài hát"), "tên bài hát")

    def test_unique(self):
        used = {"midnight love"}
        self.assertEqual(unique_in_set("Midnight Love", used), "Midnight Love (2)")
        self.assertEqual(unique_in_set("Midnight Love", used), "Midnight Love (3)")

    def test_parse_name_list(self):
        self.assertEqual(parse_name_list(" A \n\n B \r\nC\n"), ["A", "B", "C"])


class TestSpecs(unittest.TestCase):
    def test_music_naming_versions_prefix_suffix(self):
        s = base_settings(naming_mode="music", versions=2, prefix=" 01.  ", suffix="  (Remix) ",
                          resolution="1080p", fps="30")
        tracks = [track("Midnight Love", 61), track("Other", 40)]
        specs = build_job_specs(s, tracks, tempfile.gettempdir())
        self.assertEqual([sp.name for sp in specs],
                         ["01.  Midnight Love_01  (Remix)", "01.  Midnight Love_02  (Remix)",
                          "01.  Other_01  (Remix)", "01.  Other_02  (Remix)"])
        self.assertEqual(specs[0].duration, 61)
        self.assertEqual(specs[0].music_path, tracks[0].path)
        self.assertFalse(specs[0].loop_music)
        self.assertEqual(len(specs), 4)

    def test_number_naming_with_music(self):
        s = base_settings(naming_mode="number", versions=3)
        specs = build_job_specs(s, [track("A"), track("B")], tempfile.gettempdir())
        self.assertEqual([sp.name for sp in specs],
                         ["Video_001", "Video_002", "Video_003", "Video_004", "Video_005", "Video_006"])
        # thời lượng: 3 bản của A rồi 3 bản của B
        self.assertEqual([sp.music_path for sp in specs], ["C:/music/A.mp3"] * 3 + ["C:/music/B.mp3"] * 3)

    def test_number_naming_no_music(self):
        s = base_settings(use_music=False, naming_mode="number", no_music_count=3, custom_h=0, custom_m=1, custom_s=5)
        specs = build_job_specs(s, [], tempfile.gettempdir())
        self.assertEqual([sp.name for sp in specs], ["Video_001", "Video_002", "Video_003"])
        self.assertTrue(all(sp.duration == 65 for sp in specs))
        self.assertTrue(all(sp.music_path is None for sp in specs))

    def test_list_naming_with_music(self):
        s = base_settings(naming_mode="list", name_list="Tên Một\n\nTên Hai\n", versions=5)
        specs = build_job_specs(s, [track("A"), track("B")], tempfile.gettempdir())
        self.assertEqual([sp.name for sp in specs], ["Tên Một", "Tên Hai"])
        self.assertEqual(specs[0].music_path, "C:/music/A.mp3")
        self.assertEqual(specs[1].music_path, "C:/music/B.mp3")

    def test_list_naming_mismatch(self):
        s = base_settings(naming_mode="list", name_list="Một\nHai\nBa")
        with self.assertRaises(PlanError):
            build_job_specs(s, [track("A"), track("B")], tempfile.gettempdir())

    def test_list_naming_no_music(self):
        s = base_settings(use_music=False, naming_mode="list", name_list="Một\nHai\nBa", no_music_count=9)
        specs = build_job_specs(s, [], tempfile.gettempdir())
        self.assertEqual([sp.name for sp in specs], ["Một", "Hai", "Ba"])

    def test_invalid_chars_and_collisions(self):
        s = base_settings(use_music=False, naming_mode="list", name_list='a:b\nA?B\nVideo_001', prefix="", suffix="")
        specs = build_job_specs(s, [], tempfile.gettempdir())
        self.assertEqual(specs[0].name, "a_b")
        self.assertEqual(specs[1].name, "A_B (2)")   # trùng không phân biệt hoa thường -> thêm số
        self.assertEqual(specs[2].name, "Video_001")

    def test_reserved_existing_names(self):
        d = tempfile.mkdtemp()
        open(os.path.join(d, "Midnight Love.mp4"), "wb").close()
        self.assertEqual(existing_stems(d), {"midnight love"})
        s = base_settings(naming_mode="music", versions=1)
        specs = build_job_specs(s, [track("Midnight Love")], d, reserved=existing_stems(d))
        self.assertEqual([sp.name for sp in specs], ["Midnight Love (2)"])
        s = base_settings(naming_mode="music", versions=2)
        specs = build_job_specs(s, [track("Midnight Love")], d, reserved=existing_stems(d))
        self.assertEqual([sp.name for sp in specs], ["Midnight Love_01", "Midnight Love_02"])

    def test_custom_duration_loop_and_silence(self):
        s = base_settings(duration_mode="custom", custom_h=0, custom_m=1, custom_s=0, custom_short="loop")
        specs = build_job_specs(s, [track("Short", 20), track("Long", 90)], tempfile.gettempdir())
        self.assertEqual(specs[0].duration, 60)
        self.assertTrue(specs[0].loop_music)
        self.assertEqual(specs[1].duration, 60)
        self.assertFalse(specs[1].loop_music)
        s["custom_short"] = "silence"
        specs = build_job_specs(s, [track("Short", 20)], tempfile.gettempdir())
        self.assertFalse(specs[0].loop_music)

    def test_custom_duration_validation(self):
        with self.assertRaises(PlanError):
            build_job_specs(base_settings(use_music=False, custom_h=0, custom_m=0, custom_s=0), [], tempfile.gettempdir())
        with self.assertRaises(PlanError):
            build_job_specs(base_settings(use_music=False, custom_h=25, custom_m=0, custom_s=0), [], tempfile.gettempdir())

    def test_missing_music_or_names(self):
        with self.assertRaises(PlanError):
            build_job_specs(base_settings(), [], tempfile.gettempdir())
        with self.assertRaises(PlanError):
            build_job_specs(base_settings(naming_mode="music", use_music=False), [], tempfile.gettempdir())
        with self.assertRaises(PlanError):
            build_job_specs(base_settings(naming_mode="list", name_list=" \n "), [track("A")], tempfile.gettempdir())
        with self.assertRaises(PlanError):
            build_job_specs(base_settings(output_dir=""), [track("A")], "")


class TestSequencePlanner(unittest.TestCase):
    def test_normal_no_repeat_within_cycle(self):
        clips = [clip(f"c{i}", 5) for i in range(4)]
        seq = _SequencePlanner(clips, "normal", loop=True, avoid_adjacent=True, global_usage=None, rng=random.Random(1))
        segs = seq.plan_sequence(20, "job")
        names = [s.clip.path for s in segs]
        self.assertEqual(len(names), 4)
        self.assertEqual(len(set(names)), 4)

    def test_normal_restarts_cycle_per_job(self):
        clips = [clip(f"c{i}", 5) for i in range(3)]
        seq = _SequencePlanner(clips, "normal", loop=True, avoid_adjacent=True, global_usage=None, rng=random.Random(3))
        seq.new_job()
        a = [s.clip.path for s in seq.plan_sequence(15, "a")]
        seq.new_job()
        b = [s.clip.path for s in seq.plan_sequence(15, "b")]
        self.assertEqual(sorted(a), sorted(b))
        self.assertEqual(len(set(a)), 3)

    def test_normal_no_loop_error_when_insufficient(self):
        clips = [clip(f"c{i}", 4) for i in range(2)]
        seq = _SequencePlanner(clips, "normal", loop=False, avoid_adjacent=True, global_usage=None, rng=random.Random(1))
        seq.new_job()
        with self.assertRaises(PlanError):
            seq.plan_sequence(10, "job")

    def test_normal_no_loop_exact_fit(self):
        clips = [clip("a", 4), clip("b", 6)]
        seq = _SequencePlanner(clips, "normal", loop=False, avoid_adjacent=True, global_usage=None, rng=random.Random(1))
        seq.new_job()
        segs = seq.plan_sequence(10, "job")
        self.assertEqual(len(segs), 2)
        self.assertAlmostEqual(sum(s.duration for s in segs), 10.0)
        self.assertEqual(len({s.clip.path for s in segs}), 2)

    def test_avoid_adjacent_when_looping(self):
        clips = [clip("a", 5), clip("b", 5)]
        for seed in range(20):
            seq = _SequencePlanner(clips, "normal", loop=True, avoid_adjacent=True, global_usage=None, rng=random.Random(seed))
            seq.new_job()
            names = [s.clip.path for s in seq.plan_sequence(60, "job")]
            for x, y in zip(names, names[1:]):
                self.assertNotEqual(x, y, f"seed {seed}: {names}")

    def test_single_clip_adjacent_allowed(self):
        seq = _SequencePlanner([clip("only", 3)], "normal", loop=True, avoid_adjacent=True, global_usage=None, rng=random.Random(1))
        seq.new_job()
        segs = seq.plan_sequence(7, "job")
        self.assertEqual([s.duration for s in segs], [3, 3, 1])
        self.assertTrue(all(s.clip.path == "C:/clips/only.mp4" for s in segs))

    def test_unique_uses_whole_pool_before_repeat(self):
        clips = [clip(f"c{i}", 5) for i in range(5)]
        seq = _SequencePlanner(clips, "unique", loop=True, avoid_adjacent=True, global_usage=None, rng=random.Random(7))
        seq.new_job()
        all_paths = [s.clip.path for s in seq.plan_sequence(15, "job1")]   # 3 clip đầu của vòng batch
        seq.new_job()
        all_paths += [s.clip.path for s in seq.plan_sequence(15, "job2")]  # 2 clip còn lại + 1 clip vòng mới
        seq.new_job()
        all_paths += [s.clip.path for s in seq.plan_sequence(20, "job3")]  # 4 clip tiếp theo
        self.assertEqual(len(all_paths), 10)
        self.assertEqual(set(all_paths[:5]), {c.path for c in clips})      # đủ 5 clip trước khi lặp
        self.assertEqual(set(all_paths[5:10]), {c.path for c in clips})    # vòng kế tiếp cũng đủ 5 clip

    def test_unique_no_loop(self):
        clips = [clip(f"c{i}", 5) for i in range(3)]
        seq = _SequencePlanner(clips, "unique", loop=False, avoid_adjacent=True, global_usage=None, rng=random.Random(1))
        seq.new_job()
        with self.assertRaises(PlanError):
            seq.plan_sequence(20, "job")

    def test_smart_prefers_least_used(self):
        clips = [clip("a", 5), clip("b", 5), clip("c", 5)]
        usage = {"C:/clips/a.mp4": 10, "C:/clips/b.mp4": 5, "C:/clips/c.mp4": 0}
        seq = _SequencePlanner(clips, "smart", loop=True, avoid_adjacent=True, global_usage=usage, rng=random.Random(2))
        seq.new_job()
        names = [s.clip.path for s in seq.plan_sequence(150, "job")]     # 30 lượt
        counts = {n: names.count(n) for n in set(names)}
        self.assertEqual(len(counts), 3)
        for a, b in zip(names, names[1:]):
            self.assertNotEqual(a, b)                                   # không lặp liền kề
        self.assertEqual(sum(seq.delta.values()), 30)
        # tổng lượt dùng (cũ + mới) được cân bằng: a cũ 10 -> +5, b cũ 5 -> +10, c cũ 0 -> +15 = 15 mỗi clip
        totals = {p: usage[p] + counts.get(p, 0) for p in usage}
        self.assertLessEqual(max(totals.values()) - min(totals.values()), 1, totals)
        self.assertEqual(counts["C:/clips/a.mp4"], 5)
        self.assertEqual(counts["C:/clips/b.mp4"], 10)
        self.assertEqual(counts["C:/clips/c.mp4"], 15)

    def test_smart_no_loop_uses_each_clip_once(self):
        clips = [clip(f"c{i}", 4) for i in range(3)]
        seq = _SequencePlanner(clips, "smart", loop=False, avoid_adjacent=True, global_usage=None, rng=random.Random(4))
        seq.new_job()
        segs = seq.plan_sequence(12, "job")
        self.assertEqual(len({s.clip.path for s in segs}), 3)
        seq.new_job()
        with self.assertRaises(PlanError):
            seq.plan_sequence(8, "job2")

    def test_smart_ignores_global_without_save_usage_via_plan_batch(self):
        clips = [clip("a", 10), clip("b", 10)]
        specs = build_job_specs(base_settings(use_music=False, naming_mode="number", no_music_count=1,
                                              custom_h=0, custom_m=0, custom_s=10, random_mode="smart",
                                              save_usage=False), [], tempfile.gettempdir())
        batch = plan_batch(specs, clips, base_settings(random_mode="smart", save_usage=True),
                           usage_counts={"C:/clips/a.mp4": 100})
        self.assertEqual(batch.jobs[0].segments[0].clip.path, "C:/clips/b.mp4")  # ưu tiên clip ít dùng
        # save_usage=False: bỏ qua usage toàn cục -> chọn ngẫu nhiên đều, không luôn né clip 'a'
        picks = set()
        for seed in range(24):
            b = plan_batch(specs, clips, base_settings(random_mode="smart", save_usage=False),
                           usage_counts={"C:/clips/a.mp4": 100}, rng=random.Random(seed))
            picks.add(b.jobs[0].segments[0].clip.path)
        self.assertEqual(picks, {"C:/clips/a.mp4", "C:/clips/b.mp4"})

    def test_plan_batch_duration_cut_last_clip(self):
        clips = [clip("a", 5), clip("b", 6), clip("c", 4)]
        s = base_settings(use_music=False, custom_h=0, custom_m=0, custom_s=12, naming_mode="number", no_music_count=1,
                          random_mode="normal", loop_when_empty=False)
        specs = build_job_specs(s, [], tempfile.gettempdir())
        for seed in range(5):
            batch = plan_batch(specs, clips, s, rng=random.Random(seed))
            segs = batch.jobs[0].segments
            self.assertAlmostEqual(sum(x.duration for x in segs), 12.0, places=2)
            self.assertEqual(len(segs), 3)                          # mọi thứ tự: 2 clip đầu < 12s, 3 clip > 12s
            for x in segs[:-1]:
                self.assertEqual(x.duration, x.clip.duration)       # clip không phải cuối giữ nguyên
            self.assertLess(segs[-1].duration, segs[-1].clip.duration)  # clip cuối bị cắt

    def test_plan_batch_errors(self):
        specs = build_job_specs(base_settings(use_music=False, custom_h=0, custom_m=0, custom_s=10,
                                              naming_mode="number", no_music_count=1), [], tempfile.gettempdir())
        with self.assertRaises(PlanError):
            plan_batch(specs, [], base_settings())
        with self.assertRaises(PlanError):
            plan_batch([], [clip("a")], base_settings())


class TestImagesAndEffects(unittest.TestCase):
    def test_image_segments_use_image_duration(self):
        seq = _SequencePlanner([image("only")], "normal", loop=True, avoid_adjacent=True,
                               global_usage=None, rng=random.Random(1), image_duration=2.5)
        seq.new_job()
        segs = seq.plan_sequence(7.0, "job")
        self.assertEqual([round(s.duration, 3) for s in segs], [2.5, 2.5, 2.0])
        self.assertTrue(all(s.clip.is_image for s in segs))
        self.assertAlmostEqual(sum(s.duration for s in segs), 7.0)

    def test_image_only_batch_no_music(self):
        clips = [image("p1"), image("p2")]
        s = base_settings(use_music=False, naming_mode="number", no_music_count=2, custom_h=0, custom_m=0,
                          custom_s=6, random_mode="normal", loop_when_empty=True, image_duration=2.0)
        specs = build_job_specs(s, [], tempfile.gettempdir())
        batch = plan_batch(specs, clips, s, rng=random.Random(5))
        self.assertEqual(len(batch.jobs), 2)
        for job in batch.jobs:
            self.assertAlmostEqual(sum(x.duration for x in job.segments), 6.0, places=2)
            self.assertEqual(len(job.segments), 3)              # 3 ảnh × 2s
            self.assertTrue(all(x.clip.is_image for x in job.segments))
            self.assertTrue(all(x.duration == 2.0 for x in job.segments))
        self.assertEqual(set(batch.usage_delta), {c.path for c in clips})

    def test_mixed_video_and_image(self):
        clips = [clip("v", 5), image("p")]
        s = base_settings(use_music=False, naming_mode="number", no_music_count=1, custom_h=0, custom_m=0,
                          custom_s=9, random_mode="normal", loop_when_empty=True, image_duration=2.0)
        specs = build_job_specs(s, [], tempfile.gettempdir())
        seen_img = seen_vid = False
        for seed in range(30):
            batch = plan_batch(specs, clips, s, rng=random.Random(seed))
            segs = batch.jobs[0].segments
            self.assertAlmostEqual(sum(x.duration for x in segs), 9.0, places=2)
            for x in segs:
                if x.clip.is_image:
                    seen_img = True
                    self.assertLessEqual(x.duration, 2.0 + 1e-6)
                else:
                    seen_vid = True
                    self.assertLessEqual(x.duration, 5.0 + 1e-6)
        self.assertTrue(seen_img and seen_vid)

    def test_image_only_without_loop_errors_when_not_enough(self):
        clips = [image("p1")]
        s = base_settings(use_music=False, naming_mode="number", no_music_count=1, custom_h=0, custom_m=0,
                          custom_s=8, loop_when_empty=False, image_duration=3.0)
        specs = build_job_specs(s, [], tempfile.gettempdir())
        with self.assertRaises(PlanError):
            plan_batch(specs, clips, s)

    def test_image_duration_invalid_falls_back(self):
        clips = [image("p")]
        base = base_settings(use_music=False, naming_mode="number", no_music_count=1, custom_h=0, custom_m=0,
                             custom_s=10, loop_when_empty=True)
        specs = build_job_specs(base, [], tempfile.gettempdir())
        batch = plan_batch(specs, clips, dict(base, image_duration="abc"))
        self.assertEqual(batch.jobs[0].segments[0].duration, config.IMAGE_DURATION_DEFAULT)
        batch = plan_batch(specs, clips, dict(base, image_duration=-5))
        self.assertEqual(batch.jobs[0].segments[0].duration, config.IMAGE_DURATION_MIN)

    def test_batch_carries_normalized_effects_per_job(self):
        clips = [clip("a", 10)]
        s = base_settings(use_music=False, naming_mode="number", no_music_count=2, custom_h=0, custom_m=0,
                          custom_s=4, effects={"grayscale": True, "fade_in": 99, "brightness": "15"})
        specs = build_job_specs(s, [], tempfile.gettempdir())
        batch = plan_batch(specs, clips, s)
        self.assertEqual(len(batch.jobs), 2)
        for job in batch.jobs:
            self.assertIs(job.effects["grayscale"], True)
            self.assertEqual(job.effects["fade_in"], 5.0)
            self.assertEqual(job.effects["brightness"], 15)
            self.assertEqual(job.effects["border"], 0)
        # mỗi job có bản sao riêng, sửa job này không ảnh hưởng job kia / settings
        batch.jobs[0].effects["sepia"] = True
        self.assertFalse(batch.jobs[1].effects["sepia"])
        self.assertFalse(s["effects"].get("sepia", False))

    def test_batch_without_effects_uses_default(self):
        clips = [clip("a", 10)]
        s = base_settings(use_music=False, naming_mode="number", no_music_count=1, custom_h=0, custom_m=0,
                          custom_s=4)
        s.pop("effects", None)
        specs = build_job_specs(s, [], tempfile.gettempdir())
        batch = plan_batch(specs, clips, s)
        self.assertEqual(batch.jobs[0].effects, config.DEFAULT_SETTINGS["effects"])



class TestPairMode(unittest.TestCase):
    @staticmethod
    def _img(name):
        from vidmix.ffmpeg_tools import MediaInfo
        return MediaInfo(path=name, has_video=True, width=100, height=100, is_image=True)

    @staticmethod
    def _aud(name, d=60.0):
        from vidmix.ffmpeg_tools import MediaInfo
        return MediaInfo(path=name, duration=d, has_audio=True)

    @staticmethod
    def _row(image="", music="", name=""):
        return {"image": image, "music": music, "name": name, "motion": "", "overlay": "", "opacity": ""}

    def test_hundred_rows_follow_added_order(self):
        from vidmix import planner
        imgs = [f"k{i}.jpg" for i in range(100, 0, -1)]
        auds = [f"s{i}.mp3" for i in range(1, 101)]
        rows = planner.sync_pair_rows([], imgs, auds)
        self.assertEqual([(r["image"], r["music"]) for r in rows], list(zip(imgs, auds)))
        self.assertEqual(planner.sync_pair_rows(rows, imgs, auds), rows)       # chạy lại không xáo trộn

    def test_same_stem_first_then_top_down(self):
        from vidmix import planner
        rows = planner.sync_pair_rows([], ["a.jpg", "love.png", "z.jpg"], ["Love.mp3", "b.mp3"])
        self.assertEqual(rows, [self._row("a.jpg", "b.mp3"), self._row("love.png", "Love.mp3"), self._row("z.jpg")])

    def test_keep_images_replace_songs_next_day(self):
        from vidmix import planner
        rows = [self._row("k1.jpg", "old1.mp3", "Tên cũ 1"), self._row("k2.jpg", "old2.mp3", "Tên cũ 2")]
        stash = {}
        rows = planner.sync_pair_rows(rows, ["k1.jpg", "k2.jpg"], [], stash)
        self.assertEqual(rows, [self._row("k1.jpg"), self._row("k2.jpg")])     # tên cũ không dính sang bài mới
        new = planner.sync_pair_rows(rows, ["k1.jpg", "k2.jpg"], ["n1.mp3", "n2.mp3"], stash)
        self.assertEqual(new, [self._row("k1.jpg", "n1.mp3"), self._row("k2.jpg", "n2.mp3")])
        back = planner.sync_pair_rows(rows, ["k1.jpg", "k2.jpg"], ["old1.mp3", "old2.mp3"], stash)
        self.assertEqual([r["name"] for r in back], ["Tên cũ 1", "Tên cũ 2"])  # tích lại bài cũ thì tên trở lại

    def test_names_first_then_files(self):
        from vidmix import planner
        rows = [self._row(name="A"), self._row(name="B")]
        rows = planner.sync_pair_rows(rows, ["1.jpg", "2.jpg"], ["x.mp3", "y.mp3"])
        self.assertEqual(rows, [self._row("1.jpg", "x.mp3", "A"), self._row("2.jpg", "y.mp3", "B")])

    def test_name_problems(self):
        from vidmix import planner
        full = [self._row(f"{i}.jpg", f"{i}.mp3") for i in range(4)]
        self.assertEqual(planner.pair_name_problems(full), {})
        for r, n in zip(full, ("Jazz?", "", "jazz_", "Blues")):
            r["name"] = n
        self.assertEqual(sorted(planner.pair_name_problems(full)), [0, 1, 2])

    def test_motion_kept_and_spread(self):
        from vidmix import planner
        row = {**self._row("a.jpg", "a.mp3", "A"), "motion": "drift"}
        self.assertEqual(planner.sync_pair_rows([row], ["a.jpg"], ["b.mp3"])[0]["motion"], "drift")
        got = planner.spread_motions(50, ["drift", "breath", "zoom_in"])
        self.assertEqual({got.count(k) for k in set(got)}, {16, 17})
        self.assertTrue(all(a != b for a, b in zip(got, got[1:])))
        self.assertEqual(config.motion_pool({"image_motion": "random_set", "image_motion_set": ["shake"]}), ["shake"])
        self.assertEqual(len(config.motion_pool({"image_motion": "none"})), len(config.IMAGE_MOTION_KINDS))

    def test_unset_motion_is_random_but_stable(self):
        from vidmix import planner
        rows = [self._row(f"{i}.jpg") for i in range(60)]
        for common in ("none", "random"):
            got = [planner.row_motion(r, {"image_motion": common}) for r in rows]
            self.assertEqual(got, [planner.row_motion(r, {"image_motion": common}) for r in rows])
            self.assertGreater(len({k for k, _n in got}), 6)
            self.assertEqual({n for _k, n in got}, {"ngẫu nhiên"})
        self.assertEqual(planner.row_motion(rows[0], {"image_motion": "drift"}), ("drift", "theo chung"))
        self.assertEqual(planner.row_motion({**rows[0], "motion": "none"}, {}), ("none", ""))
        some = {"image_motion": "random_set", "image_motion_set": ["breath", "shake"]}
        self.assertEqual({planner.row_motion(r, some)[0] for r in rows}, {"breath", "shake"})

    def test_row_overlay_over_common(self):
        from vidmix import planner
        common = {"overlay": "snow", "overlay_opacity": 50, "grain": True}
        f = planner.row_effects(self._row(), common)
        self.assertEqual((f["overlay"], f["overlay_opacity"], f["grain"]), ("snow", 50, True))
        f = planner.row_effects({**self._row(), "overlay": "none"}, common)
        self.assertEqual((f["overlay"], f["grain"]), ("none", True))
        f = planner.row_effects({**self._row(), "overlay": "file:C:/x.mov", "opacity": "40"}, {})
        self.assertEqual((f["overlay"], f["overlay_file"], f["overlay_opacity"]), ("custom", "C:/x.mov", 40))

    def test_autosort_repairs_untouched_and_moves_whole_rows(self):
        from vidmix import planner
        # thêm nhạc trước, ảnh thêm làm 2 lần lộn xộn -> vẫn ghép 1–1
        music = [f"Bài {i}.mp3" for i in range(1, 5)]
        rows = planner.sort_pair_rows(planner.sync_pair_rows([], [], music), False)
        rows = planner.sort_pair_rows(planner.sync_pair_rows(rows, ["k10.jpg", "k2.jpg"], music), False)
        rows = planner.sort_pair_rows(planner.sync_pair_rows(rows, ["k10.jpg", "k2.jpg", "k1.jpg", "k3.jpg"], music), False)
        self.assertEqual([(r["image"], r["music"]) for r in rows],
                         [("k1.jpg", "Bài 1.mp3"), ("k2.jpg", "Bài 2.mp3"), ("k3.jpg", "Bài 3.mp3"), ("k10.jpg", "Bài 4.mp3")])
        # đã đặt tên / đổi tay -> dòng đi nguyên khối
        own = [self._row("b.jpg", "x.mp3", "Tên B"), self._row(name="chỉ tên"), self._row("a.jpg", "y.mp3", "Tên A")]
        self.assertEqual(planner.sort_pair_rows(own, False), [own[2], own[0], own[1]])
        pair = [self._row("b.jpg", "a.mp3"), self._row("a.jpg", "b.mp3")]
        self.assertEqual(planner.sort_pair_rows(pair, True), [pair[1], pair[0]])

    def test_names_find_their_files(self):
        import unicodedata
        from vidmix import planner
        rows = [self._row("d/Đêm Mưa.jpg", "1.mp3"), self._row("d/x.png", "d/Blue Moon_ part 2.mp3"), self._row("d/z.jpg", "3.mp3")]
        names = ["blue moon: part 2", "Lạ", unicodedata.normalize("NFD", "đêm  mưa.mp4"), ""]
        got, hit, left = planner.assign_names(rows, names)
        self.assertEqual((hit, left), (2, ["Lạ"]))
        self.assertEqual([r["name"] for r in got], [names[2], names[0], ""])
        self.assertEqual(rows[0]["name"], "")       # không sửa bảng gốc

    def test_move_rows(self):
        from vidmix import planner
        rows = list("abcde")
        self.assertEqual(planner.move_rows(rows, [3, 4], 1), (list("adebc"), 1))
        self.assertEqual(planner.move_rows(rows, [0], 5), (list("bcdea"), 4))
        self.assertEqual(planner.move_rows(rows, [1], 2), (rows, 1))

    def test_request_order(self):
        import os
        from vidmix import planner
        d = os.path.abspath("kho")
        f = [os.path.join(d, n) for n in ("b10.jpg", "b2.jpg", "a.jpg")]
        got = planner.in_request_order([self._img(p) for p in (f[2], f[0], f[1])], f)
        self.assertEqual([m.path for m in got], f)
        got = planner.in_request_order([self._img(p) for p in f], [d])
        self.assertEqual([os.path.basename(m.path) for m in got], ["a.jpg", "b2.jpg", "b10.jpg"])

    def test_paste_from_spreadsheet(self):
        from vidmix.ui_pairs import parse_pasted_names as parse
        self.assertEqual(parse("Một\r\n\r\nBa\r\n"), ["Một", "", "Ba"])        # giữ dòng trống ở giữa
        self.assertEqual(parse("Tên A\tghi chú\nTên B\tx"), ["Tên A", "Tên B"])
        self.assertEqual(parse('"Dòng 1\nxuống ô"\tz\nHai'), ["Dòng 1 xuống ô", "Hai"])
        self.assertEqual(len(parse('"Mở ngoặc\nHai\nBa')), 3)
        self.assertEqual(parse(" \n"), [])

    def test_short_clip_loops_alone(self):
        from vidmix import planner
        from vidmix.ffmpeg_tools import MediaInfo
        clip = MediaInfo(path="c.mp4", duration=4.0, has_video=True)
        s = dict(config.DEFAULT_SETTINGS, build_mode="pair")
        specs = planner.build_job_specs(s, [self._aud("x.mp3", 10.0)], "out")
        job = planner.plan_pairs(specs, [(clip, self._aud("x.mp3", 10.0))], s).jobs[0]
        self.assertEqual([x.duration for x in job.segments], [4.0, 4.0, 2.0])

    def test_mix_stays_default(self):
        from vidmix import planner
        self.assertFalse(planner.pair_mode(config.DEFAULT_SETTINGS))
        self.assertFalse(planner.pair_mode({"build_mode": "pair", "use_music": False}))


if __name__ == "__main__":
    unittest.main()
