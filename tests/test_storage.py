"""Kiểm thử đơn vị cho lưu trữ (settings, preset, lịch sử, usage, xuất/nhập cấu hình) và tiện ích."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from vidmix import config, storage
from vidmix.util import fmt_bytes, fmt_duration, read_json, sanitize_filename, write_json


class TempDataDir(unittest.TestCase):
    """Chuyển toàn bộ đường dẫn dữ liệu sang thư mục tạm cho mỗi test."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="vidmix_storage_"))
        self._orig = {}
        for name in ("DATA_DIR", "CACHE_DIR", "LOG_DIR", "SETTINGS_FILE", "PRESETS_FILE",
                     "HISTORY_FILE", "USAGE_FILE", "PROBE_CACHE_FILE"):
            self._orig[name] = getattr(config, name)
        config.DATA_DIR = self.tmp
        config.CACHE_DIR = self.tmp / "cache"
        config.LOG_DIR = self.tmp / "logs"
        config.SETTINGS_FILE = self.tmp / "settings.json"
        config.PRESETS_FILE = self.tmp / "presets.json"
        config.HISTORY_FILE = self.tmp / "history.json"
        config.USAGE_FILE = self.tmp / "usage.json"
        config.PROBE_CACHE_FILE = self.tmp / "probe_cache.json"

    def tearDown(self) -> None:
        for name, val in self._orig.items():
            setattr(config, name, val)
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestSettings(TempDataDir):
    def test_defaults_when_missing(self):
        s = storage.load_settings()
        self.assertEqual(s["theme"], "dark")
        self.assertEqual(s["accent"], "emerald")
        self.assertEqual(s["resolution"], "1080p")
        self.assertEqual(s["fps"], "30")
        self.assertEqual(s["method"], "auto")
        self.assertTrue(s["use_music"])
        self.assertFalse(s["keep_original_audio"])
        self.assertEqual(set(s.keys()), set(config.DEFAULT_SETTINGS.keys()))

    def test_roundtrip_and_types(self):
        s = storage.load_settings()
        s["theme"] = "light"
        s["accent"] = "violet"
        s["keep_original_audio"] = True
        s["resolution"] = "720p"
        s["music_items"] = [{"path": "C:/m/1.mp3", "checked": False}]
        s["source_files"] = ["C:/v/1.mp4"]
        storage.save_settings(s)
        self.assertTrue(config.SETTINGS_FILE.is_file())
        loaded = storage.load_settings()
        self.assertEqual(loaded["theme"], "light")
        self.assertEqual(loaded["accent"], "violet")
        self.assertIs(loaded["keep_original_audio"], True)
        self.assertEqual(loaded["music_items"], [{"path": "C:/m/1.mp3", "checked": False}])
        self.assertEqual(loaded["source_files"], ["C:/v/1.mp4"])
        # không làm thay đổi dict gốc khi nạp
        loaded["source_files"].append("x")
        self.assertEqual(len(s["source_files"]), 1)

    def test_invalid_values_are_repaired(self):
        bad = {
            "theme": "neon", "accent": "pink", "duration_mode": "forever", "naming_mode": "xyz",
            "random_mode": "weird", "method": "quantum", "gpu_encoder": "vulkan", "resolution": "4320p",
            "fps": "144", "aspect": "stretch", "custom_short": "repeat", "custom_h": 99, "custom_m": -5,
            "custom_s": 120, "versions": 0, "no_music_count": 99999, "original_volume": 500,
            "music_volume": -10, "unknown_key": 1, "custom_h_bad_type": "abc",
        }
        config.SETTINGS_FILE.write_text(json.dumps(bad), encoding="utf-8")
        s = storage.load_settings()
        self.assertEqual(s["theme"], "dark")
        self.assertEqual(s["accent"], "emerald")
        self.assertEqual(s["duration_mode"], "music")
        self.assertEqual(s["naming_mode"], "number")
        self.assertEqual(s["random_mode"], "normal")
        self.assertEqual(s["method"], "auto")
        self.assertEqual(s["gpu_encoder"], "auto")
        self.assertEqual(s["resolution"], "1080p")
        self.assertEqual(s["fps"], "30")
        self.assertEqual(s["aspect"], "letterbox")
        self.assertEqual(s["custom_short"], "loop")
        self.assertEqual(s["custom_h"], 24)
        self.assertEqual(s["custom_m"], 0)
        self.assertEqual(s["custom_s"], 59)
        self.assertEqual(s["versions"], 1)
        self.assertEqual(s["no_music_count"], 5000)
        self.assertEqual(s["original_volume"], 200)
        self.assertEqual(s["music_volume"], 0)
        self.assertNotIn("unknown_key", s)
        # sai kiểu dữ liệu -> về mặc định; fps dạng số vẫn hợp lệ và được chuyển thành chuỗi
        config.SETTINGS_FILE.write_text(json.dumps(
            {"fps": 60, "versions": "abc", "original_volume": None, "prefix": 123, "use_music": 0}),
            encoding="utf-8")
        s2 = storage.load_settings()
        self.assertEqual(s2["fps"], "60")
        self.assertEqual(s2["versions"], 1)
        self.assertEqual(s2["original_volume"], 100)
        self.assertEqual(s2["prefix"], "123")
        self.assertIs(s2["use_music"], False)

    def test_image_and_effect_settings_validation(self):
        s = storage.load_settings()
        self.assertEqual(s["image_duration"], config.IMAGE_DURATION_DEFAULT)
        self.assertEqual(s["image_motion"], "random")
        self.assertEqual(s["effects"], config.DEFAULT_SETTINGS["effects"])
        # giá trị lạ bị giới hạn / sửa về mặc định
        config.SETTINGS_FILE.write_text(json.dumps({
            "image_duration": 999, "image_zoom": 1,   # cài đặt bản cũ
            "effects": {"fade_in": 99, "fade_out": -2, "brightness": 500, "contrast": -500,
                        "saturation": 1000, "border": 999, "grayscale": "yes", "sepia": 0,
                        "mirror": "true", "vignette": "no", "sharpen": 1, "grain": False, "lạ": 1},
        }), encoding="utf-8")
        s = storage.load_settings()
        self.assertEqual(s["image_duration"], config.IMAGE_DURATION_MAX)
        self.assertEqual(s["image_motion"], "zoom_in")
        e = s["effects"]
        self.assertEqual(e["fade_in"], 5.0)
        self.assertEqual(e["fade_out"], 0.0)
        self.assertEqual(e["brightness"], 50)
        self.assertEqual(e["contrast"], -50)
        self.assertEqual(e["saturation"], 100)
        self.assertEqual(e["border"], 40)
        self.assertIs(e["grayscale"], True)
        self.assertIs(e["sepia"], False)
        self.assertIs(e["mirror"], True)
        self.assertIs(e["vignette"], False)
        self.assertIs(e["sharpen"], True)
        self.assertIs(e["grain"], False)
        self.assertNotIn("lạ", e)
        # kiểu sai -> mặc định
        config.SETTINGS_FILE.write_text(json.dumps(
            {"image_duration": "abc", "effects": "hỏng", "image_zoom": 0}), encoding="utf-8")
        s = storage.load_settings()
        self.assertEqual(s["image_duration"], config.IMAGE_DURATION_DEFAULT)
        self.assertEqual(s["effects"], config.DEFAULT_SETTINGS["effects"])
        self.assertEqual(s["image_motion"], "random")
        # giá trị hợp lệ được giữ nguyên và ghi/đọc lại ổn định
        s["image_duration"] = 4.5
        s["image_motion"] = "random"
        s["effects"]["grayscale"] = True
        s["effects"]["fade_in"] = 1.25
        storage.save_settings(s)
        loaded = storage.load_settings()
        self.assertEqual(loaded["image_duration"], 4.5)
        self.assertEqual(loaded["image_motion"], "random")
        self.assertIs(loaded["effects"]["grayscale"], True)
        self.assertEqual(loaded["effects"]["fade_in"], 1.25)

    def test_corrupted_file_falls_back_to_defaults(self):
        config.SETTINGS_FILE.write_text("{not json", encoding="utf-8")
        s = storage.load_settings()
        self.assertEqual(s["theme"], "dark")
        config.SETTINGS_FILE.write_text("[1, 2, 3]", encoding="utf-8")
        self.assertEqual(storage.load_settings()["method"], "auto")


class TestPresetsHistoryUsage(TempDataDir):
    def test_presets_roundtrip(self):
        self.assertEqual(storage.load_presets(), [])
        s = storage.load_settings()
        s.update(theme="light", accent="rose", output_dir="D:/out", source_files=["a.mp4"],
                 music_items=[{"path": "b.mp3", "checked": True}], selected_music=["b.mp3"],
                 prefix="[K]", notify_on_finish=False, versions=3, random_mode="smart",
                 image_duration=2.5, image_motion="zoom_in")
        s["effects"]["grayscale"] = True
        s["effects"]["border"] = 6
        snap = storage.settings_snapshot_for_preset(s)
        for key in ("theme", "accent", "output_dir", "source_files", "music_items", "selected_music",
                    "window_geometry", "notify_on_finish"):
            self.assertNotIn(key, snap)
        self.assertEqual(snap["prefix"], "[K]")
        self.assertEqual(snap["versions"], 3)
        self.assertEqual(snap["random_mode"], "smart")
        self.assertEqual(snap["image_duration"], 2.5)
        self.assertEqual(snap["image_motion"], "zoom_in")
        self.assertIs(snap["effects"]["grayscale"], True)
        self.assertEqual(snap["effects"]["border"], 6)
        # không ảnh hưởng settings gốc (deepcopy cả dict hiệu ứng)
        snap["versions"] = 99
        snap["effects"]["border"] = 1
        self.assertEqual(s["versions"], 3)
        self.assertEqual(s["effects"]["border"], 6)

        storage.save_presets([{"name": "Kênh A", "settings": snap, "created": "2026-01-01T00:00:00"},
                              {"bad": True}, "rác", {"name": "Thiếu settings"}])
        loaded = storage.load_presets()
        self.assertEqual([p["name"] for p in loaded], ["Kênh A"])
        config.PRESETS_FILE.write_text("oops", encoding="utf-8")
        self.assertEqual(storage.load_presets(), [])

    def test_history_add_limit_clear(self):
        self.assertEqual(storage.load_history(), [])
        for i in range(storage.MAX_HISTORY + 12):
            storage.add_history([{"name": f"v{i}.mp4", "path": f"C:/out/v{i}.mp4"}])
        h = storage.load_history()
        self.assertEqual(len(h), storage.MAX_HISTORY)
        self.assertEqual(h[0]["name"], f"v{storage.MAX_HISTORY + 11}.mp4")   # mới nhất ở đầu
        self.assertEqual(h[-1]["name"], "v12.mp4")
        storage.add_history([{"name": "x.mp4", "path": "C:/out/x.mp4"}])
        self.assertEqual(storage.load_history()[0]["name"], "x.mp4")
        storage.clear_history()
        self.assertEqual(storage.load_history(), [])
        # bản ghi thiếu đường dẫn bị bỏ qua
        config.HISTORY_FILE.write_text(json.dumps([{"name": "no path"}, {"path": "C:/ok.mp4"}]), encoding="utf-8")
        self.assertEqual(storage.load_history(), [{"path": "C:/ok.mp4"}])

    def test_usage_merge_reset(self):
        self.assertEqual(storage.load_usage(), {})
        storage.merge_usage({"C:/a.mp4": 2, "C:/b.mp4": 1})
        storage.merge_usage({"C:/a.mp4": 3})
        self.assertEqual(storage.load_usage(), {"C:/a.mp4": 5, "C:/b.mp4": 1})
        doc = json.loads(config.USAGE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(doc["counts"]["C:/a.mp4"], 5)
        self.assertIn("updated", doc)
        storage.save_usage({"C:/x.mp4": 7})
        self.assertEqual(storage.load_usage(), {"C:/x.mp4": 7})
        storage.reset_usage()
        self.assertEqual(storage.load_usage(), {})
        config.USAGE_FILE.write_text(json.dumps({"counts": {"a": "3", "b": "bad", "c": None}}), encoding="utf-8")
        self.assertEqual(storage.load_usage(), {"a": 3})
        config.USAGE_FILE.write_text(json.dumps({"counts": [1, 2]}), encoding="utf-8")
        self.assertEqual(storage.load_usage(), {})

    def test_export_import_config(self):
        s = storage.load_settings()
        s.update(theme="light", prefix="[P] ", versions=4, resolution="720p", output_dir="D:/out")
        storage.save_presets([{"name": "P1", "settings": {"prefix": "x"}}])
        out = self.tmp / "cfg.json"
        storage.export_config(str(out), s)
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(doc["app"], config.APP_NAME)
        self.assertEqual(doc["version"], config.VERSION)
        self.assertEqual(doc["settings"]["prefix"], "[P] ")
        self.assertEqual([p["name"] for p in doc["presets"]], ["P1"])

        new_settings, presets = storage.import_config(str(out))
        self.assertEqual(new_settings["theme"], "light")
        self.assertEqual(new_settings["versions"], 4)
        self.assertEqual(new_settings["prefix"], "[P] ")
        self.assertEqual([p["name"] for p in presets], ["P1"])
        # khóa lạ bị bỏ, giá trị sai được sửa
        out.write_text(json.dumps({"settings": {"theme": "abc", "versions": 999, "hack": 1},
                                   "presets": [{"name": "ok", "settings": {}}, {"bad": 1}]}), encoding="utf-8")
        ns, ps = storage.import_config(str(out))
        self.assertEqual(ns["theme"], "dark")
        self.assertEqual(ns["versions"], 100)
        self.assertNotIn("hack", ns)
        self.assertEqual([p["name"] for p in ps], ["ok"])
        # hiệu ứng / ảnh được chuẩn hóa khi nhập cấu hình
        out.write_text(json.dumps({"settings": {"effects": {"border": 999, "mirror": True},
                                                "image_duration": 0.01, "image_zoom": True},
                                   "presets": []}), encoding="utf-8")
        ns, _ps = storage.import_config(str(out))
        self.assertEqual(ns["effects"]["border"], 40)
        self.assertIs(ns["effects"]["mirror"], True)
        self.assertEqual(ns["image_duration"], config.IMAGE_DURATION_MIN)
        self.assertEqual(ns["image_motion"], "zoom_in")
        # file không hợp lệ
        for bad in ("not json", "[]", json.dumps({"no_settings": {}}), json.dumps({"settings": []})):
            out.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                storage.import_config(str(out))
        with self.assertRaises(ValueError):
            storage.import_config(str(self.tmp / "missing.json"))


class TestUtil(unittest.TestCase):
    def test_fmt_duration(self):
        self.assertEqual(fmt_duration(0), "0:00")
        self.assertEqual(fmt_duration(-5), "0:00")
        self.assertEqual(fmt_duration(9.4), "0:09")
        self.assertEqual(fmt_duration(59.6), "1:00")
        self.assertEqual(fmt_duration(61), "1:01")
        self.assertEqual(fmt_duration(3600), "1:00:00")
        self.assertEqual(fmt_duration(3661.2), "1:01:01")
        self.assertEqual(fmt_duration(24 * 3600), "24:00:00")
        self.assertEqual(fmt_duration("x"), "0:00")
        self.assertEqual(fmt_duration(None), "0:00")

    def test_fmt_bytes(self):
        self.assertEqual(fmt_bytes(0), "0 B")
        self.assertEqual(fmt_bytes(999), "999 B")
        self.assertEqual(fmt_bytes(1024), "1.0 KB")
        self.assertEqual(fmt_bytes(1024 ** 2 * 2.5), "2.5 MB")
        self.assertEqual(fmt_bytes(1024 ** 3), "1.0 GB")

    def test_sanitize_edges(self):
        self.assertEqual(sanitize_filename(""), "Video")
        self.assertEqual(sanitize_filename("   "), "Video")
        self.assertEqual(sanitize_filename("..."), "Video")
        self.assertEqual(sanitize_filename("tên. "), "tên")
        self.assertEqual(sanitize_filename("com1.txt"), "_com1.txt")
        self.assertEqual(sanitize_filename("CON"), "_CON")
        self.assertEqual(sanitize_filename("CONSOLE"), "CONSOLE")
        self.assertEqual(sanitize_filename("a\tb\nc"), "a_b_c")
        self.assertEqual(sanitize_filename("Live - 2026 (Final) [Remix]"), "Live - 2026 (Final) [Remix]")

    def test_json_atomic(self):
        d = Path(tempfile.mkdtemp(prefix="vidmix_json_"))
        try:
            p = d / "sub" / "x.json"
            write_json(p, {"a": "Tiếng Việt", "b": [1, 2]})
            self.assertEqual(read_json(p, None), {"a": "Tiếng Việt", "b": [1, 2]})
            self.assertEqual(list((p.parent).glob("*.tmp")), [])
            p.write_text("{broken", encoding="utf-8")
            self.assertEqual(read_json(p, {"default": True}), {"default": True})
            self.assertIsNone(read_json(d / "missing.json", None))
        finally:
            shutil.rmtree(d, ignore_errors=True)



class TestProbeCacheThreads(unittest.TestCase):
    def test_two_scans_share_cache(self):
        import threading
        from vidmix.ffmpeg_tools import MediaInfo, ProbeCache
        with tempfile.TemporaryDirectory() as d:
            files = []
            for i in range(400):
                f = os.path.join(d, f"{i}.mp3")
                Path(f).write_text("x")
                files.append(f)
            cache = ProbeCache(Path(d) / "cache.json")
            errors = []

            def work(part):
                try:
                    for n, f in enumerate(part):
                        cache.put(f, MediaInfo(path=f, duration=1.0))
                        if n % 5 == 0:
                            cache.save()
                    cache.save()
                except Exception as e:  # noqa: BLE001
                    errors.append(e)
            ts = [threading.Thread(target=work, args=(files[k::2],)) for k in range(2)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(errors, [])
            self.assertEqual(len(ProbeCache(Path(d) / "cache.json").entries), 400)


class TestFrameSize(unittest.TestCase):
    def test_ratios_custom_and_original(self):
        def size(ratio, res="1080p", **kw):
            return config.frame_size({"frame_ratio": ratio, "resolution": res, **kw})
        self.assertEqual({r: size(r) for r in config.FRAME_RATIOS if r != "custom"}, {
            "16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350),
            "3:4": (1080, 1440), "4:3": (1440, 1080), "21:9": (2520, 1080)})
        self.assertEqual(config.frame_size({}), (1920, 1080))
        for res, wh in config.RESOLUTIONS.items():       # 16:9 giữ nguyên như các bản trước
            self.assertEqual(size("16:9", res), wh)
        for r in config.FRAME_RATIOS:
            for res in ("720p", "1080p", "1440p", "2160p"):
                w, h = size(r, res)
                self.assertTrue(w % 2 == h % 2 == 0 and max(w, h) <= 3840, (r, res, w, h))
        self.assertEqual(size("custom", "original", custom_width=1001, custom_height=99999), (1000, config.FRAME_MAX))
        self.assertEqual(size("custom", custom_width="x", custom_height=None), (1920, 1080))


class TestOverlayLibrary(unittest.TestCase):
    def test_add_dedupe_remove(self):
        old = config.OVERLAYS_FILE
        with tempfile.TemporaryDirectory() as d:
            config.OVERLAYS_FILE = Path(d) / "overlays.json"
            try:
                self.assertEqual(storage.load_overlays(), [])
                a, b = os.path.join(d, "a.mov"), os.path.join(d, "b.mov")
                storage.add_overlays([a])
                storage.add_overlays([b, a, b])
                self.assertEqual(storage.load_overlays(), [b, a])
                storage.remove_overlay(b)
                self.assertEqual(storage.load_overlays(), [a])
                config.OVERLAYS_FILE.write_text("hỏng", encoding="utf-8")
                self.assertEqual(storage.load_overlays(), [])
            finally:
                config.OVERLAYS_FILE = old


if __name__ == "__main__":
    unittest.main()
