"""Kiểm thử đơn vị cho mô-đun hiệu ứng video (không cần FFmpeg)."""
from __future__ import annotations

import unittest

from vidmix import effects as fx


class TestEffectsModel(unittest.TestCase):
    def test_default_has_no_effect(self):
        d = fx.default_effects()
        self.assertFalse(fx.has_effects(d))
        self.assertFalse(fx.has_effects(None))
        self.assertFalse(fx.has_effects({}))
        self.assertEqual(fx.describe_effects(d), "")
        self.assertEqual(fx.filter_chain(d, 1920, 1080, 10.0), "")
        self.assertEqual(fx.video_filters(d, 1920, 1080, 10.0), [])

    def test_default_is_a_fresh_copy(self):
        a = fx.default_effects()
        a["grayscale"] = True
        self.assertFalse(fx.default_effects()["grayscale"])

    def test_normalize_clamps_and_fills(self):
        n = fx.normalize_effects({
            "fade_in": 99, "fade_out": -3, "brightness": 500, "contrast": -500,
            "saturation": 250, "border": 999, "grayscale": "yes", "sepia": 0,
            "mirror": "true", "vignette": "không", "sharpen": 1, "grain": False, "lạ": 123,
        })
        self.assertEqual(n["fade_in"], fx.FADE_MAX)
        self.assertEqual(n["fade_out"], 0.0)
        self.assertEqual(n["brightness"], fx.PCT_VOLUME_MAX)
        self.assertEqual(n["contrast"], -fx.PCT_VOLUME_MAX)
        self.assertEqual(n["saturation"], fx.PCT_SAT_MAX)
        self.assertEqual(n["border"], fx.BORDER_MAX)
        self.assertIs(n["grayscale"], True)
        self.assertIs(n["sepia"], False)
        self.assertIs(n["mirror"], True)
        self.assertIs(n["vignette"], False)
        self.assertIs(n["sharpen"], True)
        self.assertIs(n["grain"], False)
        self.assertEqual(set(n.keys()), set(fx.EFFECT_FIELDS))
        self.assertNotIn("lạ", n)

    def test_normalize_bad_input(self):
        for bad in (None, [], "abc", 5, {"brightness": "abc", "fade_in": float("nan"), "border": None}):
            n = fx.normalize_effects(bad)
            self.assertEqual(n, fx.default_effects(), bad)
        self.assertEqual(fx.normalize_effects({"fade_in": "1.5"})["fade_in"], 1.5)
        self.assertEqual(fx.normalize_effects({"border": 7.6})["border"], 8)

    def test_has_effects_detects_each_field(self):
        for key, val in (("fade_in", 0.5), ("fade_out", 1.0), ("brightness", 5), ("contrast", -5),
                         ("saturation", 10), ("border", 4), ("grayscale", True), ("sepia", True),
                         ("mirror", True), ("vignette", True), ("sharpen", True), ("grain", True)):
            f = fx.default_effects()
            f[key] = val
            self.assertTrue(fx.has_effects(f), key)
            self.assertTrue(fx.describe_effects(f), key)
            chain = fx.filter_chain(f, 640, 360, 10.0)
            self.assertTrue(chain.endswith("format=yuv420p"), f"{key}: {chain}")

    def test_describe_vietnamese(self):
        d = fx.describe_effects({"fade_in": 1.0, "fade_out": 0.5, "grayscale": True, "border": 8,
                                 "brightness": 10, "saturation": -20})
        self.assertIn("Fade vào 1s", d)
        self.assertIn("Fade ra 0.5s", d)
        self.assertIn("Đen trắng", d)
        self.assertIn("Viền trắng 8px", d)
        self.assertIn("Sáng +10%", d)
        self.assertIn("Bão hòa -20%", d)

    def test_filter_chain_order_and_content(self):
        f = {"mirror": True, "brightness": 10, "contrast": 20, "saturation": -50, "grayscale": True,
             "sepia": True, "sharpen": True, "vignette": True, "grain": True, "border": 20,
             "fade_in": 1.0, "fade_out": 2.0}
        chain = fx.filter_chain(f, 1920, 1080, 10.0)
        parts = chain.split(",")
        self.assertEqual(parts[0], "hflip")
        self.assertTrue(parts[1].startswith("eq=brightness=0.100:contrast=1.200:saturation=0.500"), parts[1])
        self.assertIn("hue=s=0", parts)
        self.assertIn("colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131:0", parts)
        self.assertIn("unsharp=5:5:0.8:5:5:0.0", parts)
        self.assertIn("vignette=angle=PI/5", parts)
        self.assertIn("noise=alls=10:allf=t+u", parts)
        self.assertIn("scale=1880:1040:flags=bicubic", parts)
        self.assertIn("pad=1920:1080:20:20:color=white", parts)
        self.assertIn("fade=t=in:st=0:d=1.00", parts)
        # fade ra bắt đầu tại duration - d = 8.0s
        self.assertIn("fade=t=out:st=8.00:d=2.00", parts)
        self.assertEqual(parts[-1], "format=yuv420p")

    def test_fade_is_clamped_to_duration(self):
        chain = fx.filter_chain({"fade_in": 5.0, "fade_out": 5.0}, 640, 360, 2.0)
        self.assertIn("fade=t=in:st=0:d=2.00", chain)
        self.assertIn("fade=t=out:st=0.00:d=2.00", chain)
        # duration = 0: bỏ qua fade
        self.assertNotIn("fade=", fx.filter_chain({"fade_in": 1.0, "fade_out": 1.0}, 640, 360, 0.0))

    def test_border_disabled_for_tiny_frames(self):
        chain = fx.filter_chain({"border": 10}, 12, 12, 5.0)
        self.assertNotIn("pad=", chain)

    def test_passthrough_only_when_effect_on(self):
        # bật rồi tắt lại => chuỗi rỗng
        self.assertEqual(fx.filter_chain(fx.normalize_effects({"border": 0, "brightness": 0}), 640, 360, 3.0), "")

    def test_styles_normalize_and_describe(self):
        n = fx.normalize_effects({"look": "lạ", "overlay": 5, "transition": None, "overlay_opacity": 3})
        self.assertEqual(n, fx.default_effects())
        # chọn 'file của tôi' nhưng chưa có file = không có lớp phủ
        self.assertFalse(fx.has_effects({"overlay": "custom"}))
        # file cũ bị bỏ khi không dùng lớp phủ riêng; độ đậm bị giới hạn
        n = fx.normalize_effects({"overlay": "snow", "overlay_file": "C:/x.mov", "overlay_opacity": 1})
        self.assertEqual((n["overlay_file"], n["overlay_opacity"]), ("", fx.OPACITY_MIN))
        desc = fx.describe_effects({"look": "warm", "overlay": "snow", "overlay_opacity": 60, "transition": "black"})
        self.assertEqual(desc, "Tông ấm áp, Lớp phủ: Tuyết rơi 60%, Chuyển cảnh: mờ qua đen")

    def test_transition_does_not_need_final_render(self):
        self.assertFalse(fx.needs_final_render({"transition": "white"}))
        self.assertTrue(fx.has_effects({"transition": "white"}))
        self.assertTrue(fx.needs_final_render({"transition": "white", "overlay": "dust"}))

    def test_transition_keeps_video_start_and_end(self):
        self.assertEqual(fx.transition_filters("black", 3.0, True, True), [])
        self.assertEqual(len(fx.transition_filters("black", 3.0, False, False)), 2)
        self.assertEqual(len(fx.transition_filters("white", 3.0, False, False)), 1)
        self.assertEqual(fx.transition_filters("none", 3.0, False, False), [])


if __name__ == "__main__":
    unittest.main()
