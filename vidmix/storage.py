"""Lưu trữ cục bộ: settings.json, presets.json, history.json, usage.json."""
from __future__ import annotations

import copy
import json
import os
import time
from datetime import datetime
from pathlib import Path

from . import config, effects
from .util import read_json, write_json

MAX_HISTORY = 500


def _migrate(raw: dict) -> dict:
    """Đổi khóa cài đặt của bản cũ sang khóa hiện tại."""
    if raw.get("image_zoom") and "image_motion" not in raw:
        raw = {**raw, "image_motion": "zoom_in"}
    old = raw.get("pair_map")      # bản 1.3–1.6 lưu {nhạc: ảnh}
    if isinstance(old, dict) and old and "pair_rows" not in raw:
        raw = {**raw, "pair_rows": [{"image": img, "music": mus, "name": ""} for mus, img in old.items()]}
    return raw


def load_settings() -> dict:
    raw = read_json(config.SETTINGS_FILE, {})
    settings = copy.deepcopy(config.DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        raw = _migrate(raw)
        for k, v in raw.items():
            if k in settings:
                # Giữ đúng kiểu dữ liệu của mặc định khi có thể
                default = settings[k]
                try:
                    if isinstance(default, bool):
                        settings[k] = bool(v)
                    elif isinstance(default, int) and not isinstance(default, bool):
                        settings[k] = int(v)
                    elif isinstance(default, float):
                        settings[k] = float(v)
                    elif isinstance(default, dict):
                        settings[k] = copy.deepcopy(v) if isinstance(v, dict) else copy.deepcopy(default)
                    elif isinstance(default, list):
                        settings[k] = list(v) if isinstance(v, list) else default
                    elif isinstance(default, str):
                        settings[k] = str(v) if v is not None else ""
                    else:
                        settings[k] = v
                except (TypeError, ValueError):
                    settings[k] = default
    _validate_settings(settings)
    return settings


def _validate_settings(s: dict) -> None:
    if s.get("theme") not in ("dark", "light", "system"):
        s["theme"] = "dark"
    if s.get("accent") not in config.ACCENTS:
        s["accent"] = "emerald"
    if s.get("font_size") not in config.FONT_SIZES:
        s["font_size"] = "medium"
    if s.get("build_mode") not in config.BUILD_MODES:
        s["build_mode"] = "mix"
    rows = s.get("pair_rows")
    s["pair_rows"] = [{k: r[k] if isinstance(r.get(k), str) else "" for k in ("image", "music", "name", "motion", "overlay", "opacity")}
                      for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    for r in s["pair_rows"]:
        if r["motion"] not in config.VIDEO_MOTIONS:
            r["motion"] = ""
        if r["overlay"] not in ("", *(k for k in effects.OVERLAYS if k != "custom")) \
                and not r["overlay"].startswith("file:"):
            r["overlay"] = ""
        if not (r["opacity"].isdigit() and effects.OPACITY_MIN <= int(r["opacity"]) <= effects.OPACITY_MAX):
            r["opacity"] = ""
    if s.get("duration_mode") not in ("music", "custom"):
        s["duration_mode"] = "music"
    if s.get("naming_mode") not in config.NAMING_MODES:
        s["naming_mode"] = "number"
    if s.get("random_mode") not in config.RANDOM_MODES:
        s["random_mode"] = "normal"
    if s.get("method") not in config.METHODS:
        s["method"] = "auto"
    if s.get("gpu_encoder") not in config.GPU_ENCODERS:
        s["gpu_encoder"] = "auto"
    if s.get("resolution") not in config.RESOLUTIONS:
        s["resolution"] = "1080p"
    if s.get("frame_ratio") not in config.FRAME_RATIOS:
        s["frame_ratio"] = "16:9"
    s["custom_width"], s["custom_height"] = config.frame_size({**s, "frame_ratio": "custom"})
    if str(s.get("fps")) not in config.FPS_OPTIONS:
        s["fps"] = "30"
    else:
        s["fps"] = str(s["fps"])
    if s.get("aspect") not in config.ASPECTS:
        s["aspect"] = "letterbox"
    if s.get("custom_short") not in ("loop", "silence"):
        s["custom_short"] = "loop"
    s["custom_h"] = max(0, min(24, int(s.get("custom_h", 0))))
    s["custom_m"] = max(0, min(59, int(s.get("custom_m", 0))))
    s["custom_s"] = max(0, min(59, int(s.get("custom_s", 0))))
    s["versions"] = max(1, min(100, int(s.get("versions", 1))))
    s["no_music_count"] = max(1, min(5000, int(s.get("no_music_count", 1))))
    s["original_volume"] = max(0, min(200, int(s.get("original_volume", 100))))
    s["music_volume"] = max(0, min(200, int(s.get("music_volume", 100))))
    # ảnh nguồn
    try:
        img_d = float(s.get("image_duration", config.IMAGE_DURATION_DEFAULT))
    except (TypeError, ValueError):
        img_d = config.IMAGE_DURATION_DEFAULT
    if img_d != img_d:  # NaN
        img_d = config.IMAGE_DURATION_DEFAULT
    s["image_duration"] = max(config.IMAGE_DURATION_MIN,
                              min(config.IMAGE_DURATION_MAX, round(img_d, 2)))
    if s.get("image_motion") not in config.IMAGE_MOTIONS:
        s["image_motion"] = "random"
    picked = s.get("image_motion_set")
    s["image_motion_set"] = [k for k in config.IMAGE_MOTION_KINDS if k in picked] if isinstance(picked, list) \
        else list(config.IMAGE_MOTION_SET_DEFAULT)
    # hiệu ứng video: luôn đủ khóa, giá trị trong giới hạn
    s["effects"] = effects.normalize_effects(s.get("effects"))


def save_settings(settings: dict) -> None:
    write_json(config.SETTINGS_FILE, settings)


# ----------------------------------------------------------- kho lớp phủ
def load_overlays() -> list[str]:
    """Các file lớp phủ đã thêm, mới nhất trước (có thể gồm file đang tạm thời không thấy)."""
    raw = read_json(config.OVERLAYS_FILE, [])
    return [p for p in raw if isinstance(p, str) and p] if isinstance(raw, list) else []


def add_overlays(paths: list[str]) -> None:
    new = list(dict.fromkeys(os.path.normpath(p) for p in paths if p))
    keys = {os.path.normcase(p) for p in new}
    old = load_overlays()
    merged = new + [p for p in old if os.path.normcase(p) not in keys]
    if merged != old:
        write_json(config.OVERLAYS_FILE, merged)


def remove_overlay(path: str) -> None:
    key = os.path.normcase(os.path.normpath(path))
    write_json(config.OVERLAYS_FILE, [p for p in load_overlays() if os.path.normcase(os.path.normpath(p)) != key])


# ------------------------------------------------------------------ presets
def load_presets() -> list[dict]:
    raw = read_json(config.PRESETS_FILE, [])
    out: list[dict] = []
    if isinstance(raw, list):
        for p in raw:
            if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("settings"), dict):
                out.append(p)
    return out


def save_presets(presets: list[dict]) -> None:
    write_json(config.PRESETS_FILE, presets)


def settings_snapshot_for_preset(settings: dict) -> dict:
    """Bỏ các trường danh sách file/thư mục khi lưu preset."""
    skip = {"pair_rows", "pair_touched", "selected_music", "music_items", "source_files", "window_geometry", "output_dir",
            "theme", "accent", "notify_on_finish"}
    return {k: copy.deepcopy(v) for k, v in settings.items() if k not in skip}


# ------------------------------------------------------------------ history
def load_history() -> list[dict]:
    raw = read_json(config.HISTORY_FILE, [])
    return [h for h in raw if isinstance(h, dict) and h.get("path")] if isinstance(raw, list) else []


def add_history(entries: list[dict]) -> list[dict]:
    hist = load_history()
    hist = entries + hist
    hist = hist[:MAX_HISTORY]
    write_json(config.HISTORY_FILE, hist)
    return hist


def clear_history() -> None:
    write_json(config.HISTORY_FILE, [])


# ------------------------------------------------------------------ usage
def load_usage() -> dict[str, int]:
    raw = read_json(config.USAGE_FILE, {})
    counts = raw.get("counts") if isinstance(raw, dict) else None
    if not isinstance(counts, dict):
        return {}
    out: dict[str, int] = {}
    for k, v in counts.items():
        try:
            out[str(k)] = int(v)
        except (TypeError, ValueError):
            continue
    return out


def save_usage(counts: dict[str, int]) -> None:
    write_json(config.USAGE_FILE, {"counts": counts, "updated": datetime.now().isoformat(timespec="seconds")})


def merge_usage(delta: dict[str, int]) -> dict[str, int]:
    counts = load_usage()
    for k, v in delta.items():
        counts[k] = counts.get(k, 0) + int(v)
    save_usage(counts)
    return counts


def reset_usage() -> None:
    save_usage({})


# ------------------------------------------------------------------ config export/import
def export_config(path: str, settings: dict) -> None:
    data = {
        "app": config.APP_NAME,
        "version": config.VERSION,
        "config_version": config.CONFIG_VERSION,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "settings": settings,
        "presets": load_presets(),
    }
    write_json(Path(path), data)


def import_config(path: str) -> tuple[dict, list[dict]]:
    """Đọc file cấu hình xuất trước đó; trả về (settings, presets)."""
    raw = read_json(Path(path), None)
    if not isinstance(raw, dict) or not isinstance(raw.get("settings"), dict):
        raise ValueError("File cấu hình không hợp lệ.")
    merged = copy.deepcopy(config.DEFAULT_SETTINGS)
    for k, v in _migrate(raw["settings"]).items():
        if k in merged:
            merged[k] = v
    _validate_settings(merged)
    presets = raw.get("presets") if isinstance(raw.get("presets"), list) else []
    clean_presets = [p for p in presets if isinstance(p, dict) and isinstance(p.get("name"), str)
                     and isinstance(p.get("settings"), dict)]
    return merged, clean_presets
