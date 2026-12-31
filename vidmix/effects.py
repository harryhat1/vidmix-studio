"""Hiệu ứng video: mô hình dữ liệu, chuẩn hóa, mô tả và tạo chuỗi filter FFmpeg.

Hiệu ứng hình ảnh và lớp phủ được áp dụng ở bước cuối (khi ghép video + nhạc) nên không
làm mất hiệu lực cache chuẩn hóa clip; riêng chuyển cảnh nằm ở bước chuẩn hóa từng clip. Mỗi video trong hàng đợi giữ bộ hiệu ứng riêng
(``MixJob.effects``) và có thể sửa riêng hoặc hàng loạt ở tab Hàng đợi.
"""
from __future__ import annotations

import copy
import os

FADE_MAX = 5.0
BORDER_MAX = 40
PCT_VOLUME_MAX = 50       # độ sáng / tương phản: -50..50 %
PCT_SAT_MAX = 100         # độ bão hòa: -100..100 %

OPACITY_MIN, OPACITY_MAX = 10, 100
TRANSITION_SECONDS = 0.35   # thời lượng mỗi nửa chuyển cảnh

LOOKS = {
    "none": "Giữ nguyên",
    "warm": "Ấm áp",
    "cool": "Lạnh",
    "vintage": "Hoài cổ",
    "cinematic": "Điện ảnh",
}
LOOK_FILTERS = {
    "warm": "colorbalance=rs=.06:gs=.01:bs=-.08:rm=.05:bm=-.06:rh=.04:bh=-.05",
    "cool": "colorbalance=rs=-.06:bs=.08:rm=-.05:bm=.06:rh=-.04:bh=.05",
    "vintage": "curves=preset=vintage",
    "cinematic": "colorbalance=rs=-.08:gs=.01:bs=.1:rm=.04:bm=-.03:rh=.09:bh=-.09,eq=contrast=1.06:saturation=1.05",
}
OVERLAYS = {
    "none": "Không",
    "snow": "Tuyết rơi",
    "dust": "Bụi sáng vàng",
    "light": "Lóa sáng ấm",
    "custom": "File của tôi",
}
TRANSITIONS = {
    "none": "Cắt thẳng",
    "black": "Mờ qua đen",
    "white": "Chớp trắng",
}

DEFAULT_EFFECTS: dict = {
    "fade_in": 0.0,        # giây, 0 = tắt (0..5)
    "fade_out": 0.0,       # giây, 0 = tắt (0..5)
    "brightness": 0,       # % (-50..50)
    "contrast": 0,         # % (-50..50)
    "saturation": 0,       # % (-100..100)
    "grayscale": False,    # đen trắng
    "sepia": False,        # màu cổ điển
    "mirror": False,       # lật ngang
    "vignette": False,     # tối bốn góc
    "sharpen": False,      # làm nét nhẹ
    "grain": False,        # nhiễu phim
    "border": 0,           # viền trắng bao quanh, pixel (0..40, 0 = tắt)
    "look": "none",        # tông màu dựng sẵn (LOOKS)
    "overlay": "none",     # lớp phủ chuyển động (OVERLAYS)
    "overlay_file": "",    # file lớp phủ riêng khi overlay = custom
    "overlay_opacity": 100,  # độ đậm lớp phủ, % (10..100)
    "transition": "none",  # chuyển cảnh giữa các clip (TRANSITIONS)
}

EFFECT_FIELDS = tuple(DEFAULT_EFFECTS.keys())
FLOAT_FIELDS = ("fade_in", "fade_out")
INT_FIELDS = ("brightness", "contrast", "saturation", "border")
BOOL_FIELDS = ("grayscale", "sepia", "mirror", "vignette", "sharpen", "grain")


def default_effects() -> dict:
    return copy.deepcopy(DEFAULT_EFFECTS)


def _flag(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "có", "co")
    return bool(v)


def _float(v, lo: float, hi: float) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return 0.0
    if n != n:  # NaN
        return 0.0
    return max(lo, min(hi, round(n, 2)))


def _int(v, lo: int, hi: int) -> int:
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return 0
    return max(lo, min(hi, n))


def normalize_effects(raw) -> dict:
    """Trả về bộ hiệu ứng hợp lệ (đủ khóa, giá trị trong giới hạn); giá trị lạ bị bỏ qua."""
    out = default_effects()
    if not isinstance(raw, dict):
        return out
    out["fade_in"] = _float(raw.get("fade_in", 0), 0.0, FADE_MAX)
    out["fade_out"] = _float(raw.get("fade_out", 0), 0.0, FADE_MAX)
    out["brightness"] = _int(raw.get("brightness", 0), -PCT_VOLUME_MAX, PCT_VOLUME_MAX)
    out["contrast"] = _int(raw.get("contrast", 0), -PCT_VOLUME_MAX, PCT_VOLUME_MAX)
    out["saturation"] = _int(raw.get("saturation", 0), -PCT_SAT_MAX, PCT_SAT_MAX)
    out["border"] = _int(raw.get("border", 0), 0, BORDER_MAX)
    for k in BOOL_FIELDS:
        out[k] = _flag(raw.get(k, False))
    for k, allowed in (("look", LOOKS), ("overlay", OVERLAYS), ("transition", TRANSITIONS)):
        v = raw.get(k)
        out[k] = v if isinstance(v, str) and v in allowed else "none"
    if out["overlay"] == "custom":
        path = raw.get("overlay_file")
        out["overlay_file"] = path.strip() if isinstance(path, str) else ""
        if not out["overlay_file"]:
            out["overlay"] = "none"
    if out["overlay"] != "none":
        out["overlay_opacity"] = _int(raw.get("overlay_opacity", 100), OPACITY_MIN, OPACITY_MAX)
    return out


# tên ngắn gọn để dùng nội bộ
normalize = normalize_effects


def has_effects(fx) -> bool:
    """True nếu bộ hiệu ứng có ít nhất một hiệu ứng đang bật."""
    return normalize_effects(fx) != DEFAULT_EFFECTS


def needs_final_render(fx) -> bool:
    """True nếu bước ghép cuối phải mã hóa lại hình (mọi hiệu ứng trừ chuyển cảnh)."""
    f = normalize_effects(fx)
    f["transition"] = "none"
    return f != DEFAULT_EFFECTS


def describe_effects(fx) -> str:
    """Mô tả ngắn gọn bằng tiếng Việt, ví dụ 'Fade vào 1s, Đen trắng, Viền trắng 8px'."""
    f = normalize_effects(fx)
    bits: list[str] = []
    if f["fade_in"] > 0:
        bits.append(f"Fade vào {f['fade_in']:g}s")
    if f["fade_out"] > 0:
        bits.append(f"Fade ra {f['fade_out']:g}s")
    if f["brightness"]:
        bits.append(f"Sáng {f['brightness']:+d}%")
    if f["contrast"]:
        bits.append(f"Tương phản {f['contrast']:+d}%")
    if f["saturation"]:
        bits.append(f"Bão hòa {f['saturation']:+d}%")
    if f["grayscale"]:
        bits.append("Đen trắng")
    if f["sepia"]:
        bits.append("Sepia")
    if f["mirror"]:
        bits.append("Lật ngang")
    if f["vignette"]:
        bits.append("Tối góc")
    if f["sharpen"]:
        bits.append("Làm nét")
    if f["grain"]:
        bits.append("Nhiễu phim")
    if f["border"] > 0:
        bits.append(f"Viền trắng {f['border']}px")
    if f["look"] != "none":
        bits.append(f"Tông {LOOKS[f['look']].lower()}")
    if f["overlay"] != "none":
        name = os.path.basename(f["overlay_file"]) if f["overlay"] == "custom" else OVERLAYS[f["overlay"]]
        extra = f" {f['overlay_opacity']}%" if f["overlay_opacity"] < 100 else ""
        bits.append(f"Lớp phủ: {name}{extra}")
    if f["transition"] != "none":
        bits.append(f"Chuyển cảnh: {TRANSITIONS[f['transition']].lower()}")
    return ", ".join(bits)


def video_filters(fx, width: int, height: int, duration: float) -> list[str]:
    """Danh sách filter FFmpeg (theo thứ tự áp dụng) cho video đã ở khung width×height, chưa gồm lớp phủ."""
    out = _picture_filters(fx) + _frame_filters(fx, width, height, duration)
    if out:
        out.append("format=yuv420p")
    return out


def _picture_filters(fx) -> list[str]:
    """Lật, chỉnh màu, tông màu, làm nét, tối góc, nhiễu — nằm DƯỚI lớp phủ."""
    f = normalize_effects(fx)
    out: list[str] = []
    if f["mirror"]:
        out.append("hflip")
    if f["brightness"] or f["contrast"] or f["saturation"]:
        b = f["brightness"] / 100.0
        c = 1.0 + f["contrast"] / 100.0
        s = 1.0 + f["saturation"] / 100.0
        out.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}:eval=init")
    if f["grayscale"]:
        out.append("hue=s=0")
    if f["sepia"]:
        out.append("colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131:0")
    if f["look"] != "none":
        out.append(LOOK_FILTERS[f["look"]])
    if f["sharpen"]:
        out.append("unsharp=5:5:0.8:5:5:0.0")
    if f["vignette"]:
        out.append("vignette=angle=PI/5")
    if f["grain"]:
        out.append("noise=alls=10:allf=t+u")
    return out


def _frame_filters(fx, width: int, height: int, duration: float) -> list[str]:
    """Viền và fade — nằm TRÊN lớp phủ."""
    f = normalize_effects(fx)
    out: list[str] = []
    # viền số chẵn (màu 4:2:0 cần tọa độ chẵn); bỏ qua khi khung quá nhỏ so với viền
    b = f["border"] + f["border"] % 2
    if b > 0 and width > 4 * b and height > 4 * b:
        iw = width - 2 * b
        ih = height - 2 * b
        out.append(f"scale={iw}:{ih}:flags=bicubic,pad={width}:{height}:{b}:{b}:color=white")
    if duration > 0:
        if f["fade_in"] > 0:
            d = min(f["fade_in"], duration)
            out.append(f"fade=t=in:st=0:d={d:.2f}")
        if f["fade_out"] > 0:
            d = min(f["fade_out"], duration)
            st = max(0.0, duration - d)
            out.append(f"fade=t=out:st={st:.2f}:d={d:.2f}")
    return out


def video_graph(fx, width: int, height: int, duration: float, src: str, dst: str,
                overlay_input: int | None = None, overlay_alpha: bool = False, fps: float = 30.0) -> str:
    """Đồ thị filter hoàn chỉnh từ nhãn src tới dst, gồm cả lớp phủ ở input số overlay_input.

    Lớp phủ có kênh trong suốt được đặt chồng; lớp phủ nền đen được hòa kiểu Screen (đen = trong suốt).
    """
    f = normalize_effects(fx)
    post = ",".join(_frame_filters(f, width, height, duration) + ["format=yuv420p"])
    pre = _picture_filters(f)
    if overlay_input is None:
        return f"{src}{','.join(pre + [post])}{dst}"
    op = f["overlay_opacity"] / 100.0
    fit = (f"[{overlay_input}:v:0]fps={fps:g},scale={width}:{height}:force_original_aspect_ratio=increase:"
           f"flags=bilinear,crop={width}:{height},setsar=1")
    if overlay_alpha:
        parts = [f"{src}{','.join(pre + ['null'])}[fxb]",
                 f"{fit},format=yuva420p,colorchannelmixer=aa={op:.2f}[fxo]",
                 f"[fxb][fxo]overlay=0:0:shortest=0:eof_action=repeat,{post}{dst}"]
    else:
        parts = [f"{src}{','.join(pre + ['format=gbrp'])}[fxb]",
                 f"{fit},format=gbrp[fxo]",
                 f"[fxb][fxo]blend=all_mode=screen:all_opacity={op:.2f}:shortest=0,{post}{dst}"]
    return ";".join(parts)


def transition_filters(kind: str, length: float, first: bool, last: bool) -> list[str]:
    """Fade đầu/cuối MỘT clip để tạo chuyển cảnh; đầu video và cuối video không bị ảnh hưởng."""
    if kind not in ("black", "white") or length <= 0.15:
        return []
    d = min(TRANSITION_SECONDS, length / 3.0)
    out: list[str] = []
    if not first:
        out.append(f"fade=t=in:st=0:d={d:.3f}:color={kind}")
    if kind == "black" and not last:
        out.append(f"fade=t=out:st={max(0.0, length - d):.3f}:d={d:.3f}:color=black")
    return out


def filter_chain(fx, width: int, height: int, duration: float) -> str:
    """Chuỗi filter nối bằng dấu phẩy; rỗng nếu không có hiệu ứng."""
    return ",".join(video_filters(fx, width, height, duration))
