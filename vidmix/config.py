"""Cấu hình chung, đường dẫn và giá trị mặc định cho VidMix Studio."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from . import effects as effects_mod

APP_NAME = "VidMix Studio"
APP_ID = "VidMixStudio"
VERSION = "1.11.0"
CONFIG_VERSION = 1

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".ts", ".wmv", ".mpg", ".mpeg", ".flv", ".3gp"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif", ".ape"}
IMAGE_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".bmp", ".tif", ".tiff"}
IMAGE_DURATION_MIN = 0.5
IMAGE_DURATION_MAX = 120.0
IMAGE_DURATION_DEFAULT = 3.0
IMAGE_MOTIONS = {
    "none": "Đứng yên",
    "zoom_in": "Phóng to chậm",
    "zoom_out": "Thu nhỏ chậm",
    "pan_right": "Lia sang phải",
    "pan_left": "Lia sang trái",
    "pan_up": "Lia lên",
    "pan_down": "Lia xuống",
    "diagonal": "Lia chéo",
    "zoom_pan": "Phóng to + lia",
    "drift": "Trôi bồng bềnh",
    "breath": "Nhịp thở",
    "shake": "Rung máy quay",
    "random": "Ngẫu nhiên tất cả các kiểu",
    "random_set": "Ngẫu nhiên trong các kiểu tôi chọn",
}
IMAGE_MOTION_KINDS = tuple(k for k in IMAGE_MOTIONS if k not in ("none", "random", "random_set"))
# lựa chọn cho riêng một video ('' = theo lựa chọn chung ở mục Nguồn video & ảnh)
VIDEO_MOTIONS = {"": "Theo chung", "none": IMAGE_MOTIONS["none"], **{k: IMAGE_MOTIONS[k] for k in IMAGE_MOTION_KINDS}}


def motion_pool(settings: dict) -> list[str]:
    """Các kiểu dùng khi chia ngẫu nhiên: theo bảng tích nếu đang chọn random_set, ngược lại là tất cả."""
    if settings.get("image_motion") == "random_set":
        picked = [k for k in IMAGE_MOTION_KINDS if k in (settings.get("image_motion_set") or [])]
        if picked:
            return picked
    return list(IMAGE_MOTION_KINDS)


IMAGE_MOTION_SET_DEFAULT = ["zoom_in", "zoom_out", "pan_right", "pan_left", "drift"]
IMAGE_MAX_SIDE = 3840   # kích thước "Gốc" theo ảnh máy ảnh được thu về tối đa 4K để GPU/trình phát đọc được

RESOLUTIONS: dict[str, tuple[int, int] | None] = {
    "720p": (1280, 720),
    "1080p": (1920, 1080),
    "1440p": (2560, 1440),
    "2160p": (3840, 2160),
    "original": None,
}
# Tỷ lệ khung hình xuất: khóa -> (nhãn, rộng, cao)
FRAME_RATIOS: dict[str, tuple[str, int, int]] = {
    "16:9": ("16:9 — Ngang (YouTube)", 16, 9),
    "9:16": ("9:16 — Dọc (TikTok, Reels, Shorts)", 9, 16),
    "1:1": ("1:1 — Vuông (Facebook, Instagram)", 1, 1),
    "4:5": ("4:5 — Dọc nhẹ (bài đăng Facebook, Instagram)", 4, 5),
    "3:4": ("3:4 — Dọc", 3, 4),
    "4:3": ("4:3 — Ngang kiểu cũ", 4, 3),
    "21:9": ("21:9 — Siêu rộng (điện ảnh)", 21, 9),
    "custom": ("Tùy chỉnh rộng × cao…", 0, 0),
}
FRAME_MIN, FRAME_MAX = 128, 4096


def frame_size(settings: dict) -> tuple[int, int] | None:
    """Kích thước khung xuất (số chẵn) theo tỷ lệ + độ phân giải; None = 'Gốc' (theo nguồn đầu tiên)."""
    ratio = settings.get("frame_ratio", "16:9")
    if ratio == "custom":
        out = []
        for key, default in (("custom_width", 1920), ("custom_height", 1080)):
            try:
                n = int(settings.get(key, default))
            except (TypeError, ValueError):
                n = default
            out.append(max(FRAME_MIN, min(FRAME_MAX, n)) // 2 * 2)
        return out[0], out[1]
    res = RESOLUTIONS.get(settings.get("resolution", "1080p"), (1920, 1080))
    if res is None:
        return None
    _label, a, b = FRAME_RATIOS.get(ratio) or FRAME_RATIOS["16:9"]
    # '1080p' là cạnh ngắn; cạnh dài không vượt 3840 để GPU và trình phát đọc được
    scale = min(res[1] / min(a, b), 3840 / max(a, b))
    return round(a * scale / 2) * 2, round(b * scale / 2) * 2


FPS_OPTIONS = ["24", "25", "30", "50", "60", "original"]


def base_dir() -> Path:
    """Thư mục gốc ứng dụng (cạnh exe khi đóng gói, gốc dự án khi chạy mã nguồn)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(path), prefix=".write_test_", delete=True):
            return True
    except Exception:
        return False


BASE_DIR = base_dir()
# Khi đóng gói bằng PyInstaller (onedir): tài nguyên (assets, bin) nằm trong _internal (sys._MEIPASS).
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR)) if getattr(sys, "frozen", False) else BASE_DIR


def _resolve_bin_dir() -> Path:
    """Ưu tiên bin/ trong tài nguyên đóng gói, sau đó bin/ cạnh exe (hoặc gốc dự án)."""
    for root in (RESOURCE_DIR, BASE_DIR):
        p = root / "bin"
        if p.is_dir():
            return p
    return BASE_DIR / "bin"


BIN_DIR = _resolve_bin_dir()


def _resolve_data_dir() -> Path:
    override = os.environ.get("VIDMIX_DATA_DIR")
    if override:
        p = Path(override)
        p.mkdir(parents=True, exist_ok=True)
        return p
    local = os.environ.get("LOCALAPPDATA") or str(Path.home())
    candidates = [BASE_DIR / "data", Path(local) / APP_ID / "data"]
    for cand in candidates:
        if _writable(cand):
            return cand
    return candidates[-1]


DATA_DIR = _resolve_data_dir()
CACHE_DIR = DATA_DIR / "cache"
LOG_DIR = DATA_DIR / "logs"
SETTINGS_FILE = DATA_DIR / "settings.json"
PRESETS_FILE = DATA_DIR / "presets.json"
HISTORY_FILE = DATA_DIR / "history.json"
USAGE_FILE = DATA_DIR / "usage.json"
OVERLAYS_FILE = DATA_DIR / "overlays.json"   # các file lớp phủ người dùng đã thêm
PROBE_CACHE_FILE = DATA_DIR / "probe_cache.json"

ACCENTS: dict[str, tuple[str, str]] = {
    # tên: (màu chính, màu hover)
    "emerald": ("#10b981", "#059669"),
    "blue": ("#3b82f6", "#2563eb"),
    "violet": ("#8b5cf6", "#7c3aed"),
    "rose": ("#f43f5e", "#e11d48"),
    "amber": ("#f59e0b", "#d97706"),
    "cyan": ("#06b6d4", "#0891b2"),
    "orange": ("#f97316", "#ea580c"),
}
ACCENT_LABELS = {
    "emerald": "Xanh lục bảo (Emerald)",
    "blue": "Xanh dương (Blue)",
    "violet": "Tím (Violet)",
    "rose": "Hồng đỏ (Rose)",
    "amber": "Hổ phách (Amber)",
    "cyan": "Xanh cyan (Cyan)",
    "orange": "Cam (Orange)",
}

# Cỡ chữ giao diện: khóa -> (nhãn, hệ số so với cỡ gốc 10pt)
FONT_SIZES: dict[str, tuple[str, float]] = {
    "small": ("Nhỏ", 1.0),
    "medium": ("Vừa", 1.15),
    "large": ("Lớn", 1.3),
    "xlarge": ("Rất lớn", 1.45),
}
BUILD_MODES = {
    "mix": "Trộn ngẫu nhiên cả kho nguồn vào từng video",
    "pair": "Ghép cặp: 1 ảnh (hoặc 1 clip) + 1 bài nhạc = 1 video",
}
RANDOM_MODES = ["normal", "smart", "unique"]
RANDOM_LABELS = {
    "normal": "Normal — xáo trộn, không lặp trong một vòng",
    "smart": "Smart — ưu tiên clip ít lượt dùng nhất",
    "unique": "Unique — xoay vòng cả kho trước khi lặp lại",
}
RANDOM_TIPS = {
    "normal": "Mỗi video xáo trộn ngẫu nhiên các clip; mỗi clip chỉ xuất hiện một lần trong một vòng, hết kho thì tạo vòng xáo trộn mới.",
    "smart": "Ưu tiên chọn clip có ít lượt dùng nhất (lưu trong thống kê sử dụng) để các clip được chia đều qua nhiều video.",
    "unique": "Dùng lần lượt toàn bộ kho clip theo một thứ tự xáo trộn chung cho cả batch, chỉ lặp lại khi đã dùng hết tất cả clip.",
}
METHODS = ["auto", "fast", "gpu", "cpu"]
METHOD_LABELS = {
    "auto": "Auto — thử Fast Mix → GPU → CPU",
    "fast": "Fast Mix — ghép không mã hóa lại",
    "gpu": "GPU Render — NVENC / AMF / QSV",
    "cpu": "CPU Render — libx264 CRF 18 veryfast",
}
METHOD_TIPS = {
    "auto": "Tự chọn: Fast Mix nếu mọi clip đều đủ điều kiện → GPU encoder đã kiểm tra hoạt động (NVENC / AMF / QSV) → CPU libx264.",
    "fast": "Fast Mix: chỉ ghép (concat) không mã hóa lại hình ảnh. Yêu cầu mọi clip là H.264 cùng kích thước, FPS, SPS/PPS và tắt 'Giữ âm gốc'. Rất nhanh, gần như không mất chất lượng.",
    "gpu": "GPU Render: mã hóa bằng card đồ họa (NVIDIA NVENC, AMD AMF hoặc Intel Quick Sync). Chọn encoder cụ thể ở ô GPU bên cạnh.",
    "cpu": "CPU Render: mã hóa bằng libx264, CRF 18, preset veryfast. Chạy được trên mọi máy, chất lượng cao.",
}
GPU_ENCODERS = {
    "auto": "Tự động",
    "nvenc": "NVIDIA NVENC",
    "amf": "AMD AMF",
    "qsv": "Intel Quick Sync (QSV)",
}
GPU_ENCODER_NAMES = {"nvenc": "h264_nvenc", "amf": "h264_amf", "qsv": "h264_qsv"}
ASPECTS = ["letterbox", "crop", "blur"]
ASPECT_LABELS = {
    "letterbox": "Viền đen (giữ trọn hình)",
    "crop": "Cắt đầy khung (cắt phần thừa)",
    "blur": "Nền mờ (giữ trọn hình)",
}
ASPECT_TIPS = {
    "letterbox": "Viền đen: giữ trọn khung hình gốc, thêm viền đen ở hai bên (hoặc trên dưới) để vừa khung đích. Không bao giờ kéo giãn méo hình.",
    "crop": "Cắt đầy khung: phóng to clip cho kín khung đích rồi cắt bớt phần thừa ở hai bên (hoặc trên dưới).",
    "blur": "Nền mờ: giữ trọn khung hình gốc ở giữa, phần dư được lấp bằng chính hình ảnh đó làm mờ và tối đi.",
}
NAMING_MODES = ["music", "number", "list"]
NAMING_LABELS = {
    "music": "Theo tên file nhạc",
    "number": "Tự đánh số (Video_001, Video_002…)",
    "list": "Nhập danh sách tên",
}

DEFAULT_SETTINGS: dict = {
    "font_size": "medium",        # FONT_SIZES
    "theme": "dark",              # dark / light / system
    "accent": "emerald",
    "build_mode": "mix",          # mix = trộn kho nguồn / pair = mỗi nguồn đi với đúng một bài nhạc
    "pair_autosort": True,        # tự xếp bảng ghép cặp theo tên file mỗi khi thêm ảnh/nhạc
    "pair_touched": False,        # người dùng đã đổi cặp bằng tay: khi tự xếp chỉ dời cả dòng, không ghép lại
    "pair_rows": [],              # bảng ghép cặp: [{"image", "music", "name", "motion", "overlay", "opacity"}], mỗi dòng một video
    "use_music": True,
    "duration_mode": "music",     # music / custom
    "custom_h": 0,
    "custom_m": 1,
    "custom_s": 0,
    "custom_short": "loop",       # loop / silence: khi nhạc ngắn hơn thời lượng tùy chỉnh
    "versions": 1,
    "no_music_count": 1,
    "naming_mode": "music",       # music / number / list
    "name_list": "",
    "prefix": "",
    "suffix": "",
    "output_dir": "",
    "random_mode": "normal",
    "loop_when_empty": True,
    "avoid_adjacent": True,
    "keep_original_audio": False,
    "original_volume": 100,
    "music_volume": 100,
    "method": "auto",
    "gpu_encoder": "auto",
    "frame_ratio": "16:9",        # FRAME_RATIOS
    "custom_width": 1920,         # dùng khi frame_ratio = custom
    "custom_height": 1080,
    "resolution": "1080p",
    "fps": "30",
    "aspect": "letterbox",
    "use_cache": True,
    "save_usage": False,
    "scan_recursive": True,
    "notify_on_finish": True,
    "image_duration": IMAGE_DURATION_DEFAULT,   # giây hiển thị mỗi ảnh khi dùng ảnh làm nguồn
    "image_motion": "random",                   # chuyển động của ảnh tĩnh (IMAGE_MOTIONS)
    "image_motion_set": list(IMAGE_MOTION_SET_DEFAULT),   # các kiểu được bốc khi image_motion = random_set
    "effects": effects_mod.default_effects(),   # hiệu ứng video mặc định cho batch mới
    "selected_music": [],         # list đường dẫn bài đã chọn
    "music_items": [],            # list {"path": ..., "checked": bool} để khôi phục danh sách
    "source_files": [],           # list clip đã đọc được lần trước
    "window_geometry": "",
}


def load_palette(theme: str, accent: str) -> dict[str, str]:
    """Trả về bảng màu cho theme light/dark + màu nhấn."""
    dark = theme == "dark"
    acc, acc_hover = ACCENTS.get(accent, ACCENTS["emerald"])
    if dark:
        return {
            "bg": "#0b1220",
            "sidebar": "#0f172a",
            "card": "#111c2e",
            "card2": "#16233a",
            "input": "#0d1626",
            "border": "#34486a",
            "text": "#f3f7fd",
            "muted": "#b4c3d9",
            "accent": acc,
            "accent_hover": acc_hover,
            "accent_text": "#04150f" if accent in ("emerald", "amber", "cyan", "orange") else "#ffffff",
            "accent_soft": _mix(acc, "#0b1220", 0.82),
            "accent_soft_text": acc,
            "danger": "#f87171",
            "ok": "#34d399",
            "warn": "#fbbf24",
            "hover": "#1a2942",
            "disabled": "#6b7f9c",
            "selection": _mix(acc, "#0b1220", 0.68),
        }
    return {
        "bg": "#d9e1eb",
        "sidebar": "#ffffff",
        "card": "#ffffff",
        "card2": "#e9eef5",
        "input": "#ffffff",
        "border": "#a9b8cb",
        "text": "#0a1524",
        "muted": "#33435a",
        "accent": acc,
        "accent_hover": acc_hover,
        "accent_text": "#ffffff",
        "accent_soft": _mix(acc, "#ffffff", 0.78),
        "accent_soft_text": _mix(acc_hover, "#000000", 0.32),
        "danger": "#dc2626",
        "ok": "#059669",
        "warn": "#b45309",
        "hover": "#dbe4ef",
        "disabled": "#7f8ea2",
        "selection": _mix(acc, "#ffffff", 0.66),
    }


def _mix(hex_a: str, hex_b: str, ratio_b: float) -> str:
    """Trộn màu hex_a với hex_b theo tỷ lệ ratio_b (0..1)."""
    a = hex_a.lstrip("#")
    b = hex_b.lstrip("#")
    ra, ga, ba = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
    rb, gb, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
    r = round(ra * (1 - ratio_b) + rb * ratio_b)
    g = round(ga * (1 - ratio_b) + gb * ratio_b)
    bl = round(ba * (1 - ratio_b) + bb * ratio_b)
    return f"#{r:02x}{g:02x}{bl:02x}"
