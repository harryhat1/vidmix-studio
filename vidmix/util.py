"""Tiện ích dùng chung."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def fmt_duration(seconds: float) -> str:
    """Định dạng giây thành m:ss hoặc h:mm:ss."""
    try:
        seconds = max(0, int(round(float(seconds))))
    except Exception:
        seconds = 0
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_bytes(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def sanitize_filename(name: str) -> str:
    """Đổi ký tự không hợp lệ trên Windows thành dấu gạch dưới, bỏ dấu chấm/khoảng trắng cuối."""
    cleaned = _INVALID.sub("_", str(name or ""))
    cleaned = cleaned.strip().rstrip(". ")
    if not cleaned:
        cleaned = "Video"
    stem = cleaned.split(".")[0].upper()
    if stem in _RESERVED:
        cleaned = "_" + cleaned
    return cleaned


def unique_in_set(base: str, used_lower: set[str]) -> str:
    """Trả về tên chưa dùng (so sánh không phân biệt hoa thường); thêm ' (2)', ' (3)'..."""
    candidate = base
    n = 2
    while candidate.lower() in used_lower:
        candidate = f"{base} ({n})"
        n += 1
    used_lower.add(candidate.lower())
    return candidate


def read_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path: Path, data) -> None:
    """Ghi JSON nguyên tử (ghi file tạm rồi thay thế)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def dir_size(path: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
    except OSError:
        pass
    return total


def open_in_explorer(path: str | Path, select: bool = False) -> None:
    """Mở thư mục (hoặc chọn file) trong Windows Explorer; mở file bằng ứng dụng mặc định."""
    p = Path(path)
    if os.name != "nt":
        return
    if select and p.is_file():
        os.spawnl(os.P_NOWAIT, "explorer.exe", "explorer.exe", f"/select,{p}")
    elif p.is_dir():
        os.startfile(str(p))  # type: ignore[attr-defined]
    elif p.is_file():
        os.startfile(str(p))  # type: ignore[attr-defined]
